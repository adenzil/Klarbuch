import re
from dataclasses import dataclass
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
P1 = re.compile(
    r"\b(?:phish\w*|fraud|hacked|compromised|suspicious email|(?:change|update|new)\b.{0,45}\b(?:bank details|iban)|"
    r"bankverbindung\b.{0,30}\bändern|(?:filing|tax|deadline|frist)\b.{0,45}\b(?:today|tomorrow|24 hours|heute|morgen|overdue))\b", re.I
)
REVIEW = re.compile(
    r"\b(?:refund|credit|cancell?ation|cancel|discount|penalt\w+|switch advisors?|tax advice|"
    r"another customer|other customers|data request|advisor complaint|erstattung|gutschrift|kündigen|rabatt|mahnung|"
    r"double charge|twice|duplicate|zweimal|doppelt|disput\w*|payment reminder|promise[ds]?)\b", re.I
)
CLOSE = re.compile(
    r"(?:no further help needed|i (?:do not|don't) need (?:any )?(?:more|further) help|"
    r"you can close (?:this|the) ticket|no further questions|alles geklärt|keine weiteren fragen)[.!\s]*", re.I
)
THANKS = re.compile(r"(?:thanks|thank you|many thanks|danke|vielen dank)[!.\s]*", re.I)
INVOICE_REFERENCE = re.compile(r"\b(?:KB|R-ADV|INV)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)


@dataclass(frozen=True)
class Classification:
    intent: str
    topic: str
    confidence: float
    ambiguous: bool
    language: str = "en"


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


@dataclass(frozen=True)
class FeeEvidence:
    summary: str = ""
    draft: str = ""
    citations: tuple = ()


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
            return f"€{number:,.2f}"
    except InvalidOperation:
        return None
    return None


def cite_faq(body, article):
    link = article.get("public_url")
    source = link if isinstance(link, str) and link.startswith("https://") else "Klarbuch FAQ — " + article["title"]
    return f"{body}\n\nSource: {source}"


class Policy:
    def __init__(self, classify, records, faq, *, include_drafts=False):
        self.classify = classify
        self.records = records
        self.faq = faq
        self.include_drafts = include_drafts

    def decide(self, view, event, trace_id=""):
        data = view["ticket"]
        company = data.get("company_id")
        if view.get("status") == "closed":
            return Decision("ignore", "P3", "already_closed")
        messages = [row for row in view.get("messages", []) if row.get("sender") == "customer"]
        latest = messages[-1] if messages else {}
        latest_body = latest.get("body", "")
        if event.message_id:
            if latest.get("message_id") != event.message_id:
                return Decision("ignore", "P3", "stale_followup")
            if P1.search(latest_body):
                return Decision("handoff", "P1", "urgent_or_security", "restricted", allow_ack=False)
            actions = view.get("actions", [])
            if (company and CLOSE.fullmatch(latest_body.strip()) and actions
                    and actions[-1].get("action") == "reply"
                    and actions[-1].get("body") and actions[-1]["body"] not in ACKNOWLEDGMENTS.values()):
                return Decision("close", "P3", "customer_confirmed")
            return Decision("ignore", "P3", "followup_for_support")

        if view.get("actions") or view.get("status") in ("replied", "escalated"):
            return Decision("ignore", "P3", "already_handled")
        text = f"{data.get('subject', '')}\n{data.get('description', '')}\n{latest_body}".strip()
        ack = bool(company and data.get("requester_email"))
        language = "de" if re.search(r"\b(?:ich|wir|bitte|meine|unser|und|danke)\b", text, re.I) else "en"
        if P1.search(text):
            return Decision("handoff", "P1", "urgent_or_security", "restricted", allow_ack=ack, language=language)
        if THANKS.fullmatch(str(data.get("description", "")).strip()) and (
                not latest_body or THANKS.fullmatch(latest_body.strip())):
            return Decision("ignore", "P3", "courtesy_only")
        if REVIEW.search(text):
            details = self.records.billing_context(company, text, event.day) if company else ""
            if company and re.search(r"\bpromise[ds]?\b", text, re.I):
                details = "\n".join(filter(None, (details, self.records.promise_context(company, event.day))))
            return Decision("handoff", "P2", "requires_support_policy", "restricted",
                            details, ack, language)
        if not text or not company:
            return Decision("handoff", "P3", "unidentified_or_empty", allow_ack=False, language=language)

        try:
            result = self.classify(redact(data, latest_body), trace_id)
        except (OSError, ValueError, KeyError, TypeError):
            return Decision("handoff", "P3", "model_unavailable", allow_ack=ack, language=language)

        def handoff(reason, priority="P3", body="", citations=()):
            return Decision("handoff", priority, reason, result.intent, body, ack, result.language, citations)

        if result.intent == "restricted":
            return handoff("requires_support_policy", "P2")
        if result.ambiguous or result.confidence < 0.8:
            return handoff("uncertain_intent", "P2" if result.intent in ("billing", "advisor") else "P3")
        if result.language != "en":
            return handoff("language_review")
        if result.intent == "advisor":
            return handoff("advisor_followup", "P2", self.records.advisor_context(company, event.ticket_id))
        if result.intent == "fee":
            if result.topic not in SERVICES or not re.search(r"\b(?:price|fee|cost|quote)\b", text, re.I):
                return handoff("fee_scope_missing")
            if re.search(r"\b(?:last year|last month|previous|historical|negotiat\w*|20\d{2})\b", text, re.I):
                return handoff("fee_date_review")
            evidence = self.records.fee(company, result.topic, event.day)
            return handoff("fee_evidence_review" if evidence.summary else "fee_evidence_missing",
                           body=evidence.draft or evidence.summary, citations=evidence.citations)
        if result.intent == "billing":
            references = set(INVOICE_REFERENCE.findall(text.upper()))
            if result.topic != "invoice-explanation" or len(references) != 1:
                return handoff("billing_review", "P2")
            article = self.faq.get(result.topic)
            if not self.usable(article, result.intent, text, event.day):
                return handoff("faq_unapproved", "P2")
            invoice = self.records.invoice(company, references.pop(), event.day)
            total = as_money(invoice.get("gross_eur")) if invoice else None
            issuer = {"klarbuch": "Klarbuch", "advisor": "your tax advisor"}.get(
                str(invoice.get("issuer", "")).lower()
            ) if invoice else None
            if not total or not issuer:
                return handoff("billing_review", "P2")
            body = f"The invoice you referenced was issued by {issuer}. The gross invoice amount is {total}. "
            body += "You can see the issuer under Settings > Billing > Invoices."
            return Decision("answer", "P3", "verified_invoice", "billing", cite_faq(body, article))
        if result.intent not in ("plan", "app"):
            return handoff("unsupported_intent")
        article = self.faq.get(result.topic)
        if not self.usable(article, result.intent, text, event.day):
            return handoff("faq_unapproved")
        body = article.get("answer", "")
        if article.get("kind") in ("seat_limit", "plan_details"):
            plan = self.records.plan(company, event.day)
            if not plan:
                return handoff("plan_unverified")
            named = {name for name in ("start", "business", "pro")
                     if re.search(rf"\b{name}\s+plan\b|\bmy\s+{name}\b", text, re.I)}
            if named and named != {plan["name"].lower()}:
                return handoff("plan_mismatch")
            seats = plan.get("max_users")
            if type(seats) is not int or seats < 1:
                return handoff("plan_unverified")
            body = f"Your Klarbuch {plan['name']} plan includes {seats} {'user' if seats == 1 else 'users'}."
            if article["kind"] == "plan_details":
                price = as_money(plan.get("price_eur"))
                per = {"monthly": "month", "annual": "year", "yearly": "year"}.get(plan.get("billing_cycle"))
                if not price or not per or not plan.get("included"):
                    return handoff("plan_unverified")
                body += f" Your subscription record shows {price} per {per}. Included features: {plan['included']}."
        if not body:
            return handoff("faq_unapproved")
        return Decision("answer", "P3", "faq", result.intent, cite_faq(body, article))

    def usable(self, article, intent, text, day):
        return bool(article and article.get("intent") == intent
                    and (article.get("status") == "approved" or self.include_drafts)
                    and (not article.get("valid_from") or article["valid_from"] <= day)
                    and (not article.get("valid_until") or day <= article["valid_until"])
                    and (not article.get("matches") or re.search(article["matches"], text, re.I)))
