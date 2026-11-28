import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import asdict

from .policy import ACKNOWLEDGMENTS


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, seq BIGINT NOT NULL, ticket_id TEXT NOT NULL,
    event TEXT NOT NULL, trace TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0, due DOUBLE PRECISION NOT NULL DEFAULT 0,
    accepted DOUBLE PRECISION NOT NULL, elapsed_ms INTEGER, company_id TEXT, decision TEXT
);
CREATE INDEX IF NOT EXISTS jobs_dispatch ON jobs(state, due, seq);
CREATE INDEX IF NOT EXISTS jobs_company ON jobs(company_id, seq);
CREATE INDEX IF NOT EXISTS jobs_active_ticket ON jobs(ticket_id, seq, id)
    WHERE state IN ('queued', 'processing');
CREATE TABLE IF NOT EXISTS outbox (
    ticket_id TEXT NOT NULL, slot TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES jobs(id),
    action TEXT NOT NULL, body TEXT NOT NULL, action_key TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, expected TEXT NOT NULL, expected_status TEXT, PRIMARY KEY(ticket_id, slot)
);
CREATE INDEX IF NOT EXISTS outbox_job ON outbox(job_id);
CREATE TABLE IF NOT EXISTS polling (id INTEGER PRIMARY KEY CHECK(id = 1), cursor BIGINT NOT NULL);
INSERT INTO polling VALUES (1, 0) ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS poll_lease (id INTEGER PRIMARY KEY CHECK(id = 1), expires DOUBLE PRECISION NOT NULL);
INSERT INTO poll_lease VALUES (1, 0) ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS ticket_leases (
    ticket_id TEXT PRIMARY KEY, token TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL
);
"""

NEXT_JOB = """
    SELECT j.* FROM jobs j
    WHERE j.state IN ('queued', 'processing') AND j.due <= ?
    AND NOT EXISTS (
        SELECT 1 FROM ticket_leases lease WHERE lease.ticket_id = j.ticket_id AND lease.expires > ?
    )
    AND NOT EXISTS (
        SELECT 1 FROM jobs p WHERE p.ticket_id=j.ticket_id AND p.state IN ('queued', 'processing')
        AND (p.seq < j.seq OR (p.seq=j.seq AND p.id < j.id))
    )
    ORDER BY j.seq, j.id LIMIT 1
"""


class QueueError(RuntimeError):
    """Queue storage could not complete the operation."""


class LeaseLost(Exception):
    """Another worker can now process this ticket."""


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, parameters=()):
        return self.connection.execute(sql.replace("?", "%s"), parameters)


class Store:
    lease_seconds = 90

    def __init__(self, path=None, *, dsn="", pool_size=8):
        self.path = path
        self.pool = None
        if dsn:
            if pool_size < 1:
                raise ValueError("PostgreSQL pool size must be positive")
            from psycopg import Error
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool, PoolTimeout

            def configure(connection):
                connection.execute("SET statement_timeout = '1500ms'")
                connection.execute("SET lock_timeout = '1000ms'")
                connection.commit()

            self.postgres_errors = (Error, PoolTimeout)
            self.pool = ConnectionPool(dsn, kwargs={"row_factory": dict_row}, min_size=min(2, pool_size),
                                       max_size=pool_size, timeout=1, configure=configure, open=False)
            self.pool.open(wait=True, timeout=10)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with self.connection() as db:
                db.execute("PRAGMA journal_mode = WAL")

        try:
            with self.connection(write=True) as db:
                if self.pool:
                    db.execute("SELECT pg_advisory_xact_lock(1294455857)")
                for statement in SCHEMA.strip().split(";"):
                    if statement.strip():
                        db.execute(statement)
        except Exception:
            self.close()
            raise

    @contextmanager
    def connection(self, *, write=False):
        if self.pool:
            try:
                with self.pool.connection() as db:
                    yield PostgresConnection(db)
            except self.postgres_errors as error:
                raise QueueError("PostgreSQL queue operation failed") from error
        else:
            try:
                with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
                    db.row_factory = sqlite3.Row
                    db.execute("PRAGMA foreign_keys = ON")
                    if write:
                        db.execute("BEGIN IMMEDIATE")
                    yield db
            except sqlite3.Error as error:
                raise QueueError("SQLite queue operation failed") from error

    def close(self):
        if self.pool:
            self.pool.close()

    def accept(self, event):
        with self.connection() as db:
            return self.insert(db, event)

    @staticmethod
    def event_row(event):
        return event.id, event.seq, event.ticket_id, json.dumps(asdict(event)), str(uuid.uuid4()), time.time()

    def insert(self, db, event):
        return db.execute(
            "INSERT INTO jobs (id,seq,ticket_id,event,trace,accepted) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT (id) DO NOTHING",
            self.event_row(event),
        ).rowcount == 1

    def cursor(self):
        with self.connection() as db:
            return db.execute("SELECT cursor FROM polling WHERE id=1").fetchone()["cursor"]

    def reserve_poll(self, now, until):
        with self.connection() as db:
            return db.execute("UPDATE poll_lease SET expires=? WHERE id=1 AND expires<=?",
                              (until, now)).rowcount == 1

    def schedule_poll(self, reserved_until, next_poll):
        with self.connection() as db:
            db.execute("UPDATE poll_lease SET expires=? WHERE id=1 AND expires=?", (next_poll, reserved_until))

    def accept_batch(self, events, cursor):
        with self.connection(write=True) as db:
            for start in range(0, len(events), 100):
                batch = events[start:start + 100]
                values = ",".join(["(?,?,?,?,?,?)"] * len(batch))
                rows = [value for event in batch for value in self.event_row(event)]
                db.execute("INSERT INTO jobs (id,seq,ticket_id,event,trace,accepted) VALUES " + values +
                           " ON CONFLICT (id) DO NOTHING", rows)
            db.execute("UPDATE polling SET cursor=? WHERE id=1 AND cursor<?", (cursor, cursor))

    def claim(self, now):
        with self.connection(write=True) as db:
            lock = " FOR UPDATE OF j SKIP LOCKED" if self.pool else ""
            job = db.execute(NEXT_JOB + lock, (now, now)).fetchone()
            if job is None:
                return None
            token = str(uuid.uuid4())
            claimed = db.execute(
                "INSERT INTO ticket_leases (ticket_id, token, expires) VALUES (?,?,?) "
                "ON CONFLICT (ticket_id) DO UPDATE SET token=excluded.token, expires=excluded.expires "
                "WHERE ticket_leases.expires<=?", (job["ticket_id"], token, now + self.lease_seconds, now),
            )
            if claimed.rowcount != 1:
                return None
            db.execute("UPDATE jobs SET state='processing' WHERE id=?", (job["id"],))
            return {**dict(job), "lease_token": token, "claimed_at": now}

    def guard(self, db, job, now):
        # Fence stale owners and lock this ticket until the current transaction commits.
        if db.execute("UPDATE ticket_leases SET expires=? WHERE ticket_id=? AND token=? AND expires>?",
                      (now + self.lease_seconds, job["ticket_id"], job["lease_token"], now)).rowcount != 1:
            raise LeaseLost()

    def prepare(self, job, decision, company, actions, revision, status, now):
        with self.connection(write=True) as db:
            self.guard(db, job, now)
            db.execute("UPDATE jobs SET company_id=?, decision=? WHERE id=?",
                       (company, json.dumps(asdict(decision)), job["id"]))
            for slot, action, body in actions:
                key = f'klarbuch:{job["ticket_id"]}:{slot}'
                if len(key) > 200:
                    key = "klarbuch:" + hashlib.sha256(key.encode()).hexdigest()
                db.execute("INSERT INTO outbox (ticket_id,slot,job_id,action,body,action_key,expected,expected_status) "
                           "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (ticket_id,slot) DO NOTHING",
                           (job["ticket_id"], slot, job["id"], action, body, key, revision, status))

    def outbox(self, job):
        with self.connection() as db:
            return db.execute("SELECT * FROM outbox WHERE job_id=? "
                              "ORDER BY CASE WHEN slot='first-reply' THEN 0 ELSE 1 END, slot", (job["id"],)).fetchall()

    def write_state(self, job, row, state, now, *, increment=False):
        with self.connection(write=True) as db:
            self.guard(db, job, now)
            db.execute("UPDATE outbox SET state=?, attempts=attempts+? WHERE ticket_id=? AND slot=?",
                       (state, int(increment), row["ticket_id"], row["slot"]))

    def retry(self, job, now):
        count = job["attempts"] + 1
        with self.connection(write=True) as db:
            self.guard(db, job, now)
            db.execute("UPDATE jobs SET state='queued', attempts=?, due=? WHERE id=?",
                       (count, now + min(60, 2**count), job["id"]))
            self.release(db, job)
        return count

    @staticmethod
    def release(db, job):
        db.execute("DELETE FROM ticket_leases WHERE ticket_id=? AND token=?",
                   (job["ticket_id"], job["lease_token"]))

    def finish(self, job, state, now, decision=None):
        try:
            with self.connection(write=True) as db:
                self.guard(db, job, now)
                elapsed = max(0, round((now - job["accepted"]) * 1000))
                db.execute("UPDATE jobs SET state=?, elapsed_ms=?, decision=COALESCE(decision, ?) WHERE id=?",
                           (state, elapsed, json.dumps(asdict(decision)) if decision else None, job["id"]))
                self.release(db, job)
                return elapsed
        except LeaseLost:
            return None

    def sent_replies(self, company, limit=5):
        """Replies this agent sent to the same company, newest first (fix 7)."""
        if not company:
            return []
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT o.ticket_id, o.body FROM outbox o JOIN jobs j ON j.id = o.job_id "
                "WHERE j.company_id = ? AND o.state = 'sent' AND o.action = 'reply' "
                "ORDER BY j.seq DESC LIMIT ?", (company, limit))]

    def recent(self, limit=100):
        with self.connection() as db:
            return [
                {**dict(row), **json.loads(row["decision"] or "{}")}
                for row in db.execute("SELECT ticket_id, state, elapsed_ms, decision FROM jobs "
                                      "ORDER BY accepted DESC LIMIT ?", (limit,))
            ]

    def totals(self):
        with self.connection() as db:
            jobs = {row["state"]: row["n"] for row in db.execute(
                "SELECT state, COUNT(*) AS n FROM jobs GROUP BY state")}
            message = "CAST(event AS jsonb)->>'message_id'" if self.pool else "json_extract(event, '$.message_id')"
            jobs["new_tickets"] = db.execute("SELECT COUNT(DISTINCT ticket_id) AS n FROM jobs "
                f"WHERE {message} IS NULL").fetchone()["n"]
            jobs["oldest_pending_at"] = db.execute(
                "SELECT MIN(accepted) AS oldest FROM jobs WHERE state IN ('queued','processing')"
            ).fetchone()["oldest"]
            actions = {row["kind"]: row["n"] for row in db.execute(
                "SELECT CASE WHEN action='reply' THEN CASE WHEN body IN (?,?) "
                "THEN 'acknowledgment' ELSE 'substantive_reply' END ELSE action END AS kind, COUNT(*) AS n "
                "FROM outbox WHERE state='sent' GROUP BY kind", tuple(ACKNOWLEDGMENTS.values()))}
            return jobs, actions
