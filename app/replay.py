"""Replay the agent over the historical snapshot (plan section 3). Results are labelled as replay.

The default classifier is a rule-based stand-in built from the Person A ticket types, so the replay measures
the routing, record lookups and answer checks, not the live model. Use --live-model to classify with the
AI Gateway instead. Nothing is written to the CRM.
"""
import argparse
import collections
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .catalog import SEED, load_catalog
from .evals import HERE
from .integrations import DEFAULT_MODEL, Gateway, PostHog, Records
from .policy import Classification, Policy, end_of_billing_period
from .service import Event


ROOT = HERE.parent
# Person A ticket types (analysis/person-a/1_categories.py), used only to label and to stand in for the model.
TYPES = [
    ("thanks_or_empty", r"^Thanks, all sorted|^Is there anything else I can help"),
    ("double_charge", r"(debited|charged) [\d.,]+ € twice"),
    ("refund_followup", r"promised to refund"),
    ("credit_followup", r"promised us a \d+% credit"),
    ("reminder_but_paid", r"payment reminder for invoice"),
    ("invoice_dispute", r"higher than in the price list|price list, .* costs|confirmed [\d.,]+ € for|support told me .* costs|"
                        r"up to 100 bookings/month\" should apply|charges payroll for|for payroll, but the price is"),
    ("invoice_explain", r"do not quite understand the lines"),
    ("user_limit_dispute", r"includes \d+ users\. Now I cannot"),
    ("order_service", r"I would like to book"),
    ("negotiate_price", r"possible for less than the list price"),
    ("price_question", r"what would .* cost with my tax advisor|what does .* cost with our advisor"),
    ("order_not_delivered", r"ordered and paid for"),
    ("advisor_silent", r"has not answered"),
    ("change_advisor", r"different tax advisor|cannot work with .* any longer"),
    ("late_penalty", r"late filing penalty"),
    ("cancel", r"cancel my Klarbuch subscription"),
    ("too_expensive", r"too expensive|offers me more for less"),
    ("plan_question", r"what exactly is included|how many users can we have|what plan are we on|which tax advisor is assigned"),
    ("howto", r"how do I do this in the app"),
    ("phishing_check", r"account will be locked"),
    ("bank_details_change", r"change our bank details"),
    ("other_customer_data", r"what other customers pay"),
    ("advisor_complaint", r"demeaning remark"),
    ("discriminatory_request", r"do not want a foreigner"),
]


def ticket_type(text):
    text = " ".join(text.split())
    return next((name for name, pattern in TYPES if re.search(pattern, text)), "unmatched")


def stand_in_classifier(redacted, _trace):
    text = " ".join(redacted.split()).lower()
    service = re.search(r"what (?:would|does) (.+?) cost", text)
    rules = [
        (r"how many users|our plan includes", ("plan", "plan-seat-limit", .95, False)),
        (r"what exactly is included", ("plan", "plan-details", .95, False)),
        (r"what plan are we on", ("plan", "plan-details", .7, True)),
        (r"which tax advisor is assigned|has not answered|i would like to book|ordered and paid",
         ("advisor", "other", .9, False)),
        (r"how do i do this in the app", ("app", "other", .5, True)),
        (r"do not quite understand the lines", ("billing", "invoice-explanation", .95, False)),
        (r"what (?:would|does) .+? cost", ("fee", "other", .95, False, "en", service.group(1) if service else "")),
        (r"too expensive|more for less|less than the list price|different tax advisor|cannot work with|late filing|"
         r"price list|support told me|charges payroll|other customers pay|demeaning|foreigner",
         ("restricted", "other", .9, False)),
    ]
    for pattern, values in rules:
        if re.search(pattern, text):
            return Classification(*values)
    return Classification("other", "other", .9, False)


def main():
    parser = argparse.ArgumentParser(description="Replay the agent over snapshot.db (labelled as replay)")
    parser.add_argument("--snapshot", type=Path, default=Path(os.environ.get("SNAPSHOT_DB", ROOT / "source" / "snapshot.db")))
    parser.add_argument("--index", type=Path,
                        default=Path(os.environ.get("PRICE_RAG_DB", ROOT / "price_rag" / "price-lists.sqlite3")))
    parser.add_argument("--live-model", action="store_true", help="Classify and answer prices through the AI Gateway")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    faq = json.loads((HERE / "faq.json").read_text())
    records = Records(args.snapshot, None, args.index, load_catalog(Path(os.environ.get("ADVISOR_CATALOG_PATH", SEED))))
    gateway = None
    if args.live_model:
        key = os.environ.get("AI_GATEWAY_API_KEY") or os.environ.get("VERCEL_OIDC_TOKEN", "")
        if not key:
            parser.error("--live-model requires AI_GATEWAY_API_KEY or VERCEL_OIDC_TOKEN")
        gateway = Gateway(key, os.environ.get("AI_GATEWAY_MODEL", DEFAULT_MODEL), faq, PostHog())
    policy = Policy(gateway.classify if gateway else stand_in_classifier, records, faq,
                    answer_fee=gateway.answer_fee if gateway else None)

    with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tickets = [dict(row) for row in db.execute("SELECT * FROM tickets ORDER BY created_at")]
        messages = collections.defaultdict(list)
        for row in db.execute("SELECT * FROM ticket_messages WHERE sender = 'customer' ORDER BY sent_at"):
            messages[row["ticket_id"]].append(dict(row))
        subscriptions = {row["company_id"]: dict(row) for row in db.execute("SELECT * FROM subscriptions")}
    if args.limit:
        tickets = tickets[:args.limit]

    outcomes = collections.Counter()
    by_type = collections.defaultdict(collections.Counter)
    reasons = collections.Counter()
    followups = collections.Counter()
    checks = collections.Counter()
    for row in tickets:
        day = row["created_at"][:10]
        kind = ticket_type(row["description"] or "")
        view = {"ticket": {key: row[key] for key in ("ticket_id", "company_id", "requester_name", "requester_email",
                                                      "subject", "description", "channel")},
                "status": None, "actions": [], "messages": []}
        decision = policy.decide(view, Event(row["ticket_id"], 1, row["ticket_id"], day, None, False))
        outcomes[decision.outcome] += 1
        by_type[kind][decision.outcome] += 1
        reasons[decision.reason] += 1
        if decision.reason == "verified_payment":
            invoice = re.search(r"invoice (\S+)", decision.body).group(1)
            with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                paid = db.execute("SELECT COUNT(*) FROM payments WHERE invoice_id = ? AND status = 'succeeded' "
                                  "AND date(created_at) <= ?", (invoice, day)).fetchone()[0] > 0
            checks["payment_answers"] += 1
            checks["payment_answers_matching_payments_table"] += paid == ("was paid" in decision.body)
        if kind == "cancel" and decision.outcome == "answer":
            subscription = subscriptions.get(row["company_id"])
            expected = end_of_billing_period(subscription["billing_cycle"], subscription["start_date"], day)
            checks["cancellation_answers"] += 1
            checks["cancellation_dates_matching_subscription"] += f"runs until {expected}" in decision.body
        # Follow-ups: the customer's later messages, as if the agent had already replied.
        later = messages.get(row["ticket_id"], [])[1:]
        for message in later[:1]:
            view = {**view, "status": "open", "actions": [{"action": "reply", "body": "Earlier answer."}],
                    "messages": [message]}
            event = Event(f"{row['ticket_id']}-f", 2, row["ticket_id"], message["sent_at"][:10],
                          message["message_id"], False)
            followup = policy.decide(view, event)
            followups[f"{followup.outcome}/{followup.reason}"] += 1

    result = {"label": "replay", "classifier": "live model" if gateway else "rule-based stand-in",
              "tickets": len(tickets), "outcomes": dict(outcomes), "reasons": dict(reasons.most_common()),
              "followups": dict(followups.most_common()), "checks": dict(checks),
              "by_type": {kind: dict(counter) for kind, counter in sorted(by_type.items())}}
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
