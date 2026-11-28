import hashlib
import hmac
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from .queue import Store
from .service import parse_event
from .test_triage import EVENT, ticket


PG_TEST_DSN = os.getenv("TRIAGE_TEST_POSTGRES_DSN")


def make_event(seq, ticket_id=None):
    return {
        **EVENT, "id": f"event-{seq}", "seq": seq,
        "data": {**EVENT["data"], "ticket_id": ticket_id or f"TKT-{seq}"},
    }


class CRMFixture(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer simulated-crm" or not self.path.startswith("/tickets/"):
            self.send_error(404)
            return
        ticket_id = self.path.rsplit("/", 1)[-1]
        view = ticket("Suspicious email", "Is this a phishing email?", ticket_id=ticket_id)
        view["ticket_id"] = ticket_id
        time.sleep(0.035)
        body = json.dumps(view).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(PG_TEST_DSN, "Set TRIAGE_TEST_POSTGRES_DSN to an isolated PostgreSQL test database")
class PostgresQueueIntegrationTests(unittest.TestCase):
    def setUp(self):
        from psycopg import connect, sql
        from psycopg.conninfo import make_conninfo

        self.schema = f"triage_test_{uuid.uuid4().hex}"
        with connect(PG_TEST_DSN, autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))

        def drop_schema():
            with connect(PG_TEST_DSN, autocommit=True) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

        self.addCleanup(drop_schema)
        self.dsn = make_conninfo(PG_TEST_DSN, options=f"-c search_path={self.schema}")
        self.store = Store(dsn=self.dsn)
        self.addCleanup(self.store.close)

    def test_parallel_claims_ticket_order_and_expiry(self):
        for seq, ticket_id in enumerate(("TKT-a", "TKT-a", "TKT-b"), 1):
            self.store.accept(parse_event(make_event(seq, ticket_id)))
        other = Store(dsn=self.dsn)
        self.addCleanup(other.close)
        with ThreadPoolExecutor(max_workers=8) as pool:
            claims = [job for job in pool.map(lambda store: store.claim(10), [self.store, other] * 4) if job]
        self.assertEqual({job["id"] for job in claims}, {"event-1", "event-3"})
        self.assertEqual(len(claims), 2)
        first = next(job for job in claims if job["id"] == "event-1")
        recovered = other.claim(10 + self.store.lease_seconds)
        self.assertEqual(recovered["id"], "event-1")
        self.assertIsNone(self.store.finish(first, "done", 10 + self.store.lease_seconds))
        self.assertIsNotNone(other.finish(recovered, "done", 10 + self.store.lease_seconds))
        self.assertEqual(self.store.claim(10 + self.store.lease_seconds)["id"], "event-2")

    def wait_for(self, check, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            result = check()
            if result:
                return result
            time.sleep(0.04)
        self.fail("Expected service state was not reached")

    def run_role(self, env, role, output):
        with output.open("w") as logs:
            process = subprocess.Popen(
                [sys.executable, "-m", "app", "--role", role, "--port", "0", "--workers", "4"],
                env=env, stdout=logs, stderr=logs
            )

        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        self.addCleanup(stop)
        return process

    def test_webhook_burst_and_two_independent_worker_processes(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        logs = Path(folder.name)
        crm = ThreadingHTTPServer(("127.0.0.1", 0), CRMFixture)
        thread = threading.Thread(target=crm.serve_forever)
        thread.start()

        def close_crm():
            crm.shutdown()
            thread.join()
            crm.server_close()

        self.addCleanup(close_crm)
        secret = "load-test-signature"
        env = {
            **os.environ, "TRIAGE_QUEUE_DSN": self.dsn, "CRM_WEBHOOK_SECRET": secret,
            "CRM_BASE_URL": f"http://127.0.0.1:{crm.server_port}", "CRM_POLL_SECONDS": "0",
            "CRM_ENABLE_REPLY": "0", "CRM_ENABLE_ESCALATE": "0", "CRM_ENABLE_ACK": "0",
            "CRM_ENABLE_CLOSE": "0", "POSTHOG_PROJECT_TOKEN": "", "AI_GATEWAY_API_KEY": "",
            "VERCEL_OIDC_TOKEN": "", "TRIAGE_HOST": "127.0.0.1",
        }
        ingress_log = logs / "web.log"
        self.run_role({**env, "CRM_API_KEY": ""}, "web", ingress_log)
        ready = self.wait_for(lambda: re.search(r"triage_listening .* port=(\d+)", ingress_log.read_text()))
        url = f"http://127.0.0.1:{ready.group(1)}/webhook"
        workers = [logs / f"worker-{index}.log" for index in range(2)]

        def send(seq):
            raw = json.dumps(make_event(seq)).encode()
            stamp = str(int(time.time()))
            digest = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
            start = time.perf_counter()
            request = Request(url, data=raw, headers={"x-signature": f"t={stamp},v1={digest}"})
            with urlopen(request, timeout=5) as result:
                self.assertEqual(result.status, 200)
                self.assertEqual(json.load(result), {"accepted": True})
            return (time.perf_counter() - start) * 1000

        # Prove the public ingress accepts and persists events with no agents running.
        with ThreadPoolExecutor(max_workers=32) as clients:
            latencies = list(clients.map(send, range(1, 201)))
        send(1)
        self.assertEqual(self.store.totals()[0]["queued"], 200)
        self.assertLess(max(latencies), 5000)
        for path in workers:
            self.run_role({**env, "CRM_API_KEY": "simulated-crm"}, "worker", path)
        started = time.perf_counter()
        self.wait_for(lambda: self.store.totals()[0].get("done") == 200)
        drained = time.perf_counter() - started
        self.wait_for(lambda: sum(path.read_text().count("klarbuch_ticket_decision ") for path in workers) == 200)
        processed = [path.read_text().count("klarbuch_ticket_decision ") for path in workers]
        self.assertTrue(all(processed), processed)
        p95 = statistics.quantiles(latencies, n=100)[94]
        print(f"200 signed webhooks: p95 {p95:.1f} ms, max {max(latencies):.1f} ms; "
              f"drained in {drained:.2f} s by two processes ({processed[0]} + {processed[1]} events).")
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=32) as clients:
            latencies = list(clients.map(send, range(201, 401)))
        self.assertLess(max(latencies), 5000)
        self.wait_for(lambda: self.store.totals()[0].get("done") == 400)
        print(f"200 more signed webhooks with active workers: p95 {statistics.quantiles(latencies, n=100)[94]:.1f} ms, "
              f"max {max(latencies):.1f} ms; all accepted and processed in {time.perf_counter() - started:.2f} s.")
