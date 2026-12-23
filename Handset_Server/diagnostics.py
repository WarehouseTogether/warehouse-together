"""Bounded, credential-free handset traces, independent of warehouse transactions.

Only the handset service writes this journal. SQLite lives on the persistent
runtime volume. Recording never waits for disk.
"""
import contextvars
import hashlib
from functools import wraps
import json
import logging
import os
from pathlib import Path
import queue
import re
import sqlite3
import threading
import time
import traceback
from uuid import uuid4

from Web.logging_config import redact_handset_credentials

active_client = contextvars.ContextVar("handset_diagnostic_client", default=None)
_SENSITIVE = re.compile(r"password|secret|token|authorization|cookie|api.?key|x-handset-support", re.I)
_TEXT_SECRET = re.compile(
    r"((?:password|secret|[\w-]*token|authorization|cookie|api[_-]?key|x-handset-support)[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,}&]+)", re.I
)


def sanitize(value, secrets=(), depth=0, _budget=None):
    budget = _budget if _budget is not None else [48000, 1000]
    budget[1] -= 1
    if depth > 7 or budget[0] <= 0 or budget[1] <= 0:
        return "[truncated]"
    if isinstance(value, dict):
        return {str(k)[:200]: "[REDACTED]" if _SENSITIVE.search(str(k)) else sanitize(v, secrets, depth + 1, budget)
                for k, v in list(value.items())[:100]}
    if isinstance(value, (list, tuple)):
        return [sanitize(v, secrets, depth + 1, budget) for v in value[:100]]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(str(secret), "[REDACTED]")
        value = redact_handset_credentials(value)
        value = re.sub(r"\b(Bearer|Basic)\s+[\w.~+/=\-]+", r"\1 [REDACTED]", value, flags=re.I)
        masked = _TEXT_SECRET.sub(r"\1[REDACTED]", value)
        limit = min(16000, budget[0])
        result = masked[:limit]
        if len(masked) > limit:
            result += '\n[truncated]'
        budget[0] -= len(result)
        return result
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return sanitize(str(value), secrets, depth + 1, budget)


def credential_hash(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def journal_path():
    if os.getenv("WT_HANDSET_TRACE_JOURNAL"):
        return Path(os.environ["WT_HANDSET_TRACE_JOURNAL"])
    if os.getenv("WT_MAINTENANCE_FILE"):
        return Path(os.environ["WT_MAINTENANCE_FILE"]).parent / "handset-traces.sqlite3"
    return Path(__file__).resolve().parents[1] / "output" / "handset-traces.sqlite3"


class TraceStore:
    def __init__(self, path=None, *, max_events=None, retention_days=None):
        self.path = Path(path or journal_path())
        self.max_events = max_events or int(os.getenv("WT_HANDSET_TRACE_MAX_EVENTS", "100000"))
        self.retention_days = retention_days or int(os.getenv("WT_HANDSET_TRACE_DAYS", "14"))
        self.pending = queue.Queue(maxsize=2000)
        self.dropped = 0
        self.error = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(descriptor)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, updated REAL, document TEXT);
                CREATE INDEX IF NOT EXISTS sessions_updated ON sessions(updated);
                CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, session_id TEXT, seq INTEGER, document TEXT);
                CREATE UNIQUE INDEX IF NOT EXISTS events_session ON events(session_id, seq);
                CREATE TABLE IF NOT EXISTS revoked (hash TEXT PRIMARY KEY);
            """)
            for sid, raw in db.execute("SELECT id, document FROM sessions").fetchall():
                data = json.loads(raw)
                if data.get("status") not in {"ended", "expired", "interrupted"}:
                    data.update(status="interrupted", connected=False, current_request=None,
                                recovery_error="Handset service restarted; unfinished work may need review.")
                    db.execute("UPDATE sessions SET document=? WHERE id=?", (json.dumps(data), sid))
        os.chmod(self.path, 0o600)
        self.worker = threading.Thread(target=self._write, name="handset-trace-writer", daemon=True)
        self.worker.start()

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def enqueue(self, snapshot, event):
        if len(json.dumps(event)) > 64000:
            event = {**event, 'data': {'truncated': True, 'message': 'Diagnostic data exceeded the recording limit.'}}
        try:
            self.pending.put_nowait((snapshot, event))
        except queue.Full:
            self.dropped += 1

    def _write(self):
        count = 0
        while True:
            item = self.pending.get()
            try:
                if item is None:
                    return
                snapshot, event = item
                with self.connect() as db:
                    db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)",
                               (snapshot["id"], snapshot["updated_at"], json.dumps(snapshot)))
                    db.execute("INSERT OR IGNORE INTO events(session_id, seq, document) VALUES (?, ?, ?)",
                               (snapshot["id"], event["seq"], json.dumps(event)))
                    count += 1
                    if count % 100 == 1:
                        cutoff = time.time() - self.retention_days * 86400
                        db.execute("DELETE FROM events WHERE session_id IN (SELECT id FROM sessions WHERE updated < ?)", (cutoff,))
                        db.execute("DELETE FROM sessions WHERE updated < ?", (cutoff,))
                        db.execute("DELETE FROM events WHERE id < COALESCE((SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?), 0)",
                                   (self.max_events - 1,))
                self.error = None
            except Exception as exc:
                self.error = type(exc).__name__
                self.dropped += 1
            finally:
                self.pending.task_done()

    def flush(self):
        self.pending.join()

    def close(self):
        self.pending.put(None)
        self.worker.join(timeout=10)

    def list_sessions(self, search="", limit=100):
        with self.connect() as db:
            rows = db.execute("SELECT document FROM sessions ORDER BY updated DESC LIMIT 1000").fetchall()
        values = [json.loads(row[0]) for row in rows]
        return [row for row in values if search.lower() in
                f"{row.get('username', '')} {row.get('user_id', '')} {row.get('title', '')} {row['id']}".lower()][:limit]

    def detail(self, sid, before=None, limit=250):
        with self.connect() as db:
            row = db.execute("SELECT document FROM sessions WHERE id=?", (sid,)).fetchone()
            if not row:
                return None
            events = db.execute("SELECT document FROM events WHERE session_id=? AND seq < ? ORDER BY seq DESC LIMIT ?",
                                (sid, before or 9223372036854775807, limit + 1)).fetchall()
        return {"session": json.loads(row[0]), "events": [json.loads(r[0]) for r in reversed(events[:limit])],
                "has_older": len(events) > limit}

    def revoke(self, token):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO revoked VALUES (?)", (credential_hash(token),))

    def is_revoked(self, token):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM revoked WHERE hash=?", (credential_hash(token),)).fetchone() is not None


class SessionTrace:
    def __init__(self, client, store):
        self.client = client
        self.store = store
        self.id = uuid4().hex
        self.seq = 0
        self.created = time.time()
        self.updated = self.created
        self.status = "active"
        self.connected = True
        self.run_id = None
        self.process = None
        self.debug_until = 0
        self.recovery_error = None
        self.unknown_operations = {}
        self.last_action_id = None
        self.last_command = None

    def snapshot(self):
        client = self.client
        user = client.user or {}
        return sanitize({"id": self.id, "user_id": user.get("id"), "username": user.get("username") or user.get("email"),
                         "created_at": self.created, "updated_at": self.updated, "seq": self.seq,
                         "status": self.status, "connected": self.connected, "title": client.current_title,
                         "current_request": client.pending_request, "run_id": self.run_id, "process": self.process,
                         "debug_until": self.debug_until, "recovery_error": self.recovery_error,
                         "unknown_operations": list(self.unknown_operations.values()),
                         "last_command": self.last_command,
                         "recording_dropped": self.store.dropped, "recording_error": self.store.error},
                        (client.handset_token,))

    def record(self, kind, data=None, level="info"):
        self.seq += 1
        self.updated = time.time()
        event = sanitize({"seq": self.seq, "at": self.updated, "kind": kind, "level": level,
                          "run_id": self.run_id, "action_id": self.last_action_id, "data": data or {}},
                         (self.client.handset_token,))
        self.store.enqueue(self.snapshot(), event)


def record(kind, data=None, level="info"):
    client = active_client.get()
    if client is not None:
        client.record(kind, data, level)


class SessionLogHandler(logging.Handler):
    """Attach code logs without capturing arbitrary locals or other operators."""
    def emit(self, entry):
        try:
            self._emit(entry)
        except Exception:
            # A broken diagnostic message must never interrupt stock handling.
            client = active_client.get()
            if client is not None and client.trace:
                client.trace.store.dropped += 1

    def _emit(self, entry):
        client = active_client.get()
        trace = getattr(client, "trace", None)
        if trace is None or (entry.levelno < logging.INFO and trace.debug_until < time.time()):
            return
        data = {"message": entry.getMessage(), "logger": entry.name, "file": entry.pathname,
                "line": entry.lineno, "function": entry.funcName}
        if entry.exc_info:
            data["stack"] = "".join(traceback.format_exception(*entry.exc_info))
        standard = logging.makeLogRecord({}).__dict__
        data['context'] = {key: value for key, value in entry.__dict__.items()
                           if key not in standard and key not in {'message', 'asctime', 'exc_text'}}
        trace.record("code_log", data, entry.levelname.lower())


def install_logging():
    handler = SessionLogHandler()
    # Service loggers do not propagate; ordinary process loggers use the root.
    for logger in (logging.getLogger(), logging.getLogger("handset")):
        if not any(isinstance(h, SessionLogHandler) for h in logger.handlers):
            logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)


def trace_process(function):
    @wraps(function)
    async def wrapped(client, user, data, identifier, **kwargs):
        trace = getattr(client, "trace", None)
        if trace is None:
            return await function(client, user, data, identifier, **kwargs)
        parent_run, parent_process = trace.run_id, trace.process
        process = data.get("process") or data
        relative = process.get("script_location") or ""
        root = Path(__file__).parent / "Handset" / "Processes"
        path = (root / relative).resolve()
        version = None
        if root.resolve() in path.parents and path.is_file():
            version = hashlib.sha256(path.read_bytes()).hexdigest()
        trace.run_id = uuid4().hex
        trace.process = {"name": identifier, "script": relative, "code_version": version,
                         "settings_version": hashlib.sha256(json.dumps(data.get("settings"), sort_keys=True, default=str).encode()).hexdigest()}
        trace.record("process_started", {**trace.process, "parent_run_id": parent_run})
        try:
            result = await function(client, user, data, identifier, **kwargs)
            trace.record("process_finished", {"result": result})
            return result
        except BaseException as exc:
            trace.record("process_stopped", {"reason": type(exc).__name__})
            raise
        finally:
            trace.run_id, trace.process = parent_run, parent_process
    return wrapped
