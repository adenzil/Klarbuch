import hashlib
import hmac
import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.error import HTTPError

from .policy import ACKNOWLEDGMENTS, Decision, escalation_note
from .queue import LeaseLost, Store


LOG = logging.getLogger(__name__)
ID = re.compile(r"[A-Za-z0-9_.:-]{1,512}")
ATTEMPTS = 4
POLL_LIMIT = 500


def sequence(value):
    if type(value) not in (int, float) or not 0 <= value < 2**63 or value != int(value):
        raise ValueError("Invalid queue sequence")
    return int(value)
@dataclass(frozen=True)
class Event:
    id: str
    seq: int
    ticket_id: str
    day: str
    message_id: str | None
    sandbox: bool


def parse_event(raw):
    data = raw["data"]
    kind = raw["type"]
    message = data["message_id"] if kind == "ticket.message_created" else None
    if kind not in ("ticket.created", "ticket.message_created") or type(raw["sandbox"]) is not bool:
        raise ValueError("Invalid event shape")
    for value in [raw["id"], data["ticket_id"]] + ([message] if kind == "ticket.message_created" else []):
        if not isinstance(value, str) or not ID.fullmatch(value):
            raise ValueError("Invalid event identifier")
    datetime.fromisoformat(raw["created_at"])
    day = datetime.fromisoformat(data["simulated_at"]).date().isoformat()
    if data["ticket_id"] in (".", ".."):
        raise ValueError("Invalid ticket identifier")
    return Event(raw["id"], sequence(raw["seq"]), data["ticket_id"], day, message, raw["sandbox"])


def valid_signature(raw, header, secret):
    if not secret or not header:
        return False
    fields = [part.strip() for part in header.split(",")]
    signed_at = [part[2:] for part in fields if part.startswith("t=")]
    signatures = [part[3:] for part in fields if part.startswith("v1=")]
    if len(signed_at) != 1 or not re.fullmatch(r"[0-9]{1,12}", signed_at[0]) or not signatures:
        return False
    timestamp = signed_at[0]
    expected = hmac.digest(secret, timestamp.encode() + b"." + raw, "sha256")
    return any(re.fullmatch(r"[0-9a-fA-F]{64}", value)
               and hmac.compare_digest(expected, bytes.fromhex(value)) for value in signatures)


def revision(view, *, without_last_action=False):
    actions = view.get("actions", [])
    wire = json.dumps([view.get("ticket"), view.get("messages"), actions[:-1] if without_last_action else actions],
                      sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(wire).hexdigest()


def matches_action(row, action, body):
    return isinstance(row, dict) and row.get("action") == action and (
        action == "close" or row.get("body") == body)


class Worker:
    def __init__(self, store, crm, policy, telemetry, *, reply_enabled=False, ack_enabled=False,
                 escalate_enabled=False, close_enabled=False, ack_channels=("email", "web_form")):
        self.store = store
        self.crm = crm
        self.policy = policy
        self.telemetry = telemetry
        self.enabled = {"answer": reply_enabled, "ack": ack_enabled, "handoff": escalate_enabled, "close": close_enabled}
        self.mode = "write" if any(self.enabled.values()) else "shadow"
        self.ack_channels = ack_channels

    def poll(self):
        cursor = self.store.cursor()
        for _ in range(10):
            page = self.crm.events(cursor, limit=POLL_LIMIT)
            events = [parse_event(raw) for raw in page["events"]]
            next_cursor = sequence(page["next_after"])
            positions = [event.seq for event in events]
            if (next_cursor < cursor or positions != sorted(set(positions))
                    or any(not cursor < position <= next_cursor for position in positions)):
                raise ValueError("Invalid CRM polling cursor")
            self.store.accept_batch(events, next_cursor)
            if len(events) < POLL_LIMIT:
                break
            cursor = next_cursor

    def prepare(self, job, event, view, decision, now):
        actions = []
        # Follow-ups get their own slots so a second reply or close is not dropped as a duplicate.
        suffix = "" if not event.message_id else "-" + event.id
        if decision.outcome == "answer" and self.enabled["answer"]:
            actions.append(("first-reply" if not suffix else "reply" + suffix, "reply", decision.body))
        if decision.outcome == "handoff":
            ticket = view["ticket"]
            if (self.enabled["ack"] and decision.allow_ack and not event.message_id
                    and ticket.get("channel") in self.ack_channels and ticket.get("requester_email")
                    and decision.language in ACKNOWLEDGMENTS):
                actions.append(("first-reply", "reply", ACKNOWLEDGMENTS[decision.language]))
            if self.enabled["handoff"]:
                actions.append(("escalate" + suffix, "escalate", escalation_note(decision)))
        if decision.outcome == "close" and self.enabled["close"]:
            actions.append(("close" + suffix, "close", ""))
        self.store.prepare(job, decision, view["ticket"].get("company_id"), actions,
                           revision(view), view.get("status"), now)

    def run_one(self, now=None):
        clock = time.time if now is None else lambda: now
        job = self.store.claim(clock())
        if job is None:
            return False
        try:
            self.process(job, clock)
        except LeaseLost:
            pass
        return True

    def process(self, job, clock):
        event = Event(**json.loads(job["event"]))
        trace = job["trace"]
        decision = Decision("handoff", "P3", "service_error")
        try:
            if job["decision"]:
                decision = Decision(**json.loads(job["decision"]))
            else:
                view = self.crm.ticket(event.ticket_id)
                try:
                    decision = self.policy.decide(view, event, trace)
                except (OSError, sqlite3.Error):
                    ticket = view["ticket"]
                    decision = Decision("handoff", "P2", "records_unavailable",
                                        allow_ack=bool(ticket.get("company_id") and ticket.get("requester_email")))
                self.prepare(job, event, view, decision, clock())
            outcome = self.deliver(job, event, trace, clock)
            if outcome == "retry":
                self.store.retry(job, clock())
                return
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
            attempt = job["attempts"] + 1
            self.telemetry.capture("klarbuch_job_retry", trace, attempt=attempt, error_type=type(error).__name__)
            if attempt < ATTEMPTS:
                self.store.retry(job, clock())
                return
            outcome = "failed"
        elapsed = self.store.finish(job, outcome, clock(), decision)
        if elapsed is not None:
            queue_wait = max(0, round((job["claimed_at"] - job["accepted"]) * 1000))
            self.telemetry.decision(trace, decision, outcome, self.mode, elapsed, queue_wait_ms=queue_wait)

    def deliver(self, job, event, trace, clock):
        rows = self.store.outbox(job)
        first_reply = next((row for row in rows if row["slot"] == "first-reply"), None)
        failed = any(row["state"] == "failed" for row in rows)
        for row in rows:
            if row["state"] == "sent":
                continue
            if row["state"] == "failed":
                continue
            if row["state"] == "held":
                return "held"
            action = row["action"]
            kind = {"close": "close", "escalate": "handoff", "reply": "answer"}[action]
            if action == "reply" and row["body"] in ACKNOWLEDGMENTS.values():
                kind = "ack"
            if not self.enabled[kind]:
                self.store.write_state(job, row, "held", clock())
                return "held"

            view = self.crm.ticket(event.ticket_id)
            actions = view.get("actions", [])
            if row["attempts"] and actions and matches_action(actions[-1], action, row["body"]):
                self.store.write_state(job, row, "sent", clock())
                self.telemetry.capture("klarbuch_crm_action", trace, action=kind, state="reconciled")
                continue

            expected = revision(view) == row["expected"] and view.get("status") == row["expected_status"]
            if (action == "escalate" and not expected and first_reply is not None and actions
                    and view.get("status") == "replied"):
                expected = matches_action(actions[-1], "reply", first_reply["body"]) and (
                    revision(view, without_last_action=True) == row["expected"])
            if view.get("status") == "closed" or not expected:
                self.store.write_state(job, row, "held", clock())
                self.telemetry.capture("klarbuch_crm_action", trace, action=kind, state="stale")
                return "held"

            self.store.write_state(job, row, "pending", clock(), increment=True)
            try:
                self.crm.action(event.ticket_id, action, row["body"], row["action_key"])
            except (OSError, ValueError) as error:
                retryable = not isinstance(error, HTTPError) or error.code in (408, 425, 429) or error.code >= 500
                retry = retryable and row["attempts"] + 1 < ATTEMPTS
                self.telemetry.capture("klarbuch_crm_action", trace, action=kind,
                                       state="retry" if retry else "failed", error_type=type(error).__name__)
                if retry:
                    return "retry"
                self.store.write_state(job, row, "failed", clock())
                failed = True
                continue
            self.store.write_state(job, row, "sent", clock())
            self.telemetry.capture("klarbuch_crm_action", trace, action=kind, state="sent")
        return "failed" if failed else "done"
