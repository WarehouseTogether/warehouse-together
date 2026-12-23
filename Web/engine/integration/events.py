"""Application-recorded integration events.

Most warehouse events are written by the ``engine.record_warehouse_event``
database trigger. Some outcomes, such as a pick allocation changing its
source stock, have no audited table to hang a trigger on, so the engine
records them here. Rows use the same shape and transaction ordering as the
trigger: ``<resource>.<operation>`` type, ``txid_current()`` transaction id
and a ``{"operation", "data"}`` payload. They are written in the caller's
transaction, so they only become visible when the business change commits.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy import func

from Web.models import Owners, WarehouseEvent


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def record_warehouse_event(
    session,
    *,
    resource: str,
    resource_id: Any,
    operation: str,
    data: Dict[str, Any],
    owner_id: Optional[str] = None,
    client_id: Optional[str] = None,
) -> WarehouseEvent:
    """Add one integration event to the current transaction (flush, no commit)."""
    if owner_id is not None and client_id is None:
        client_id = session.query(Owners.client_id).filter(Owners.id == owner_id).scalar()
    event = WarehouseEvent(
        transaction_id=func.txid_current(),
        event_type=f"{resource}.{operation}",
        resource=resource,
        resource_id=str(resource_id),
        client_id=client_id,
        owner_id=owner_id,
        payload={"operation": operation, "data": _json_value(data)},
    )
    session.add(event)
    return event
