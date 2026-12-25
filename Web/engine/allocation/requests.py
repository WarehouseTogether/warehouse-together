"""Reusable allocation requests and bounded queue execution."""
import json

from sqlalchemy import func
from Web.database import db
from Web.models import (
    ACTIVE_QUEUE_STATUSES, HOLDING_QUEUE_STATUSES, AllocationQueue, AllocationTemplates, GlobalSettings, Orderlines,
    Orders, QueueStatus, WaveOrderlines, Waves,
)

# JSON object: wave strategy ID -> allocation template code. Strategies not
# named here use the default search of the pick faces.
WAVE_TEMPLATES_SETTING = "wave_allocation_templates"


def wave_template_ids(assignment_ids):
    """The allocation template each wave assignment's strategy uses, where one is set."""
    if not assignment_ids:
        return {}
    setting = db.session.query(GlobalSettings.value).filter(GlobalSettings.key == WAVE_TEMPLATES_SETTING).scalar()
    if not str(setting or "").strip():
        return {}
    try:
        codes = json.loads(setting)
    except ValueError as error:
        raise ValueError(f"Global setting {WAVE_TEMPLATES_SETTING} is not valid JSON") from error
    if not isinstance(codes, dict):
        raise ValueError(f"Global setting {WAVE_TEMPLATES_SETTING} must map wave strategies to allocation templates")
    strategies = dict(
        db.session.query(WaveOrderlines.id, Waves.wave_strategy_id)
        .join(Waves, Waves.id == WaveOrderlines.wave_id)
        .filter(WaveOrderlines.id.in_(assignment_ids), Waves.wave_strategy_id.in_(list(codes)))
        .all()
    )
    templates = dict(
        db.session.query(AllocationTemplates.code, AllocationTemplates.id)
        .filter(AllocationTemplates.code.in_({codes[strategy] for strategy in strategies.values()}))
        .all()
    )
    for strategy in strategies.values():
        if codes[strategy] not in templates:
            raise ValueError(f"Wave strategy {strategy} uses allocation template {codes[strategy]}, which was not found")
    return {assignment_id: templates[codes[strategy]] for assignment_id, strategy in strategies.items()}


def queue_orders(order_ids=None, *, orderline_ids=None, assignment_ids=None, priority=50,
                 retry_failed=False, allocation_template_id=None, allocation_type="PICK"):
    """Queue assignment shortages and unassigned demand under order/line locks.

    Callers own the transaction. Never wait for a worker's queue lock while
    holding an order lock. Assignment requests cannot spill into another wave.
    """
    from Web.engine.waves.demand import assignment_demand, unassigned_demand, validate_line_commitments

    if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 32767:
        raise ValueError("priority must be an integer between 0 and 32767")
    if assignment_ids is not None:
        if not assignment_ids:
            raise ValueError("Provide at least one assignment ID")
        assignment_ids = list(dict.fromkeys(assignment_ids))
        assignments = db.session.query(WaveOrderlines).filter(WaveOrderlines.id.in_(assignment_ids)).all()
        if {row.id for row in assignments} != set(assignment_ids):
            raise ValueError("One or more wave assignments were not found")
        selected_lines = {row.orderline_id for row in assignments}
        if orderline_ids is not None and not selected_lines.issubset(set(orderline_ids)):
            raise ValueError("Assignment does not belong to the selected order lines")
        orderline_ids = list(selected_lines)
    if orderline_ids is not None:
        if not orderline_ids:
            raise ValueError("Provide at least one order-line ID")
        lines = db.session.query(Orderlines.id, Orderlines.order_id).filter(Orderlines.id.in_(orderline_ids)).all()
        if {line[0] for line in lines} != set(orderline_ids):
            raise ValueError("One or more order lines were not found")
        derived_orders = {line[1] for line in lines}
        if order_ids is not None and not derived_orders.issubset(set(order_ids)):
            raise ValueError("Assignment does not belong to the selected orders")
        order_ids = sorted(derived_orders)
    if not isinstance(order_ids, (list, tuple)) or not order_ids:
        raise ValueError("Provide at least one order ID")
    order_ids = list(dict.fromkeys(str(value).strip() for value in order_ids))
    if any(not value for value in order_ids):
        raise ValueError("Order IDs must not be empty")
    orders = Orders.query.filter(Orders.id.in_(order_ids)).order_by(Orders.id).with_for_update().populate_existing().all()
    missing = sorted(set(order_ids) - {order.id for order in orders})
    if missing:
        raise ValueError(f"Orders not found: {', '.join(missing)}")
    if any(order.cancelled_at is not None or (order.status or '').upper() == 'CANCELLED' for order in orders):
        raise ValueError("Cancelled orders cannot be queued for allocation")
    if allocation_template_id is not None and db.session.get(AllocationTemplates, allocation_template_id) is None:
        raise ValueError("Allocation template not found")
    line_query = Orderlines.query.filter(Orderlines.order_id.in_(order_ids))
    if orderline_ids is not None:
        line_query = line_query.filter(Orderlines.id.in_(orderline_ids))
    lines = line_query.order_by(Orderlines.id).with_for_update().populate_existing().all()
    line_map = {line.id: line for line in lines}
    validate_line_commitments(db.session, line_map)
    demand = assignment_demand(orderline_ids=list(line_map), assignment_ids=assignment_ids).subquery()
    targets = [(row.orderline_id, row.wave_assignment_id, int(row.unallocated_quantity))
               for row in db.session.query(demand).join(WaveOrderlines, WaveOrderlines.id == demand.c.wave_assignment_id)
               .join(Waves, Waves.id == WaveOrderlines.wave_id)
               .filter(WaveOrderlines.settled_at.is_(None), Waves.cancelled_at.is_(None)).all()]
    if assignment_ids is None:
        unassigned = unassigned_demand(orderline_ids=list(line_map)).subquery()
        targets += [(row.orderline_id, None, int(row.unallocated_quantity))
                    for row in db.session.query(unassigned).all()]
    wave_templates = {} if allocation_template_id is not None else wave_template_ids(
        [assignment_id for _, assignment_id, _ in targets if assignment_id is not None])
    result = {'order_ids': order_ids, 'total_orderlines': len(lines), 'already_queued': 0,
              'newly_queued': 0, 'retried': 0, 'queue_ids': []}
    for line_id, assignment_id, remaining in targets:
        if remaining < 0:
            raise ValueError(f"Allocation demand is inconsistent for order line {line_id}")
        # An ERROR or HELD row holds its line until someone retries, releases
        # or dismisses it, so a new request never opens beside it.
        query = AllocationQueue.query.filter(AllocationQueue.orderline_id == line_id,
            AllocationQueue.wave_assignment_id == assignment_id,
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES) + list(HOLDING_QUEUE_STATUSES)))
        row = query.order_by(AllocationQueue.id.desc()).with_for_update(skip_locked=True).populate_existing().first()
        owns_lock = row is not None
        if row is None:
            row = query.order_by(AllocationQueue.id.desc()).populate_existing().first()
        if row:
            if retry_failed and row.status in (QueueStatus.FAILED, QueueStatus.ERROR, QueueStatus.HELD) and owns_lock:
                if remaining:
                    reopen_queue_row(
                        row,
                        "Released from hold" if row.status == QueueStatus.HELD else "Retry requested for this order line",
                        requested_quantity=remaining,
                    )
                else:
                    row.requested_quantity = 0
                    row.status = QueueStatus.COMPLETED
                result['retried'] += 1
            else:
                result['already_queued'] += 1
            result['queue_ids'].append(row.id)
            continue
        if remaining == 0:
            continue
        line = line_map[line_id]
        if not line.owner_id:
            raise ValueError(f"Order line {line.id} has no stock owner")
        template_id = allocation_template_id or wave_templates.get(assignment_id)
        row = AllocationQueue(product_id=line.product_id, owner_id=line.owner_id,
            requested_quantity=remaining, orderline_id=line.id, wave_assignment_id=assignment_id,
            allocation_type=allocation_type, priority=priority,
            allocation_template_id=template_id, status=QueueStatus.UNPROCESSED)
        db.session.add(row)
        db.session.flush()
        from .allocate_orders import _append_log
        _append_log(row, f"Queued for allocation: {remaining} unit(s), type {allocation_type}, priority {priority}"
                    + (f", template {template_id}" if template_id else ""), flush=False)
        result['queue_ids'].append(row.id)
        result['newly_queued'] += 1
    db.session.flush()
    # Allocate what was just queued (or retried) straight after the commit,
    # instead of waiting for the processor's next run.
    to_allocate = [
        queue_id for queue_id in result['queue_ids']
        if (row := db.session.get(AllocationQueue, queue_id)) is not None and row.status == QueueStatus.UNPROCESSED
    ]
    if to_allocate:
        from .opportunities import register_allocation_opportunity
        register_allocation_opportunity(db.session, "Queued for allocation", queue_ids=to_allocate)
    return result


def reopen_queue_row(row, reason, *, requested_quantity=None):
    """Put a FAILED, ERROR or COMPLETED row back in the queue, keeping its rules.

    The attempt count is a lifetime total and carries on; the log says why
    the row was reopened. The allocator recalculates the demand under
    the order-line lock before it allocates, so ``requested_quantity`` is only
    the best current figure.
    """
    from .allocate_orders import _append_log

    previous = getattr(row.status, "name", row.status)
    row.status = QueueStatus.UNPROCESSED
    if requested_quantity is not None:
        row.requested_quantity = int(requested_quantity)
    # The caller's session flushes it; never flush a different session here.
    _append_log(row, f"Reopened (was {previous}): {reason}", flush=False)
    return row


def recover_abandoned_requests(session, cutoff, limit=100):
    """The allocator owns a row lock through commit. Never take work from a live allocator."""
    rows = (session.query(AllocationQueue)
            .filter(AllocationQueue.status == QueueStatus.PROCESSING,
                    AllocationQueue.orderline_id.isnot(None),
                    func.coalesce(AllocationQueue.last_attempt_at, AllocationQueue.created_at) < cutoff)
            .order_by(AllocationQueue.id).limit(limit).with_for_update(skip_locked=True).all())
    for row in rows:
        reopen_queue_row(row, "Recovered abandoned allocation attempt")
    return len(rows)


def execute_queue(*, batch_size=100, max_batches=1, retry_failed=False, allocation_type=None,
                  allocation_template_id=None, order_ids=None, processor=None):
    """Run bounded work over UNPROCESSED rows.

    FAILED rows are not retried on a timer: they wait for a change that could
    let them succeed (``Web.engine.allocation.opportunities``). ``retry_failed``
    is accepted for compatibility and ignored.

    Each engine batch commits independently; result counts describe partial
    success. A subsequent call can safely continue the pending queue.
    """
    if not 1 <= batch_size <= 500 or not 1 <= max_batches <= 20:
        raise ValueError("batch_size must be 1..500 and max_batches must be 1..20")
    if processor is None:
        from .allocate_orders import allocate_orders
        processor = allocate_orders
    query = AllocationQueue.query.filter(AllocationQueue.orderline_id.isnot(None))
    if allocation_type:
        query = query.filter(func.upper(AllocationQueue.allocation_type) == allocation_type.strip().upper())
    if allocation_template_id is not None:
        query = query.filter(AllocationQueue.allocation_template_id == allocation_template_id)
    if order_ids is not None:
        if not order_ids or len(order_ids) > 500:
            raise ValueError("order_ids must contain between 1 and 500 IDs")
        query = query.filter(AllocationQueue.orderline_id.in_(db.session.query(Orderlines.id).filter(Orderlines.order_id.in_(order_ids))))
    retried = 0
    summary = {'total_rows_considered': 0, 'total_succeeded_count': 0, 'total_failed_count': 0,
               'total_errors_encountered': 0, 'total_error_rows': 0, 'batches': 0, 'retried_count': retried}
    reports = []
    for _ in range(max_batches):
        kwargs = dict(batch_size=batch_size, allocation_type=allocation_type, allocation_template_id=allocation_template_id)
        if order_ids is not None:
            kwargs['order_ids'] = order_ids
        report = processor(**kwargs)
        reports.append(report)
        summary['batches'] += 1
        for source, target in [('rows_considered_in_batch', 'total_rows_considered'), ('succeeded_count', 'total_succeeded_count'),
                               ('failed_count', 'total_failed_count'), ('errors_encountered', 'total_errors_encountered'),
                               ('error_rows', 'total_error_rows')]:
            summary[target] += report.get(source, 0)
        if report.get('errors_encountered') or report.get('rows_considered_in_batch', 0) < batch_size:
            break
    summary['pending_count'] = query.filter(AllocationQueue.status == QueueStatus.UNPROCESSED).count()
    summary['has_more'] = summary['pending_count'] > 0
    return {'summary_report': summary, 'reports': reports}


def hold_queue_row(row, reason, *, requested_quantity=None):
    """Park a row as HELD: nothing allocates it until someone releases it."""
    from .allocate_orders import _append_log

    row.status = QueueStatus.HELD
    if requested_quantity is not None:
        row.requested_quantity = int(requested_quantity)
    _append_log(row, f"Held: {reason}. Release it to allocate again.", flush=False)
    return row


def requeue_orderline_shortage(session, *, orderline_id, wave_assignment_id=None, product_id=None,
                               priority=50, allocation_template_id=None, source_queue_id=None, reason=None,
                               hold=False):
    """Queue an order line's unallocated demand again after stock was taken from it.

    Used when a short pick or a stock reduction releases an allocation. The
    request asks for the line's (or wave assignment's) whole unallocated
    demand and keeps the line's allocation rules:

    - an open row for the line and assignment is updated and reopened;
    - otherwise the row that made the released allocation
      (``source_queue_id``, from ``allocations.allocation_queue_id``) is
      reopened when it is for the same line and assignment;
    - otherwise (the line was waved after it was allocated, so the allocation
      moved to a wave assignment) a row is created for the current line and
      assignment, copying the template, type and priority of the source row.

    Reopening sets the shortfall and logs ``reason`` (the attempt count is a
    lifetime total and is kept). With ``hold`` (a supervisor's deallocation) the row is left
    HELD instead, and a line that is already held stays held whatever
    released its stock. Returns the queue row, or None when nothing is needed.
    """
    from .allocate_orders import _append_log

    reason = reason or "Stock was taken back from this line"
    # Serialize shortage demand for one order line so simultaneous shortages
    # cannot overwrite each other or race the active-queue unique constraint.
    orderline = (
        session.query(Orderlines)
        .filter(Orderlines.id == orderline_id)
        .with_for_update()
        .first()
    )
    if orderline is None:
        raise ValueError(f"Orderline {orderline_id} not found for requeue")

    active_rows = session.query(AllocationQueue).filter(
        AllocationQueue.orderline_id == orderline_id,
        AllocationQueue.wave_assignment_id == wave_assignment_id,
        AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES)),
    )
    # The allocator locks its queue rows before the order line, the reverse of
    # this function, so never wait for a row. A row a worker holds needs no
    # update: the worker recalculates the demand under the order-line lock,
    # which it gets only after this transaction commits.
    existing_queue = active_rows.with_for_update(skip_locked=True).first()
    if existing_queue is None and active_rows.first() is not None:
        return None
    session.flush()
    if wave_assignment_id is not None:
        from Web.engine.waves.demand import assignment_demand
        demand = session.execute(assignment_demand(assignment_ids=[wave_assignment_id])).mappings().one()
    else:
        from Web.engine.waves.demand import unassigned_demand
        demand = session.execute(unassigned_demand(orderline_ids=[orderline_id])).mappings().one()
    requested_quantity = int(demand["unallocated_quantity"])
    if requested_quantity < 0:
        raise ValueError("Allocation quantities exceed outstanding demand; reconcile the line before retrying")
    if requested_quantity == 0:
        return None

    held = None if existing_queue is not None else (
        session.query(AllocationQueue)
        .filter(AllocationQueue.orderline_id == orderline_id,
                AllocationQueue.wave_assignment_id == wave_assignment_id,
                AllocationQueue.status == QueueStatus.HELD)
        .order_by(AllocationQueue.id.desc())
        .with_for_update(skip_locked=True)
        .first()
    )
    if held is not None:
        hold_queue_row(held, f"{reason} (line already held)", requested_quantity=requested_quantity)
        return held
    settle = hold_queue_row if hold else reopen_queue_row

    source = session.get(AllocationQueue, int(source_queue_id)) if source_queue_id else None
    if source is not None and source.orderline_id != orderline_id:
        source = None  # never borrow rules from another line's request

    def copy_rules(row):
        if source is not None:
            if not row.allocation_template_id and source.allocation_template_id:
                row.allocation_template_id = source.allocation_template_id
            if not row.allocation_type and source.allocation_type:
                row.allocation_type = source.allocation_type
        if allocation_template_id and not row.allocation_template_id:
            row.allocation_template_id = int(allocation_template_id)

    if existing_queue is not None:
        copy_rules(existing_queue)
        settle(existing_queue, reason, requested_quantity=requested_quantity)
        return existing_queue

    if source is not None and source.wave_assignment_id == wave_assignment_id:
        locked = (
            session.query(AllocationQueue)
            .filter(AllocationQueue.id == source.id)
            .with_for_update(skip_locked=True)
            .populate_existing()
            .first()
        )
        if locked is not None:
            copy_rules(locked)
            settle(locked, reason, requested_quantity=requested_quantity)
            return locked

    row = AllocationQueue(
        product_id=product_id or orderline.product_id,
        owner_id=orderline.owner_id,
        requested_quantity=requested_quantity,
        orderline_id=orderline_id,
        wave_assignment_id=wave_assignment_id,
        allocation_type=(source.allocation_type if source is not None and source.allocation_type else "PICK"),
        allocation_template_id=(
            source.allocation_template_id if source is not None and source.allocation_template_id
            else (int(allocation_template_id) if allocation_template_id
                  else wave_template_ids([wave_assignment_id] if wave_assignment_id else []).get(wave_assignment_id))
        ),
        priority=(source.priority if source is not None and source.priority is not None else (priority or 50)),
        status=QueueStatus.UNPROCESSED,
    )
    session.add(row)
    session.flush()
    origin = f" (rules copied from queue row {source.id})" if source is not None else ""
    _append_log(row, f"Opened: {reason}{origin}", flush=False)
    if hold:
        hold_queue_row(row, reason)
    return row
