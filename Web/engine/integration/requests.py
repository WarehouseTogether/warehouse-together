"""Durable, atomic command replay shared by integration-facing APIs."""

import hashlib
import json
import re

from flask import g
from sqlalchemy.dialects.postgresql import insert

from Web.models import APIRequest


class RequestConflict(ValueError):
    """The same principal, operation and key were used for different work."""


def request_actor():
    actor = getattr(g, "audit_actor", {}) or {}
    if actor.get("user_id") is not None:
        return f"user:{actor['user_id']}"
    key = getattr(g, "api_key", None)
    if key is not None:
        return f"api-key:{key.id}"
    return actor.get("username") or f"api-key:{getattr(g, 'api_key_name', 'unknown')}"


def _fingerprint(payload):
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False,
    ).encode()).hexdigest()


def recorded_response(session, actor, operation, request_key, payload):
    """The response recorded for this same request, or None if it has not been completed.

    Lets a caller answer a repeat before checks that the first request has made fail.
    """
    entry = session.query(APIRequest).filter_by(actor=actor, operation=operation, request_key=request_key).first()
    if entry is None or entry.response is None:
        return None
    if entry.payload_hash != _fingerprint(payload):
        raise RequestConflict("Idempotency-Key was already used with a different payload for this operation")
    return entry.response


def record_request(session, actor, operation, request_key, payload, callback, status_code=201):
    """Return (original JSON, HTTP status, replayed), committing once.

    Callback must return JSON-compatible data and MUST NOT commit. Domain writes
    and the recorded response belong to the same transaction. Failed commands
    roll back their key, allowing a corrected retry. Successful keys have no
    automatic expiry: callers must keep a key for retries and use a fresh key
    for new work. PostgreSQL uniqueness serializes simultaneous identical keys.
    """
    if not isinstance(request_key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", request_key):
        raise ValueError("Idempotency-Key must contain 1–128 letters, digits, dots, colons, underscores or hyphens")
    if not operation or len(operation) > 160 or not actor or len(actor) > 255:
        raise ValueError("Invalid command identity")
    fingerprint = _fingerprint(payload)
    try:
        session.execute(insert(APIRequest).values(
            actor=actor, operation=operation, request_key=request_key,
            payload_hash=fingerprint, status_code=status_code,
        ).on_conflict_do_nothing(index_elements=["actor", "operation", "request_key"]))
        entry = session.query(APIRequest).filter_by(
            actor=actor, operation=operation, request_key=request_key,
        ).with_for_update().one()
        if entry.payload_hash != fingerprint:
            raise RequestConflict("Idempotency-Key was already used with a different payload for this operation")
        replayed = entry.response is not None
        if not replayed:
            entry.response = json.loads(json.dumps(callback(), default=str, allow_nan=False))
            session.flush()
        response, original_status = entry.response, entry.status_code
        session.commit()
        return response, original_status, replayed
    except Exception:
        session.rollback()
        raise


def stock_command(operation, payload, execute, schema=None):
    """Keyed commands commit their serialized result alongside stock. Keep legacy callers working."""
    from flask import request
    from Web.database import db

    key = request.headers.get("Idempotency-Key")
    if key is None:
        return execute(), False

    def apply():
        result = execute(auto_commit=False)
        return schema().dump(result) if schema else result

    result, _, replayed = record_request(db.session, request_actor(), operation, key, payload, apply, 200)
    return result, replayed
