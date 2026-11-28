import hashlib
import hmac
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from price_rag.index import APPLICATION_ID, SCHEMA

from app.__main__ import handler_for
from app.catalog import candidates, load_catalog
from app.integrations import CRM, Gateway, PostHog, Records
from app.policy import Classification, Decision, FeeEvidence, Policy, redact
from app.service import Store, Worker, parse_event, valid_signature


EVENT = {
    "id": "event-1", "seq": 1, "sandbox": True, "type": "ticket.created",
    "created_at": "2026-11-28T10:00:00Z",
    "data": {"ticket_id": "TKT-1", "simulated_at": "2025-09-25T08:00:00Z"},
}


def ticket(subject="Seat limit", description="How many users does my plan include?", **fields):
    return {
        "ticket_id": "TKT-1", "status": None, "messages": [], "actions": [],
        "ticket": {"ticket_id": "TKT-1", "subject": subject, "description": description,
                   "company_id": "CMP-test", "channel": "email",
                   "requester_name": "Test Person", "requester_email": "person@example.test",
                   **fields},
    }


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.classify = Mock(return_value=Classification("plan", "plan-seat-limit", 0.99, False))
        self.records = Mock()
        self.records.plan.return_value = {"name": "Business", "max_users": 3}
        self.faq = {
            "plan-seat-limit": {"intent": "plan", "kind": "seat_limit", "status": "approved", "title": "Seat limits"},
            "billing-issuers": {"intent": "app", "kind": "static", "status": "draft", "title": "Who invoices?",
                                "answer": "An advisor invoices advisor services."},
        }
        self.policy = Policy(self.classify, self.records, self.faq)

    def choose(self, view):
        return self.policy.decide(view, parse_event(EVENT))

    def test_plan_facts_come_from_owned_record(self):
        decision = self.choose(ticket())
        self.assertEqual(decision.outcome, "answer")
        self.assertIn("3 users", decision.body)
        self.records.plan.assert_called_once_with("CMP-test", "2025-09-25")

    def test_risk_overrides_model_and_unidentified_sender_gets_no_ack(self):
        decision = self.choose(ticket("Change our IBAN", "Urgently change our bank details", company_id=None))
        self.assertEqual((decision.outcome, decision.priority, decision.allow_ack), ("handoff", "P1", False))
        self.classify.assert_not_called()

    def test_low_confidence_and_draft_faq_hand_off(self):
        self.classify.return_value = Classification("plan", "plan-seat-limit", 0.55, False)
        self.assertEqual(self.choose(ticket()).reason, "uncertain_intent")
        self.classify.return_value = Classification("app", "billing-issuers", 0.99, False)
        self.assertEqual(self.choose(ticket()).reason, "faq_unapproved")

    def test_follow_up_close_requires_explicit_customer_message_and_prior_reply(self):
        event = parse_event({**EVENT, "type": "ticket.message_created",
                             "data": {**EVENT["data"], "message_id": "msg-2"}})
        view = ticket()
        view.update(status="open", actions=[{"action": "reply", "body": "A substantive answer."}],
                    messages=[{"message_id": "msg-2", "sender": "customer", "body": "No further help needed."}])
        self.assertEqual(self.policy.decide(view, event).outcome, "close")
        view["messages"][0]["body"] = "Thanks, but I also need a refund."
        self.assertEqual(self.policy.decide(view, event).outcome, "ignore")
        view["messages"][0]["body"] = "No further help needed."
        view["actions"][0]["body"] = "Thanks for contacting Klarbuch. Our support team is reviewing your request and will get back to you shortly."
        self.assertEqual(self.policy.decide(view, event).outcome, "ignore")

    def test_redaction_removes_contact_account_ids_and_numbers(self):
        view = ticket(description="Test Person person@example.test CMP-123 INV-456 DE89370400440532013000 €123.45")
        words = redact(view["ticket"])
        for value in ("Test Person", "person@example.test", "CMP-123", "INV-456", "DE89", "123.45"):
            self.assertNotIn(value, words)

    def test_verified_fee_always_remains_an_internal_draft(self):
        self.classify.return_value = Classification("fee", "fee-vat", 0.99, False)
        citations = ({"source": "approved.pdf", "page": 1},)
        self.records.fee.return_value = FeeEvidence("Reviewed source", "Draft amount €50 net.", citations)
        decision = self.choose(ticket("Advisor fee", "What does a VAT return cost?"))
        self.assertEqual((decision.outcome, decision.reason, decision.citations),
                         ("handoff", "fee_evidence_review", citations))
        self.assertEqual(decision.body, "Draft amount €50 net.")


class QueueTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Store(Path(temporary.name) / "queue.db")
        self.event = parse_event(EVENT)
        self.crm = Mock()
        self.state = ticket()
        self.crm.ticket.side_effect = lambda _: json.loads(json.dumps(self.state))
        self.policy = Mock()
        self.telemetry = Mock()

    def worker(self, **flags):
        return Worker(self.store, self.crm, self.policy, self.telemetry, **flags)

    def accept(self, event=None):
        return self.store.accept(event or self.event)

    def test_hmac_requires_the_same_raw_body_and_deduplicates(self):
        body = json.dumps(EVENT).encode()
        now = int(time.time())
        signed = str(now).encode() + b"." + body
        signature = f"t={now},v1={hmac.digest(b'secret', signed, 'sha256').hex()}"
        self.assertTrue(valid_signature(body, signature, b"secret"))
        self.assertFalse(valid_signature(body + b" ", signature, b"secret"))
        older = now - 7200
        valid_redelivery = hmac.digest(b"secret", str(older).encode() + b"." + body, "sha256").hex()
        self.assertTrue(valid_signature(body, f"t={older},v1={valid_redelivery}", b"secret"))
        self.assertTrue(self.accept())
        self.assertFalse(self.accept())

    def test_default_shadow_records_proposed_answer_without_crm_write(self):
        self.accept()
        self.policy.decide.return_value = Decision("answer", "P3", "faq", "plan", "Three users.")
        self.worker().run_one()
        self.crm.action.assert_not_called()
        self.assertEqual(self.store.recent()[0]["outcome"], "answer")
        self.assertEqual(self.store.recent()[0]["state"], "done")

    def test_fallback_acknowledges_then_escalates_with_different_keys(self):
        self.accept()
        self.policy.decide.return_value = Decision("handoff", "P2", "billing_review", "billing")
        def record(_, action, body, key):
            self.state["actions"].append({"action": action, "body": body})
            self.state["status"] = {"reply": "replied", "escalate": "escalated"}[action]
        self.crm.action.side_effect = record
        self.worker(ack_enabled=True, escalate_enabled=True).run_one()
        calls = self.crm.action.call_args_list
        self.assertEqual([call.args[1] for call in calls], ["reply", "escalate"])
        self.assertIn("get back to you shortly", calls[0].args[2])
        self.assertNotEqual(calls[0].args[3], calls[1].args[3])

    def test_ambiguous_crm_failure_retries_exact_body_and_key(self):
        self.accept()
        self.policy.decide.return_value = Decision("answer", "P3", "faq", "plan", "Three users.")
        self.crm.action.side_effect = [OSError("timeout"), None]
        worker = self.worker(reply_enabled=True)
        worker.run_one(now=100)
        worker.run_one(now=110)
        calls = self.crm.action.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])

    def test_new_human_activity_before_write_stops_outbound(self):
        self.accept()
        changed = ticket()
        changed["actions"] = [{"action": "reply", "body": "Human answer."}]
        self.crm.ticket.side_effect = [self.state, changed]
        self.policy.decide.return_value = Decision("answer", "P3", "faq", "plan", "Three users.")
        self.worker(reply_enabled=True).run_one(now=100)
        self.crm.action.assert_not_called()
        self.assertEqual(self.store.recent()[0]["state"], "held")

    def test_status_change_without_action_history_stops_outbound(self):
        self.accept()
        self.crm.ticket.side_effect = [self.state, {**self.state, "status": "replied"}]
        self.policy.decide.return_value = Decision("answer", "P3", "faq", "plan", "Three users.")
        self.worker(reply_enabled=True).run_one()
        self.crm.action.assert_not_called()
        self.assertEqual(self.store.recent()[0]["state"], "held")

    def test_records_outage_is_escalated_instead_of_answered(self):
        self.accept()
        self.policy.decide.side_effect = OSError("records unavailable")
        self.worker(escalate_enabled=True).run_one()
        self.crm.action.assert_called_once()
        self.assertEqual(self.crm.action.call_args.args[1], "escalate")
        self.assertEqual(self.store.recent()[0]["reason"], "records_unavailable")

    def test_received_reply_before_crash_is_reconciled_without_sending_again(self):
        self.accept()
        self.policy.decide.return_value = Decision("answer", "P3", "faq", "plan", "Three users.")
        def applied_but_timed_out(_, action, body, key):
            self.state["actions"].append({"action": action, "body": body})
            raise OSError("timeout")
        self.crm.action.side_effect = applied_but_timed_out
        worker = self.worker(reply_enabled=True)
        worker.run_one(now=100)
        worker.run_one(now=110)
        self.crm.action.assert_called_once()
        self.assertEqual(self.store.totals()[1], {"substantive_reply": 1})

    def test_polling_and_webhook_duplicates_use_same_job_and_persist_cursor(self):
        self.accept()
        self.crm.events.return_value = {"events": [EVENT, {
            **EVENT, "id": "event-2", "seq": 2, "type": "ticket.message_created",
            "data": {**EVENT["data"], "message_id": "msg-2"},
        }], "next_after": 2}
        self.worker().poll()
        self.assertEqual(self.store.cursor(), 2)
        self.assertEqual(len(self.store.recent()), 2)
        self.assertEqual(self.store.totals()[0]["new_tickets"], 1)

    def test_parallel_claims_keep_same_ticket_order_and_recover_expired_lease(self):
        self.accept()
        self.accept(parse_event({**EVENT, "id": "event-2", "seq": 2}))
        self.accept(parse_event({**EVENT, "id": "event-3", "seq": 3,
                                 "data": {**EVENT["data"], "ticket_id": "TKT-2"}}))
        with ThreadPoolExecutor(max_workers=4) as workers:
            claimed = list(workers.map(lambda _: self.store.claim(100), range(4)))
        first = {job["id"]: job for job in claimed if job is not None}
        self.assertEqual(set(first), {"event-1", "event-3"})
        self.assertIsNone(self.store.claim(101))
        recovered = self.store.claim(100 + self.store.lease_seconds)
        self.assertEqual(recovered["id"], "event-1")
        self.assertNotEqual(first["event-1"]["lease_token"], recovered["lease_token"])
        self.assertIsNone(self.store.finish(first["event-1"], "done", 100 + self.store.lease_seconds))
        self.assertIsNotNone(self.store.finish(recovered, "done", 100 + self.store.lease_seconds))
        self.assertEqual(self.store.claim(101 + self.store.lease_seconds)["id"], "event-2")

    def test_retry_keeps_followup_behind_the_first_event(self):
        self.accept()
        self.accept(parse_event({**EVENT, "id": "event-2", "seq": 2}))
        claimed = self.store.claim(100)
        self.assertEqual(self.store.retry(claimed, 100), 1)
        self.assertIsNone(self.store.claim(101))
        self.assertEqual(self.store.claim(103)["id"], "event-1")

    def test_poll_catches_up_past_the_first_page(self):
        events = [{**EVENT, "id": f"event-{seq}", "seq": seq} for seq in range(1, 502)]
        self.crm.events.side_effect = [
            {"events": events[:500], "next_after": 500}, {"events": events[500:], "next_after": 501},
        ]
        self.worker().poll()
        self.assertEqual(self.store.cursor(), 501)
        self.assertEqual(self.store.totals()[0]["queued"], 501)
        self.assertEqual(self.crm.events.call_args_list[-1].args, (500,))
        self.assertEqual(self.crm.events.call_args.kwargs, {"limit": 500})

    def test_long_ids_still_produce_a_valid_stable_idempotency_key(self):
        event = parse_event({**EVENT, "id": "evt-" + ("a" * 200), "seq": 1.0,
                             "data": {**EVENT["data"], "ticket_id": "ticket-" + ("b" * 200), "message_id": "msg-1"},
                             "type": "ticket.message_created"})
        self.accept(event)
        self.policy.decide.return_value = Decision("handoff", "P1", "urgent_or_security")
        worker = self.worker(escalate_enabled=True)
        self.crm.action.side_effect = [OSError("timeout"), None]
        worker.run_one(now=100)
        worker.run_one(now=110)
        calls = self.crm.action.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[3], calls[1].args[3])
        self.assertLessEqual(len(calls[0].args[3]), 200)

    def test_http_ingress_rejects_unsigned_posts_and_accepts_signed_redelivery(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.store, "secret", "test-password", "shadow"))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        def close_server():
            server.shutdown()
            thread.join()
            server.server_close()
        self.addCleanup(close_server)
        client = HTTPConnection(*server.server_address, timeout=2)
        self.addCleanup(client.close)
        raw = json.dumps(EVENT).encode()
        stamp = str(int(time.time()))
        signature = hmac.digest(b"secret", stamp.encode() + b"." + raw, "sha256").hex()
        for headers, expected in (
            ({}, 401), ({"x-signature": f"t={stamp},v1={signature}"}, 200),
            ({"x-signature": f"t={stamp},v1={signature}"}, 200),
        ):
            client.request("POST", "/webhook", raw, headers=headers)
            response = client.getresponse()
            self.assertEqual(response.status, expected)
            response.read()
        self.assertEqual(len(self.store.recent()), 1)
        client.request("GET", "/analytics")
        response = client.getresponse()
        self.assertEqual(response.status, 401)
        response.read()
        client.request("GET", "/analytics", headers={"Authorization": "Basic c3VwcG9ydDp0ZXN0LXBhc3N3b3Jk"})
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn(b"Live triage", response.read())


class RecordTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        self.snapshot = folder / "snapshot.db"
        self.index = folder / "prices.db"
        self.crm = Mock()
        self.crm.records.return_value = []
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.executescript("""
                CREATE TABLE advisor_contracts(contract_id, company_id, advisor_id, started_at, ended_at);
                INSERT INTO advisor_contracts VALUES ('contract','owned-company','advisor-one','2025-01-01',NULL);
                CREATE TABLE invoices(invoice_id, company_id, issuer, issue_date, gross_eur);
                INSERT INTO invoices VALUES ('KB-001','owned-company','klarbuch','2025-09-01',58.31);
            """)
        with closing(sqlite3.connect(self.index)) as db, db:
            db.executescript(f"PRAGMA application_id = {APPLICATION_ID};" + SCHEMA)
            db.execute("INSERT INTO documents VALUES (?,?,?)", ("approved.pdf", "matched-hash", "Advisor"))
            db.execute("INSERT INTO pages VALUES (1,'approved.pdf',1,'pdf_text',?)",
                       ("VAT return €50.00 net per submission",))
            db.execute("INSERT INTO page_search(rowid,body,source_hint) VALUES (1,?,?)",
                       ("VAT return €50.00 net per submission", "Advisor"))
        self.scope = {"advisor_id": "advisor-one", "valid_from": "2025-01-01", "valid_until": "2025-12-31",
                      "source": "approved.pdf", "sha256": "matched-hash", "review_status": "approved",
                      "document_type": "fee_schedule",
                      "quotes": {"fee-vat": {"page": 1, "amount_eur": 50, "basis": "net",
                                "excerpt": "VAT return €50.00 net", "conditions": "Per submission."}}}
        self.records = Records(self.snapshot, self.crm, self.index, [self.scope])

    def test_existing_price_index_requests_are_scoped_and_hash_verified(self):
        evidence = self.records.fee("owned-company", "fee-vat", "2025-09-25")
        self.assertEqual((evidence.citations[0]["source"], evidence.citations[0]["page"]), ("approved.pdf", 1))
        self.assertIn("€50.00 net", evidence.draft)
        self.assertEqual(self.records.fee("different-company", "fee-vat", "2025-09-25"), FeeEvidence())
        self.scope["sha256"] = "wrong-hash"
        self.assertEqual(self.records.fee("owned-company", "fee-vat", "2025-09-25"), FeeEvidence())

    def test_historical_versions_are_selected_by_service_date_and_overlaps_stay_in_review(self):
        previous = {**self.scope, "source": "earlier.pdf", "sha256": "earlier-hash",
                    "valid_from": "2024-01-01", "valid_until": "2024-12-31"}
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.execute("UPDATE advisor_contracts SET started_at = '2024-01-01'")
        with closing(sqlite3.connect(self.index)) as db, db:
            db.execute("INSERT INTO documents VALUES ('earlier.pdf','earlier-hash','Advisor')")
            db.execute("INSERT INTO pages VALUES (2,'earlier.pdf',1,'pdf_text','VAT return €50.00 net')")
            db.execute("INSERT INTO page_search(rowid,body,source_hint) VALUES (2,'VAT return €50.00 net','Advisor')")
        self.records.fees.append(previous)
        for day, source in (("2024-09-25", "earlier.pdf"), ("2025-09-25", "approved.pdf")):
            self.assertEqual(self.records.fee("owned-company", "fee-vat", day).citations[0]["source"], source)
        previous["valid_until"] = "2025-12-31"
        conflicting = self.records.fee("owned-company", "fee-vat", "2025-09-25")
        self.assertEqual(len(conflicting.citations), 2)
        self.assertFalse(conflicting.draft)
        for row in self.records.fees:
            row["review_status"] = "identity_reviewed"
        self.assertEqual(self.records.fee("owned-company", "fee-vat", "2025-09-25"), FeeEvidence())

    def test_new_crm_record_is_scoped_by_company_and_date(self):
        self.crm.records.return_value = [
            {"invoice_id": "KB-001", "company_id": "different-company", "issue_date": "2025-09-01", "gross_eur": 15},
            {"invoice_id": "KB-002", "company_id": "owned-company", "issue_date": "2025-10-01", "gross_eur": 20},
        ]
        self.assertEqual(self.records.invoice("owned-company", "KB-001", "2025-09-25")["gross_eur"], 58.31)
        self.assertIsNone(self.records.invoice("owned-company", "KB-002", "2025-09-25"))


class CatalogTests(unittest.TestCase):
    def test_shared_firm_needs_corrobating_advisor_name_and_city(self):
        shared = {"firm": "Schäfer Tax Advisors", "email": "team@example.test", "phone": ""}
        advisors = [
            {**shared, "advisor_id": "ADV-041", "name": "Theresa Schäfer", "city": "Munich"},
            {**shared, "advisor_id": "ADV-042", "name": "Miriam Schäfer", "city": "Wuppertal"},
        ]
        results = candidates("Fee_agreement_annex1_Schaefer.pdf",
                             "SSchaefer Tax Advisors\nMiriam Schaefer · Wuppertal · team@example.test", advisors)
        self.assertEqual([match["advisor_id"] for match in results], ["ADV-042", "ADV-041"])
        self.assertIn("name_and_city", results[0]["signals"])
        equal = candidates("fee.pdf", "Schäfer Tax Advisors · team@example.test", advisors)
        self.assertEqual(equal[0]["score"], equal[1]["score"])

    def test_seed_identity_review_does_not_approve_fee_terms(self):
        rows = load_catalog(Path(__file__).with_name("advisor_documents.json"))
        self.assertEqual(len(rows), 16)
        self.assertTrue(all(row["review_status"] == "identity_reviewed" for row in rows))
        friedrich = [row for row in rows if row["advisor_id"] == "ADV-041"]
        self.assertEqual(len({row["sha256"] for row in friedrich}), 2)

    def test_source_links_require_auth_and_the_approved_file_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            origin = Path(folder) / "fees.pdf"
            initial = b"%PDF-1.4\nfixture"
            origin.write_bytes(initial)
            digest = hashlib.sha256(initial).hexdigest()
            catalog = [{"source": origin.name, "sha256": digest, "review_status": "approved"}]
            store = Store(Path(folder) / "queue.db")
            with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(
                    store, "secret", "test-password", "shadow", origin.parent.resolve(), catalog)) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                client = HTTPConnection(*server.server_address, timeout=2)
                path = f"/analytics/documents/{digest}"
                auth = {"Authorization": "Basic c3VwcG9ydDp0ZXN0LXBhc3N3b3Jk"}
                try:
                    client.request("GET", path)
                    response = client.getresponse()
                    self.assertEqual(response.status, 401)
                    response.read()
                    client.request("GET", path, headers=auth)
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), initial)
                    origin.write_bytes(b"%PDF-1.4\nchanged")
                    client.request("GET", path, headers=auth)
                    response = client.getresponse()
                    self.assertEqual(response.status, 404)
                    response.read()
                finally:
                    client.close()
                    server.shutdown()
                    thread.join()


class ProviderTests(unittest.TestCase):
    @patch("app.integrations.request_json")
    def test_workshop_crm_actions_keep_idempotency_header_and_verify_ticket(self, request_json):
        crm = CRM("https://example.test", "team-key")
        request_json.return_value = {"ticket_id": "TKT-1", "action_id": "action-1", "status": "replied"}
        crm.action("TKT-1", "reply", "Message", "ticket-key")
        self.assertEqual(request_json.call_args.args[0], "https://example.test/tickets/TKT-1/actions")
        self.assertEqual(request_json.call_args.kwargs["headers"], {
            "Authorization": "Bearer team-key", "Idempotency-Key": "ticket-key", "User-Agent": "Klarbuch Triage/1.0",
        })
        self.assertEqual(request_json.call_args.kwargs["body"], {"action": "reply", "body": "Message"})
        request_json.return_value["ticket_id"] = "TKT-2"
        with self.assertRaisesRegex(ValueError, "confirm action"):
            crm.action("TKT-1", "reply", "Message", "ticket-key")

    @patch("app.integrations.request_json")
    def test_gateway_sends_strict_schema_without_telemetry_payload(self, request_json):
        request_json.return_value = {"choices": [{"message": {"content": json.dumps({
            "intent": "plan", "topic": "plan-seat-limit", "confidence": 0.91, "ambiguous": False, "language": "en",
        })}}], "usage": {"prompt_tokens": 12, "completion_tokens": 5}}
        telemetry = Mock()
        gateway = Gateway("key", "openai/gpt-4.1-mini", ["plan-seat-limit"], telemetry)
        answer = gateway.classify("How many users?", "trace-test")
        self.assertEqual(answer.intent, "plan")
        self.assertTrue(request_json.call_args.kwargs["body"]["response_format"]["json_schema"]["strict"])
        call = str(telemetry.generation.call_args)
        self.assertIn("12", call)
        self.assertNotIn("How many users?", call)

    @patch("app.integrations.request_json")
    def test_posthog_emits_anonymous_event_without_ip_or_contact(self, request_json):
        PostHog("project-key").decision("trace-test", Decision("answer", "P3", "faq", "plan", "personal message"),
                                        "done", "shadow", 350)
        data = request_json.call_args.kwargs["body"]
        self.assertEqual(data["event"], "klarbuch_ticket_decision")
        self.assertFalse(data["properties"]["$process_person_profile"])
        self.assertTrue(data["properties"]["$ip"] is None)
        self.assertNotIn("personal message", str(data))
