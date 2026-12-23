# coding: utf-8
from datetime import datetime
import logging
from typing import List, Optional, Dict
import enum

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from Web.database import db
from Web.models import (
    AllocationQueue,
    AllocationSearchRules,
    Allocations,
    AllocationTemplates,
    Inventory,
    LocationLocks,
    Locations,
    LocationTypes,
    Orderlines,
    Orders,
    QueueStatus,
    utc_now,
)
from Web.api.sql_rule_common import normalize_rule_sql, normalize_timeout_ms, wrap_rule_sql_for_execution
from Web.engine.location_lock import location_lock_blocks_allocation

# ---------------------------------------------------------------------------
#  Constants & logging
# ---------------------------------------------------------------------------
class AllocationLogStatus(enum.Enum): # For Allocations.status
    ALLOCATED = "ALLOCATED"
    COMMITTED = "COMMITTED"


# Both statuses hold stock: committed (picked or packed) units are never free.
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES  # noqa: E402

class AllocationLogType(enum.Enum): # For Allocations.allocation_type
    ORDER = "Order"
    # Add other types like REPLENISHMENT, TRANSFER as needed

class AllocationStrategyType(enum.Enum): # For AllocationQueue.allocation_type (driving logic)
    PICK = "PICK"
    REPLENISH = "REPLENISH"
    # Note: "REPLEN" and "REPLENISHMENT" variants in code will need to map to REPLENISH.

MAX_LOG_LENGTH = 2048  # Max characters for the log field
TRUNCATION_MARKER = "...(log truncated)...\n" # Marker for truncated logs
MAX_ALLOCATION_RULE_CANDIDATES = 500
# Extra candidates fetched beyond the units still needed, for rows skipped
# because another worker holds them or their availability changed.
ALLOCATION_CANDIDATE_PAGE_MARGIN = 50

# Lock contention: another transaction held the order, line or stock. The row
# is skipped for the rest of the run and left UNPROCESSED; the next allocator
# run (the scheduled processor) picks it up. No history is kept or counted.
CONTENTION_SQLSTATES = frozenset({"40P01", "55P03", "40001"})  # deadlock, lock timeout, serialization
# Blocking lock waits on orders and lines fail with 55P03 after this, so they
# count as contention instead of hanging the batch.
ROW_LOCK_TIMEOUT_MS = 5000
STATEMENT_TIMEOUT_SQLSTATE = "57014"


class AllocationRuleError(ValueError):
    """A template, rule or data problem a person has to fix: the row goes to ERROR."""

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Row logging helper
# ---------------------------------------------------------------------------

def _append_log(row: AllocationQueue, message: str, *, flush: bool = True) -> None:
    """Append a UTC-timestamped line to allocation_queue.log (and flush), truncating if too long."""
    stamped_message = f"{datetime.utcnow().isoformat()} | {message}"
    current_log_content = getattr(row, "log", None) or ""

    if current_log_content:
        updated_log = current_log_content + "\n" + stamped_message
    else:
        updated_log = stamped_message
    
    if len(updated_log) > MAX_LOG_LENGTH:
        # Calculate how much of the end of the log to keep
        chars_to_keep_from_end = MAX_LOG_LENGTH - len(TRUNCATION_MARKER)
        if chars_to_keep_from_end < 0: # Should not happen with reasonable MAX_LOG_LENGTH
            chars_to_keep_from_end = 0
        
        # Ensure the latest stamped_message is prioritized in the kept portion
        if len(stamped_message) >= chars_to_keep_from_end:
            # The new message (or its tail) makes up most/all of the allowed space
            kept_end_part = stamped_message[-chars_to_keep_from_end:]
        else:
            # The new message fits; take as much of the preceding log as possible
            needed_from_updated_log_tail = chars_to_keep_from_end
            kept_end_part = updated_log[-needed_from_updated_log_tail:]

        row.log = TRUNCATION_MARKER + kept_end_part
    else:
        row.log = updated_log

    if not flush:
        return
    try:
        db.session.flush()
    except Exception as e:
        logger.error(f"Failed to flush log for AllocationQueue row {row.id}: {e}", exc_info=True)

# ---------------------------------------------------------------------------
#  Helper queries
# ---------------------------------------------------------------------------

def _fetch_pending_rows(
    batch_size: int = 100,
    allocation_type: Optional[str] = None,
    allocation_template_id: Optional[int] = None,
    order_ids: Optional[List[str]] = None,
    orderline_ids: Optional[List[str]] = None,
    exclude_ids: Optional[List[int]] = None,
) -> List[AllocationQueue]:
    """Return a *locked* batch of unprocessed allocation-queue rows only.

    FAILED rows wait for a change that could let them succeed; they are
    reopened by ``Web.engine.allocation.opportunities``, never by a timer here.
    ``exclude_ids`` are rows this run already tried (for example one left
    UNPROCESSED after lock contention), so a run never retries a row itself.
    """
    query = db.session.query(AllocationQueue).filter(
        AllocationQueue.status == QueueStatus.UNPROCESSED,
        AllocationQueue.orderline_id.isnot(None),
        # Requests for an order on hold wait until the hold is lifted.
        AllocationQueue.orderline_id.notin_(
            select(Orderlines.id).join(Orders, Orders.id == Orderlines.order_id)
            .where(Orders.held_at.isnot(None))
        ),
    )
    if exclude_ids:
        query = query.filter(AllocationQueue.id.notin_(list(exclude_ids)))

    if allocation_type:
        query = query.filter(func.upper(AllocationQueue.allocation_type) == str(allocation_type).strip().upper())

    if allocation_template_id is not None:
        query = query.filter(AllocationQueue.allocation_template_id == int(allocation_template_id))

    if order_ids is not None:
        query = query.filter(AllocationQueue.orderline_id.in_(
            db.session.query(Orderlines.id).filter(Orderlines.order_id.in_(order_ids))
        ))

    if orderline_ids is not None:
        query = query.filter(AllocationQueue.orderline_id.in_(list(orderline_ids)))

    rows = (
        # New demand goes ahead of retries at the same priority, so a backlog of
        # out-of-stock lines can never starve freshly queued ones.
        query.order_by(
            AllocationQueue.priority.asc(),
            (AllocationQueue.attempt_count > 0).asc(),
            AllocationQueue.created_at.asc(),
        )
        .limit(batch_size)
        .with_for_update(skip_locked=True)
        .all()
    )

    return rows


def _mark_row_status(row: AllocationQueue, status: QueueStatus) -> None:
    """Update the given queue row status and flush the change."""
    row.status = status
    db.session.flush()


def _normalize_allocation_type(value: Optional[str]) -> str:
    normalized = str(value or AllocationStrategyType.PICK.value).strip().upper()
    if normalized in {"REPLEN", "REPLENISHMENT"}:
        return AllocationStrategyType.REPLENISH.value
    return normalized


def _template_label(template: AllocationTemplates) -> str:
    code = str(getattr(template, "code", "") or "").strip()
    description = str(getattr(template, "description", "") or "").strip()
    if code and description:
        return f"{code} ({description})"
    if code:
        return code
    if description:
        return f"{template.id} ({description})"
    return str(template.id)


def _get_stock_by_lt_flag(
    product_id: str,
    owner_id: str,
    flag_field: str,
    *,
    timeout_cap_ms: Optional[int] = None,
    session=None,
    limit: Optional[int] = None,
    exclude_inventory_ids: Optional[List[int]] = None,
):
    """Return inventory rows anywhere the linked LocationType has `flag_field` == True.

    Ordered by expiry (FEFO, undated last) then creation date. ``limit`` returns
    only the first rows in that order; ``exclude_inventory_ids`` skips rows a
    caller already considered, so it can page through the candidates.
    """
    from Web.engine.inventory.service import get_inventory_adjustment_suspense_location

    work_session = session or db.session
    # Active allocations are summed only for this product and owner's lines,
    # so the candidates need no grouping over every stock line.
    active = (
        work_session.query(
            Allocations.inventory_id.label("inventory_id"),
            func.sum(Allocations.quantity).label("allocated"),
        )
        .join(Inventory, Inventory.id == Allocations.inventory_id)
        .filter(
            Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
            Inventory.product_id == product_id,
            Inventory.owner_id == owner_id,
        )
        .group_by(Allocations.inventory_id)
        .subquery()
    )
    available = Inventory.quantity - func.coalesce(active.c.allocated, 0)
    suspense_location_id = get_inventory_adjustment_suspense_location(work_session)
    q = (
        work_session.query(
            Inventory.id.label("inventory_id"),
            available.label("available_quantity"),
            Inventory.expiry_date,
            Inventory.creation_date,
        )
        .join(Locations, Inventory.location_id == Locations.id)
        .join(LocationTypes, Locations.location_type_id == LocationTypes.id)
        .outerjoin(LocationLocks, Locations.location_lock_id == LocationLocks.id)
        .outerjoin(active, active.c.inventory_id == Inventory.id)
        .filter(
            getattr(LocationTypes, flag_field) == True,
            Inventory.product_id == product_id,
            Inventory.owner_id == owner_id,
            or_(
                Locations.location_lock_id.is_(None),
                and_(
                    LocationLocks.status == "ACTIVE",
                    LocationLocks.out_lock.is_(False),
                ),
            ),
            Inventory.quantity > 0,
            Inventory.condition.has(allocatable=True),
            available > 0,
        )
        .order_by(Inventory.expiry_date.asc().nulls_last(), Inventory.creation_date.asc())
    )
    if suspense_location_id:
        q = q.filter(Inventory.location_id != suspense_location_id)
    if exclude_inventory_ids:
        q = q.filter(Inventory.id.notin_(list(exclude_inventory_ids)))
    if limit is not None:
        q = q.limit(int(limit))
    if timeout_cap_ms is None:
        return q.all()

    timeout_ms = max(int(timeout_cap_ms), 100)
    try:
        work_session.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))
        return q.all()
    finally:
        try:
            work_session.execute(text("SET LOCAL statement_timeout = 0"))
        except Exception:
            # A statement timeout leaves the savepoint failed until its caller
            # rolls it back; the inline short flow owns that savepoint.
            pass


# ---------------------------------------------------------------------------
#  Template resolution helpers
# ---------------------------------------------------------------------------

def _resolve_template(row: AllocationQueue):
    """Return (template | None, log_msg)."""
    if row.allocation_template_id:
        template = AllocationTemplates.query.get(row.allocation_template_id)
        if not template:
            raise AllocationRuleError(f"Allocation template id {row.allocation_template_id} not found.")
        if not template.is_active:
            raise AllocationRuleError(f"Allocation template '{_template_label(template)}' is inactive.")
        return template, f"Using allocation template {_template_label(template)}."

    return None, "No allocation template specified; will fallback by allocation_type."


def _get_sequence_search_rule(template_step) -> AllocationSearchRules:
    rule = getattr(template_step, "allocation_search_rule", None)
    if not rule:
        raise AllocationRuleError(f"Allocation template step {template_step.id} has no search rule.")
    if not rule.is_active:
        raise AllocationRuleError(f"Allocation search rule '{rule.code}' is inactive")
    return rule


def _execute_allocation_search_rule(
    row: AllocationQueue,
    rule: AllocationSearchRules,
    *,
    timeout_cap_ms: Optional[int] = None,
    session=None,
) -> List[int]:
    sql_query = normalize_rule_sql(rule.sql_query)
    timeout_ms = normalize_timeout_ms(rule.timeout_ms)
    if timeout_cap_ms is not None:
        timeout_ms = min(timeout_ms, max(int(timeout_cap_ms), 100))
    execution_sql = wrap_rule_sql_for_execution(
        sql_query,
        limit=MAX_ALLOCATION_RULE_CANDIDATES,
        alias="allocation_search_result",
    )

    result = None
    work_session = session or db.session
    try:
        work_session.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))
        result = work_session.execute(text(execution_sql), {"allocation_queue_id": int(row.id)})
        rows = result.fetchall()
        columns = list(result.keys())
    except SQLAlchemyError as error:
        # Mark it as the rule's failure: the row goes to ERROR, and the run
        # carries on with other rows.
        error.allocation_rule_code = rule.code
        raise
    finally:
        if result is not None:
            result.close()
        try:
            work_session.execute(text("SET LOCAL statement_timeout = 0"))
        except Exception:
            pass

    if rows and "inventory_id" not in columns:
        raise AllocationRuleError(f"Allocation search rule '{rule.code}' must return an 'inventory_id' column")

    candidate_inventory_ids = []
    seen_inventory_ids = set()
    for result_row in rows:
        inventory_id = result_row._mapping.get("inventory_id")
        if inventory_id is None:
            raise AllocationRuleError(f"Allocation search rule '{rule.code}' returned an empty 'inventory_id'")
        try:
            normalized_inventory_id = int(inventory_id)
        except (TypeError, ValueError) as error:
            raise AllocationRuleError(f"Allocation search rule '{rule.code}' returned invalid inventory_id '{inventory_id}'") from error
        if normalized_inventory_id in seen_inventory_ids:
            continue
        seen_inventory_ids.add(normalized_inventory_id)
        candidate_inventory_ids.append(normalized_inventory_id)

    return candidate_inventory_ids


def _get_locked_inventory_available_quantity(
    inventory_id: int,
    product_id: str,
    owner_id: str,
    *,
    skip_locked: bool = False,
    excluded_location_id: Optional[str] = None,
    session=None,
):
    work_session = session or db.session
    query = work_session.query(Inventory).filter(Inventory.id == inventory_id)
    if excluded_location_id:
        query = query.join(Locations, Inventory.location_id == Locations.id)
        query = query.filter(Inventory.location_id != excluded_location_id)
    inventory_row = query.with_for_update(
        skip_locked=skip_locked,
        of=Inventory,
    ).populate_existing().first()
    if not inventory_row:
        return None, 0
    if str(inventory_row.product_id) != str(product_id):
        return inventory_row, 0
    if str(inventory_row.owner_id) != str(owner_id):
        return inventory_row, 0
    from Web.engine.inventory.conditions import is_fulfillable
    if not is_fulfillable(work_session, inventory_row):
        return inventory_row, 0
    location = getattr(inventory_row, "location", None)
    if location is None:
        location = work_session.query(Locations).filter(Locations.id == inventory_row.location_id).first()
    if location is not None and location_lock_blocks_allocation(getattr(location, "location_lock", None)):
        return inventory_row, 0

    allocated_quantity = (
        work_session.query(func.coalesce(func.sum(Allocations.quantity), 0))
        .filter(
            Allocations.inventory_id == inventory_id,
            Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
        )
        .scalar()
        or 0
    )
    available_quantity = max(int(inventory_row.quantity or 0) - int(allocated_quantity), 0)
    return inventory_row, available_quantity


def _build_allocation(row: AllocationQueue, orderline: Orderlines, inventory_id: int, quantity: int) -> Allocations:
    return Allocations(
        allocation_type=AllocationLogType.ORDER.value,
        inventory_id=inventory_id,
        quantity=quantity,
        allocation_date=utc_now(),
        status=AllocationLogStatus.ALLOCATED.value,
        orderline_id=orderline.id if orderline else None,
        allocation_queue_id=row.id,
        wave_assignment_id=getattr(row, "wave_assignment_id", None),
    )


def _plan_and_allocate(row: AllocationQueue, orderline: Orderlines, steps, quantity_needed: int):
    """Plan with the shared planner, then reserve the planned stock."""
    from Web.engine.allocation.planning import plan_candidates

    plan = plan_candidates(
        db.session,
        product_id=orderline.product_id,
        owner_id=orderline.owner_id,
        quantity=quantity_needed,
        steps=steps,
        log=lambda message: _append_log(row, message),
    )
    for inventory_row, quantity in plan.lines:
        db.session.add(_build_allocation(row, orderline, int(inventory_row.id), quantity))
    return plan


def plan_steps_for_row(row: AllocationQueue, template: Optional[AllocationTemplates], *, default_flag: str,
                       quantity_needed: int, product_id: str, owner_id: str):
    """The planner steps for one queue row: its template's rules, or the default search.

    Shared by order lines (default ``pick_from``) and replenishment
    (default ``replenish_from``), so both follow the same step rules, locking
    and rechecks. Template and rule problems raise ``AllocationRuleError``.
    """
    from Web.engine.allocation.planning import PlanStep

    if template is not None and template.sequences:
        def search(template_step, step_label):
            def candidates():
                search_rule = _get_sequence_search_rule(template_step)
                _append_log(row, f"Evaluating template step {step_label} via allocation search rule '{search_rule.code}'.")
                return [(inventory_id, None) for inventory_id in _execute_allocation_search_rule(row, search_rule)]
            return candidates

        steps = []
        for template_step in sorted(template.sequences, key=lambda step: step.sequence):
            step_label = str(template_step.step_name or f"Step {template_step.sequence}")
            steps.append(PlanStep(
                candidates=search(template_step, step_label),
                progression_mode=str(template_step.progression_mode or "CONTINUE_IF_REMAINING").strip().upper(),
                must_fully_allocate=bool(template_step.must_fully_allocate),
                label=step_label,
            ))
        return steps

    # Search availability is only a hint: the planner locks and rechecks
    # each candidate. Candidates come in pages, in search order, sized to
    # what is needed, so a product with many lines is not read whole.
    page_size = int(quantity_needed) + ALLOCATION_CANDIDATE_PAGE_MARGIN

    def pages():
        considered: List[int] = []
        while True:
            stock_rows = _get_stock_by_lt_flag(
                product_id, owner_id, default_flag,
                limit=page_size, exclude_inventory_ids=considered,
            )
            for stock in stock_rows:
                considered.append(int(stock.inventory_id))
                yield int(stock.inventory_id), int(stock.available_quantity or 0)
            if len(stock_rows) < page_size:
                return

    return [PlanStep(candidates=pages, label=f"default {default_flag} search")]


def _allocate_via_template_rules(row: AllocationQueue, orderline: Orderlines, template: AllocationTemplates, quantity_needed: int):
    steps = plan_steps_for_row(
        row, template, default_flag="pick_from", quantity_needed=quantity_needed,
        product_id=orderline.product_id, owner_id=orderline.owner_id,
    )
    plan = _plan_and_allocate(row, orderline, steps, quantity_needed)
    if plan.stopped_at is not None:
        return False, (
            f"Step {plan.stopped_at} requires full allocation but only partial stock "
            f"available for orderline {orderline.id}."
        ), plan
    if plan.remaining == 0:
        return True, "Allocated successfully via template.", plan
    return False, "Not enough stock after evaluating all template steps.", plan


# ---------------------------------------------------------------------------
#  Allocation primitives
# ---------------------------------------------------------------------------

def remaining_orderline_quantity(orderline: Orderlines) -> int:
    """Unassigned demand still uncovered by preallocated stock."""
    from Web.engine.waves.demand import unassigned_demand

    demand = unassigned_demand(orderline_ids=[orderline.id]).subquery()
    return int(db.session.query(demand.c.unallocated_quantity).scalar() or 0)


def remaining_request_quantity(row: AllocationQueue, orderline: Orderlines) -> int:
    """Calculate the queue owner's current shortage, never the whole line."""
    assignment_id = getattr(row, "wave_assignment_id", None)
    if assignment_id is None:
        return remaining_orderline_quantity(orderline)
    from Web.models import WaveOrderlines, Waves
    from Web.engine.waves.demand import assignment_demand

    assignment = db.session.query(WaveOrderlines).filter_by(id=assignment_id).with_for_update().populate_existing().first()
    if assignment is None or assignment.orderline_id != orderline.id:
        raise ValueError("Allocation request has an invalid wave assignment")
    wave = db.session.get(Waves, assignment.wave_id)
    if assignment.settled_at is not None or wave is None or wave.cancelled_at is not None:
        return 0
    demand = assignment_demand(assignment_ids=[assignment_id]).subquery()
    return int(db.session.query(demand.c.unallocated_quantity).scalar() or 0)


class AllocationOutcome(tuple):
    """``(success, message)`` plus the queue status the attempt leaves the row in.

    COMPLETED: demand covered, or nothing left to allocate (line or order gone).
    FAILED:    not enough stock; the row waits for a change that could help.
    ERROR:     a template, rule or data problem a person has to fix.
    """

    def __new__(cls, success: bool, message: str, status: QueueStatus):
        outcome = super().__new__(cls, (bool(success), message))
        outcome.status = status
        return outcome


def _allocated(message: str) -> AllocationOutcome:
    return AllocationOutcome(True, message, QueueStatus.COMPLETED)


def _closed(message: str) -> AllocationOutcome:
    return AllocationOutcome(False, message, QueueStatus.COMPLETED)


def _short(message: str) -> AllocationOutcome:
    return AllocationOutcome(False, message, QueueStatus.FAILED)


def _error(message: str) -> AllocationOutcome:
    return AllocationOutcome(False, message, QueueStatus.ERROR)


def _short_or_contended(row: AllocationQueue, plan, message: str) -> AllocationOutcome:
    """Short of stock: FAILED, unless stock was skipped because it was in use.

    Stock another transaction held may be free a moment later, and no stock
    change will fire for it, so the row is left UNPROCESSED for the next
    allocator run instead. The request asks for what is still missing.
    """
    remaining = int(getattr(plan, "remaining", 0) or 0)
    if remaining > 0:
        row.requested_quantity = remaining
    if getattr(plan, "skipped_in_use", 0):
        return AllocationOutcome(
            False,
            f"{remaining} unit(s) still to allocate, but {plan.skipped_in_use} candidate stock line(s) were in use "
            "by another transaction; skipped until the next allocator run.",
            QueueStatus.UNPROCESSED,
        )
    return _short(message)


def _allocate_to_orderline(row: AllocationQueue, orderline: Orderlines) -> AllocationOutcome:
    """Try to fully allocate the given orderline; see ``AllocationOutcome``."""
    if orderline is None:
        return _closed("Orderline no longer exists; nothing to allocate.")
    # Serialize demand calculations for duplicate queue entries, and read the
    # cancellation state under the same order lock used by lifecycle updates.
    order = (
        db.session.query(Orders)
        .filter(Orders.id == orderline.order_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if order is None:
        return _closed("Parent order no longer exists; nothing to allocate.")
    if order.cancelled_at is not None or str(order.status or "").strip().upper() == "CANCELLED":
        return _closed("Cancelled orders cannot be allocated; closing the request.")
    if order.held_at is not None:
        return AllocationOutcome(False, "Order is on hold; waiting for it to be taken off hold.", QueueStatus.UNPROCESSED)
    orderline = db.session.query(Orderlines).filter_by(id=orderline.id).with_for_update().populate_existing().one()
    try:
        from Web.engine.waves.demand import validate_line_commitments
        validate_line_commitments(db.session, [orderline.id])
        qty_needed = remaining_request_quantity(row, orderline)
    except ValueError as error:
        return _error(str(error))
    if qty_needed < 0:
        return _error("Allocation demand is inconsistent: reserved or shipped stock exceeds the owner's target.")
    row.requested_quantity = qty_needed
    if qty_needed <= 0:
        return _allocated("No outstanding allocation demand: covered by active allocations or completed shipments.")
    if str(row.owner_id) != str(orderline.owner_id):
        return _error(f"Allocation queue owner {row.owner_id} does not match orderline owner {orderline.owner_id}.")

    try:
        template, template_msg = _resolve_template(row)
    except ValueError as error:
        return _error(str(error))
    _append_log(row, template_msg)

    if template and template.sequences:
        try:
            success, message, plan = _allocate_via_template_rules(row, orderline, template, qty_needed)
        except ValueError as error:
            return _error(str(error))
        return _allocated(message) if success else _short_or_contended(row, plan, message)

    # No template: fallback by allocation_type flag
    raw_alloc_type = _normalize_allocation_type(row.allocation_type)
    if raw_alloc_type == AllocationStrategyType.PICK.value:
        strategy, flag_field = AllocationStrategyType.PICK, "pick_from"
    elif raw_alloc_type == AllocationStrategyType.REPLENISH.value:
        strategy, flag_field = AllocationStrategyType.REPLENISH, "replenish_from"
    else:
        return _error(f"Unknown allocation_type '{row.allocation_type}'.")

    steps = plan_steps_for_row(
        row, None, default_flag=flag_field, quantity_needed=qty_needed,
        product_id=orderline.product_id, owner_id=orderline.owner_id,
    )
    plan = _plan_and_allocate(row, orderline, steps, qty_needed)
    if plan.remaining == 0:
        return _allocated(f"Allocated via fallback strategy: {strategy.value}.")
    return _short_or_contended(row, plan, f"Not enough stock for fallback strategy: {strategy.value}.")


# ---------------------------------------------------------------------------
#  Queue processing
# ---------------------------------------------------------------------------

def _process_queue_row(row: AllocationQueue) -> AllocationOutcome:
    """Process a single queue row and leave it in the outcome's status."""
    _mark_row_status(row, QueueStatus.PROCESSING)

    # Currently, only orderline-based rows are handled.
    if row.orderline_id:
        outcome = _allocate_to_orderline(row, row.orderline)
    else:
        outcome = _error("No handler for queue row (orderline_id is NULL).")
        logger.warning(outcome[1])
    _append_log(row, outcome[1])
    _mark_row_status(row, outcome.status)
    return outcome


# Rows fetched and committed together. Each chunk is one transaction, so the
# order, order-line and stock locks of a row are held only until its chunk
# commits, never for a whole batch.
ALLOCATION_CHUNK_SIZE = 20


def _record_attempt(row: AllocationQueue) -> None:
    """Count every attempt, over the row's whole life (kept when the attempt rolls back)."""
    row.attempt_count = int(row.attempt_count or 0) + 1
    row.last_attempt_at = utc_now()
    db.session.flush()


def _sqlstate(error: Exception) -> Optional[str]:
    return getattr(getattr(error, "orig", None), "pgcode", None)


def _record_database_error(row: AllocationQueue, error: SQLAlchemyError) -> QueueStatus:
    """Leave the row as the database error says: retry contention, ERROR otherwise."""
    code = _sqlstate(error)
    if code in CONTENTION_SQLSTATES:
        status = QueueStatus.UNPROCESSED
        message = (
            "Lock contention: another transaction held this order, line or stock; skipped until the next "
            f"allocator run. ({getattr(error, 'orig', error)})"
        )
    elif code == STATEMENT_TIMEOUT_SQLSTATE and getattr(error, "allocation_rule_code", None):
        status = QueueStatus.ERROR
        message = (
            f"Allocation search rule '{error.allocation_rule_code}' timed out: the rule took longer than its "
            f"timeout. Speed up the rule or raise its timeout, then retry. ({getattr(error, 'orig', error)})"
        )
    elif getattr(error, "allocation_rule_code", None):
        status = QueueStatus.ERROR
        message = f"Allocation search rule '{error.allocation_rule_code}' failed; fix its SQL, then retry: {getattr(error, 'orig', error)}"
    elif code == STATEMENT_TIMEOUT_SQLSTATE:
        status = QueueStatus.ERROR
        message = (
            "Allocation search timed out: the rule took longer than its timeout. "
            f"Speed up the rule or raise its timeout, then retry. ({getattr(error, 'orig', error)})"
        )
    else:
        status = QueueStatus.ERROR
        message = f"SQL error: {error}"
    _mark_row_status(row, status)
    _append_log(row, message)
    return status


def _lock_chunk_demand(rows: List[AllocationQueue], counts: Dict[str, int]) -> List[AllocationQueue]:
    """Lock the chunk's orders, then its order lines, each in one sorted statement.

    Every other writer takes orders and lines sorted by id, then waves (see
    ``Web.engine.inventory.locking``). Locking them one row at a time in queue
    order deadlocked with pickers, shippers and other allocator runs. With
    SKIP LOCKED the allocator never waits: rows whose order or line is busy
    stay UNPROCESSED for the next run, without counting an attempt.
    """
    line_ids = sorted({row.orderline_id for row in rows if row.orderline_id})
    if not line_ids:
        return rows
    order_ids = {
        order_id for (order_id,) in db.session.query(Orders.id).join(
            Orderlines, Orderlines.order_id == Orders.id,
        ).filter(Orderlines.id.in_(line_ids)).order_by(Orders.id).with_for_update(
            of=Orders, skip_locked=True,
        ).all()
    }
    locked_line_ids = {
        line_id for (line_id,) in db.session.query(Orderlines.id).filter(
            Orderlines.id.in_(line_ids), Orderlines.order_id.in_(order_ids),
        ).order_by(Orderlines.id).with_for_update(skip_locked=True).all()
    } if order_ids else set()
    # A row whose line was deleted has nothing to lock; let it close normally.
    existing_line_ids = {
        line_id for (line_id,) in db.session.query(Orderlines.id).filter(Orderlines.id.in_(line_ids)).all()
    }
    ready = []
    for row in rows:
        if row.orderline_id in locked_line_ids or row.orderline_id not in existing_line_ids:
            ready.append(row)
            continue
        _append_log(row, "Lock contention: another transaction held this order or line; "
                         "skipped until the next allocator run.")
        counts["failed_count"] += 1
    return ready


def _process_chunk(rows: List[AllocationQueue]) -> Dict[str, int]:
    # errors_encountered: faults to look at (unexpected exceptions, unknown SQL
    # errors); they end an execution run. error_rows: rows left in ERROR.
    counts = {"succeeded_count": 0, "failed_count": 0, "errors_encountered": 0, "error_rows": 0}
    # Blocking waits for an order or line lock fail fast as contention.
    db.session.execute(text(f"SET LOCAL lock_timeout = {int(ROW_LOCK_TIMEOUT_MS)}"))
    rows = _lock_chunk_demand(rows, counts)

    for row in rows:
        _record_attempt(row)
        try:
            with db.session.begin_nested():
                outcome = _process_queue_row(row)
            if outcome[0]:
                counts["succeeded_count"] += 1
            else:
                counts["failed_count"] += 1
                if outcome.status == QueueStatus.ERROR:
                    counts["error_rows"] += 1
        except SQLAlchemyError as e:
            contention = _sqlstate(e) in CONTENTION_SQLSTATES
            (logger.warning if contention else logger.error)(
                f"DB error processing AllocationQueue row {row.id}: {e}", exc_info=not contention,
            )
            status = None
            try:
                with db.session.begin_nested():
                    status = _record_database_error(row, e)
            except Exception:
                logger.error(f"Failed to record the error on AllocationQueue row {row.id}.", exc_info=True)
            counts["failed_count"] += 1
            if status == QueueStatus.ERROR:
                counts["error_rows"] += 1
            # An unknown SQL error is a fault; contention, slow or broken rules are not.
            if (_sqlstate(e) not in CONTENTION_SQLSTATES and _sqlstate(e) != STATEMENT_TIMEOUT_SQLSTATE
                    and not getattr(e, "allocation_rule_code", None)):
                counts["errors_encountered"] += 1
        except Exception as e:
            logger.error(f"Error processing AllocationQueue row {row.id}: {e}", exc_info=True)
            try:
                with db.session.begin_nested():
                    _append_log(row, f"CRITICAL ERROR: {e}")
                    _mark_row_status(row, QueueStatus.ERROR)
            except Exception:
                logger.error(f"Failed to mark AllocationQueue row {row.id} as ERROR after unexpected exception.", exc_info=True)
            counts["failed_count"] += 1
            counts["errors_encountered"] += 1
            counts["error_rows"] += 1

    # Refresh derived order/wave status for these lines. A failure here must
    # never cost the chunk's allocations, so it runs in its own savepoint.
    touched_orderline_ids = [row.orderline_id for row in rows if row.orderline_id]
    if touched_orderline_ids:
        try:
            with db.session.begin_nested():
                from Web.engine.lifecycle import recompute_for_orderlines

                recompute_for_orderlines(touched_orderline_ids)
        except Exception as e:
            logger.warning(f"Lifecycle recompute after allocation chunk failed (non-fatal): {e}", exc_info=True)
    return counts


# ---------------------------------------------------------------------------
#  Main entrypoint
# ---------------------------------------------------------------------------

def allocate_orders(
    batch_size: int = 100,
    allocation_type: Optional[str] = None,
    allocation_template_id: Optional[int] = None,
    order_ids: Optional[List[str]] = None,
    orderline_ids: Optional[List[str]] = None,
    chunk_size: int = ALLOCATION_CHUNK_SIZE,
) -> Dict[str, int]:
    """Process up to ``batch_size`` pending allocation-queue entries.

    Rows are fetched with SKIP LOCKED and committed in chunks of
    ``chunk_size``. The report counts only rows whose chunk committed; a chunk
    whose commit fails is rolled back, counted as an error and ends the run.
    """
    report = {
        "rows_considered_in_batch": 0,
        "succeeded_count": 0,
        "failed_count": 0,
        "errors_encountered": 0,
        "error_rows": 0,
    }
    filters = {
        "allocation_type": allocation_type,
        "allocation_template_id": allocation_template_id,
        **({"order_ids": order_ids} if order_ids is not None else {}),
        **({"orderline_ids": orderline_ids} if orderline_ids is not None else {}),
    }
    remaining = int(batch_size)
    tried: List[int] = []  # never retry a row within one run (e.g. after contention)
    while remaining > 0:
        try:
            rows = _fetch_pending_rows(batch_size=min(int(chunk_size), remaining), exclude_ids=tried, **filters)
            tried.extend(int(row.id) for row in rows)
            if not rows:
                if report["rows_considered_in_batch"] == 0:
                    logger.info("No pending allocation queue entries to process.")
                break
            counts = _process_chunk(rows)
            db.session.commit()
        except SQLAlchemyError as e:
            db.session.rollback()
            logger.error(f"Database error during allocation processing: {e}", exc_info=True)
            report["errors_encountered"] += 1
            break
        except Exception as e:
            db.session.rollback()
            logger.error(f"Unexpected error during allocation processing: {e}", exc_info=True)
            report["errors_encountered"] += 1
            break
        report["rows_considered_in_batch"] += len(rows)
        for key, value in counts.items():
            report[key] += value
        remaining -= len(rows)
        if len(rows) < min(int(chunk_size), remaining + len(rows)):
            break  # the queue had no more matching rows
    logger.info(
        f"Allocation batch summary: {report['rows_considered_in_batch']} considered, "
        f"{report['succeeded_count']} succeeded, {report['failed_count']} failed, "
        f"{report['errors_encountered']} errors during row processing."
    )
    return report
