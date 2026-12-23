"""Controlled outbound order-line quantity adjustments."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

from sqlalchemy import func

from Web.database import db
from Web.models import (
    Allocations,
    AllocationQueue,
    OrderlineQuantityAdjustments,
    Orderlines,
    OutboundShipmentLines,
    QueueStatus,
    TaskDetail,
    TaskHeader,
    WaveOrderlines,
)
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


from Web.models import ACTIVE_QUEUE_STATUSES as _ACTIVE_QUEUE_STATUSES  # noqa: E402
_TERMINAL_PICK_DETAIL_STATUSES = ("COMPLETE", "CANCELLED", "SHORT")


def _whole_nonnegative_quantity(value, field_name: str) -> int:
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{field_name} must be a whole number") from error
    if quantity != quantity.to_integral_value():
        raise ValueError(f"{field_name} must be a whole number")
    if quantity < 0:
        raise ValueError(f"{field_name} cannot be negative")
    return int(quantity)


def _append_queue_log(row: AllocationQueue, message: str) -> None:
    row.log = "\n".join(part for part in (row.log, message) if part)


def _reconcile_queue_rows(rows, allowed_quantity: int, *, reason: str) -> int:
    """Cap active queue demand at ``allowed_quantity`` and close the excess."""
    remaining = max(int(allowed_quantity), 0)
    retained = 0
    timestamp = datetime.now(timezone.utc).isoformat()
    for row in rows:
        requested = max(int(row.requested_quantity or 0), 0)
        keep = min(requested, remaining)
        if keep > 0:
            row.requested_quantity = keep
            retained += keep
            remaining -= keep
            continue
        row.status = QueueStatus.COMPLETED
        _append_queue_log(
            row,
            f"{timestamp} | Fulfilment target reduced: {reason}",
        )
    return retained


def _release_excess_allocations(session, rows, excess_quantity: int, protected_ids) -> int:
    """Release or shrink unworked allocations until ``excess_quantity`` is removed.

    The demand itself shrank, so nothing is queued again.
    """
    from Web.engine.inventory.service import release_allocations

    remaining = max(int(excess_quantity), 0)
    protected = {int(value) for value in protected_ids if value is not None}
    plan = []
    for allocation in rows:
        if remaining <= 0:
            break
        if int(allocation.id) in protected:
            continue
        quantity = min(max(int(allocation.quantity or 0), 0), remaining)
        if quantity:
            plan.append((allocation, quantity))
            remaining -= quantity
    release_allocations(session, plan, requeue=False)
    return sum(quantity for _, quantity in plan)


def _accept_assignment_short(session, orderline, assignment_id, target, reason, actor):
    """Reduce just this assignment and the customer target in one transaction."""
    from Web.engine.waves.demand import assignment_demand

    assignment = session.query(WaveOrderlines).filter_by(id=assignment_id).with_for_update(nowait=True).one()
    if assignment.orderline_id != orderline.id or assignment.settled_at is not None:
        raise ValueError("Accepted shortage must belong to an unfinished assignment on this order line")
    session.flush()
    demand = session.execute(assignment_demand(assignment_ids=[assignment_id])).mappings().one()
    reduction = int(orderline.fulfilment_quantity) - target
    if int(demand["remaining_quantity"]) < 0 or int(demand["unallocated_quantity"]) < 0:
        raise ValueError("Assignment quantities conflict with its stock or shipment history")
    if reduction > int(demand["unallocated_quantity"]):
        raise ValueError("Accepted shortage cannot include reserved, picked or shipped stock")
    queue_rows = session.query(AllocationQueue).filter(
        AllocationQueue.wave_assignment_id == assignment_id,
        AllocationQueue.status.in_(_ACTIVE_QUEUE_STATUSES),
    ).order_by(AllocationQueue.id).with_for_update(nowait=True).all()
    if any(row.status == QueueStatus.PROCESSING for row in queue_rows):
        raise ValueError("Allocation is processing; retry accepting this shortage")
    previous = int(orderline.fulfilment_quantity)
    assignment.quantity = int(assignment.quantity) - reduction
    assignment.version = int(assignment.version or 1) + 1
    orderline.fulfilment_quantity = target
    retained = _reconcile_queue_rows(queue_rows, int(demand["unallocated_quantity"]) - reduction, reason=reason)
    session.add(OrderlineQuantityAdjustments(
        orderline_id=orderline.id, wave_assignment_id=assignment.id, previous_fulfilment_quantity=previous,
        new_fulfilment_quantity=target, reason=reason, changed_by_user_id=actor,
    ))
    session.flush()
    return {
        "orderline_id": str(orderline.id), "wave_assignment_id": assignment_id,
        "previous_fulfilment_quantity": previous, "fulfilment_quantity": target,
        "released_allocation_quantity": 0, "retained_queue_quantity": retained,
    }


def adjust_fulfilment_quantity(
    orderline_id: str,
    new_quantity,
    *,
    reason: str,
    changed_by_user_id: Optional[int] = None,
    session=None,
    commit: bool = True,
    recompute: bool = True,
    wave_assignment_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Reduce an order line's operational target and reconcile open demand.

    This operation deliberately supports reductions only. Increasing demand is
    an order-amendment workflow and must create allocation demand through the
    normal queueing service. Zero is valid when a pick shortage is explicitly
    accepted; lifecycle signals distinguish that resolved shortage from an
    order that has never entered picking.
    """
    active_session = session or db.session
    normalized_reason = str(reason or "").strip()
    if not normalized_reason:
        raise ValueError("A reason is required to change fulfilment quantity")
    target = _whole_nonnegative_quantity(new_quantity, "new_quantity")
    try:
        orderline = (
            active_session.query(Orderlines)
            .filter(Orderlines.id == str(orderline_id))
            .with_for_update()
            .first()
        )
        if orderline is None:
            raise ValueError(f"Orderline {orderline_id} not found")

        previous = int(orderline.fulfilment_quantity or 0)
        if target == previous:
            return {
                "orderline_id": str(orderline.id),
                "previous_fulfilment_quantity": previous,
                "fulfilment_quantity": target,
                "released_allocation_quantity": 0,
                "retained_queue_quantity": 0,
            }
        if target > previous:
            raise ValueError(
                "This operation only accepts fulfilment reductions; use the order amendment workflow to increase demand"
            )

        if wave_assignment_id is not None:
            result = _accept_assignment_short(
                active_session, orderline, int(wave_assignment_id), target,
                normalized_reason, changed_by_user_id,
            )
            if recompute:
                from Web.engine.lifecycle import recompute_for_orderlines
                recompute_for_orderlines([orderline.id])
            if commit:
                active_session.commit()
            return result

        from Web.engine.waves.demand import assignment_demand
        assignment_rows = active_session.execute(assignment_demand(orderline_ids=[orderline.id])).mappings().all()
        shipped_total = int(active_session.query(func.coalesce(func.sum(OutboundShipmentLines.quantity), 0)).filter(
            OutboundShipmentLines.orderline_id == orderline.id, OutboundShipmentLines.status == "SHIPPED",
        ).scalar() or 0)
        committed_floor = shipped_total + sum(int(row["remaining_quantity"]) for row in assignment_rows)
        if target < committed_floor:
            raise ValueError("Defer or accept the affected wave quantity before reducing the order target")

        open_shipment_line = (
            active_session.query(OutboundShipmentLines.id)
            .filter(
                OutboundShipmentLines.orderline_id == orderline.id,
                OutboundShipmentLines.wave_assignment_id.is_(None),
                OutboundShipmentLines.status == "OPEN",
            )
            .first()
        )
        if open_shipment_line is not None:
            raise ValueError("Cannot reduce fulfilment quantity while an open shipment line exists")

        open_pick_detail = (
            active_session.query(TaskDetail.id)
            .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
            .filter(
                TaskDetail.orderline_id == orderline.id,
                TaskDetail.wave_assignment_id.is_(None),
                func.upper(TaskHeader.task_type).in_(("PICK", "MULTI_PICK")),
                func.upper(TaskDetail.status).notin_(_TERMINAL_PICK_DETAIL_STATUSES),
            )
            .first()
        )
        if open_pick_detail is not None:
            raise ValueError("Cannot reduce fulfilment quantity while pick work is still open")

        picked_quantity = int(
            active_session.query(func.coalesce(func.sum(TaskDetail.actual_quantity), 0))
            .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
            .filter(
                TaskDetail.orderline_id == orderline.id,
                func.upper(TaskHeader.task_type).in_(("PICK", "MULTI_PICK")),
                func.upper(TaskDetail.status).in_(("COMPLETE", "SHORT")),
            )
            .scalar()
            or 0
        )
        shipped_quantity = int(
            active_session.query(func.coalesce(func.sum(OutboundShipmentLines.quantity), 0))
            .filter(
                OutboundShipmentLines.orderline_id == orderline.id,
                OutboundShipmentLines.status == "SHIPPED",
            )
            .scalar()
            or 0
        )
        completed_floor = max(picked_quantity, shipped_quantity)
        if target < completed_floor:
            raise ValueError(
                f"Fulfilment quantity cannot be lower than the {completed_floor} already picked or shipped"
            )

        protected_allocation_ids = {
            row[0]
            for row in (
                active_session.query(TaskDetail.allocation_id)
                .filter(
                    TaskDetail.orderline_id == orderline.id,
                    TaskDetail.allocation_id.isnot(None),
                    TaskDetail.actual_quantity > 0,
                )
                .all()
            )
            if row[0] is not None
        }
        protected_allocation_ids.update(
            row[0]
            for row in (
                active_session.query(OutboundShipmentLines.allocation_id)
                .filter(OutboundShipmentLines.orderline_id == orderline.id)
                .all()
            )
            if row[0] is not None
        )

        # Allocation workers lock queue rows while creating allocations. Take
        # the same lock before reading allocations so the snapshot below
        # cannot miss a concurrently committed allocation.
        queue_rows = (
            active_session.query(AllocationQueue)
            .filter(
                AllocationQueue.orderline_id == orderline.id,
                AllocationQueue.wave_assignment_id.is_(None),
                AllocationQueue.status.in_(_ACTIVE_QUEUE_STATUSES),
            )
            .order_by(AllocationQueue.id.asc())
            .with_for_update()
            .all()
        )
        if any(row.status == QueueStatus.PROCESSING for row in queue_rows):
            raise ValueError("Cannot reduce fulfilment quantity while allocation is processing")

        active_allocations = (
            active_session.query(Allocations)
            .filter(
                Allocations.orderline_id == orderline.id,
                Allocations.wave_assignment_id.is_(None),
                Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
            )
            .order_by(Allocations.id.desc())
            .with_for_update()
            .all()
        )
        # Picked or packed stock belongs to the order: never released here.
        protected_allocation_ids |= {row.id for row in active_allocations if row.status == "COMMITTED"}
        allocated_quantity = sum(int(row.quantity or 0) for row in active_allocations)
        maximum_active_allocation = max(target - committed_floor, 0)
        excess_allocation = max(allocated_quantity - maximum_active_allocation, 0)
        released_allocation_quantity = _release_excess_allocations(
            active_session,
            active_allocations,
            excess_allocation,
            protected_allocation_ids,
        )
        if released_allocation_quantity < excess_allocation:
            raise ValueError(
                "The target conflicts with picked or shipment-linked allocations that cannot be released"
            )

        remaining_allocated = allocated_quantity - released_allocation_quantity
        allowed_queue_quantity = max(
            target - committed_floor - remaining_allocated,
            0,
        )
        retained_queue_quantity = _reconcile_queue_rows(
            queue_rows,
            allowed_queue_quantity,
            reason=normalized_reason,
        )

        orderline.fulfilment_quantity = target
        active_session.add(
            OrderlineQuantityAdjustments(
                orderline_id=orderline.id,
                previous_fulfilment_quantity=previous,
                new_fulfilment_quantity=target,
                reason=normalized_reason,
                changed_by_user_id=changed_by_user_id,
            )
        )
        active_session.flush()

        if recompute:
            from Web.engine.lifecycle import recompute_for_orderlines

            recompute_for_orderlines([orderline.id])
        if commit:
            active_session.commit()

        return {
            "orderline_id": str(orderline.id),
            "previous_fulfilment_quantity": previous,
            "fulfilment_quantity": target,
            "released_allocation_quantity": released_allocation_quantity,
            "retained_queue_quantity": retained_queue_quantity,
        }
    except Exception:
        if commit:
            active_session.rollback()
        raise
