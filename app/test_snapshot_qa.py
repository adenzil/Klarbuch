import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import snapshot_qa


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "snapshot.db"
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE plans(plan_id, name, monthly_price_eur, annual_price_eur, max_users, bank_accounts, included);
            CREATE TABLE subscriptions(subscription_id, company_id, plan_id, billing_cycle, price_eur, start_date, end_date, status);
            CREATE TABLE invoices(invoice_id, company_id, issuer, issue_date, period, net_eur, vat_eur, gross_eur, due_date);
            CREATE TABLE payments(payment_id, invoice_id, company_id, created_at, amount_eur, status);
            CREATE TABLE refunds(refund_id, payment_id, company_id, amount_eur, requested_at, processed_at, reason);
            CREATE TABLE companies(company_id, advisor_id);
            CREATE TABLE advisors(advisor_id, name, title, firm, city, email, phone, languages);
            CREATE TABLE advisor_requests(request_id, ticket_id, advisor_id, company_id, sent_at, answered_at, question);
            CREATE TABLE advisor_contracts(contract_id, company_id, advisor_id, service_code, service_name, started_at,
                                           ended_at);
            CREATE TABLE addon_orders(order_id, company_id, advisor_id, service_code, service_name, description,
                                      quantity, unit_price_eur, ordered_at, due_date, delivered_at, prepaid);
            CREATE TABLE invoice_items(item_id, invoice_id, description, service_code, quantity, unit_price_eur,
                                       amount_eur, order_id);
            CREATE TABLE credits(credit_id, company_id, percent, months, granted_at, note);
            INSERT INTO plans VALUES ('P-1', 'Business', 49, 490, 3, 3, 'VAT export');
            INSERT INTO plans VALUES ('P-2', 'Pro', 99, 990, 10, 99, 'Unlimited bank accounts');
            INSERT INTO subscriptions VALUES ('S-1', 'CO-1', 'P-1', 'monthly', 49, '2025-01-01', '2025-04-01', 'cancelled');
            INSERT INTO subscriptions VALUES ('S-2', 'CO-2', 'P-2', 'monthly', 99, '2025-04-01', NULL, 'active');
            INSERT INTO invoices VALUES ('INV-1', 'CO-1', 'klarbuch', '2025-01-01', '2025-01', 100, 19, 119, '2025-01-15');
            INSERT INTO invoices VALUES ('INV-2', 'CO-2', 'advisor', '2025-01-01', '2025-01', 100, 19, 119, '2025-01-15');
            INSERT INTO payments VALUES ('PAY-1', 'INV-1', 'CO-1', '2025-01-12', 119, 'succeeded');
            INSERT INTO payments VALUES ('PAY-2', 'INV-1', 'CO-2', '2025-01-12', 119, 'succeeded');
            INSERT INTO refunds VALUES ('REF-1', 'PAY-1', 'CO-1', 119, '2025-01-13', '2025-01-21', 'private reason');
            INSERT INTO refunds VALUES ('REF-2', 'PAY-1', 'CO-2', 119, '2025-01-13', '2025-01-21', 'private reason');
            INSERT INTO companies VALUES ('CO-1', 'AD-1'), ('CO-2', 'AD-2'), ('CO-3', 'AD-MISSING');
            INSERT INTO advisors VALUES ('AD-1', 'Avery Sample', 'Tax advisor', 'Example Tax', 'Berlin',
                                         'avery@example.com', '+49 30 12345678', 'English, German');
            INSERT INTO advisors VALUES ('AD-2', 'Jordan Sample', 'Tax advisor', 'Other Tax', 'Ulm',
                                         'jordan@example.com', '+49 30 98765432', 'English');
            INSERT INTO advisor_requests VALUES ('REQ-1', 'TK-1', 'AD-1', 'CO-1', '2025-01-10', '2025-01-12', 'private question');
            INSERT INTO advisor_requests VALUES ('REQ-2', 'TK-9', 'AD-1', 'CO-1', '2025-01-20', '2025-02-03', 'private question');
            INSERT INTO advisor_contracts VALUES ('CT-1', 'CO-1', 'AD-1', 'S01', 'VAT advance return', '2024-01-01', NULL);
            INSERT INTO advisor_contracts VALUES ('CT-2', 'CO-1', 'AD-1', 'S02', 'Payroll', '2024-01-01', '2024-12-31');
            INSERT INTO advisor_contracts VALUES ('CT-3', 'CO-2', 'AD-2', 'S01', 'VAT advance return', '2024-01-01', NULL);
            INSERT INTO addon_orders VALUES ('ORD-1', 'CO-1', 'AD-1', 'S03', 'Annual financial statements',
                                             'Annual financial statements 2024', 1, 1200, '2025-01-05', '2025-02-01',
                                             '2025-01-30', 0);
            INSERT INTO addon_orders VALUES ('ORD-2', 'CO-1', 'AD-1', 'S10', 'Objection proceedings',
                                             'Objection proceedings 2024', 1, 350, '2025-02-10', '2025-03-01', NULL, 1);
            INSERT INTO addon_orders VALUES ('ORD-3', 'CO-2', 'AD-2', 'S10', 'Objection proceedings',
                                             'Other company', 1, 350, '2025-02-10', '2025-03-01', NULL, 1);
            INSERT INTO invoice_items VALUES ('IT-1', 'INV-1', 'Klarbuch Business - Month 2025-01', NULL, 1, 100, 100, NULL);
            INSERT INTO credits VALUES ('C-1', 'CO-1', 10, 3, '2025-02-01', 'private note');
        """)
        self.db = db

    def test_tools_are_scoped_to_the_company_before_the_model_runs(self):
        public = snapshot_qa.SnapshotTools(self.path)
        private = snapshot_qa.SnapshotTools(self.path, "CO-1")
        self.assertEqual([tool["function"]["name"] for tool in public.definitions()], ["list_plans"])
        self.assertEqual(len(private.definitions()), 9)
        with self.assertRaises(ValueError):
            public.execute("list_invoices", {})
        with self.assertRaises(ValueError):
            private.execute("list_invoices", {"company_id": "CO-2"})
        self.assertIsNone(private.execute("get_invoice_activity", {"invoice_id": "INV-2"})["data"])

    def test_tax_advisor_returns_contact_details_and_services(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1", as_of="2025-06-01")
        self.assertEqual(tools.execute("get_tax_advisor", {}), {
            "tables": ["companies", "advisors", "advisor_contracts"],
            "data": {"name": "Avery Sample", "title": "Tax advisor", "firm": "Example Tax", "city": "Berlin",
                     "email": "avery@example.com", "phone": "+49 30 12345678", "languages": "English, German",
                     "services": ["VAT advance return"], "current_assignment_verified": True},
        })
        for arguments in ({"company_id": "CO-2"}, {"advisor_id": "AD-2"}):
            with self.assertRaises(ValueError):
                tools.execute("get_tax_advisor", arguments)
        with self.assertRaises(ValueError):
            snapshot_qa.SnapshotTools(self.path).execute("get_tax_advisor", {})

    def test_tax_advisor_withholds_missing_or_conflicting_assignments(self):
        self.assertIsNone(snapshot_qa.SnapshotTools(self.path, "CO-3").execute("get_tax_advisor", {})["data"])
        self.db.execute("INSERT INTO companies VALUES ('CO-1', 'AD-2')")
        self.db.commit()
        self.assertIsNone(snapshot_qa.SnapshotTools(self.path, "CO-1").execute("get_tax_advisor", {})["data"])

    def test_invoice_activity_is_historical_and_checks_each_company_join(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1")
        result = tools.execute("get_invoice_activity", {"invoice_id": "inv-1", "through_date": "2025-01-15"})
        self.assertEqual(result["data"]["invoice"]["gross_eur"], 119)
        self.assertEqual([p["payment_id"] for p in result["data"]["payments"]["rows"]], ["PAY-1"])
        refunds = result["data"]["refunds"]["rows"]
        self.assertEqual([r["refund_id"] for r in refunds], ["REF-1"])
        self.assertIsNone(refunds[0]["processed_at"])
        self.assertNotIn("reason", refunds[0])
        self.assertEqual(result["tables"], ["invoices", "invoice_items", "payments", "refunds"])
        self.assertEqual(result["data"]["lines"]["rows"][0]["description"], "Klarbuch Business - Month 2025-01")

    def test_dates_and_result_limits(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1")
        self.assertIsNotNone(tools.execute("get_subscription", {"on_date": "2025-03-31"})["data"])
        self.assertIsNone(tools.execute("get_subscription", {"on_date": "2025-04-01"})["data"])
        with self.assertRaises(ValueError):
            tools.execute("list_invoices", {"from_date": "2025-02-30"})
        with self.assertRaises(ValueError):
            tools.execute("list_invoices", {"from_date": "2025-03-01", "through_date": "2025-02-01"})
        first = tools.execute("list_advisor_requests", {"through_date": "2025-01-11"})["data"]["rows"][0]
        self.assertIsNone(first["answered_at"])
        self.assertIsNone(first["days_to_answer"])
        self.assertNotIn("question", first)
        self.assertEqual(tools.execute("list_credits", {"through_date": "2025-01-31"})["data"]["rows"], [])
        self.db.executemany("INSERT INTO credits VALUES (?, 'CO-1', 10, 3, '2025-02-01', 'private')",
                            [(f"C-{index}",) for index in range(2, 22)])
        self.db.commit()
        credits = tools.execute("list_credits", {})["data"]
        self.assertEqual(len(credits["rows"]), 20)
        self.assertTrue(credits["truncated"])
        self.assertNotIn("note", credits["rows"][0])

    def test_subscription_is_not_extrapolated_beyond_observed_dates(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-2")
        self.assertIsNotNone(tools.execute("get_subscription", {"on_date": "2025-04-01"})["data"])
        self.assertIsNone(tools.execute("get_subscription", {"on_date": "2035-01-01"})["data"])

    def test_subscription_after_the_snapshot_is_labelled_with_next_renewal(self):
        data = snapshot_qa.SnapshotTools(self.path, "CO-2", as_of="2025-06-20").execute(
            "get_subscription", {"on_date": "2025-06-20"})["data"]
        self.assertEqual((data["name"], data["price_eur"], data["billing_cycle"]), ("Pro", 99, "monthly"))
        self.assertEqual(data["state_recorded_through"], "2025-04-01")
        self.assertEqual(data["next_renewal_date"], "2025-07-01")
        self.assertEqual(snapshot_qa.next_renewal("annual", "2024-05-29", "2025-12-25"), "2026-05-29")
        self.assertEqual(snapshot_qa.next_renewal("monthly", "2023-01-31", "2026-02-10"), "2026-02-28")
        self.assertIsNone(snapshot_qa.next_renewal("weekly", "2023-01-31", "2026-02-10"))

    def test_advisor_contracts_and_requests_are_company_wide_with_contacts(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1", as_of="2025-06-01", ticket_id="TK-NEW")
        contracts = tools.execute("get_advisor_contracts", {})["data"]["rows"]
        self.assertEqual([(row["service_name"], row["email"]) for row in contracts],
                         [("VAT advance return", "avery@example.com")])
        old = tools.execute("get_advisor_contracts", {"on_date": "2024-06-01"})["data"]["rows"]
        self.assertEqual([row["service_name"] for row in old], ["VAT advance return", "Payroll"])
        requests = tools.execute("list_advisor_requests", {})["data"]["rows"]
        self.assertEqual([(row["request_id"], row["days_to_answer"]) for row in requests],
                         [("REQ-2", 14), ("REQ-1", 2)])

    def test_addon_orders_show_status_and_advisor_contact(self):
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1", as_of="2025-06-01")
        rows = tools.execute("list_addon_orders", {})["data"]["rows"]
        self.assertEqual([(row["order_id"], row["status"], row["prepaid"]) for row in rows],
                         [("ORD-2", "overdue", True), ("ORD-1", "delivered", False)])
        self.assertEqual(rows[0]["advisor"]["phone"], "+49 30 12345678")
        early = tools.execute("list_addon_orders", {"through_date": "2025-01-20"})["data"]["rows"]
        self.assertEqual([(row["order_id"], row["status"], row["delivered_at"]) for row in early],
                         [("ORD-1", "open", None)])

    def test_live_crm_rows_are_merged_when_the_worker_records_are_passed(self):
        from .integrations import Records

        class LiveCRM:
            def records(self, table, company):
                return {"invoices": [{"invoice_id": "R-ADV-9-1", "company_id": company, "issuer": "advisor",
                                      "issue_date": "2025-12-01", "gross_eur": 46.0}]}.get(table, [])

            def records_by(self, table, field, value):
                return [{"item_id": "IT-9", "invoice_id": value, "description": "Payroll 2025-11", "quantity": 1,
                         "unit_price_eur": 38.66, "amount_eur": 38.66}] if table == "invoice_items" else []

        tools = snapshot_qa.SnapshotTools(self.path, "CO-1", as_of="2025-12-25",
                                          records=Records(self.path, LiveCRM(), None, ()))
        data = tools.execute("get_invoice_activity", {"invoice_id": "R-ADV-9-1"})["data"]
        self.assertEqual(data["invoice"]["gross_eur"], 46.0)
        self.assertEqual(data["lines"]["rows"][0]["description"], "Payroll 2025-11")

    def test_draft_tools_follow_the_handoff_reason_and_intent(self):
        chosen = []

        def fake(tools, question, **_):
            chosen.append(sorted(tools.allowed))
            return {"answer": None, "sources": []}

        ticket = {"ticket_id": "TK-NEW", "company_id": "CO-1", "subject": "Plan", "description": "Which plan?"}
        with patch("app.snapshot_qa.answer_question", side_effect=fake):
            for reason, intent in (("uncertain_intent", "plan"), ("advisor_identity_review", "advisor"),
                                   ("fee_scope_missing", "fee"), ("advisor_followup", "advisor")):
                snapshot_qa.draft_ticket(self.path, ticket, "", "2025-06-01", reason, intent, key="k", model="m")
            self.assertEqual(snapshot_qa.draft_ticket(self.path, ticket, "", "2025-06-01", "requires_support_policy",
                                                      "restricted", key="k", model="m"), "")
        self.assertEqual(chosen, [
            ["get_subscription", "list_plans"],
            ["get_advisor_contracts", "get_tax_advisor", "list_advisor_requests"],
            ["get_advisor_contracts", "list_addon_orders"],
            ["get_advisor_contracts", "get_tax_advisor", "list_addon_orders", "list_advisor_requests"],
        ])

    def test_plan_catalog_normalizes_unlimited_bank_accounts(self):
        tools = snapshot_qa.SnapshotTools(self.path)
        limits = {row["name"]: row["bank_accounts"] for row in tools.execute("list_plans", {})["data"]["rows"]}
        self.assertEqual(limits, {"Business": 3, "Pro": "unlimited"})

    @patch("app.snapshot_qa.request_json")
    def test_model_can_chain_invoice_lookup_to_payment_activity(self, request):
        def completion(message):
            return {"choices": [{"message": {"role": "assistant", **message}}]}

        def call(call_id, name, arguments):
            return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}

        request.side_effect = [
            completion({"tool_calls": [call("call_1", "list_invoices", {})]}),
            completion({"tool_calls": [call("call_2", "get_invoice_activity", {"invoice_id": "INV-1"})]}),
            completion({"content": "The snapshot records a €119 payment for invoice INV-1."}),
        ]
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1")
        question = ("Was INV-1 for €119 paid on 2025-01-12? CO-1, person@example.com, "
                    "https://example.com/receipt, DE89 3704 0044 0532 0130 00 and +49 30 12345678")
        answer = snapshot_qa.answer_question(tools, question, key="test-key")
        self.assertIn("€119", answer["answer"])
        self.assertEqual([source["tool"] for source in answer["sources"]], ["list_invoices", "get_invoice_activity"])
        first, second, third = [entry.kwargs["body"] for entry in request.call_args_list]
        self.assertEqual(first["tool_choice"], "required")
        self.assertEqual(second["messages"][-1]["tool_call_id"], "call_1")
        evidence = json.loads(third["messages"][-1]["content"])
        self.assertEqual(evidence["data"]["payments"]["rows"][0]["amount_eur"], 119)
        self.assertNotIn("CO-1", json.dumps(third))
        sent_question = first["messages"][1]["content"]
        self.assertEqual(sent_question, "Was INV-1 for €119 paid on 2025-01-12? [company], [redacted], "
                                        "[redacted] [redacted] and [redacted]")

    @patch("app.snapshot_qa.request_json")
    def test_model_answer_without_successful_lookup_is_held_for_support(self, request):
        request.return_value = {"choices": [{"message": {"role": "assistant", "content": "Fabricated answer"}}]}
        result = snapshot_qa.answer_question(snapshot_qa.SnapshotTools(self.path), "What is my balance?", key="test-key")
        self.assertIsNone(result["answer"])
        self.assertEqual(result["sources"], [])

    @patch("app.snapshot_qa.request_json")
    def test_empty_company_lookup_does_not_unlock_a_draft(self, request):
        request.side_effect = [
            {"choices": [{"message": {"tool_calls": [{"id": "call_1", "type": "function", "function": {
                "name": "get_invoice_activity", "arguments": '{"invoice_id":"INV-2"}'}}]}}]},
            {"choices": [{"message": {"content": "The other company owes €119."}}]},
        ]
        tools = snapshot_qa.SnapshotTools(self.path, "CO-1")
        result = snapshot_qa.answer_question(tools, "Was invoice INV-2 paid?", key="test-key")
        self.assertIsNone(result["answer"])
