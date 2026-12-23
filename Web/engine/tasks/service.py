from datetime import datetime, timezone
from decimal import Decimal
from time import monotonic
from typing import Any, List, Optional, Dict, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from sqlalchemy.exc import DBAPIError

from Web.database import db
from Web.models import (
    TaskHeader,
    TaskDetail,
    Inventory,
    Locations,
    Allocations,
    AllocationQueue,
    Orderlines,
    AreaZones,
    Waves,
    WaveOrderlines,
)
from Web.engine.inventory.service import (
    commit_allocation,
    move_loose as engine_move_loose,
    move_allocated as engine_move_allocated,
    merge_inventory_records as engine_merge_inventory_records,
)
from Web.engine.inventory.locking import LockContentionError
from Web.engine.lifecycle import recompute_for_tasks as _lifecycle_recompute_for_tasks
from Web.engine.waves.demand import lock_line_commitments


def _safe_recompute_for_tasks(header_ids):
    """Best-effort wrapper around the lifecycle recompute.

    Picking, packing and shipping must not fail because the derived status
    label could not be refreshed - the user-facing operation has already
    succeeded by the time we reach this hook. Lifecycle drift will be cleaned
    up on the next event or by the admin "recompute all" action.
    """
    try:
        # A savepoint, so a database error here can't abort the caller's transaction.
        with db.session.begin_nested():
            _lifecycle_recompute_for_tasks(header_ids)
    except Exception:  # pragma: no cover - defensive only
        try:
            from logging import getLogger

            getLogger(__name__).warning(
                "Lifecycle recompute after task changes failed (non-fatal)",
                exc_info=True,
            )
        except Exception:
            pass


# Keep the original public alias so call sites read cleanly.
recompute_for_tasks = _safe_recompute_for_tasks


class TaskChangedError(ValueError):
    """The task changed under the picker, e.g. stock adjusted away: refresh, don't retry."""


TERMINAL_TASK_HEADER_STATUSES = {"COMPLETE", "CANCELLED"}
TERMINAL_TASK_DETAIL_STATUSES = {"COMPLETE", "CANCELLED", "SHORT"}
MOVE_TASK_TYPES = {"PICK", "REPLENISHMENT", "MOVE"}
COUNT_CHECK_TASK_SUBTYPE = "COUNT_CHECK"
COMMITTING_COUNT_TASK_SUBTYPE = "COUNT"
# Legacy open LOCATION_SCAN tasks remain valid committing counts until completed.
LEGACY_COMMITTING_COUNT_TASK_SUBTYPES = {"LOCATION_SCAN", "CYCLE_COUNT"}
COMMITTING_COUNT_TASK_SUBTYPES = {
    COMMITTING_COUNT_TASK_SUBTYPE,
    *LEGACY_COMMITTING_COUNT_TASK_SUBTYPES,
}
AUTO_COUNT_TASK_SUBTYPE = COMMITTING_COUNT_TASK_SUBTYPE
INLINE_SHORT_REALLOCATION_TIMEOUT_MS = 2000


def lock_pick_commitments(session, detail_ids):
    """Lock only the order lines being picked before their detail/stock rows."""
    line_ids = [line_id for (line_id,) in session.query(TaskDetail.orderline_id).join(TaskHeader).filter(
        TaskDetail.id.in_(detail_ids), TaskHeader.task_type == "PICK",
        TaskDetail.orderline_id.isnot(None),
    ).distinct().all()]
    lock_line_commitments(session, line_ids)


def assert_task_wave_released(session, header):
    """Keep wave picking behind its release boundary, including direct calls."""
    if str(getattr(header, "task_type", "") or "").strip().upper() != "PICK":
        return
    wave_id = getattr(header, "wave_id", None)
    if wave_id is None:
        owned_detail = session.query(TaskDetail.id).filter(
            TaskDetail.task_header_id == header.id, TaskDetail.wave_assignment_id.isnot(None),
        ).first()
        if owned_detail:
            raise ValueError("Assignment-owned picking requires its owning wave on the task")
        return
    wave = session.query(Waves).filter(Waves.id == wave_id).first()
    if wave is None:
        raise ValueError("The task's wave no longer exists")
    if wave.cancelled_at is not None:
        raise ValueError("Cannot execute picking for a cancelled wave")
    if wave.released_at is not None and _normalized_status(header.status) == "PLANNED":
        from Web.engine.orders.holds import held_only_task_ids

        if header.id in held_only_task_ids(session, wave_ids=[wave_id]):
            raise ValueError("Picking is paused: the order is on hold")
    if wave.released_at is None or _normalized_status(header.status) == "PLANNED":
        raise ValueError("Wave must be released before its picking tasks can be claimed or completed")
    invalid_detail = (
        session.query(TaskDetail.id)
        .outerjoin(WaveOrderlines, WaveOrderlines.id == TaskDetail.wave_assignment_id)
        .filter(TaskDetail.task_header_id == header.id)
        .filter(or_(WaveOrderlines.id.is_(None), WaveOrderlines.wave_id != wave_id,
                    WaveOrderlines.orderline_id != TaskDetail.orderline_id))
        .first()
    )
    if invalid_detail:
        raise ValueError("Pick task details must belong to the task's wave and order line")


class InlineShortReallocationTimedOut(RuntimeError):
    """The best-effort inline allocation exceeded its handset time budget."""


def _remaining_inline_reallocation_timeout_ms(deadline: Optional[float]) -> int:
    if deadline is None:
        return INLINE_SHORT_REALLOCATION_TIMEOUT_MS
    remaining_ms = int((deadline - monotonic()) * 1000)
    if remaining_ms < 100:
        raise InlineShortReallocationTimedOut()
    return min(remaining_ms, INLINE_SHORT_REALLOCATION_TIMEOUT_MS)


def _utc_now() -> datetime:
    """Return an aware UTC timestamp for task lifecycle facts.

    Task timestamps are stored in ``TIMESTAMP WITH TIME ZONE`` columns.  Keep
    all transition paths on one clock so completion times remain comparable
    across deployments (and do not drift by the local DST offset).
    """
    return datetime.now(timezone.utc)


def _get_allocation_source(session: Session, detail: TaskDetail):
    alloc = (
        session.query(Allocations)
        .filter(Allocations.id == int(detail.allocation_id))
        .first()
    )
    if not alloc:
        raise ValueError("Allocation not found for this task detail")
    if (alloc.orderline_id != detail.orderline_id
            or alloc.wave_assignment_id != detail.wave_assignment_id):
        raise ValueError("Task allocation ownership changed; refresh the task")

    src = (
        session.query(Inventory)
        .filter(Inventory.id == int(alloc.inventory_id))
        .first()
    )
    if not src:
        raise ValueError("Allocated inventory row not found for this task detail")

    return alloc, src


def _to_decimal(value) -> Decimal:
    return Decimal(str(value or 0))


def _whole_number_quantity(value, field_name: str) -> Decimal:
    quantity = _to_decimal(value)
    if quantity != quantity.to_integral_value():
        raise ValueError(f"{field_name} must be a whole number")
    return quantity


def _normalized_status(value) -> str:
    return str(value or "").strip().upper().replace(" ", "_")


def _is_retryable_inline_reallocation_error(error: DBAPIError) -> bool:
    """Return whether an allocation database error should fall back to the queue."""
    original = getattr(error, "orig", None)
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    )
    # 57014: query cancelled/statement timeout; 55P03: lock not available.
    return str(sqlstate or "") in {"57014", "55P03"}


def _append_header_note(header: TaskHeader, note: str) -> None:
    note_text = str(note or "").strip()
    if not note_text:
        return

    existing_notes = str(header.notes or "").strip()
    if existing_notes:
        header.notes = f"{existing_notes}\n{note_text}"
    else:
        header.notes = note_text


def _release_active_allocations(session: Session, allocation_ids) -> None:
    normalized_ids = [
        int(allocation_id)
        for allocation_id in dict.fromkeys(allocation_ids or [])
        if allocation_id is not None
    ]
    if not normalized_ids:
        return

    from Web.engine.inventory.service import release_allocations

    # Callers queue any shortage themselves (or hold it), so no requeue here.
    remaining = (
        session.query(Allocations)
        .filter(Allocations.id.in_(normalized_ids), Allocations.status == "ALLOCATED")
        .order_by(Allocations.id)
        .with_for_update()
        .all()
    )
    release_allocations(session, [(allocation, None) for allocation in remaining], requeue=False)


def _resolve_short_pick_count_location(session: Session, detail: TaskDetail) -> Optional[str]:
    location_id = getattr(detail, "from_location_id", None)
    if location_id:
        return location_id

    if detail.allocation_id:
        _, src = _get_allocation_source(session, detail)
        detail.from_location_id = src.location_id
        if getattr(detail, "from_container_id", None) is None:
            detail.from_container_id = src.container_id
        return src.location_id

    return None


def _normalized_task_subtype(value: Any) -> Optional[str]:
    text = str(value or "").strip().upper().replace(" ", "_")
    return text or None


def is_committing_count_subtype(task_subtype: Any) -> bool:
    """Return True when a COUNT task posts inventory variances."""
    normalized = _normalized_task_subtype(task_subtype)
    if normalized == COUNT_CHECK_TASK_SUBTYPE:
        return False
    if normalized is None:
        return True
    return normalized in COMMITTING_COUNT_TASK_SUBTYPES


def ensure_committing_location_count_task(
    session: Session,
    *,
    location_id: str,
    note: str,
    reference: Optional[str] = None,
    priority: Optional[int] = None,
) -> Dict[str, Optional[int]]:
    """Create or reuse one open committing COUNT task for a location.

    Open ``COUNT_CHECK`` tasks are ignored so a failed check can raise a
    separate blind recount without colliding with itself.
    """
    normalized_location_id = str(location_id or "").strip()
    if not normalized_location_id:
        raise ValueError("location_id is required to create a count task")

    existing_header = (
        session.query(TaskHeader)
        .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
        .filter(
            TaskHeader.task_type == "COUNT",
            TaskHeader.status.notin_(list(TERMINAL_TASK_HEADER_STATUSES)),
            or_(
                TaskHeader.task_subtype.in_(sorted(COMMITTING_COUNT_TASK_SUBTYPES)),
                TaskHeader.task_subtype.is_(None),
            ),
            or_(
                TaskDetail.from_location_id == normalized_location_id,
                TaskDetail.to_location_id == normalized_location_id,
            ),
        )
        .order_by(TaskHeader.priority.asc(), TaskHeader.creation_date.asc(), TaskHeader.id.asc())
        .first()
    )

    if existing_header is not None:
        _append_header_note(existing_header, note)
        return {
            "count_task_header_id": int(existing_header.id),
            "count_task_created": False,
        }

    count_header = TaskHeader(
        task_type="COUNT",
        task_subtype=COMMITTING_COUNT_TASK_SUBTYPE,
        reference=reference or f"COUNT {normalized_location_id}",
        status="RELEASED",
        priority=int(priority) if priority is not None else 50,
    )
    _append_header_note(count_header, note)
    session.add(count_header)
    session.flush()

    session.add(
        TaskDetail(
            task_header_id=count_header.id,
            sequence=1,
            status="RELEASED",
            from_location_id=normalized_location_id,
        )
    )
    session.flush()

    return {
        "count_task_header_id": int(count_header.id),
        "count_task_created": True,
    }


def _ensure_location_count_task(
    session: Session,
    *,
    location_id: str,
    source_header: TaskHeader,
    source_detail: TaskDetail,
) -> Dict[str, Optional[int]]:
    note = (
        f"[{_utc_now().isoformat()}] Auto-raised from short pick "
        f"task_header={source_header.id} task_detail={source_detail.id}"
    )
    return ensure_committing_location_count_task(
        session,
        location_id=location_id,
        note=note,
        reference=f"SHORT PICK COUNT {str(location_id or '').strip()}",
        priority=source_header.priority or 50,
    )


def _source_attributes_key(attributes: Optional[Dict[str, Any]]) -> Tuple[Tuple[str, Any], ...]:
    if not isinstance(attributes, dict):
        return ()
    return tuple(sorted((str(key), value) for key, value in attributes.items()))


def _get_detail_source_snapshot(session: Session, detail: TaskDetail) -> Dict[str, Any]:
    if not detail.allocation_id:
        raise ValueError("Batch completion currently requires allocation-backed task details")

    alloc, source = _get_allocation_source(session, detail)
    return {"allocation": alloc, **_inventory_source_snapshot(source)}


def _inventory_source_snapshot(source: Inventory) -> Dict[str, Any]:
    lot = getattr(source, "lot", None)
    lot_attributes = getattr(lot, "attributes", None) if lot is not None else None
    attributes = dict(lot_attributes) if isinstance(lot_attributes, dict) else {}

    return {
        "inventory": source,
        "inventory_id": int(source.id),
        "location_id": source.location_id,
        "container_id": source.container_id,
        "owner_id": source.owner_id,
        "lot_id": source.lot_id,
        "lot_code": getattr(lot, "lot_code", None) if lot is not None else None,
        "expiry_date": source.expiry_date,
        "attributes": attributes,
        "condition_code": getattr(source, "condition_code", "GOOD"),
    }


def _remaining_detail_qty(detail: TaskDetail) -> Decimal:
    return _to_decimal(detail.planned_quantity) - _to_decimal(detail.actual_quantity)


def _batch_group_key(
    detail: TaskDetail,
    source: Dict[str, Any],
    destination_location_id: str,
    destination_container_id: Optional[str],
) -> Tuple[Any, ...]:
    return (
        detail.product_id,
        source["location_id"],
        source["container_id"],
        source["owner_id"],
        source["lot_id"],
        source["lot_code"],
        source["expiry_date"],
        source.get("condition_code", "GOOD"),
        _source_attributes_key(source.get("attributes")),
        destination_location_id,
        destination_container_id,
    )


def _requeue_short_pick_quantity(
    session: Session,
    *,
    detail: TaskDetail,
    header: TaskHeader,
    short_qty: Decimal,
    allocation_template_id: Optional[int] = None,
) -> None:
    if short_qty <= 0 or not detail.orderline_id:
        return
    from Web.engine.allocation.requests import requeue_orderline_shortage

    allocation_id = getattr(detail, "allocation_id", None)
    allocation = session.get(Allocations, int(allocation_id)) if allocation_id else None
    requeue_orderline_shortage(
        session,
        orderline_id=detail.orderline_id,
        wave_assignment_id=getattr(detail, "wave_assignment_id", None),
        product_id=detail.product_id,
        priority=header.priority or 50,
        allocation_template_id=allocation_template_id,
        source_queue_id=getattr(allocation, "allocation_queue_id", None),
        reason=f"Short pick of {int(short_qty) if short_qty == int(short_qty) else short_qty} on task {getattr(header, 'id', None)} (detail {getattr(detail, 'id', None)})",
    )


def _hold_short_pick_stock(
    session: Session,
    *,
    source_inventory_id: Optional[int],
    short_qty: Decimal,
    user_id: Optional[int],
) -> Dict[str, Any]:
    """Hold the whole free balance of a short pick's stock line until it is counted.

    A picker who finds fewer units than the system shows has found the line
    empty, so the rest of its free balance is held too: the queued shortage
    can't be allocated back to the same location and shorted again. The
    stock stays in place; a SHORT_HOLD allocation with no order line reserves
    it. The committing count raised for the location releases the holds.
    Reservations other orders already hold stay with them, and only the
    shorted quantity is treated as missing.
    """
    from Web.engine.inventory.service import SHORT_HOLD_ALLOCATION_TYPE, _sum_active_allocations

    result: Dict[str, Any] = {"short_held_quantity": 0, "short_hold_allocation_id": None}
    quantity = int(short_qty)
    if quantity <= 0 or source_inventory_id is None:
        return result
    source = (
        session.query(Inventory)
        .filter(Inventory.id == int(source_inventory_id))
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not source:
        return result
    free_quantity = int(source.quantity or 0) - int(_sum_active_allocations(session, source.id))
    # The whole free balance is held; the shorted units are part of it.
    quantity = max(free_quantity, 0)
    if quantity <= 0:
        return result
    hold = Allocations(
        allocation_type=SHORT_HOLD_ALLOCATION_TYPE,
        inventory_id=int(source.id),
        quantity=quantity,
        allocation_date=_utc_now(),
        status="ALLOCATED",
        created_by=int(user_id) if user_id is not None else None,
    )
    session.add(hold)
    session.flush()
    result.update({
        "short_held_quantity": quantity,
        "short_hold_allocation_id": int(hold.id),
    })
    return result


def _short_reallocation_candidate_steps(
    session: Session,
    *,
    source_allocation: Allocations,
    product_id: str,
    owner_id: str,
    deadline: Optional[float] = None,
) -> List[Tuple[List[int], str, bool]]:
    """Return allocation-policy steps for reallocating a short pick.

    When the source allocation came from a template, reuse that template's
    search and progression rules so lot/expiry and other site-owned routing
    rules remain in force. Older or manually-created allocations fall back to
    one standard PICK candidate step.
    """
    queue_entry = getattr(source_allocation, "allocation_queue", None)
    template = getattr(queue_entry, "allocation_template", None) if queue_entry else None

    has_template = template is not None
    has_active_template = has_template and bool(getattr(template, "is_active", False))
    candidate_steps: List[Tuple[List[int], str, bool]] = []
    if has_active_template:
        from Web.engine.allocation.allocate_orders import _execute_allocation_search_rule

        for step in sorted(
            list(getattr(template, "sequences", None) or []),
            key=lambda current_step: int(current_step.sequence or 0),
        ):
            rule = getattr(step, "allocation_search_rule", None)
            if rule is None or not bool(getattr(rule, "is_active", False)):
                return []
            candidate_ids: List[int] = []
            seen = set()
            for inventory_id in _execute_allocation_search_rule(
                queue_entry,
                rule,
                timeout_cap_ms=_remaining_inline_reallocation_timeout_ms(deadline),
                session=session,
            ):
                normalized_id = int(inventory_id)
                if normalized_id not in seen:
                    candidate_ids.append(normalized_id)
                    seen.add(normalized_id)
            candidate_steps.append(
                (
                    candidate_ids,
                    str(getattr(step, "progression_mode", None) or "CONTINUE_IF_REMAINING")
                    .strip()
                    .upper(),
                    bool(getattr(step, "must_fully_allocate", False)),
                )
            )

    # A configured template remains authoritative even when it is inactive or
    # its rules find no stock. Falling back could bypass site-owned restrictions.
    if has_template:
        return candidate_steps

    from Web.engine.allocation.allocate_orders import _get_stock_by_lt_flag

    return [
        (
            [
                int(row.inventory_id)
                for row in _get_stock_by_lt_flag(
                    product_id,
                    owner_id,
                    "pick_from",
                    timeout_cap_ms=_remaining_inline_reallocation_timeout_ms(deadline),
                    session=session,
                )
            ],
            "CONTINUE_IF_REMAINING",
            False,
        )
    ]


def _try_reallocate_short(
    session: Session,
    *,
    detail: TaskDetail,
    header: TaskHeader,
    source_allocation: Allocations,
    source_inventory: Inventory,
    short_qty: Decimal,
    user_id: int,
    destination_location_id: str,
    destination_container_id: Optional[str],
    requested_area_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Reallocate a short quantity onto the current picker-owned PICK header.

    Short reallocation is deliberately all-or-nothing. The reported-short
    source location is always excluded. The normal allocation policy plans the
    replacement in its ordinary priority order. When an area is configured, the
    completed plan is accepted only if every selected location belongs to a zone
    mapped to that area; the area never changes candidate ranking. A blank area
    adds no area gate. If the full shortage cannot be covered, no replacement
    allocations or task rows are created and the ordinary shortage queue remains
    the fallback.
    """
    result: Dict[str, Any] = {
        "short_reallocated": False,
        "short_reallocation_task_header_id": None,
        "short_reallocation_task_detail_ids": [],
        "short_reallocation_area_id": None,
        "short_reallocation_source_locations": [],
        "short_reallocation_message": None,
        "short_reallocation_skipped_in_use": 0,
    }

    quantity_needed = int(short_qty)
    if quantity_needed <= 0:
        result["short_reallocation_message"] = "No shortage quantity remained to reallocate."
        return result
    if not header.container_id:
        result["short_reallocation_message"] = "Short reallocation requires the existing destination tote."
        return result
    if (
        destination_container_id
        and str(destination_container_id) != str(header.container_id)
    ):
        result["short_reallocation_message"] = (
            "Short reallocation must use the tote assigned to the current PICK header."
        )
        return result
    if not destination_location_id:
        result["short_reallocation_message"] = "Short reallocation requires the current picking destination location."
        return result
    if not header.equipment_id:
        result["short_reallocation_message"] = "Short reallocation requires the current picking equipment assignment."
        return result

    area_id = str(requested_area_id or "").strip()
    result["short_reallocation_area_id"] = area_id or None

    allowed_zone_ids = None
    if area_id:
        allowed_zone_ids = {
            str(row[0])
            for row in (
                session.query(AreaZones.zone_id)
                .filter(AreaZones.area_id == area_id)
                .all()
            )
            if row[0] is not None
        }
        if not allowed_zone_ids:
            result["short_reallocation_message"] = (
                f"Short reallocation area {area_id} has no mapped zones; "
                "the shortage remains queued for normal resolution."
            )
            return result

    orderline = (
        session.query(Orderlines)
        .filter(Orderlines.id == detail.orderline_id)
        .first()
    )
    if orderline is None:
        raise ValueError(f"Orderline {detail.orderline_id} not found for short reallocation")

    from Web.engine.allocation.planning import PlanStep, plan_candidates

    deadline = monotonic() + (INLINE_SHORT_REALLOCATION_TIMEOUT_MS / 1000)
    candidate_steps = _short_reallocation_candidate_steps(
        session,
        source_allocation=source_allocation,
        product_id=detail.product_id,
        owner_id=orderline.owner_id,
        deadline=deadline,
    )
    excluded_location_id = str(source_inventory.location_id or "")
    # The same planner as the allocator: same step rules, batched SKIP LOCKED
    # locking. The reported-short location is never used again.
    plan = plan_candidates(
        session,
        product_id=detail.product_id,
        owner_id=orderline.owner_id,
        quantity=quantity_needed,
        steps=[
            PlanStep(candidates=lambda ids=ids: [(int(i), None) for i in ids], progression_mode=mode,
                     must_fully_allocate=must_fully)
            for ids, mode, must_fully in candidate_steps
        ],
        excluded_location_id=excluded_location_id,
        require_pick_from=True,
        before_batch=lambda: _remaining_inline_reallocation_timeout_ms(deadline),
    )
    planned_inventory: Dict[int, Inventory] = {int(row.id): row for row, _ in plan.lines}
    planned_locations: Dict[int, Locations] = {int(row.id): plan.locations[int(row.id)] for row, _ in plan.lines}
    planned_quantities: Dict[int, int] = {int(row.id): quantity for row, quantity in plan.lines}
    planned_inventory_order: List[int] = [int(row.id) for row, _ in plan.lines]
    remaining = plan.remaining if plan.stopped_at is None else max(plan.remaining, 1)

    if remaining > 0:
        skipped_in_use = int(plan.skipped_in_use or 0)
        result["short_reallocation_skipped_in_use"] = skipped_in_use
        if skipped_in_use:
            result["short_reallocation_message"] = (
                f"No full replacement was free: {skipped_in_use} candidate stock line(s) were in use by "
                "another operation; the shortage remains queued for normal resolution."
            )
        else:
            result["short_reallocation_message"] = (
                "No full replacement was available under the normal allocation policy; "
                "the shortage remains queued for normal resolution."
            )
        return result

    if allowed_zone_ids is not None:
        outside_area_locations = list(
            dict.fromkeys(
                str(planned_inventory[inventory_id].location_id)
                for inventory_id in planned_inventory_order
                if str(planned_locations[inventory_id].zone_id or "")
                not in allowed_zone_ids
            )
        )
        if outside_area_locations:
            result["short_reallocation_message"] = (
                f"The allocation policy selected stock outside area {area_id} "
                f"at {', '.join(outside_area_locations)}; the shortage remains queued "
                "for normal resolution."
            )
            return result

    locked_header = (
        session.query(TaskHeader)
        .filter(TaskHeader.id == header.id)
        .with_for_update(nowait=True)
        .first()
    )
    if locked_header is None:
        raise ValueError(f"Task header {header.id} not found for short reallocation")
    header = locked_header

    header_status = _normalized_status(header.status)
    if header_status in TERMINAL_TASK_HEADER_STATUSES:
        raise ValueError("Cannot append short reallocation work to a terminal task header")
    if header.user_id is not None and int(header.user_id) != int(user_id):
        raise ValueError("Cannot append short reallocation work assigned to another picker")
    if header.user_id is None:
        header.user_id = int(user_id)
        if header.assigned_at is None:
            header.assigned_at = _utc_now()

    last_sequence = (
        session.query(func.coalesce(func.max(TaskDetail.sequence), 0))
        .filter(TaskDetail.task_header_id == header.id)
        .scalar()
        or 0
    )
    next_sequence = int(last_sequence) + 1

    replacement_detail_ids: List[int] = []
    source_locations: List[str] = []
    planned_allocations = [
        (planned_inventory[inventory_id], planned_quantities[inventory_id])
        for inventory_id in planned_inventory_order
    ]
    for sequence, (candidate, allocation_quantity) in enumerate(
        planned_allocations,
        start=next_sequence,
    ):
        replacement_allocation = Allocations(
            allocation_type=source_allocation.allocation_type,
            inventory_id=int(candidate.id),
            quantity=int(allocation_quantity),
            allocation_date=_utc_now(),
            status="ALLOCATED",
            created_by=user_id,
            move_type=source_allocation.move_type,
            allocation_queue_id=source_allocation.allocation_queue_id,
            orderline_id=detail.orderline_id,
            wave_assignment_id=detail.wave_assignment_id,
        )
        session.add(replacement_allocation)
        session.flush()

        replacement_detail = TaskDetail(
            task_header_id=header.id,
            sequence=sequence,
            status="IN_PROGRESS",
            product_id=detail.product_id,
            planned_quantity=int(allocation_quantity),
            actual_quantity=0,
            allocation_id=replacement_allocation.id,
            from_location_id=candidate.location_id,
            to_location_id=destination_location_id,
            from_container_id=candidate.container_id,
            to_container_id=header.container_id,
            orderline_id=detail.orderline_id,
            wave_assignment_id=detail.wave_assignment_id,
            reallocated_from_task_detail_id=detail.id,
        )
        session.add(replacement_detail)
        session.flush()
        replacement_detail_ids.append(int(replacement_detail.id))
        source_locations.append(str(candidate.location_id))

    result.update(
        {
            "short_reallocated": True,
            "short_reallocation_task_header_id": int(header.id),
            "short_reallocation_task_detail_ids": replacement_detail_ids,
            "short_reallocation_source_locations": list(dict.fromkeys(source_locations)),
            "short_reallocation_message": (
                f"Short quantity reallocated in "
                f"{f'area {area_id}' if area_id else 'the eligible pick locations'} from "
                f"{', '.join(dict.fromkeys(source_locations))}."
            ),
        }
    )
    _append_header_note(
        header,
        (
            f"[{_utc_now().isoformat()}] Short reallocation from detail {detail.id} "
            f"to details {', '.join(str(value) for value in replacement_detail_ids)}; "
            f"area {area_id or 'unrestricted'}; excluded location {excluded_location_id}"
        ),
    )
    return result


def _existing_short_reallocation_result(
    session: Session,
    *,
    detail: TaskDetail,
    requested_area_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Reconstruct the durable inline-reallocation result for an idempotent retry."""
    header_details = getattr(getattr(detail, "header", None), "details", None)
    if header_details is not None:
        replacement_details = sorted(
            list(header_details),
            key=lambda row: (
                int(getattr(row, "sequence", 0) or 0),
                int(getattr(row, "id", 0) or 0),
            ),
        )
    else:
        replacement_details = (
            session.query(TaskDetail)
            .filter(TaskDetail.reallocated_from_task_detail_id == detail.id)
            .order_by(TaskDetail.sequence.asc(), TaskDetail.id.asc())
            .all()
        )
    # Keep test doubles and defensive callers honest even if their query
    # implementation does not apply SQLAlchemy predicates.
    replacement_details = [
        row
        for row in replacement_details
        if getattr(row, "reallocated_from_task_detail_id", None) == detail.id
    ]
    area_id = str(requested_area_id or "").strip() or None
    if not replacement_details:
        return {
            "short_reallocated": False,
            "short_reallocation_task_header_id": None,
            "short_reallocation_task_detail_ids": [],
            "short_reallocation_area_id": area_id,
            "short_reallocation_source_locations": [],
            "short_reallocation_message": None,
        }

    source_locations = list(
        dict.fromkeys(
            str(row.from_location_id)
            for row in replacement_details
            if row.from_location_id
        )
    )
    return {
        "short_reallocated": True,
        "short_reallocation_task_header_id": int(
            getattr(detail, "task_header_id", None) or detail.header.id
        ),
        "short_reallocation_task_detail_ids": [int(row.id) for row in replacement_details],
        "short_reallocation_area_id": area_id,
        "short_reallocation_source_locations": source_locations,
        "short_reallocation_message": (
            "Short quantity reallocated in "
            f"{f'area {area_id}' if area_id else 'the eligible pick locations'} from "
            f"{', '.join(source_locations)}."
        ),
    }


def finalize_task_header(
    session: Session,
    header: TaskHeader,
    *,
    completed_at: Optional[datetime] = None,
) -> bool:
    """Derive a header's lifecycle state from its detail rows.

    A header may only become ``COMPLETE`` when every detail is terminal and
    completed details carry an actual quantity.  The operation is idempotent:
    an existing completion timestamp is retained on retries.  This is the
    shared guardrail used by all task completion entry points.
    """
    # Serialize header-level transitions as well as the detail update.  This
    # prevents two workers completing different details from both observing a
    # stale, partially-complete header.
    header_lock_query = session.query(TaskHeader).filter(TaskHeader.id == header.id)
    if hasattr(header_lock_query, "with_for_update"):
        header_lock_query = header_lock_query.with_for_update()
    if hasattr(header_lock_query, "first"):
        locked_header = header_lock_query.first()
        if locked_header is not None and getattr(locked_header, "id", None) is not None:
            header = locked_header

    open_count = session.query(func.count(TaskDetail.id)).filter(
        TaskDetail.task_header_id == header.id,
        TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
    ).scalar()
    if open_count:
        header.status = "IN_PROGRESS"
        # A reopened header must not retain a stale terminal fact.
        header.completed_at = None
        return False

    details = session.query(TaskDetail).filter(
        TaskDetail.task_header_id == header.id,
    ).all()
    for detail in details:
        detail_status = _normalized_status(detail.status)
        if detail_status == "COMPLETE" and detail.actual_quantity is None:
            raise ValueError(
                f"Task detail {detail.id} cannot be COMPLETE without actual_quantity"
            )

    header.status = "COMPLETE"
    if header.completed_at is None:
        header.completed_at = completed_at or _utc_now()
    return True


def task_integrity_report(session: Optional[Session] = None) -> Dict[str, int]:
    """Return a read-only reconciliation snapshot for task lifecycle facts.

    Historical records are intentionally not guessed or rewritten here: the
    report lets an operator review the affected rows against inventory/audit
    evidence before choosing a business-specific repair.
    """
    session = session or db.session
    complete_headers = session.query(func.count(TaskHeader.id)).filter(
        TaskHeader.status == "COMPLETE",
        TaskHeader.completed_at.is_(None),
    ).scalar() or 0
    complete_details = session.query(func.count(TaskDetail.id)).filter(
        TaskDetail.status == "COMPLETE",
        TaskDetail.actual_quantity.is_(None),
    ).scalar() or 0
    complete_headers_with_open_details = session.query(
        func.count(func.distinct(TaskHeader.id))
    ).join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id).filter(
        TaskHeader.status == "COMPLETE",
        TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
    ).scalar() or 0
    completed_before_creation = session.query(func.count(TaskHeader.id)).filter(
        TaskHeader.status == "COMPLETE",
        TaskHeader.completed_at.isnot(None),
        TaskHeader.creation_date.isnot(None),
        TaskHeader.completed_at < TaskHeader.creation_date,
    ).scalar() or 0
    return {
        "complete_headers_missing_completed_at": int(complete_headers),
        "complete_details_missing_actual_quantity": int(complete_details),
        "complete_headers_with_open_details": int(complete_headers_with_open_details),
        "completed_before_creation": int(completed_before_creation),
    }


def _update_headers_after_detail_changes(session: Session, headers: List[TaskHeader]) -> None:
    changed_header_ids: List[int] = []
    for header in dict.fromkeys(headers):
        finalize_task_header(session, header)
        if header.id is not None:
            changed_header_ids.append(int(header.id))
    if changed_header_ids:
        # Refresh derived wave/order status from the new task header state. We
        # flush first so the lifecycle signals see the in-memory updates.
        session.flush()
        recompute_for_tasks(changed_header_ids)


def complete_pick_steps_batch(
    *,
    task_detail_ids: List[int],
    user_id: int,
    actual_qty,
    from_location_id: Optional[str] = None,
    scanned_product_id: Optional[str] = None,
    to_location_id: Optional[str] = None,
    to_container_id: Optional[str] = None,
    reason_code: Optional[str] = None,
    generate_cycle_count_on_shortage: bool = False,
    accept_short_as_fulfilment: bool = False,
    picked_inventory_id: Optional[int] = None,
    picked_container_id: Optional[str] = None,
    picked_serial: Optional[str] = None,
    allow_inventory_swap: bool = False,
    picked_serials: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Complete a compatible group of pick task details in one database transaction.
    Quantity is distributed by header priority, detail sequence, then detail id.

    ``picked_inventory_id`` / ``picked_container_id`` name the stock actually
    picked for the whole group; each detail's allocation is swapped onto it
    (see ``Web.engine.tasks.swap``) before the group is moved. A swap cannot be
    combined with a short group.

    ``picked_serials`` (or ``picked_serial`` for one unit) are the serials
    scanned, one per unit picked (see ``Web.engine.tasks.serial_pick``). A
    serial that is a detail's allocated line goes to that detail; others swap
    or stamp the remaining units. FULL picks of serial lines must scan.
    """
    session = db.session
    normalized_ids = [
        int(detail_id)
        for detail_id in dict.fromkeys(task_detail_ids or [])
        if detail_id is not None
    ]
    if not normalized_ids:
        raise ValueError("task_detail_ids is required")

    actual_qty_decimal = _whole_number_quantity(actual_qty, "actual_qty")
    if actual_qty_decimal < 0:
        raise ValueError("actual_qty cannot be negative")

    from Web.engine.tasks import serial_pick

    try:
        serial_scans = serial_pick.picked_serial_list(picked_serial, picked_serials)
        scanned_serials: Optional[List[str]] = None
        if serial_scans is not None:
            if picked_inventory_id is not None or picked_container_id is not None:
                raise serial_pick.SerialPickError(
                    "Name the picked stock once: serials, picked_inventory_id or picked_container_id"
                )
            # Serial locks come before every commitment, allocation and stock lock.
            _, scanned_serials = serial_pick.lock_pick_serials(session, normalized_ids, serial_scans)
            picked_serial = None
        lock_pick_commitments(session, normalized_ids)
        details = (
            session.query(TaskDetail)
            .filter(TaskDetail.id.in_(normalized_ids))
            .with_for_update()
            .all()
        )
        if len(details) != len(normalized_ids):
            found_ids = {int(detail.id) for detail in details}
            missing_ids = [detail_id for detail_id in normalized_ids if detail_id not in found_ids]
            raise ValueError(f"Task detail IDs not found: {missing_ids}")

        details.sort(
            key=lambda d: (
                -int(getattr(d.header, "priority", 0) or 0),
                int(getattr(d, "sequence", 0) or 0),
                int(d.id),
            )
        )

        terminal_details = [
            detail
            for detail in details
            if _normalized_status(detail.status) in TERMINAL_TASK_DETAIL_STATUSES
        ]
        if terminal_details:
            # A retried batch must never move a terminal detail again.  An
            # all-terminal retry is safely idempotent; mixing terminal and
            # open rows is rejected before any inventory operation so callers
            # can re-dispatch the open work explicitly.
            if len(terminal_details) != len(details):
                raise ValueError("Batch contains a mix of terminal and open task details")
            for detail in terminal_details:
                header_status = _normalized_status(detail.header.status)
                if header_status == "CANCELLED":
                    raise TaskChangedError("This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
            for detail in terminal_details:
                if _normalized_status(detail.status) in {"COMPLETE", "SHORT"} and detail.actual_quantity is None:
                    raise ValueError(
                        f"Task detail {detail.id} is terminal but has no actual_quantity"
                    )
            headers = [detail.header for detail in details]
            return {
                "status": "already_completed",
                "task_detail_ids": [int(detail.id) for detail in details],
                "completed_detail_ids": [
                    int(detail.id)
                    for detail in details
                    if _normalized_status(detail.status) == "COMPLETE"
                ],
                "short_detail_ids": [
                    int(detail.id)
                    for detail in details
                    if _normalized_status(detail.status) == "SHORT"
                ],
                "header_ids": sorted({int(header.id) for header in headers}),
                "moved_quantity": "0",
                "group_planned_quantity": "0",
                "short_pick_count_task_ids": [],
                "short_pick_count_task_created": False,
                "fulfilment_adjustments": [],
                "source_location_id": None,
                "to_location_id": to_location_id,
                "to_container_id": to_container_id,
                "short": False,
            }

        swap_requested = any(
            value is not None for value in (picked_inventory_id, picked_container_id, picked_serial)
        )
        swap_moves: List[Dict[str, Any]] = []
        # A batch's own allocations are never exchange partners for each
        # other: the named stock must cover every detail in the batch.
        batch_allocation_ids = [int(d.allocation_id) for d in details if d.allocation_id is not None]
        detail_contexts = []
        first_group_key = None
        total_remaining_qty = Decimal("0")
        destination_location_id = str(to_location_id or details[0].to_location_id or "").strip()
        if not destination_location_id:
            raise ValueError("to_location_id is required for batch completion")

        for detail in details:
            status = _normalized_status(detail.status)
            if status in TERMINAL_TASK_DETAIL_STATUSES:
                raise ValueError(f"Task detail {detail.id} is already terminal ({detail.status})")

            header = detail.header
            assert_task_wave_released(session, header)
            header_status = _normalized_status(header.status)
            if header_status in {"COMPLETE", "CANCELLED"}:
                raise ValueError("Cannot complete a detail under a terminal task header")
            if header.user_id and int(header.user_id) != int(user_id):
                raise ValueError(f"Task {header.id} is assigned to another user")

            task_type = str(header.task_type or "").strip().upper()
            if task_type not in MOVE_TASK_TYPES:
                raise ValueError(f"Task {header.id} has unsupported task_type {header.task_type}")

            remaining_qty = _remaining_detail_qty(detail)
            if remaining_qty <= 0:
                raise ValueError(f"Task detail {detail.id} has no remaining quantity")

            if swap_requested:
                from Web.engine.tasks.swap import swap_allocation_source

                try:
                    detail_swap = swap_allocation_source(
                        session,
                        detail,
                        user_id=user_id,
                        picked_inventory_id=picked_inventory_id,
                        picked_container_id=picked_container_id,
                        picked_serial=picked_serial,
                        allow_inventory_swap=allow_inventory_swap,
                        excluded_partner_ids=batch_allocation_ids,
                    )
                except ValueError as swap_error:
                    if len(details) > 1:
                        raise type(swap_error)(
                            f"The picked stock cannot cover every step in this batch "
                            f"(task detail {detail.id}): {swap_error}"
                        ) from swap_error
                    raise
                if detail_swap.get("swapped"):
                    swap_moves.extend(detail_swap["moves"])

            source = _get_detail_source_snapshot(session, detail)
            destination_container_id = to_container_id or header.container_id or detail.to_container_id
            group_key = _batch_group_key(
                detail,
                source,
                destination_location_id,
                destination_container_id,
            )
            if first_group_key is None:
                first_group_key = group_key
            elif group_key != first_group_key:
                raise ValueError("Task details are no longer compatible for grouped completion")

            if from_location_id and str(from_location_id) != str(source["location_id"]):
                raise ValueError(
                    f"Location mismatch: expected {source['location_id']}, scanned {from_location_id}"
                )
            if scanned_product_id and str(scanned_product_id) != str(detail.product_id):
                raise ValueError(
                    f"Product mismatch: expected {detail.product_id}, scanned {scanned_product_id}"
                )

            total_remaining_qty += remaining_qty
            detail_contexts.append(
                {
                    "detail": detail,
                    "header": header,
                    "task_type": task_type,
                    "remaining_qty": remaining_qty,
                    "source": source,
                    "destination_container_id": destination_container_id,
                }
            )

        if swap_moves:
            # A later detail's swap can move an earlier detail's allocation
            # (a whole-LP container pick). Re-read every source after all
            # swaps so moves and grouping use the post-swap stock.
            first_group_key = None
            for context in detail_contexts:
                fresh_source = _get_detail_source_snapshot(session, context["detail"])
                fresh_key = _batch_group_key(
                    context["detail"], fresh_source, destination_location_id, context["destination_container_id"],
                )
                if first_group_key is None:
                    first_group_key = fresh_key
                elif fresh_key != first_group_key:
                    raise ValueError("Task details are no longer compatible for grouped completion after the swap")
                context["source"] = fresh_source

        if actual_qty_decimal > total_remaining_qty:
            raise ValueError(f"Cannot pick more than grouped remaining quantity ({total_remaining_qty})")

        is_short_group = actual_qty_decimal < total_remaining_qty
        if is_short_group and swap_moves:
            raise ValueError(
                "An inventory swap cannot be combined with a short pick; pick the allocated stock "
                "or confirm the full quantity from the swapped stock"
            )
        units_left = actual_qty_decimal
        for context in detail_contexts:
            context["assigned"] = int(min(context["remaining_qty"], units_left))
            units_left -= context["assigned"]
        if scanned_serials is not None:
            if len(scanned_serials) != int(actual_qty_decimal):
                raise serial_pick.SerialPickError(
                    f"Scan one serial per unit picked: expected {int(actual_qty_decimal)}, got {len(scanned_serials)}"
                )
            if any(context["task_type"] != "PICK" for context in detail_contexts):
                raise serial_pick.SerialPickError("Serials are scanned on pick tasks only")
            assignment = serial_pick.assign_batch_serials(session, detail_contexts, scanned_serials)
            first_group_key = None
            for context in detail_contexts:
                serials_for_detail = assignment.get(int(context["detail"].id))
                if serials_for_detail:
                    plan = serial_pick.plan_detail_units(
                        session,
                        context["detail"],
                        serials_for_detail,
                        user_id=user_id,
                        allow_inventory_swap=allow_inventory_swap,
                        allow_swaps=not is_short_group,
                        excluded_partner_ids=batch_allocation_ids,
                    )
                    context["serial_plan"] = plan
                    swap_moves.extend(plan["swap_moves"])
            # Each unit may now come from its own line: every one must still
            # match the group (same location, container, lot and so on).
            for context in detail_contexts:
                plan = context.get("serial_plan")
                unit_rows = (
                    [
                        session.get(Inventory, session.get(Allocations, unit["allocation_id"]).inventory_id)
                        for unit in plan["units"]
                    ]
                    if plan else [context["source"]["inventory"]]
                )
                for row in unit_rows:
                    snapshot = _inventory_source_snapshot(row)
                    unit_key = _batch_group_key(
                        context["detail"], snapshot, destination_location_id, context["destination_container_id"],
                    )
                    if first_group_key is None:
                        first_group_key = unit_key
                    elif unit_key != first_group_key:
                        raise serial_pick.SerialPickError(
                            "The scanned serials are not all in the same stock group; pick them separately"
                        )
                if plan:
                    context["source"] = {**context["source"], **_inventory_source_snapshot(unit_rows[0])}
        else:
            for context in detail_contexts:
                serial_pick.assert_unit_identified(
                    session, context["detail"], context["assigned"], task_type=context["task_type"],
                )
        normalized_reason = str(reason_code or "").strip()
        short_reason = normalized_reason or "SHORT_PICK"

        remaining_to_apply = actual_qty_decimal
        moved_qty = Decimal("0")
        completed_detail_ids: List[int] = []
        short_detail_ids: List[int] = []
        changed_headers: List[TaskHeader] = []
        count_task_ids: List[int] = []
        source_locations = set()
        accepted_short_by_orderline: Dict[Tuple[str, Optional[int]], Decimal] = {}
        fulfilment_adjustments: List[Dict[str, Any]] = []
        held_quantity = 0

        for context in detail_contexts:
            detail = context["detail"]
            header = context["header"]
            source = context["source"]
            detail_remaining = context["remaining_qty"]
            assigned_qty = min(detail_remaining, remaining_to_apply)
            assigned_int = int(assigned_qty)
            detail_short_qty = detail_remaining - assigned_qty

            detail.from_location_id = source["location_id"]
            detail.from_container_id = source["container_id"]
            if detail.to_location_id != destination_location_id:
                detail.to_location_id = destination_location_id
            if context["destination_container_id"]:
                detail.to_container_id = context["destination_container_id"]

            move_result = None
            if assigned_int > 0 and context.get("serial_plan"):
                move_result = serial_pick.move_detail_units(
                    session,
                    context["serial_plan"],
                    to_location_id=destination_location_id,
                    to_container=context["destination_container_id"],
                    change_source="engine.tasks.complete_pick_steps_batch",
                    reason_code=short_reason if detail_short_qty > 0 else normalized_reason or None,
                    commit=context["task_type"] == "PICK",
                )
                moved_qty += assigned_qty
                source_locations.add(source["location_id"])
            elif assigned_int > 0:
                move_result = engine_move_allocated(
                    allocation_id=int(detail.allocation_id),
                    quantity_to_move=assigned_int,
                    to_location_id=destination_location_id,
                    to_container=context["destination_container_id"],
                    change_source="engine.tasks.complete_pick_steps_batch",
                    reason_code=short_reason if detail_short_qty > 0 else normalized_reason or None,
                    auto_commit=False,
                )
                if context["task_type"] == "PICK" and move_result:
                    commit_allocation(session, move_result["allocation_id"])
                moved_qty += assigned_qty
                source_locations.add(source["location_id"])

            detail.actual_quantity = _to_decimal(detail.actual_quantity) + assigned_qty
            if detail_short_qty > 0:
                detail.status = "SHORT"
                short_detail_ids.append(int(detail.id))

                allocation_ids_to_release = []
                if context["task_type"] == "REPLENISHMENT":
                    allocation_ids_to_release.append(detail.allocation_id)
                    if move_result:
                        allocation_ids_to_release.append(move_result.get("remaining_allocation_id"))
                elif detail.allocation_id:
                    if move_result and move_result.get("remaining_allocation_id"):
                        allocation_ids_to_release.append(move_result.get("remaining_allocation_id"))
                    elif assigned_int == 0:
                        allocation_ids_to_release.append(detail.allocation_id)
                _release_active_allocations(session, allocation_ids_to_release)
                # The released balance still points at the source line.
                short_source_allocation_id = (
                    move_result.get("remaining_allocation_id")
                    if move_result
                    else (detail.allocation_id if assigned_int == 0 else None)
                )
                short_source_allocation = (
                    session.get(Allocations, int(short_source_allocation_id))
                    if short_source_allocation_id
                    else None
                )
                detail_hold = _hold_short_pick_stock(
                    session,
                    source_inventory_id=getattr(short_source_allocation, "inventory_id", None),
                    short_qty=detail_short_qty,
                    user_id=user_id,
                )
                held_quantity += int(detail_hold["short_held_quantity"])
                if accept_short_as_fulfilment and context["task_type"] == "PICK":
                    if not detail.orderline_id:
                        raise ValueError("Accepted pick shortages require an orderline")
                    short_key = (detail.orderline_id, detail.wave_assignment_id)
                    accepted_short_by_orderline[short_key] = (
                        accepted_short_by_orderline.get(short_key, Decimal("0"))
                        + detail_short_qty
                    )
                else:
                    _requeue_short_pick_quantity(
                        session,
                        detail=detail,
                        header=header,
                        short_qty=detail_short_qty,
                    )
                # Held stock is pending a count, so its count is never optional.
                if generate_cycle_count_on_shortage or detail_hold["short_held_quantity"]:
                    count_task_result = _ensure_location_count_task(
                        session,
                        location_id=source["location_id"],
                        source_header=header,
                        source_detail=detail,
                    )
                    if count_task_result.get("count_task_header_id") is not None:
                        count_task_ids.append(int(count_task_result["count_task_header_id"]))
            else:
                detail.status = "COMPLETE"
                completed_detail_ids.append(int(detail.id))
                if context["task_type"] == "REPLENISHMENT":
                    _release_active_allocations(session, [detail.allocation_id])

            if normalized_reason:
                _append_header_note(
                    header,
                    f"[{_utc_now().isoformat()}] Batch step {detail.id} {normalized_reason}",
                )

            changed_headers.append(header)
            remaining_to_apply -= assigned_qty

        if accepted_short_by_orderline:
            from Web.engine.orders import adjust_fulfilment_quantity

            for (accepted_orderline_id, assignment_id), accepted_short_qty in accepted_short_by_orderline.items():
                accepted_orderline = (
                    session.query(Orderlines)
                    .filter(Orderlines.id == accepted_orderline_id)
                    .with_for_update()
                    .first()
                )
                if accepted_orderline is None:
                    raise ValueError(f"Orderline {accepted_orderline_id} not found")
                fulfilment_adjustments.append(
                    adjust_fulfilment_quantity(
                        accepted_orderline_id,
                        int(accepted_orderline.fulfilment_quantity or 0) - int(accepted_short_qty),
                        reason=short_reason,
                        changed_by_user_id=user_id,
                        session=session,
                        commit=False,
                        recompute=False,
                        wave_assignment_id=assignment_id,
                    )
                )

        _update_headers_after_detail_changes(session, changed_headers)

        for location_id in source_locations | {destination_location_id}:
            engine_merge_inventory_records(
                location_id,
                change_source="engine.tasks.complete_pick_steps_batch.merge",
                auto_commit=False,
            )

        session.commit()
        result = {
            "status": "batch_completed",
            "task_detail_ids": [int(detail.id) for detail in details],
            "completed_detail_ids": completed_detail_ids,
            "short_detail_ids": short_detail_ids,
            "header_ids": sorted({int(header.id) for header in changed_headers}),
            "moved_quantity": str(int(moved_qty)),
            "group_planned_quantity": str(int(total_remaining_qty)),
            "short_pick_count_task_ids": sorted(set(count_task_ids)),
            "short_pick_count_task_created": bool(count_task_ids),
            "fulfilment_adjustments": fulfilment_adjustments,
            "short_held_quantity": held_quantity,
            "source_location_id": first_group_key[1] if first_group_key else None,
            "to_location_id": destination_location_id,
            "to_container_id": first_group_key[9] if first_group_key else None,
            "short": is_short_group,
        }
        if swap_requested or scanned_serials is not None:
            result["inventory_swap"] = {
                "swapped": bool(swap_moves),
                "exchanged": any(move["kind"] == "exchange" for move in swap_moves),
                "moves": swap_moves,
            }
        if scanned_serials is not None:
            result["serial_units"] = [
                {"task_detail_id": int(context["detail"].id), **unit}
                for context in detail_contexts
                for unit in (context.get("serial_plan") or {}).get("units", [])
            ]
        return result
    except Exception:
        session.rollback()
        raise


def assign_tasks_to_user(user_id: int, task_ids: List[int], container_ids: Optional[List[str]] = None, equipment_id: Optional[str] = None) -> Dict:
    """
    Assign multiple tasks to a user and optionally link them to containers and equipment.
    """
    session = db.session
    tasks = session.query(TaskHeader).filter(TaskHeader.id.in_(task_ids)).all()
    
    if not tasks:
        raise ValueError("No tasks found for the provided IDs")
    
    assigned_count = 0
    assigned_header_ids: List[int] = []
    for i, task in enumerate(tasks):
        assert_task_wave_released(session, task)
        if task.status not in ["PLANNED", "RELEASED", "IN_PROGRESS", "IN PROGRESS"]:
            continue

        task.user_id = user_id
        task.status = "IN_PROGRESS"
        task.assigned_at = _utc_now()
        task.equipment_id = equipment_id

        if container_ids and i < len(container_ids):
            task.container_id = container_ids[i]

        assigned_count += 1
        if task.id is not None:
            assigned_header_ids.append(int(task.id))

    if assigned_header_ids:
        session.flush()
        recompute_for_tasks(assigned_header_ids)

    session.commit()
    return {"assigned_count": assigned_count, "task_ids": [t.id for t in tasks]}

def _hold_short_replenishment_source(
    session: Session,
    *,
    header: TaskHeader,
    detail: TaskDetail,
    source_inventory_id: int,
    short_qty: Decimal,
    user_id: Optional[int],
) -> Dict[str, Any]:
    """Hold a short replen's source line and raise a count for its location.

    Without this the missing stock still looks free, so the next generation
    run reserves it again and recreates the same task.
    """
    result: Dict[str, Any] = {
        "short_held_quantity": 0,
        "short_hold_allocation_id": None,
        "short_count_task_id": None,
        "short_count_task_created": False,
    }
    if short_qty <= 0:
        return result
    source = session.get(Inventory, int(source_inventory_id))
    location_id = getattr(source, "location_id", None)
    result.update(_hold_short_pick_stock(
        session, source_inventory_id=source_inventory_id, short_qty=short_qty, user_id=user_id,
    ))
    if location_id and result["short_held_quantity"]:
        count = ensure_committing_location_count_task(
            session,
            location_id=location_id,
            note=(
                f"[{_utc_now().isoformat()}] Auto-raised from short replenishment "
                f"task_header={header.id} task_detail={detail.id}"
            ),
            reference=f"SHORT REPLEN COUNT {location_id}",
            priority=header.priority or 50,
        )
        result["short_count_task_id"] = count["count_task_header_id"]
        result["short_count_task_created"] = count["count_task_created"]
    return result


def complete_pick_step(
    detail_id: int, 
    user_id: int, 
    scanned_qty, 
    to_location_id: str,
    to_container_id: Optional[str] = None,
    exception_reason_code: Optional[str] = None,
    picked_inventory_id: Optional[int] = None,
    picked_container_id: Optional[str] = None,
    picked_serial: Optional[str] = None,
    allow_inventory_swap: bool = False,
    picked_serials: Optional[List[str]] = None,
) -> Dict:
    """
    Perform the physical movement of stock and update task status.
    This is a platform feature that combines inventory movement with task management.

    ``picked_inventory_id`` / ``picked_container_id`` name the stock actually
    picked. When it differs from the allocated stock the allocation is moved
    onto it first (see ``Web.engine.tasks.swap``), in the same transaction, if
    ``allow_inventory_swap`` is true.

    ``picked_serial`` / ``picked_serials`` are the serials scanned, one per unit
    picked (see ``Web.engine.tasks.serial_pick``): each unit is confirmed,
    swapped onto the scanned serial line, or (stock without a serial) stamped.
    A FULL pick of a serial line must scan it; naming the line with
    ``picked_inventory_id`` is not enough.
    """
    session = db.session
    from Web.engine.tasks import serial_pick

    serial_scans = serial_pick.picked_serial_list(picked_serial, picked_serials)
    scanned_serials: Optional[List[str]] = None
    if serial_scans is not None:
        if picked_inventory_id is not None or picked_container_id is not None:
            raise serial_pick.SerialPickError(
                "Name the picked stock once: serials, picked_inventory_id or picked_container_id"
            )
        try:
            # Serial locks come before every commitment, allocation and stock lock.
            _, scanned_serials = serial_pick.lock_pick_serials(session, [detail_id], serial_scans)
        except Exception:
            session.rollback()
            raise
        picked_serial = None
    lock_pick_commitments(session, [detail_id])
    detail = session.query(TaskDetail).filter(TaskDetail.id == detail_id).with_for_update().populate_existing().first()
    
    if not detail:
        raise ValueError(f"Task detail {detail_id} not found")

    header = detail.header
    assert_task_wave_released(session, header)
    header_status = _normalized_status(header.status)
    if header_status == "CANCELLED":
        raise TaskChangedError("This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
    detail_status = _normalized_status(detail.status)
    if header_status == "COMPLETE":
        if detail_status in {"COMPLETE", "SHORT"} and detail.actual_quantity is not None:
            result = {
                "status": "already_completed",
                "detail_status": detail_status,
                "header_status": header.status,
                "move_result": None,
            }
            return result
        raise ValueError("Cannot complete a detail under a terminal task header")
    if detail_status == "CANCELLED":
        raise TaskChangedError("This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
    if detail_status == "SHORT":
        if detail.actual_quantity is None:
            raise ValueError("Task detail is terminal but has no actual_quantity; reconcile it before retrying")
        return {
            "status": "already_completed",
            "detail_status": "SHORT",
            "header_status": detail.header.status,
            "move_result": None,
        }
    task_type = (header.task_type or "").upper()
    
    # Validation
    if header.user_id and header.user_id != user_id:
        raise ValueError("Task is assigned to another user")
    scanned_qty_decimal = _whole_number_quantity(scanned_qty, "scanned_qty")
    planned_qty_decimal = _to_decimal(detail.planned_quantity)
    current_actual_qty_decimal = _to_decimal(detail.actual_quantity)
    remaining_qty_decimal = planned_qty_decimal - current_actual_qty_decimal
    if remaining_qty_decimal <= 0:
        raise ValueError("Task detail is already fully completed")
    if scanned_qty_decimal > remaining_qty_decimal:
        raise TaskChangedError(
            f"Cannot pick more than remaining planned quantity ({remaining_qty_decimal}); "
            "the task may have changed, so refresh it"
        )
    terminal_short = bool(str(exception_reason_code or "").strip()) and scanned_qty_decimal < remaining_qty_decimal
    swap_requested = any(
        value is not None for value in (picked_inventory_id, picked_container_id, picked_serial)
    )
    if swap_requested and terminal_short:
        from Web.engine.tasks.swap import assert_no_swap_for_short

        assert_no_swap_for_short(
            session, detail,
            picked_inventory_id=picked_inventory_id,
            picked_container_id=picked_container_id,
            picked_serial=picked_serial,
        )
    if task_type == "PICK" and terminal_short:
        return short_pick_step(
            detail_id, user_id, scanned_qty_decimal, to_location_id, to_container_id,
            shortage_reason=str(exception_reason_code),
            picked_serials=scanned_serials,
        )

    # Determine destination container
    # Priority: 1. Scanned container, 2. Header container, 3. Detail to_container
    dest_container = to_container_id or header.container_id or detail.to_container_id
    
    if not to_location_id:
        raise ValueError("Destination location is required for pick completion")
    if detail.to_location_id != to_location_id:
        detail.to_location_id = to_location_id
    dest_location = to_location_id

    swap_result = None
    if swap_requested:
        from Web.engine.tasks.swap import swap_allocation_source

        try:
            swap_result = swap_allocation_source(
                session,
                detail,
                user_id=user_id,
                picked_inventory_id=picked_inventory_id,
                picked_container_id=picked_container_id,
                picked_serial=picked_serial,
                allow_inventory_swap=allow_inventory_swap,
            )
        except Exception:
            session.rollback()
            raise

    serial_plan = None
    try:
        if scanned_serials is not None:
            if len(scanned_serials) != int(scanned_qty_decimal):
                raise serial_pick.SerialPickError(
                    f"Scan one serial per unit picked: expected {int(scanned_qty_decimal)}, "
                    f"got {len(scanned_serials)}"
                )
            if task_type != "PICK":
                raise serial_pick.SerialPickError("Serials are scanned on pick tasks only")
            serial_plan = serial_pick.plan_detail_units(
                session, detail, scanned_serials, user_id=user_id, allow_inventory_swap=allow_inventory_swap,
            )
        else:
            serial_pick.assert_unit_identified(
                session, detail, int(scanned_qty_decimal), task_type=task_type,
            )
    except Exception:
        session.rollback()
        raise

    # Perform movement
    move_result = None
    try:
        move_qty = int(scanned_qty_decimal)
        if move_qty <= 0 and not (terminal_short and scanned_qty_decimal == 0):
            raise ValueError("Pick quantity must be > 0")

        if serial_plan is not None:
            # Each scanned unit has its own allocation on the line holding it.
            first_unit = session.get(Allocations, serial_plan["units"][0]["allocation_id"])
            first_row = session.get(Inventory, first_unit.inventory_id)
            detail.from_location_id = first_row.location_id
            detail.from_container_id = first_row.container_id
            move_result = serial_pick.move_detail_units(
                session,
                serial_plan,
                to_location_id=dest_location,
                to_container=dest_container,
                change_source="engine.tasks.complete_pick_step",
                commit=task_type == "PICK",
            )
        elif move_qty == 0:
            move_result = {
                "moved_quantity": 0,
                "allocation_id": int(detail.allocation_id) if detail.allocation_id else None,
                "remaining_allocation_id": None,
                "remaining_allocation_qty": int(remaining_qty_decimal),
            }
        else:
            # Allocation-backed tasks use the allocation's current inventory row as the
            # source of truth. Capture that onto the task detail before moving so the
            # task retains an execution snapshot of the source that was used.
            if detail.allocation_id:
                _, src = _get_allocation_source(session, detail)
                detail.from_location_id = src.location_id
                detail.from_container_id = src.container_id

                move_result = engine_move_allocated(
                    allocation_id=int(detail.allocation_id),
                    quantity_to_move=move_qty,
                    to_location_id=dest_location,
                    to_container=dest_container,
                    change_source="engine.tasks.complete_pick_step",
                    auto_commit=False,
                )
            else:
                move_result = engine_move_loose(
                    require_fulfillable=True,
                    from_location_id=detail.from_location_id,
                    product_id=detail.product_id,
                    to_location_id=dest_location,
                    quantity_to_move=move_qty,
                    owner_id=getattr(getattr(detail, "orderline", None), "owner_id", None),
                    from_container=detail.from_container_id,
                    to_container=dest_container,
                    change_source="engine.tasks.complete_pick_step",
                    auto_commit=False,
                )
    except (DBAPIError, LockContentionError):
        # Contention, a lost constraint race or a database fault: the API maps
        # these itself (409, or a generic message), so keep their type.
        session.rollback()
        raise
    except Exception as e:
        session.rollback()
        raise ValueError(f"Inventory move failed: {str(e)}")

    if task_type == "PICK" and serial_plan is None and move_result and move_result.get("allocation_id") and move_qty > 0:
        commit_allocation(session, move_result["allocation_id"])

    # Update detail
    detail.actual_quantity = current_actual_qty_decimal + scanned_qty_decimal
    if detail.actual_quantity >= planned_qty_decimal:
        detail.status = "COMPLETE"
    elif terminal_short:
        detail.status = "SHORT"
    else:
        detail.status = "PARTIAL"

    # A split moves the original allocation and leaves a new allocation at the
    # source. Keep unfinished work tied to that remainder for the next scan.
    remaining_allocation_id = (move_result or {}).get("remaining_allocation_id")
    if detail.status == "PARTIAL" and remaining_allocation_id:
        detail.allocation_id = int(remaining_allocation_id)

    replen_short_source_id = None
    if task_type == "REPLENISHMENT" and detail.status == "SHORT" and detail.allocation_id:
        # The unmoved reservation sits on the source line: the split remainder,
        # or the original allocation when nothing moved.
        source_allocation_id = (move_result or {}).get("remaining_allocation_id") or (
            detail.allocation_id if scanned_qty_decimal == 0 else None
        )
        source_allocation = session.get(Allocations, int(source_allocation_id)) if source_allocation_id else None
        replen_short_source_id = getattr(source_allocation, "inventory_id", None)

    if detail.allocation_id:
        allocation_ids_to_release = []
        if task_type == "REPLENISHMENT" and detail.status in {"COMPLETE", "SHORT"}:
            allocation_ids_to_release.extend(
                [
                    detail.allocation_id,
                    (move_result or {}).get("remaining_allocation_id"),
                ]
            )
        elif task_type == "REPLENISHMENT" and detail.status == "PARTIAL" and remaining_allocation_id:
            # This portion has arrived; only the remainder still needs a move
            # reservation. Its allocation is no longer referenced by the task.
            allocation_ids_to_release.append((move_result or {}).get("allocation_id"))
        elif detail.status == "SHORT":
            remaining_allocation_id = (move_result or {}).get("remaining_allocation_id")
            if remaining_allocation_id:
                allocation_ids_to_release.append(remaining_allocation_id)
            elif scanned_qty_decimal == 0:
                allocation_ids_to_release.append(detail.allocation_id)

        _release_active_allocations(session, allocation_ids_to_release)

    replen_short_result: Dict[str, Any] = {}
    if replen_short_source_id is not None:
        replen_short_result = _hold_short_replenishment_source(
            session,
            header=header,
            detail=detail,
            source_inventory_id=replen_short_source_id,
            short_qty=remaining_qty_decimal - scanned_qty_decimal,
            user_id=user_id,
        )

    # Header lifecycle is derived centrally from its detail rows.
    finalize_task_header(session, header)

    # Refresh derived wave/order status before committing so the new header
    # state is visible to the lifecycle signals.
    session.flush()
    recompute_for_tasks([int(header.id)])

    merge_locations = {dest_location}
    if detail.from_location_id:
        merge_locations.add(detail.from_location_id)
    for location_id in merge_locations:
        engine_merge_inventory_records(
            location_id,
            change_source="engine.tasks.complete_pick_step.merge",
            auto_commit=False,
        )

    session.commit()
    result = {
        "status": "success",
        "detail_status": detail.status,
        "header_status": header.status,
        "move_result": move_result
    }
    if swap_result is not None:
        result["inventory_swap"] = swap_result
    result.update(replen_short_result)
    if serial_plan is not None:
        result["inventory_swap"] = {
            "swapped": bool(serial_plan["swap_moves"]),
            "exchanged": any(move["kind"] == "exchange" for move in serial_plan["swap_moves"]),
            "moves": serial_plan["swap_moves"],
        }
    return result

def short_pick_step(
    detail_id: int,
    user_id: int,
    actual_qty,
    to_location_id: Optional[str] = None,
    to_container_id: Optional[str] = None,
    generate_cycle_count_on_shortage: bool = False,
    reallocate_short: bool = False,
    reallocate_short_area_id: Optional[str] = None,
    accept_short_as_fulfilment: bool = False,
    shortage_reason: str = "SHORT_PICK",
    picked_serials: Optional[List[str]] = None,
) -> Dict:
    """
    Handle a short pick where the user cannot find enough stock.

    ``picked_serials`` are the serials of the units that were picked, one per
    unit. Each must be the allocated serial line or, for stock without a
    serial, a serial not on hand (stamped); a short pick never swaps.
    """
    if accept_short_as_fulfilment and reallocate_short:
        raise ValueError("A short pick cannot be both accepted and reallocated")
    session = db.session
    from Web.engine.tasks import serial_pick

    scanned_serials = None
    if picked_serials is not None:
        try:
            # Serial locks come before every commitment, allocation and stock lock.
            _, scanned_serials = serial_pick.lock_pick_serials(
                session, [detail_id], serial_pick.picked_serial_list(picked_serials=picked_serials),
            )
        except Exception:
            session.rollback()
            raise
    lock_pick_commitments(session, [detail_id])
    detail = session.query(TaskDetail).filter(TaskDetail.id == detail_id).with_for_update().populate_existing().first()
    
    if not detail:
        raise ValueError(f"Task detail {detail_id} not found")
        
    header = detail.header

    assert_task_wave_released(session, header)
    detail_status = _normalized_status(detail.status)
    header_status = _normalized_status(header.status)
    if header_status == "CANCELLED":
        raise TaskChangedError("This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
    if header_status == "COMPLETE":
        if detail_status in {"COMPLETE", "SHORT"} and detail.actual_quantity is not None:
            result = {
                "status": "already_completed",
                "detail_status": detail_status,
                "header_status": header.status,
                "move_result": None,
                "count_task_header_id": None,
                "count_task_created": False,
            }
            if detail_status == "SHORT":
                result.update(
                    _existing_short_reallocation_result(
                        session,
                        detail=detail,
                        requested_area_id=reallocate_short_area_id,
                    )
                )
            return result
        raise ValueError("Cannot complete a detail under a terminal task header")
    if detail_status == "CANCELLED":
        raise TaskChangedError("This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
    if detail_status == "COMPLETE":
        raise ValueError("Task detail is already complete")
    if detail_status == "SHORT":
        if detail.actual_quantity is None:
            raise ValueError("Task detail is terminal but has no actual_quantity; reconcile it before retrying")
        return {
            "status": "already_completed",
            "detail_status": "SHORT",
            "header_status": header.status,
            "move_result": None,
            "count_task_header_id": None,
            "count_task_created": False,
            **_existing_short_reallocation_result(
                session,
                detail=detail,
                requested_area_id=reallocate_short_area_id,
            ),
        }
    
    if header.user_id and header.user_id != user_id:
        raise ValueError("Task is assigned to another user")
    if (
        reallocate_short
        and to_container_id
        and header.container_id
        and str(to_container_id) != str(header.container_id)
    ):
        raise ValueError(
            "Inline short reallocation must use the tote assigned to the current PICK header"
        )

    actual_qty_decimal = _whole_number_quantity(actual_qty, "actual_qty")
    if actual_qty_decimal < 0:
        raise ValueError("Actual quantity cannot be negative")

    planned_qty = _to_decimal(detail.planned_quantity)
    previously_picked_qty = _to_decimal(detail.actual_quantity)
    remaining_qty = max(Decimal("0"), planned_qty - previously_picked_qty)
    if actual_qty_decimal > remaining_qty:
        raise TaskChangedError(
            f"Cannot pick more than remaining planned quantity ({remaining_qty}); the task may have changed, so refresh it"
        )
    cumulative_picked_qty = previously_picked_qty + actual_qty_decimal
    short_qty = max(Decimal("0"), planned_qty - cumulative_picked_qty)
    if short_qty > 0 and not detail.allocation_id and (accept_short_as_fulfilment or reallocate_short):
        raise ValueError("Accepting or reallocating a pick shortage requires an allocation-backed task")

    source_allocation = None
    source_inventory = None
    source_allocation_template_id = None
    if detail.allocation_id:
        source_allocation, source_inventory = _get_allocation_source(session, detail)
        detail.from_location_id = source_inventory.location_id
        detail.from_container_id = source_inventory.container_id
        source_queue = getattr(source_allocation, "allocation_queue", None)
        if source_queue is None and getattr(source_allocation, "allocation_queue_id", None):
            source_queue = (
                session.query(AllocationQueue)
                .filter(AllocationQueue.id == int(source_allocation.allocation_queue_id))
                .first()
            )
        if source_queue is not None:
            source_allocation_template_id = getattr(source_queue, "allocation_template_id", None)

    # If some quantity was picked, perform the movement (allocation-aware if applicable).
    if actual_qty_decimal > 0:
        effective_to_location = to_location_id or detail.to_location_id
        if not effective_to_location:
            raise ValueError("to_location_id is required to move picked quantity for a short pick")

        dest_container = to_container_id or header.container_id or detail.to_container_id

        # Allocation-backed tasks use the allocation's live inventory row as the
        # source of truth. Capture it onto the task detail before moving any picked
        # quantity so the task keeps an execution snapshot.
        if scanned_serials is not None:
            try:
                if len(scanned_serials) != int(actual_qty_decimal):
                    raise serial_pick.SerialPickError(
                        f"Scan one serial per unit picked: expected {int(actual_qty_decimal)}, "
                        f"got {len(scanned_serials)}"
                    )
                plan = serial_pick.plan_detail_units(
                    session, detail, scanned_serials, user_id=user_id, allow_swaps=False,
                )
                move_result = serial_pick.move_detail_units(
                    session,
                    plan,
                    to_location_id=effective_to_location,
                    to_container=dest_container,
                    change_source="engine.tasks.short_pick_step",
                    reason_code="SHORT_PICK",
                    commit=str(header.task_type or "").upper() == "PICK",
                )
            except Exception:
                session.rollback()
                raise
        elif detail.allocation_id:
            serial_pick.assert_unit_identified(
                session, detail, int(actual_qty_decimal), task_type=str(header.task_type or ""),
            )
            move_result = engine_move_allocated(
                allocation_id=int(detail.allocation_id),
                quantity_to_move=int(actual_qty_decimal),
                to_location_id=effective_to_location,
                to_container=dest_container,
                change_source="engine.tasks.short_pick_step",
                reason_code="SHORT_PICK",
                auto_commit=False,
            )
        else:
            move_result = engine_move_loose(
                require_fulfillable=True,
                from_location_id=detail.from_location_id,
                product_id=detail.product_id,
                to_location_id=effective_to_location,
                quantity_to_move=int(actual_qty_decimal),
                owner_id=getattr(getattr(detail, "orderline", None), "owner_id", None),
                from_container=detail.from_container_id,
                to_container=dest_container,
                change_source="engine.tasks.short_pick_step",
                reason_code="SHORT_PICK",
                auto_commit=False,
            )
    else:
        if scanned_serials:
            raise serial_pick.SerialPickError("No units were picked, so no serials can be scanned")
        move_result = None

    if (
        str(header.task_type or "").upper() == "PICK"
        and scanned_serials is None
        and move_result
        and move_result.get("allocation_id")
        and actual_qty_decimal > 0
    ):
        commit_allocation(session, move_result["allocation_id"])

    # Mark as short
    detail.status = "SHORT"
    detail.actual_quantity = cumulative_picked_qty
    
    # We might want to trigger something here, like releasing the allocation 
    # for the missing quantity, or marking the location for a count task.

    short_reallocation_result: Dict[str, Any] = {
        "short_reallocated": False,
        "short_reallocation_task_header_id": None,
        "short_reallocation_task_detail_ids": [],
        "short_reallocation_area_id": None,
        "short_reallocation_source_locations": [],
        "short_reallocation_message": None,
    }
    hold_result: Dict[str, Any] = {"short_held_quantity": 0, "short_hold_allocation_id": None}

    # If this detail is allocation-backed, release the shorted balance and
    # either replace it inline or re-queue it for normal shortage resolution.
    if detail.allocation_id and short_qty > 0:
        alloc = source_allocation
        if alloc:
            # If we moved some quantity, there may be a remainder allocation created by move_allocated.
            # If no move happened, release this allocation directly.
            remaining_allocation_id = None
            if move_result and move_result.get("remaining_allocation_id"):
                remaining_allocation_id = int(move_result["remaining_allocation_id"])
            # Only the unpicked (ALLOCATED) part is released; picked units stay committed.
            _release_active_allocations(session, [remaining_allocation_id or alloc.id])

        if (
            reallocate_short
            and source_allocation is not None
            and source_inventory is not None
        ):
            try:
                # Allocation rules are already statement-time-bounded. The
                # savepoint ensures a timeout/contention rolls back only the
                # inline attempt, while the recorded short can still proceed.
                with session.begin_nested():
                    short_reallocation_result = _try_reallocate_short(
                        session,
                        detail=detail,
                        header=header,
                        source_allocation=source_allocation,
                        source_inventory=source_inventory,
                        short_qty=short_qty,
                        user_id=user_id,
                        destination_location_id=(to_location_id or detail.to_location_id),
                        destination_container_id=(
                            to_container_id or header.container_id or detail.to_container_id
                        ),
                        requested_area_id=reallocate_short_area_id,
                    )
            except (DBAPIError, InlineShortReallocationTimedOut) as error:
                if isinstance(error, DBAPIError) and not _is_retryable_inline_reallocation_error(error):
                    raise
                short_reallocation_result["short_reallocation_area_id"] = (
                    str(reallocate_short_area_id or "").strip() or None
                )
                short_reallocation_result["short_reallocation_message"] = (
                    "Inline reallocation could not reserve replacement stock promptly; "
                    "the shortage remains queued for normal resolution."
                )

        # Inline reallocation above already excluded this location; holding
        # the missing units stops the queued shortage reserving them again.
        hold_result = _hold_short_pick_stock(
            session,
            source_inventory_id=getattr(source_inventory, "id", None),
            short_qty=short_qty,
            user_id=user_id,
        )

        if accept_short_as_fulfilment:
            from Web.engine.orders import adjust_fulfilment_quantity

            accepted_orderline = (
                session.query(Orderlines)
                .filter(Orderlines.id == detail.orderline_id)
                .with_for_update()
                .first()
            )
            if accepted_orderline is None:
                raise ValueError(f"Orderline {detail.orderline_id} not found")
            adjustment = adjust_fulfilment_quantity(
                detail.orderline_id,
                int(accepted_orderline.fulfilment_quantity or 0) - int(short_qty),
                reason=shortage_reason,
                changed_by_user_id=user_id,
                session=session,
                commit=False,
                recompute=False,
                wave_assignment_id=detail.wave_assignment_id,
            )
            short_reallocation_result["fulfilment_adjustment"] = adjustment
        elif not short_reallocation_result["short_reallocated"]:
            _requeue_short_pick_quantity(
                session,
                detail=detail,
                header=header,
                short_qty=short_qty,
                allocation_template_id=source_allocation_template_id,
            )

    count_task_result = {
        "count_task_header_id": None,
        "count_task_created": False,
    }
    # Held stock is pending a count, so its count is never optional.
    if short_qty > 0 and (generate_cycle_count_on_shortage or hold_result["short_held_quantity"]):
        count_location_id = _resolve_short_pick_count_location(session, detail)
        if not count_location_id:
            raise ValueError("Could not determine the source location for the shortage count task")
        count_task_result = _ensure_location_count_task(
            session,
            location_id=count_location_id,
            source_header=header,
            source_detail=detail,
        )

    # A short step is terminal for the detail; derive the header state through
    # the same transition guard used by normal completion.
    finalize_task_header(session, header)

    session.flush()
    changed_header_ids = [int(header.id)]
    if short_reallocation_result.get("short_reallocation_task_header_id") is not None:
        changed_header_ids.append(int(short_reallocation_result["short_reallocation_task_header_id"]))
    recompute_for_tasks(changed_header_ids)

    if actual_qty_decimal > 0:
        merge_locations = {effective_to_location}
        if detail.from_location_id:
            merge_locations.add(detail.from_location_id)
        for location_id in merge_locations:
            engine_merge_inventory_records(
                location_id,
                change_source="engine.tasks.short_pick_step.merge",
                auto_commit=False,
            )

    session.commit()
    return {
        "status": "short_recorded",
        "detail_status": detail.status,
        "header_status": header.status,
        "move_result": move_result,
        **count_task_result,
        **short_reallocation_result,
        **hold_result,
    }
