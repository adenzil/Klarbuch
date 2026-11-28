import argparse
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import signal
import threading
import time
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import SAFE_HASH, SEED, load_catalog
from .integrations import CRM, DEFAULT_MODEL, Gateway, PostHog, Records
from .policy import Policy
from .queue import QueueError, Store
from .service import Worker, parse_event, valid_signature
from .snapshot_qa import draft_ticket


ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)


class WebServer(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = False
    timeout = 0.5


def render_analytics(store, mode):
    jobs, sent = store.totals()
    oldest = jobs["oldest_pending_at"]
    age = max(0, int(time.time() - oldest)) if oldest is not None else 0
    cards = [("New tickets", jobs.get("new_tickets", 0)), ("Queued events", jobs.get("queued", 0)),
             ("In progress", jobs.get("processing", 0)), ("Oldest pending", f"{age}s"),
             ("Substantive replies", sent.get("substantive_reply", 0)),
             ("Acknowledgments", sent.get("acknowledgment", 0)), ("Escalated", sent.get("escalate", 0)),
             ("Needs review", jobs.get("held", 0) + jobs.get("failed", 0))]
    cards = "".join(f"<div><dt>{escape(label)}</dt><dd>{value}</dd></div>" for label, value in cards)
    rows = sorted(store.recent(), key=lambda row: row.get("priority", "P3"))
    table_rows = []
    for row in rows:
        cells = "".join(f"<td>{escape(str(row.get(key) or ''))}</td>" for key in (
            "ticket_id", "priority", "intent", "outcome", "state", "reason"))
        links = []
        for source in row.get("citations", []):
            digest, page = source["sha256"], source["page"]
            if SAFE_HASH.fullmatch(digest) and type(page) is int and page >= 1:
                label = escape(f'{source["source"]}, page {page} ({source["extraction"]})')
                links.append(f'<a href="/analytics/documents/{digest}#page={page}">{label}</a>')
        body = escape(str(row.get("body") or ""))
        evidence = [part for part in (body, *links) if part]
        if draft := row.get("review_draft"):
            evidence.append(f"<strong>Historical draft for support review</strong><br>{escape(draft)}")
        table_rows.append(f"<tr>{cells}<td>{'<br>'.join(evidence)}</td></tr>")
    rows = "".join(table_rows)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Klarbuch live triage</title><style>
:root {{color-scheme:light;font:15px system-ui,sans-serif;color:#173b35;background:#f4f8f6}}
body {{margin:0}} main {{margin:auto;padding:3rem clamp(1rem,4vw,3rem);max-width:1200px}}
h1 {{font-size:clamp(2rem,5vw,3.5rem);letter-spacing:-.05em;margin:0}} p,dt {{color:#43615a}}
dl {{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:.75rem;margin:2rem 0}}
dl div {{border:1px solid #bed6cc;background:white;padding:.9rem;border-radius:.55rem}}
dd {{font-size:1.8rem;margin:.25rem 0 0}} section {{overflow-x:auto}} table {{width:100%;background:white;border-collapse:collapse}}
td,th {{text-align:left;padding:.7rem;border-bottom:1px solid #bed6cc;vertical-align:top}}
td:last-child {{min-width:190px;white-space:pre-line;overflow-wrap:anywhere}} th {{background:#e4f1eb}}
</style></head><body><main><h1>Live triage</h1><p>Mode: {escape(mode)}</p><dl>{cards}</dl>
<h2>Recent tickets by priority</h2><section><table>
<thead><tr><th>Ticket</th><th>Priority</th><th>Intent</th><th>Outcome</th><th>State</th><th>Reason</th><th>Draft or evidence</th></tr></thead>
<tbody>{rows}</tbody></table></section></main></body></html>"""


def handler_for(store, webhook_secret, dashboard_password, mode, pdf_root=None, catalog=()):
    auth = base64.b64encode(f"support:{dashboard_password}".encode())
    secret = webhook_secret.encode()
    files = {row["sha256"]: row["source"] for row in catalog if row["review_status"] == "approved"}

    class Handler(BaseHTTPRequestHandler):
        timeout = 4

        def log_message(self, _format, *_args):
            return

        def respond(self, status, body, content_type="application/json; charset=utf-8", challenge=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if challenge:
                self.send_header("WWW-Authenticate", 'Basic realm="Klarbuch support"')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/healthz":
                try:
                    store.cursor()
                except QueueError:
                    self.respond(503, b'{"ok":false}')
                    return
                self.respond(200, b'{"ok":true}')
            elif (path == "/analytics" or path.startswith("/analytics/documents/")) and dashboard_password:
                scheme, _, token = self.headers.get("Authorization", "").partition(" ")
                if scheme.lower() != "basic" or not hmac.compare_digest(token.encode(), auth):
                    self.respond(401, b'{"error":"authentication required"}', challenge=True)
                    return
                if path == "/analytics":
                    try:
                        body = render_analytics(store, mode).encode()
                    except QueueError:
                        self.respond(503, b'{"error":"queue unavailable"}')
                        return
                    self.respond(200, body, "text/html; charset=utf-8")
                    return
                digest = path.rsplit("/", 1)[-1]
                source = files.get(digest)
                if pdf_root is not None and source and SAFE_HASH.fullmatch(digest):
                    original = (pdf_root / source).resolve()
                    if original.is_relative_to(pdf_root) and original.suffix.lower() == ".pdf":
                        try:
                            body = original.read_bytes()
                        except OSError:
                            body = b""
                        if body.startswith(b"%PDF-") and hashlib.sha256(body).hexdigest() == digest:
                            self.respond(200, body, "application/pdf")
                            return
                self.respond(404, b'{"error":"document unavailable"}')
            else:
                self.respond(404, b'{"error":"not found"}')

        def do_POST(self):
            started = time.perf_counter()
            if urlsplit(self.path).path != "/webhook":
                self.respond(404, b'{"error":"not found"}')
                return
            if not secret:
                self.respond(503, b'{"error":"webhook not configured"}')
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = 0
            if not 0 < length <= 65536:
                self.respond(400, b'{"error":"invalid body size"}')
                return
            try:
                raw = self.rfile.read(length)
            except OSError:
                self.respond(408, b'{"error":"request timed out"}')
                return
            if not valid_signature(raw, self.headers.get("x-signature"), secret):
                self.respond(401, b'{"error":"invalid signature"}')
                return
            try:
                event = parse_event(json.loads(raw))
            except (ValueError, KeyError, TypeError):
                self.respond(400, b'{"error":"invalid event"}')
                return
            try:
                inserted = store.accept(event)
            except QueueError:
                self.respond(503, b'{"error":"could not persist event"}')
                return
            self.respond(200, b'{"accepted":true}')
            LOG.info("triage_webhook_accepted new=%s latency_ms=%.1f", inserted, (time.perf_counter() - started) * 1000)

    return Handler


def work(stop, worker):
    delay = 0.1
    while not stop.is_set():
        try:
            if worker.run_one():
                delay = 0.1
                continue
        except QueueError as error:
            LOG.error("queue_storage_error type=%s", type(error).__name__)
        stop.wait(delay)
        delay = min(0.75, delay * 1.5)


def poll_events(stop, worker, interval):
    while not stop.is_set():
        try:
            now = time.time()
            reserved_until = now + max(120, interval)
            if worker.store.reserve_poll(now, reserved_until):
                try:
                    worker.poll()
                finally:
                    worker.store.schedule_poll(reserved_until, time.time() + interval)
        except (OSError, ValueError, KeyError, TypeError, QueueError) as error:
            worker.telemetry.capture("klarbuch_poll_error", "klarbuch-poll", error_type=type(error).__name__)
        stop.wait(interval)


def load_env(path):
    """Read KEY=value lines from a local .env file. Variables already set in the shell win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if re.fullmatch(r"[A-Z_][A-Z0-9_]*", key):
            os.environ.setdefault(key, value)


def main():
    load_env(Path(os.environ.get("TRIAGE_ENV_FILE", str(ROOT / ".env"))))
    parser = argparse.ArgumentParser(description="Run the Klarbuch webhook app")
    parser.add_argument("--host", default=os.environ.get("TRIAGE_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "8000"))
    parser.add_argument("--role", choices=("all", "web", "worker", "poller"), default=os.environ.get("TRIAGE_ROLE", "all"))
    parser.add_argument("--workers", type=int, default=os.environ.get("TRIAGE_WORKERS", "4"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    env = os.environ
    team_id = env.get("TEAM_ID", "")
    if team_id and not re.fullmatch(r"tm_[A-Za-z0-9_-]{1,100}", team_id):
        parser.error("TEAM_ID must be a workshop team ID")
    queue_url = env.get("CRM_BASE_URL") or env.get("QUEUE") or "https://weekend-alpha.fdeskool.com"
    crm_key = env.get("CRM_API_KEY") or env.get("API_KEY", "")
    gateway_key = env.get("AI_GATEWAY_API_KEY") or env.get("VERCEL_OIDC_TOKEN", "")
    dashboard_password = env.get("TRIAGE_DASHBOARD_PASSWORD", "")
    webhook_secret = env.get("CRM_WEBHOOK_SECRET") or env.get("WEBHOOK_SECRET", "")
    flags = {name + "_enabled": env.get("CRM_ENABLE_" + name.upper(), "") == "1"
             for name in ("reply", "ack", "escalate", "close")}
    any_writes = any(flags.values())
    starts_web = args.role in ("all", "web")
    starts_worker = args.role in ("all", "worker") and bool(crm_key)
    poll_seconds = int(env.get("CRM_POLL_SECONDS", "30"))
    starts_poller = args.role in ("all", "poller") and bool(crm_key) and poll_seconds > 0
    if not 1 <= args.workers <= 64:
        parser.error("--workers must be between 1 and 64")
    if args.role in ("worker", "poller") and not crm_key:
        parser.error("Worker and poller roles require CRM_API_KEY")
    if args.role == "poller" and poll_seconds <= 0:
        parser.error("The poller role requires a positive CRM_POLL_SECONDS")
    if args.role == "all" and any_writes and not crm_key:
        parser.error("CRM write switches require CRM_API_KEY")
    if starts_worker and flags["reply_enabled"] and not gateway_key:
        parser.error("Substantive replies require AI_GATEWAY_API_KEY or VERCEL_OIDC_TOKEN")
    if flags["ack_enabled"] and not flags["escalate_enabled"]:
        parser.error("Acknowledgments require CRM_ENABLE_ESCALATE so support keeps ownership")
    if starts_web and flags["escalate_enabled"] and not dashboard_password:
        parser.error("Escalation requires TRIAGE_DASHBOARD_PASSWORD for the protected worklist")

    queue_name = f"{team_id}.sqlite3" if team_id else "queue.sqlite3"
    state = Path(env.get("TRIAGE_DB", str(ROOT / ".triage" / queue_name)))
    os.umask(0o077)
    store = Store(state, dsn=env.get("TRIAGE_QUEUE_DSN", ""), pool_size=int(env.get("TRIAGE_DB_POOL_SIZE", "8")))
    try:
        crm = CRM(queue_url, crm_key)
        faq = json.loads(Path(env.get("FAQ_PATH", str(HERE / "faq.json"))).read_text()) if starts_worker else {}
        fees = load_catalog(Path(env.get("ADVISOR_CATALOG_PATH", str(SEED)))) if starts_worker or starts_web else []
        telemetry = PostHog(env.get("POSTHOG_PROJECT_TOKEN", ""),
                            env.get("POSTHOG_HOST", "https://eu.i.posthog.com"))
        gateway = Gateway(gateway_key, env.get("AI_GATEWAY_MODEL", DEFAULT_MODEL), faq, telemetry)
        records = Records(Path(env.get("SNAPSHOT_DB", str(ROOT / "source" / "snapshot.db"))), crm,
                          Path(env.get("PRICE_RAG_DB", str(ROOT / "price_rag" / "price-lists.sqlite3"))), fees,
                          history=store.sent_replies)
        snapshot_draft = None
        if starts_worker and gateway_key and env.get("TRIAGE_SNAPSHOT_DRAFTS", "1") == "1":
            snapshot_draft = partial(draft_ticket, records.snapshot, key=gateway.key, model=gateway.model,
                                     records=records)
        policy = Policy(gateway.classify, records, faq, include_drafts=not any_writes, answer_fee=gateway.answer_fee,
                        snapshot_draft=snapshot_draft)
        worker = Worker(store, crm, policy, telemetry, **flags,
                        ack_channels=tuple(filter(None, (channel.strip() for channel in
                                           env.get("CRM_ACK_CHANNELS", "email").split(",")))))

        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda _signal, _frame: stop.set())
        server = WebServer((args.host, args.port), handler_for(
            store, webhook_secret, dashboard_password, worker.mode,
            Path(env.get("ADVISOR_PDF_DIR", str(ROOT / "source" / "price-lists"))).resolve(), fees)) if starts_web else None
        threads = [threading.Thread(target=work, args=(stop, worker), name=f"triage-worker-{index}")
                   for index in range(args.workers if starts_worker else 0)]
        if starts_poller:
            threads.append(threading.Thread(target=poll_events, args=(stop, worker, poll_seconds), name="triage-poller"))
        for thread in threads:
            thread.start()
        LOG.info("triage_started role=%s workers=%s poller=%s mode=%s snapshot_drafts=%s", args.role,
                 args.workers if starts_worker else 0, starts_poller, worker.mode, snapshot_draft is not None)
        try:
            if server:
                LOG.info("triage_listening host=%s port=%s mode=%s", args.host, server.server_port, worker.mode)
                while not stop.is_set():
                    server.handle_request()
            else:
                stop.wait()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            if server:
                server.server_close()
            for thread in threads:
                thread.join()
    finally:
        store.close()


if __name__ == "__main__":
    main()
