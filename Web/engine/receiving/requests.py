"""Serialize retries of one receipt submission without blocking unrelated keys."""

import hashlib
import json

from sqlalchemy.dialects.postgresql import insert

from Web.models import ReceiptRequests


class ReceiptRequestConflict(ValueError):
    pass


def record_receipt_request(session, actor, request_key, payload, operation):
    """Commit a JSON result and its stock writes together; replay identical retries.

    The callback must flush, not commit. PostgreSQL's unique-key insertion waits
    for a concurrent submitter to commit or roll back before we inspect its row.
    """
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
    try:
        session.execute(
            insert(ReceiptRequests)
            .values(actor=actor, request_key=request_key, payload_hash=fingerprint)
            .on_conflict_do_nothing(index_elements=["actor", "request_key"])
        )
        entry = session.query(ReceiptRequests).filter_by(actor=actor, request_key=request_key).with_for_update().one()
        if entry.payload_hash != fingerprint:
            raise ReceiptRequestConflict("This request ID was already used with different receipt data.")
        if entry.response is None:
            entry.response = operation()
            session.flush()
        result = entry.response
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
