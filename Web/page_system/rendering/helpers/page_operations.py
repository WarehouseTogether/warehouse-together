from __future__ import annotations

"""Whitelisted service operations callable from configured page actions.

Page JSON must name an operation in ``PAGE_OPERATIONS``. Keeping this registry
explicit lets configurable pages reuse the same transactional domain services
used by the generic ``/api/move`` routes without exposing arbitrary Python
imports or adding one-off HTTP endpoints.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, Mapping, Optional
from uuid import uuid4

from Web.database import db
from Web.engine.inventory.service import (
    CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
    move_container,
    move_loose,
)
from Web.models import Containers, Inventory, Locations


PageOperation = Callable[[Mapping[str, Any], str], Dict[str, Any]]


def _required_text(params: Mapping[str, Any], name: str) -> str:
    value = params.get(name)
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _required_snapshot_text(params: Mapping[str, Any], name: str) -> str:
    """Require a snapshot field while allowing an intentionally empty value."""
    if name not in params:
        raise ValueError(f"{name} is required")
    return str(params.get(name) or "").strip()


def _required_int(params: Mapping[str, Any], name: str, *, minimum: Optional[int] = None) -> int:
    value = params.get(name)
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a whole number") from exc
    if not decimal_value.is_finite() or decimal_value != decimal_value.to_integral_value():
        raise ValueError(f"{name} must be a whole number")
    normalized = int(decimal_value)
    if minimum is not None and normalized < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return normalized


def _move_inventory_layer(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    inventory_id = _required_int(params, "inventory_id", minimum=1)
    expected_product_id = _required_text(params, "expected_product_id")
    expected_owner_id = _required_text(params, "expected_owner_id")
    expected_location_id = _required_text(params, "expected_location_id")
    expected_receipt_id = _required_snapshot_text(params, "expected_receipt_id")
    expected_lot_id = _required_snapshot_text(params, "expected_lot_id")
    expected_quantity = _required_int(params, "expected_quantity", minimum=0)
    expected_available_quantity = _required_int(
        params,
        "expected_available_quantity",
        minimum=0,
    )
    quantity_to_move = _required_int(params, "quantity_to_move", minimum=1)
    to_location_id = _required_text(params, "to_location_id")

    # Read the submitted snapshot without taking locks here.  The movement
    # service owns the deterministic Locations -> Inventory lock order and
    # revalidates this identity under lock; pre-locking rows in the page
    # adapter would invert that order for concurrent generic moves.
    source = (
        db.session.query(Inventory)
        .filter(Inventory.id == inventory_id)
        .first()
    )
    if source is None:
        raise ValueError("The selected stock layer no longer exists")
    if source.container_id is not None:
        raise ValueError("Selected stock is containerized; use Put Away Container")
    source_location_id = str(source.location_id)
    current_identity = (
        str(source.product_id or ""),
        str(source.owner_id or ""),
        source_location_id,
        str(source.receipt_id or ""),
        str(source.lot_id or ""),
    )
    expected_identity = (
        expected_product_id,
        expected_owner_id,
        expected_location_id,
        expected_receipt_id,
        expected_lot_id,
    )
    if current_identity != expected_identity:
        raise ValueError("The selected stock identity changed after the page was loaded; refresh and try again")

    source_location = (
        db.session.query(Locations)
        .filter(Locations.id == source_location_id)
        .first()
    )
    if source_location is None or str(source_location.location_type_id) != "RECV":
        raise ValueError("Loose putaway can only move stock from a receiving location")
    if source_location_id == to_location_id:
        raise ValueError("Destination location must be different from the current location")

    result = move_loose(
        from_location_id=source_location_id,
        product_id=str(source.product_id),
        owner_id=str(source.owner_id),
        from_container=None,
        to_container=None,
        to_location_id=to_location_id,
        quantity_to_move=quantity_to_move,
        inventory_id=inventory_id,
        expected_quantity=expected_quantity,
        expected_available_quantity=expected_available_quantity,
        expected_receipt_id=expected_receipt_id,
        expected_lot_id=expected_lot_id,
        change_source=change_source,
    )
    return {
        **result,
        "source_inventory_id": inventory_id,
        "source_location_id": source_location_id,
        "destination_location_id": to_location_id,
    }


def _move_container(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    container_id = _required_text(params, "container_id")
    source_location_id = _required_text(params, "expected_source_location_id")
    inventory_ids = _required_text(params, "expected_inventory_ids")
    total_quantity = _required_int(params, "expected_total_quantity", minimum=0)
    to_location_id = _required_text(params, "to_location_id")
    allocation_policy = _required_text(params, "allocation_policy")
    if allocation_policy != CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED:
        raise ValueError("Container putaway requires the strict allocation policy")

    selected_container = (
        db.session.query(Containers)
        .filter(Containers.id == container_id)
        .first()
    )
    if selected_container is None:
        raise ValueError("The selected container no longer exists")
    if selected_container.parent_container_id is not None:
        raise ValueError("Select the root container/LPN for putaway")

    source_location = (
        db.session.query(Locations)
        .filter(Locations.id == source_location_id)
        .first()
    )
    if source_location is None or str(source_location.location_type_id) != "RECV":
        raise ValueError("Container putaway can only move stock from a receiving location")

    if source_location_id == to_location_id:
        raise ValueError("Destination location must be different from the current location")

    result = move_container(
        container_id=container_id,
        to_location_id=to_location_id,
        allocation_policy=allocation_policy,
        change_source=change_source,
        expected_source_location_id=source_location_id,
        expected_inventory_ids=inventory_ids,
        expected_total_quantity=total_quantity,
    )
    return {
        **result,
        "source_location_id": source_location_id,
        "destination_location_id": to_location_id,
    }


def _receive_purchase_order(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.receiving.purchase_order import receive_purchase_order

    return receive_purchase_order(
        _required_text(params, "purchase_order_id"),
        _required_text(params, "location_id"),
        change_source=change_source,
    )


def _required_datetime(params: Mapping[str, Any], name: str) -> datetime:
    try:
        raw = _required_text(params, name)
        value = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO-8601 date-time") from exc
    if value.tzinfo is None:
        raise ValueError(f"{name} must include a time zone")
    return value


def _reschedule_inbound_shipment(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Move a booking to another receiving slot or time (timeline move_action)."""
    from Web.engine.receiving.scheduling import validate_booking
    from Web.models import InboundShipments

    shipment_id = _required_text(params, "id")
    start_at = _required_datetime(params, "start_at")
    end_at = _required_datetime(params, "end_at")
    slot_id = str(params.get("lane_id") or "").strip() or None
    shipment = (
        db.session.query(InboundShipments)
        .filter(InboundShipments.id == shipment_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if shipment is None:
        raise ValueError("Shipment not found")
    validate_booking(
        receiving_slot_id=slot_id,
        planned_start_at=start_at,
        planned_end_at=end_at,
        status=shipment.status,
        shipment_id=shipment.id,
    )
    shipment.receiving_slot_id = slot_id
    shipment.planned_start_at = start_at
    shipment.planned_end_at = end_at
    db.session.commit()
    return {"id": shipment.id, "receiving_slot_id": slot_id}


PAGE_OPERATIONS: Dict[str, PageOperation] = {
    "receiving.reschedule_inbound_shipment": _reschedule_inbound_shipment,
    "receiving.receive_purchase_order": _receive_purchase_order,
    "inventory.move_container": _move_container,
    "inventory.move_loose_layer": _move_inventory_layer,
}


def recorded(operation: PageOperation) -> PageOperation:
    """Mark an operation that leaves the commit to its caller.

    Its request and result are then recorded in the same transaction as its
    changes, so a repeat of the request, such as after a lost connection, gets
    the first result instead of doing the work twice. Operations that commit
    for themselves cannot be recorded.
    """
    operation.recorded = True  # type: ignore[attr-defined]
    return operation


def find_page_operation(operation_name: Any) -> PageOperation:
    normalized_name = str(operation_name or "").strip()
    operation = PAGE_OPERATIONS.get(normalized_name)
    if operation is None:
        from Web.page_system.admin_operations import admin_operations

        operation = admin_operations().get(normalized_name)
    if operation is None:
        raise ValueError(f"Unsupported page operation '{normalized_name or 'unknown'}'")
    return operation


def _actor() -> str:
    """Who a recorded request belongs to. One user's key can never fetch another user's result."""
    from flask_login import current_user

    from Web.engine.integration.requests import request_actor

    user_id = getattr(current_user, "id", None)
    return f"user:{user_id}" if user_id is not None else request_actor()


def _request_operation(page_name: str, button_id: str) -> str:
    return f"PAGE:{page_name}:{button_id}"[:160]


def repeated_page_operation(
    operation_name: Any, *, page_name: str, button_id: str, request_key: Optional[str], payload: Any
) -> Optional[Dict[str, Any]]:
    """The first result, when this request repeats one that has already finished."""
    if not request_key or not getattr(find_page_operation(operation_name), "recorded", False):
        return None
    from Web.engine.integration.requests import recorded_response

    return recorded_response(db.session, _actor(), _request_operation(page_name, button_id), request_key, payload)


def execute_page_operation(
    operation_name: Any,
    params: Mapping[str, Any],
    *,
    page_name: str,
    button_id: str,
    request_key: Optional[str] = None,
    payload: Any = None,
) -> Dict[str, Any]:
    """Run a registered operation.

    ``request_key`` is the browser's Idempotency-Key and ``payload`` what it
    sent. They only matter to operations marked ``recorded``.
    """
    operation = find_page_operation(operation_name)
    change_source = f"page.{page_name}.{button_id}"[:100]
    if not getattr(operation, "recorded", False):
        return operation(params, change_source)

    from Web.engine.integration.requests import record_request

    result, _status, _replayed = record_request(
        db.session,
        _actor(),
        _request_operation(page_name, button_id),
        request_key or uuid4().hex,
        dict(params) if payload is None else payload,
        lambda: operation(params, change_source),
        status_code=200,
    )
    return result
