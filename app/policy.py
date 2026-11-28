import calendar
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


INTENTS = ("plan", "app", "fee", "billing", "advisor", "restricted", "other")
SERVICES = {
    "fee-vat": "VAT return",
    "fee-payroll": "payroll",
    "fee-annual": "annual financial statements",
    "fee-bookkeeping": "bookkeeping",
}
ACKNOWLEDGMENTS = {
    "en": "Thanks for contacting Klarbuch. Our support team is reviewing your request and will get back to you shortly.",
    "de": "Vielen Dank für Ihre Nachricht. Unser Support-Team prüft Ihre Anfrage und meldet sich in Kürze bei Ihnen.",
}
COURTESY_REPLY = "Thank you for your message. Is there anything else we can help you with?"

# Security cases always go to a person. A bank detail change is only answered with the FAQ when a
# registered contact asks how to do it in the app (fix 3).
SECURITY = re.compile(
    r"\b(?:phish\w*|fraud|hacked|compromised|suspicious (?:e-?mail|message|link)|account will be locked|"
    r"is this (?:e-?mail|message) (?:really )?from you)\b", re.I)
BANK_CHANGE = re.compile(
    r"\b(?:change|update|new)\b.{0,45}\b(?:bank details|bank account|iban)\b|\bbankverbindung\b.{0,30}\bändern", re.I)
HOW_TO = re.compile(r"\b(?:how (?:do|can) (?:i|we)|where (?:do|can) (?:i|we)|wie (?:kann|können) (?:ich|wir))\b", re.I)
DEADLINE = re.compile(
    r"\b(?:filing|deadline|frist)\b.{0,45}\b(?:today|tomorrow|within 24 hours|heute|morgen|overdue)\b|"
    r"\b(?:today|tomorrow|heute|morgen)\b.{0,45}\b(?:filing|deadline|frist)\b", re.I)
# Topics with no single rule in the data stay with a person (see "Not in this FAQ").
REVIEW = re.compile(
    r"\b(?:refund\w*|credit(?!\s*card)|erstattung|gutschrift|discount\w*|rabatt|penalt\w+|"
    r"switch advisors?|different (?:tax )?advisor|tax advice|another customer|other customers|data request|"
    r"advisor complaint|disput\w*)\b", re.I)
DOUBLE_CHARGE = re.compile(
    r"\b(?:charged|debited|billed|paid)\b.{0,40}\btwice\b|\b(?:double|duplicate) (?:charge|debit|payment)s?\b|"
    r"\btwo debits\b|\bzweimal\b|\bdoppelt\b", re.I)
ADVISOR_CHANGE = re.compile(
    r"\bcannot work with\b|\b(?:different|another|new|other) (?:tax )?advisor\b|\bswitch advisors?\b|\bforeign\w*\b",
    re.I)
PAYMENT_REMINDER = re.compile(r"\b(?:payment reminder|reminder|mahnung|dunning)\b", re.I)
CANCELLATION = re.compile(r"\bcancel\w*\b.{0,60}\b(?:subscription|plan|klarbuch)\b|\bkündig\w*", re.I)
REFUND_PROMISE = re.compile(r"\bpromised (?:to |us a |me a |a )?refund", re.I)
CREDIT_PROMISE = re.compile(r"\bpromised (?:us|me) an? (\d+)\s*% credit(?: for (\d+) months?)?", re.I)
EARLIER_ANSWER = re.compile(r"\bpromise[ds]?\b|\b(?:support|your colleague|you) (?:told|said|confirmed)\b", re.I)
CLOSE = re.compile(
    r"\b(?:that was all|that'?s all|that is all|all sorted|all good|no further (?:help|questions)|"
    r"nothing (?:more|else)|(?:do not|don't) need (?:any )?(?:more|further|anything)|you can close|"
    r"problem (?:is )?solved|alles geklärt|keine weiteren fragen)\b", re.I)
# A close is only safe when nothing but the close phrase and thank-you words is left (fix 4).
CLOSING_FILLER = re.compile(
    r"\b(?:no|nope|ok|okay|great|perfect|thanks?|thank you|thx|a lot|many|very much|so much|again|everything|"
    r"is|it|was|that|all|good|fine|needed|this|the|ticket|now|danke|vielen|nein)\b", re.I)
THANKS = re.compile(r"(?:thanks|thank you|many thanks|thanks a lot|danke|vielen dank)[!.\s]*", re.I)
COURTESY_ONLY = re.compile(r"(?:thanks|thank you|many thanks|danke|vielen dank)[!.\s]*|"
                           r"is there anything else i can help you with\?", re.I)
INVOICE_REFERENCE = re.compile(r"\b(?:KB|R-ADV|INV)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)
AMOUNT = re.compile(r"(\d[\d.,]*\d|\d)\s*(?:€|eur\b)|€\s*(\d[\d.,]*\d|\d)", re.I)
ISSUERS = {"klarbuch": "Klarbuch", "advisor": "your tax advisor"}
GROSS_MARKERS = re.compile(r"\bincl(?:\.|uding|usive)?\s*(?:\d{1,2}\s*%\s*)?(?:vat|value added tax)\b|"
                           r"\binkl\.?\s*(?:\d{1,2}\s*%\s*)?(?:mwst|ust)\b|\bgross\b|\bbrutto\b", re.I)
NET_MARKERS = re.compile(r"\b(?:plus|excl(?:\.|uding|usive)?)\s*(?:\d{1,2}\s*%\s*)?(?:statutory\s*)?(?:vat|value added tax)\b|"
                         r"\bzzgl\.?|\bnet\b|\bnetto\b|\+\s*(?:\d{1,2}\s*%\s*)?vat\b", re.I)
ON_REQUEST = re.compile(r"\bon request\b|\bauf anfrage\b|\bupon request\b", re.I)

REASONS = {
    "urgent_or_security": "Security case or urgent deadline",
    "requires_support_policy": "Topic without a fixed support rule",
    "duplicate_charge": "The same invoice was paid more than once",
    "duplicate_unclear": "Customer reports a double charge the records do not explain",
    "refund_not_recorded": "Customer refers to a promised refund that is not recorded as processed",
    "credit_not_recorded": "Customer refers to a promised credit that the records do not show",
    "earlier_answer_review": "Customer refers to an earlier answer or promise",
    "followup_after_escalation": "Customer wrote again on an escalated ticket",
    "followup_for_support": "Customer says they are done, but the agent has not answered yet",
    "advisor_followup": "Advisor delay or tax question",
    "advisor_identity_review": "Customer asks who their tax advisor is",
    "unidentified_or_empty": "Sender is not a registered contact or the message is empty",
    "records_unavailable": "Customer records could not be read",
    "model_unavailable": "The classifier was not available",
    "uncertain_intent": "The request is unclear or has several issues",
    "language_review": "Message is not in English",
    "unsupported_intent": "No approved answer for this request",
    "faq_unapproved": "No approved FAQ answer matches",
    "billing_review": "Billing question the records do not answer",
    "payment_unverified": "No payment record for the invoice named",
    "plan_unverified": "No single active subscription found",
    "fee_scope_missing": "Advisor price question without a clear service",
    "fee_date_review": "Price question about a past date or negotiated price",
    "fee_evidence_missing": "No applicable price list found for this advisor and service",
    "fee_model_unavailable": "The price answer could not be generated",
    "fee_check_failed": "The price answer did not pass the checks against the price list",
    "service_error": "Processing error",
}
NEXT_ACTIONS = {
    "urgent_or_security": "Verify the sender through the registered contact before changing anything.",
    "duplicate_charge": "Refund the duplicate payment and confirm it to the customer.",
    "duplicate_unclear": "Check the customer's bank debits against the payments listed and reply.",
    "refund_not_recorded": "Check the refund status, process it if it is due, and reply.",
    "credit_not_recorded": "Check whether the credit was promised and apply it if it was.",
    "advisor_followup": "Check the advisor request and follow up with the advisor.",
    "advisor_identity_review": "Confirm the current advisor assignment and reply to the customer.",
    "fee_check_failed": "Confirm the price with the advisor's price list or the advisor.",
    "fee_evidence_missing": "Find the advisor's current price list or ask the advisor.",
}


@dataclass(frozen=True)
class Classification:
    intent: str
    topic: str
    confidence: float
    ambiguous: bool
    language: str = "en"
    service: str = ""


@dataclass(frozen=True)
class Decision:
    outcome: str
    priority: str
    reason: str
    intent: str = "other"
    body: str = ""
    allow_ack: bool = True
    language: str = "en"
    citations: tuple = ()
    review_draft: str = ""


@dataclass(frozen=True)
class FeePages:
    service: str = ""
    hits: tuple = ()
    documents: tuple = ()


def redact(ticket, latest=""):
    values = [ticket.get("subject", ""), latest or ticket.get("description", "")]
    text = "\n".join(str(value or "") for value in values)[:4500]
    text = re.sub(r"https?://\S+|[\w.+%-]+@[\w.-]+\.[a-z]{2,}", "[redacted]", text, flags=re.I)
    for name in (ticket.get("requester_name"), ticket.get("company_id")):
        if isinstance(name, str) and name.strip():
            text = re.sub(re.escape(name.strip()), "[redacted]", text, flags=re.I)
    text = re.sub(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){10,30}\b", "[redacted]", text, flags=re.I)
    text = re.sub(r"\b(?:[A-Z]{2,10}-)+\d[\w-]*\b|\+?\d[\d()., /-]*\d|\d", "[redacted]", text, flags=re.I)
    return text


def as_money(value):
    try:
        number = Decimal(str(value))
        if number.is_finite() and number >= 0 and number == number.quantize(Decimal("0.01")):
            return f"{number:,.2f} €"
    except InvalidOperation:
        return None
    return None


def parse_amount(raw):
    """Read 1.234,56 / 1,234.56 / 42,00 / 42.00 / 42 as a Decimal."""
    raw = raw.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2}|\d+", raw):
        raw = raw.replace(",", "")
    else:
        return None
    return Decimal(raw)


def amounts_in(text):
    values = set()
    for match in AMOUNT.finditer(text):
        value = parse_amount(match.group(1) or match.group(2))
        if value is not None:
            values.add(value)
    return values


def amount_variants(amount):
    whole, cents = f"{amount:.2f}".split(".")
    grouped = f"{int(whole):,}"
    variants = {f"{whole}.{cents}", f"{whole},{cents}", f"{grouped}.{cents}",
                f"{grouped.replace(',', '.')},{cents}"}
    if cents == "00":
        variants |= {whole, grouped, grouped.replace(",", "."), f"{whole},-", f"{whole}.-"}
    return variants


def lines_with_amount(text, amount):
    pattern = re.compile(r"(?<![\d.,])(?:" + "|".join(re.escape(v) for v in sorted(amount_variants(amount), key=len,
                                                                                    reverse=True)) + r")(?![\d])")
    return [line for line in text.splitlines() if pattern.search(line)]


def document_basis(text):
    gross, net = bool(GROSS_MARKERS.search(text)), bool(NET_MARKERS.search(text))
    if gross == net:
        return None
    return "gross" if gross else "net"


def check_fee_answer(answer, hits, bases):
    """Validate a model price answer against the retrieved pages. Returns (hit, reason)."""
    if not isinstance(answer, dict) or answer.get("answerable") is not True:
        return None, "not_answerable"
    if answer.get("on_request") is not False:
        return None, "on_request"
    index = answer.get("page_ref")
    if type(index) is not int or not 1 <= index <= len(hits):
        return None, "unknown_page"
    hit = hits[index - 1]
    try:
        amount = Decimal(str(answer.get("amount_eur")))
    except InvalidOperation:
        return None, "invalid_amount"
    if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
        return None, "invalid_amount"
    lines = lines_with_amount(hit["text"], amount)
    if not lines:
        return None, "amount_not_on_page"
    if any(ON_REQUEST.search(line) for line in lines):
        return None, "on_request"
    basis = answer.get("basis")
    if basis not in ("net", "gross"):
        return None, "basis_missing"
    if bases.get(hit["source"]) != basis:
        return None, "basis_not_confirmed"
    return hit, ""


def end_of_billing_period(cycle, start, day):
    today = date.fromisoformat(day)
    if cycle == "monthly":
        return date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    if cycle in ("annual", "yearly"):
        begun = date.fromisoformat(start[:10])
        def anniversary(year):
            return begun.replace(year=year, day=min(begun.day, calendar.monthrange(year, begun.month)[1]))
        upcoming = anniversary(today.year)
        if upcoming <= today:
            upcoming = anniversary(today.year + 1)
        return upcoming - timedelta(days=1)
    return None


def cite_faq(body, article):
    link = article.get("public_url")
    source = link if isinstance(link, str) and link.startswith("https://") else "Klarbuch FAQ: " + article["title"]
    return f"{body}\n\nSource: {source}"


def escalation_note(decision):
    lines = [f"{decision.priority}: {REASONS.get(decision.reason, decision.reason)}."]
    if decision.body:
        lines.append("Facts: " + decision.body)
    for source in decision.citations[:5]:
        lines.append(f"Source: {source.get('source')}, page {source.get('page')}")
    lines.append("Next action: " + NEXT_ACTIONS.get(decision.reason, "Review the ticket and reply to the customer."))
    note = "\n".join(lines)
    return note if len(note) <= 1800 else note[:1797] + "..."


def quantity(value):
    number = Decimal(str(value))
    return str(number.quantize(Decimal(1))) if number == number.to_integral() else str(number)


class Policy:
    def __init__(self, classify, records, faq, *, include_drafts=False, answer_fee=None, snapshot_draft=None):
        self.classify = classify
        self.records = records
        self.faq = faq
        self.include_drafts = include_drafts
        self.answer_fee = answer_fee
        self.snapshot_draft = snapshot_draft

    def decide(self, view, event, trace_id=""):
        data = view["ticket"]
        company = data.get("company_id")
        if view.get("status") == "closed":
            return Decision("ignore", "P3", "already_closed")
        messages = [row for row in view.get("messages", []) if row.get("sender") == "customer"]
        latest = messages[-1] if messages else {}
        latest_body = str(latest.get("body") or "")
        actions = view.get("actions", [])
        last = actions[-1] if actions else {}
        ack = bool(company and data.get("requester_email"))

        if event.message_id:
            if latest.get("message_id") != event.message_id:
                return Decision("ignore", "P3", "stale_followup")
            text = f"{data.get('subject', '')}\n{latest_body}".strip()
            if self.security(latest_body, company):
                return Decision("handoff", "P1", "urgent_or_security", "restricted", allow_ack=False)
            if last.get("action") == "escalate":
                return Decision("handoff", "P2", "followup_after_escalation", allow_ack=False)
            substantive = last.get("action") == "reply" and last.get("body") and \
                last["body"] not in ACKNOWLEDGMENTS.values()
            if self.done(latest_body):
                if substantive:
                    return Decision("close", "P3", "customer_confirmed")
                return Decision("handoff", "P3", "followup_for_support", allow_ack=False)
            if substantive and THANKS.fullmatch(latest_body.strip()):
                return Decision("answer", "P3", "courtesy_followup", body=COURTESY_REPLY)
            return self.route(data, company, text, latest_body, event, trace_id, ack=False, followup=True)

        if actions or view.get("status") in ("replied", "escalated"):
            return Decision("ignore", "P3", "already_handled")
        description = str(data.get("description") or "")
        text = f"{data.get('subject', '')}\n{description}\n{latest_body if latest_body != description else ''}".strip()
        language = "de" if re.search(r"\b(?:ich|wir|bitte|meine|unser|und|danke)\b", text, re.I) else "en"
        if self.security(text, company):
            return Decision("handoff", "P1", "urgent_or_security", "restricted", allow_ack=ack, language=language)
        body = latest_body or description
        if self.done(body):
            return Decision("close", "P3", "customer_confirmed")
        if COURTESY_ONLY.fullmatch(description.strip()) and (not latest_body or COURTESY_ONLY.fullmatch(latest_body.strip())):
            return Decision("ignore", "P3", "courtesy_only")
        return self.route(data, company, text, latest_body, event, trace_id, ack=ack, language=language)

    def security(self, text, company):
        if SECURITY.search(text) or DEADLINE.search(text):
            return True
        if BANK_CHANGE.search(text):
            return not (company and HOW_TO.search(text))
        return False

    @staticmethod
    def done(text):
        text = text.strip()
        if not text or "?" in text or not CLOSE.search(text):
            return False
        return not re.search(r"[^\W\d_]", CLOSING_FILLER.sub("", CLOSE.sub("", text)))

    def route(self, data, company, text, latest_body, event, trace_id, *, ack, followup=False, language="en"):
        day = event.day

        def handoff(reason, priority="P3", body="", intent="other", citations=()):
            draft = self.snapshot_draft(data, latest_body, day, reason, intent) if company and self.snapshot_draft else ""
            return Decision("handoff", priority, reason, intent, body, ack, language, citations, draft)

        if company and (REFUND_PROMISE.search(text) or CREDIT_PROMISE.search(text)):
            return self.promise(company, text, day, handoff)
        if company and EARLIER_ANSWER.search(text) and not re.search(r"\b(?:users?|seats?)\b", text, re.I):
            return handoff("earlier_answer_review", "P2", self.records.promise_context(company, day), "restricted")
        if ADVISOR_CHANGE.search(text):
            return handoff("requires_support_policy", "P2", intent="restricted")
        if company and DOUBLE_CHARGE.search(text):
            return self.double_charge(company, text, day, handoff)
        if company and PAYMENT_REMINDER.search(text) and INVOICE_REFERENCE.search(text):
            return self.article("payment-reminder", company, text, day, handoff) or handoff("faq_unapproved", "P2")
        if company and CANCELLATION.search(text):
            return self.article("cancel-subscription", company, text, day, handoff) or handoff("faq_unapproved")
        if REVIEW.search(text):
            details = self.records.billing_context(company, text, day) if company else ""
            return handoff("requires_support_policy", "P2", details, "restricted")
        if not text or not company:
            return Decision("handoff", "P3", "unidentified_or_empty", allow_ack=False, language=language)

        try:
            result = self.classify(redact(data, latest_body), trace_id)
        except (OSError, ValueError, KeyError, TypeError):
            return handoff("model_unavailable")
        language = result.language
        if result.intent == "restricted":
            return handoff("requires_support_policy", "P2", intent=result.intent)
        if result.ambiguous or result.confidence < 0.8:
            return handoff("uncertain_intent", "P2" if result.intent in ("billing", "advisor") else "P3",
                           intent=result.intent)
        if result.intent == "advisor" and result.topic == "advisor-identity":
            return handoff("advisor_identity_review", intent="advisor")
        if result.language != "en":
            return handoff("language_review", intent=result.intent)
        if result.intent == "advisor":
            return handoff("advisor_followup", "P2", self.records.advisor_context(company, event.ticket_id),
                           result.intent)
        if result.intent == "fee":
            return self.fee(company, text, result, day, trace_id, data, latest_body, handoff)
        if result.intent not in ("plan", "app", "billing"):
            return handoff("unsupported_intent", intent=result.intent)
        article = self.faq.get(result.topic)
        if not article or article.get("intent") != result.intent:
            return handoff("billing_review" if result.intent == "billing" else "unsupported_intent",
                           "P2" if result.intent == "billing" else "P3", intent=result.intent)
        return self.article(result.topic, company, text, day, handoff) or handoff(
            "faq_unapproved", "P2" if result.intent == "billing" else "P3", intent=result.intent)

    def usable(self, article, intent, text, day):
        return bool(article and article.get("intent") == intent
                    and (article.get("status") == "approved" or self.include_drafts)
                    and (not article.get("valid_from") or article["valid_from"] <= day)
                    and (not article.get("valid_until") or day <= article["valid_until"])
                    and (not article.get("matches") or re.search(article["matches"], text, re.I)))

    def article(self, topic, company, text, day, handoff):
        """Answer from one FAQ entry. Returns None when the entry is missing, unapproved or off-topic."""
        article = self.faq.get(topic)
        if not article or not self.usable(article, article.get("intent"), text, day):
            return None
        intent, kind = article["intent"], article.get("kind")

        def answer(body, reason="faq"):
            return Decision("answer", "P3", reason, intent, cite_faq(body, article))

        if kind == "static":
            body = str(article.get("answer") or "").replace("{company_id}", company)
            return answer(body) if body else None
        if kind in ("seat_limit", "plan_details"):
            plan = self.records.plan(company, day)
            seats = plan.get("max_users") if plan else None
            if not plan or type(seats) is not int or seats < 1:
                return handoff("plan_unverified", intent=intent)
            body = f"Your company is on the Klarbuch {plan['name']} plan, which includes {seats} " \
                   f"{'user' if seats == 1 else 'users'}."
            if kind == "seat_limit":
                others = [f"{row['name']} {row['max_users']} {'user' if row['max_users'] == 1 else 'users'}"
                          for row in self.records.all_plans() if type(row.get("max_users")) is int]
                if others:
                    body += " By plan: " + ", ".join(others) + "."
                body += " To get more users, you can change your plan under Settings > Billing > Change plan."
            else:
                price = as_money(plan.get("price_eur"))
                per = {"monthly": "month", "annual": "year", "yearly": "year"}.get(plan.get("billing_cycle"))
                if not price or not per or not plan.get("included"):
                    return handoff("plan_unverified", intent=intent)
                body += f" Your subscription is {price} net per {per}. Included: {plan['included']}."
            return answer(body)
        if kind == "cancellation":
            plan = self.records.plan(company, day)
            end = end_of_billing_period(plan.get("billing_cycle"), plan.get("start_date") or "", day) if plan else None
            if not end:
                return handoff("plan_unverified", intent=intent)
            return answer(
                "You can cancel under Settings > Billing > Cancel subscription. If you cancel now, your subscription "
                f"runs until {end.isoformat()}, the end of your current billing period. Contracts with your tax "
                "advisor are separate, so please cancel them with your advisor. After your plan ends, your data "
                "export stays available for 90 days.")
        references = set(INVOICE_REFERENCE.findall(text.upper()))
        if kind in ("invoice", "invoice_due", "payment_reminder"):
            if len(references) != 1:
                return handoff("billing_review", "P2", intent=intent)
            invoice_id = references.pop()
            invoice = self.records.invoice(company, invoice_id, day)
            issuer = ISSUERS.get(str(invoice.get("issuer", "")).lower()) if invoice else None
            if not invoice or not issuer:
                return handoff("billing_review", "P2", intent=intent)
            if kind == "invoice":
                return self.explain_invoice(invoice, issuer, answer, handoff, intent)
            if kind == "invoice_due":
                due = str(invoice.get("due_date") or "")[:10]
                if not due:
                    return handoff("billing_review", "P2", intent=intent)
                return answer(f"Invoice {invoice['invoice_id']} from {issuer} is due on {due}. Klarbuch invoices "
                              "are due 7 days after the invoice date, advisor invoices 14 days after.")
            payments = [row for row in self.records.payments(company, day)
                        if row.get("invoice_id") == invoice["invoice_id"]]
            paid = sorted(str(row.get("created_at", ""))[:10] for row in payments if row.get("status") == "succeeded")
            failed = sorted((row for row in payments if row.get("status") == "failed"),
                            key=lambda row: str(row.get("created_at", "")))
            if paid:
                return answer(f"Our records show that invoice {invoice['invoice_id']} was paid on {paid[-1]}. "
                              "Please ignore the reminder.", "verified_payment")
            if failed and failed[-1].get("failure_reason"):
                return answer(f"The payment for invoice {invoice['invoice_id']} on "
                              f"{str(failed[-1].get('created_at', ''))[:10]} failed "
                              f"({failed[-1]['failure_reason']}), so the invoice is still open.", "verified_payment")
            return handoff("payment_unverified", "P2", intent=intent)
        if kind == "two_debits":
            return self.double_charge(company, text, day, handoff, article)
        return None

    def explain_invoice(self, invoice, issuer, answer, handoff, intent):
        lines = self.records.invoice_lines(invoice["invoice_id"])
        net, vat, gross = (as_money(invoice.get(key)) for key in ("net_eur", "vat_eur", "gross_eur"))
        if not gross:
            return handoff("billing_review", "P2", intent=intent)
        rendered = []
        for line in lines:
            unit, amount = as_money(line.get("unit_price_eur")), as_money(line.get("amount_eur"))
            if not line.get("description") or not unit or not amount or line.get("quantity") is None:
                return handoff("billing_review", "P2", intent=intent)
            rendered.append(f"- {line['description']}: {quantity(line['quantity'])} x {unit} = {amount} net")
        head = f"Invoice {invoice['invoice_id']} was issued by {issuer}."
        if rendered:
            head += " It has these lines:\n" + "\n".join(rendered)
        tail = [f"Total: {net} net plus {vat} VAT, {gross}." if net and vat else f"Total: {gross}."]
        if issuer == "your tax advisor":
            tail.append("Your tax advisor sets these prices and bills the services directly.")
        tail.append("You can see all invoices under Settings > Billing > Invoices.")
        return answer(head + ("\n" if rendered else " ") + " ".join(tail), "verified_invoice")

    def double_charge(self, company, text, day, handoff, article=None):
        article = article or self.faq.get("two-debits")
        payments = [row for row in self.records.payments(company, day) if row.get("status") == "succeeded"]
        references = set(INVOICE_REFERENCE.findall(text.upper()))
        amounts = amounts_in(text)
        window = (date.fromisoformat(day) - timedelta(days=120)).isoformat()
        if references:
            scope = [row for row in payments if str(row.get("invoice_id", "")).upper() in references]
        elif amounts:
            scope = [row for row in payments if row.get("amount_eur") is not None
                     and Decimal(str(row["amount_eur"])).quantize(Decimal("0.01")) in amounts
                     and str(row.get("created_at", ""))[:10] >= window]
        else:
            scope = [row for row in payments if str(row.get("created_at", ""))[:10] >= window]
        by_invoice = {}
        for row in scope:
            by_invoice.setdefault(row.get("invoice_id"), []).append(row)
        duplicates = {invoice: rows for invoice, rows in by_invoice.items() if len(rows) > 1}
        if duplicates:
            facts = []
            for invoice, rows in sorted(duplicates.items()):
                dates = ", ".join(f"{as_money(row.get('amount_eur'))} on {str(row.get('created_at', ''))[:10]} "
                                  f"({row.get('payment_id')})" for row in rows)
                facts.append(f"Invoice {invoice}: {len(rows)} successful payments: {dates}.")
            refunds = self.records.refunds(company, day)
            paid_ids = {row.get("payment_id") for rows in duplicates.values() for row in rows}
            recorded = [row for row in refunds if row.get("payment_id") in paid_ids]
            facts.append("Refunds recorded for these payments: " + (", ".join(
                f"{as_money(row.get('amount_eur'))} ({'processed ' + str(row['processed_at'])[:10] if row.get('processed_at') else 'not processed'})"
                for row in recorded) or "none") + ".")
            # Decision 4: a confirmed duplicate is only escalated, with no reply to the customer first.
            return replace(handoff("duplicate_charge", "P2", " ".join(facts), "billing"), allow_ack=False)
        if not references and len(by_invoice) == 2 and article and self.usable(article, "billing", text, day):
            invoices = {invoice: self.records.invoice(company, invoice, day) for invoice in by_invoice}
            issuers = sorted(str((row or {}).get("issuer", "")).lower() for row in invoices.values())
            if issuers == ["advisor", "klarbuch"]:
                parts = []
                for invoice, rows in sorted(by_invoice.items()):
                    parts.append(f"{as_money(rows[0].get('amount_eur'))} on {str(rows[0].get('created_at', ''))[:10]} "
                                 f"for invoice {invoice} from {ISSUERS[invoices[invoice]['issuer'].lower()]}")
                body = ("Our records show two different invoices, each paid once: " + " and ".join(parts) + ". "
                        "One is your Klarbuch subscription (KB- invoice) and the other is your tax advisor's invoice "
                        "(R-ADV- invoice). You can see both under Settings > Billing > Invoices.")
                return Decision("answer", "P3", "verified_two_invoices", "billing", cite_faq(body, article))
        facts = "; ".join(f"{invoice}: {as_money(rows[0].get('amount_eur'))} on {str(rows[0].get('created_at', ''))[:10]}"
                          for invoice, rows in sorted(by_invoice.items())) or "no matching successful payments"
        return replace(handoff("duplicate_unclear", "P2", f"Matching payments: {facts}.", "billing"), allow_ack=False)

    def promise(self, company, text, day, handoff):
        credit = CREDIT_PROMISE.search(text)
        if credit:
            percent, months = int(credit.group(1)), int(credit.group(2)) if credit.group(2) else None
            credits = self.records.credits(company, day)
            matching = [row for row in credits if row.get("percent") == percent
                        and (months is None or row.get("months") == months)]
            if matching:
                row = matching[-1]
                return Decision("answer", "P3", "verified_credit", "billing",
                                f"Our records show a {row['percent']}% credit for {row['months']} months, granted on "
                                f"{str(row.get('granted_at', ''))[:10]}.")
            found = "; ".join(f"{row.get('percent')}% for {row.get('months')} months granted "
                              f"{str(row.get('granted_at', ''))[:10]}" for row in credits) or "none"
            return handoff("credit_not_recorded", "P2",
                           f"Customer says: {percent}% credit{f' for {months} months' if months else ''}. "
                           f"Credits recorded for this company: {found}. "
                           + self.records.promise_context(company, day), "billing")
        refunds = self.records.refunds(company, day)
        amounts = amounts_in(text)
        matching = [row for row in refunds if not amounts or (row.get("amount_eur") is not None and Decimal(
            str(row["amount_eur"])).quantize(Decimal("0.01")) in amounts)]
        processed = [row for row in matching if row.get("processed_at") and str(row["processed_at"])[:10] <= day]
        if processed:
            row = processed[-1]
            return Decision("answer", "P3", "verified_refund", "billing",
                            f"Our records show a refund of {as_money(row.get('amount_eur'))}, processed on "
                            f"{str(row['processed_at'])[:10]}.")
        found = "; ".join(f"{as_money(row.get('amount_eur'))} requested {str(row.get('requested_at', ''))[:10]}, "
                          f"{'processed ' + str(row['processed_at'])[:10] if row.get('processed_at') else 'not processed'}"
                          for row in matching) or "none"
        return handoff("refund_not_recorded", "P2", f"Refunds recorded for the amount named: {found}. "
                       + self.records.promise_context(company, day), "billing")

    def fee(self, company, text, result, day, trace_id, data, latest_body, handoff):
        service = (result.service or SERVICES.get(result.topic, "")).strip()
        if not service or not re.search(r"\b(?:price|fee|fees|cost|costs|quote|charge)\b", text, re.I):
            return handoff("fee_scope_missing", intent="fee")
        if re.search(r"\b(?:last year|last month|previous|historical|negotiat\w*|20\d{2})\b", text, re.I):
            return handoff("fee_date_review", intent="fee")
        pages = self.records.fee_pages(company, result.topic, service, day)
        if not pages.hits:
            return handoff("fee_evidence_missing", body=f"Service asked: {service}.", intent="fee")
        citations = tuple({key: hit[key] for key in ("source", "sha256", "page", "extraction")} for hit in pages.hits)
        bases = {doc["source"]: doc.get("basis") for doc in pages.documents}
        if not self.answer_fee:
            return handoff("fee_model_unavailable", body=f"Service asked: {service}.", intent="fee",
                           citations=citations)
        try:
            answer = self.answer_fee(redact(data, latest_body), service, pages.hits, trace_id)
        except (OSError, ValueError, KeyError, TypeError):
            return handoff("fee_model_unavailable", body=f"Service asked: {service}.", intent="fee",
                           citations=citations)
        hit, problem = check_fee_answer(answer, pages.hits, bases)
        if not hit:
            return handoff("fee_check_failed", body=f"Service asked: {service}. Check failed: {problem}.",
                           intent="fee", citations=citations)
        amount = as_money(Decimal(str(answer["amount_eur"])))
        basis = "net, plus VAT" if answer["basis"] == "net" else "including VAT"
        condition = " ".join(str(answer.get("conditions") or "").split())
        if condition and condition.lower() not in " ".join(hit["text"].split()).lower():
            condition = ""
        valid_from = next((doc.get("valid_from") for doc in pages.documents if doc["source"] == hit["source"]), None)
        body = (f"Your tax advisor's price list{f' valid from {valid_from}' if valid_from else ''} lists {service} at "
                f"{amount} ({basis}){f', {condition}' if condition else ''}. Source: {hit['source']}, page "
                f"{hit['page']}. Your tax advisor sets this price and bills the service directly.")
        cited = ({key: hit[key] for key in ("source", "sha256", "page", "extraction")},)
        return Decision("answer", "P3", "fee_from_price_list", "fee", body, citations=cited)
