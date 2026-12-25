"""Reopen FAILED allocation requests when something changes that could let them succeed.

A queue row that found too little stock is left FAILED and is never retried on
a timer. Instead, the code that changes stock or allocation rules registers an
*opportunity* in its own transaction::

    register_allocation_opportunity(session, "Putaway into A02C03", location_ids=["A02C03"])
    register_allocation_opportunity(session, "Allocation 51 released", product_id=p, owner_id=o)
    register_allocation_opportunity(session, "Template edited", template_id=7)

Registering only records the key in ``session.info``: it costs the stock
transaction no query and no lock. When that transaction commits, the keys are
handed to a single background worker per process (inside the Flask app), which
reopens and allocates the matching FAILED rows. A rollback discards them.

The worker caps the work per change. FAILED rows are grouped by product,
owner, template and allocation type, and each group is *probed* in priority
order: each batch takes rows only until their requested quantity covers the
stock now free for that product and owner (at least one row). The first row
that still finds too little stock ends the group, and the rest of the group
are stamped as evaluated (``last_attempt_at``) without running. So a single
stock movement never re-runs every line that is short of that product.

The same hand-off moves waves on: a wave that is due its next automatic step
(``Web.engine.waves.automation``) is registered with ``wave_ids`` and taken
there after the commit.

Anything the hooks miss (bulk SQL, a missing call, a custom rule that reads
other data, a web restart losing these in-memory keys) is caught by the
sweep, ``sweep_failed_requests``, which the scheduled Allocation Queue
Processor runs on every run with its own interval as the age.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import event, func, or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_SESSION_KEY = "allocation_opportunities"

# Most rows reopened in one batch; batches are also sized to the free stock.
PROBE_BATCH_LIMIT = 50
# Upper bound on rows reopened for one group in one pass; the rest wait for
# the next change or the sweep.
MAX_ROWS_PER_GROUP = 500
MAX_LOG_REASON = 300
# Handling one change can bring on the next (allocated, so cluster); stop well past any real chain.
MAX_DRAIN_PASSES = 10


# ---------------------------------------------------------------------------
#  Registering (inside the caller's transaction)
# ---------------------------------------------------------------------------

# session.info key: hold opportunities here until an outer transaction commits.
WAITING_KEY = "allocation_opportunities_waiting"


class _Pending:
    """Opportunity keys, each with the first reason seen for it."""

    def __init__(self):
        self.products: Dict[Tuple[str, str], str] = {}
        self.locations: Dict[str, str] = {}
        self.templates: Dict[int, str] = {}
        self.queue_ids: Dict[int, str] = {}
        self.wave_ids: Dict[int, str] = {}

    def __bool__(self):
        return bool(self.products or self.locations or self.templates or self.queue_ids or self.wave_ids)

    def merge(self, other: "_Pending") -> None:
        for source, target in ((other.products, self.products), (other.locations, self.locations),
                               (other.templates, self.templates), (other.queue_ids, self.queue_ids),
                               (other.wave_ids, self.wave_ids)):
            for key, reason in source.items():
                target.setdefault(key, reason)


def register_allocation_opportunity(
    session,
    reason: str,
    *,
    product_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    location_ids: Optional[Iterable[Optional[str]]] = None,
    template_id: Optional[int] = None,
    queue_ids: Optional[Iterable[int]] = None,
    wave_ids: Optional[Iterable[int]] = None,
) -> None:
    """Record that waiting work may now go ahead, for handling after commit.

    - ``product_id`` + ``owner_id``: stock of that product and owner was freed
      or became available.
    - ``location_ids``: stock arrived at, or became allocatable in, these
      locations (a putaway, move, receipt, lock lift, type or condition
      change). The products are worked out after the commit.
    - ``template_id``: the template or one of its rules changed; its FAILED
      and ERROR rows are reopened.
    - ``queue_ids``: these requests were just queued (or retried); allocate
      them now rather than on the processor's next run.
    - ``wave_ids``: these waves are due their next automatic step.
    """
    try:
        info = session.info
    except (AttributeError, RuntimeError):
        return  # a stand-in session (unit tests) or no app: nothing to hand off
    if not isinstance(info, dict):
        return
    # Each savepoint owns its own keys. A rollback discards only that scope.
    real_session = session() if callable(session) else session
    nested = real_session.get_nested_transaction()
    pending = info.setdefault(nested or _SESSION_KEY, _Pending())
    reason = str(reason or "Stock changed")[:MAX_LOG_REASON]
    if product_id and owner_id:
        pending.products.setdefault((str(product_id), str(owner_id)), reason)
    for location_id in location_ids or ():
        if location_id:
            pending.locations.setdefault(str(location_id), reason)
    if template_id:
        pending.templates.setdefault(int(template_id), reason)
    for queue_id in queue_ids or ():
        if queue_id:
            pending.queue_ids.setdefault(int(queue_id), reason)
    for wave_id in wave_ids or ():
        if wave_id:
            pending.wave_ids.setdefault(int(wave_id), reason)


# ---------------------------------------------------------------------------
#  Hand-off after commit
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_committed = _Pending()
_executor: Optional[ThreadPoolExecutor] = None
_scheduled = False


@event.listens_for(Session, "after_commit")
def _after_commit(session) -> None:
    nested = session.get_nested_transaction()
    pending = session.info.pop(nested or _SESSION_KEY, None)
    if not pending:
        return
    if nested:
        parent = nested.parent
        key = parent if parent.nested else _SESSION_KEY
        session.info.setdefault(key, _Pending()).merge(pending)
        return
    waiting = session.info.get(WAITING_KEY)
    if waiting is not None:
        # This commit is inside a larger transaction that may yet be undone
        # (Web.data_exchange.work). Its owner hands these over when it is saved.
        waiting.merge(pending)
        return
    hand_over(pending)


def hand_over(pending: "_Pending") -> None:
    """Queue committed opportunities for the background worker."""
    if not pending:
        return
    with _lock:
        _committed.merge(pending)
    _schedule()


@event.listens_for(Session, "after_transaction_end")
def _clear_pending(session, transaction):
    # Successful commits already handed off their keys. Clean up rollback/close.
    if transaction.nested or transaction.parent is None:
        session.info.pop(transaction if transaction.nested else _SESSION_KEY, None)


def pending_opportunities() -> _Pending:
    """Committed opportunities not yet handled (for tests and diagnostics)."""
    with _lock:
        snapshot = _Pending()
        snapshot.merge(_committed)
        return snapshot


def clear_pending_opportunities() -> None:
    global _committed
    with _lock:
        _committed = _Pending()


def _take_committed() -> _Pending:
    global _committed
    with _lock:
        taken, _committed = _committed, _Pending()
        return taken


def _schedule() -> None:
    """Start the background worker, inside the Flask app, if one is running.

    Without an app context (scripts, tests), in a TESTING app, or where
    ``ALLOCATION_OPPORTUNITY_DISPATCH`` is "off" (the scheduler daemon), the
    keys wait for an explicit ``drain_allocation_opportunities()`` or the
    processor's sweep. Draining can't happen here: no SQL may run inside
    SQLAlchemy's after-commit hook, so the worker uses its own thread.
    """
    global _executor, _scheduled
    try:
        from flask import current_app, has_app_context
    except ImportError:  # pragma: no cover
        return
    if not has_app_context():
        return
    app = current_app._get_current_object()
    # Test apps keep the keys for an explicit drain unless a test opts in.
    default_mode = "off" if app.config.get("TESTING") else "background"
    mode = str(app.config.get("ALLOCATION_OPPORTUNITY_DISPATCH", default_mode)).lower()
    if mode == "off":
        return
    with _lock:
        if _scheduled:
            return
        _scheduled = True
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="allocation-opportunities")
    _executor.submit(_run_in_app, app)


def _run_in_app(app) -> None:
    global _scheduled
    try:
        while True:
            with _lock:
                if not _committed:
                    _scheduled = False
                    return
            with app.app_context():
                from Web.database import db
                try:
                    drain_allocation_opportunities()
                finally:
                    # Never leave this thread's connection idle in a transaction.
                    db.session.remove()
    except Exception:
        logger.exception("Allocation opportunity worker failed; the sweep will catch anything missed")
        with _lock:
            _scheduled = False


def drain_allocation_opportunities() -> Dict[str, int]:
    """Handle every committed opportunity now, in the current session."""
    from Web.database import db

    report = {"groups": 0, "reopened": 0, "allocated": 0, "waves_advanced": 0}
    try:
        # Allocating can finish a wave, which registers that wave's next step.
        for _ in range(MAX_DRAIN_PASSES):
            pending = _take_committed()
            if not pending:
                break
            for name, count in process_allocation_opportunities(pending).items():
                report[name] += count
    except Exception:
        db.session.rollback()
        logger.exception("Handling allocation opportunities failed; the sweep will catch anything missed")
    finally:
        # Never leak keys an unfinished transaction registered.
        db.session.info.pop(_SESSION_KEY, None)
    return report


# ---------------------------------------------------------------------------
#  Reopening (outside the stock transaction)
# ---------------------------------------------------------------------------

def _is_replenishment(allocation_type) -> bool:
    return str(allocation_type or "").strip().upper() in {"REPLENISHMENT", "REPLENISH", "REPLEN"}


def _flag_for(allocation_type) -> str:
    """The location flag a request of this type allocates from by default."""
    return "replenish_from" if _is_replenishment(allocation_type) else "pick_from"


def _products_at_locations(session, locations: Dict[str, str]) -> Dict[Tuple[str, str], Tuple[str, set]]:
    """Product and owner of stock now in these locations, with the location flags it arrived under.

    Returns ``{(product, owner): (reason, {"pick_from", "replenish_from"} subset)}``
    so a bulk-only arrival wakes replenishment requests, not pick lines.
    """
    from Web.models import Inventory, Locations, LocationTypes

    if not locations:
        return {}
    rows = (
        session.query(Inventory.product_id, Inventory.owner_id, Inventory.location_id,
                      LocationTypes.pick_from, LocationTypes.replenish_from)
        .join(Locations, Locations.id == Inventory.location_id)
        .join(LocationTypes, LocationTypes.id == Locations.location_type_id)
        .filter(
            Inventory.location_id.in_(list(locations)),
            Inventory.quantity > 0,
            or_(LocationTypes.pick_from.is_(True), LocationTypes.replenish_from.is_(True)),
        )
        .distinct()
        .all()
    )
    found: Dict[Tuple[str, str], Tuple[str, set]] = {}
    for product_id, owner_id, location_id, pick_from, replenish_from in rows:
        if not (product_id and owner_id):
            continue
        key = (str(product_id), str(owner_id))
        reason, flags = found.get(key, (locations[str(location_id)], set()))
        if pick_from:
            flags.add("pick_from")
        if replenish_from:
            flags.add("replenish_from")
        found[key] = (reason, flags)
    return found


def process_allocation_opportunities(pending: _Pending, *, stamp_rest: bool = True) -> Dict[str, int]:
    """Reopen and allocate the FAILED rows these changes could help."""
    from Web.database import db
    from Web.models import AllocationQueue, QueueStatus
    from .requests import reopen_queue_row

    session = db.session
    report = {"groups": 0, "reopened": 0, "allocated": 0, "waves_advanced": 0}

    # Waves due a step go first: it is quick, and pickers may be waiting for it.
    if pending.wave_ids:
        from Web.engine.waves.automation import advance_wave

        for wave_id in pending.wave_ids:
            report["waves_advanced"] += advance_wave(wave_id) is not None

    # Newly queued requests: allocate them straight away.
    if pending.queue_ids:
        report["allocated"] += _allocate_queued(session, list(pending.queue_ids))

    # Template or rule edits: their ERROR rows get another go straight away;
    # their FAILED rows are probed like any other change.
    groups: Dict[Tuple[str, str, Optional[int], Optional[str]], str] = {}
    reopened_errors = []
    for template_id, reason in pending.templates.items():
        errored = (
            session.query(AllocationQueue)
            .filter(AllocationQueue.allocation_template_id == template_id,
                    AllocationQueue.status == QueueStatus.ERROR)
            .with_for_update(skip_locked=True)
            .all()
        )
        for row in errored:
            if _has_other_active_row(session, row):
                continue
            reopen_queue_row(row, reason)
            reopened_errors.append(row)
            report["reopened"] += 1
        session.commit()
        for key in _failed_groups(session, template_id=template_id):
            groups.setdefault(key, reason)

    # Freed stock (a release) can help any request for the product; stock that
    # arrived in a location helps requests that allocate from that kind of
    # location by default, or that follow a template (its rules decide).
    products = {key: (reason, None) for key, reason in pending.products.items()}
    for key, (reason, flags) in _products_at_locations(session, pending.locations).items():
        if key not in products:
            products[key] = (reason, flags)
    if products:
        for key in _failed_groups(session, products=list(products)):
            reason, flags = products[(key[0], key[1])]
            _product, _owner, template_id, allocation_type = key
            if flags is not None and template_id is None and _flag_for(allocation_type) not in flags:
                continue
            groups.setdefault(key, reason)

    if reopened_errors:
        _allocate_reopened(session, reopened_errors)
    for (product_id, owner_id, template_id, allocation_type), reason in groups.items():
        result = probe_group(
            product_id, owner_id, template_id, allocation_type, reason, stamp_rest=stamp_rest,
        )
        report["groups"] += 1
        report["reopened"] += result["reopened"]
        report["allocated"] += result["allocated"]
    return report


def _allocate_queued(session, queue_ids: List[int]) -> int:
    """Allocate just-queued UNPROCESSED rows; returns how many completed."""
    from Web.models import AllocationQueue, QueueStatus

    allocated = 0
    for start in range(0, len(queue_ids), 500):
        chunk = queue_ids[start:start + 500]
        rows = (
            session.query(AllocationQueue)
            .filter(AllocationQueue.id.in_(chunk), AllocationQueue.status == QueueStatus.UNPROCESSED)
            .all()
        )
        if not rows:
            continue
        session.commit()
        _allocate_reopened(session, rows)
        session.expire_all()
        allocated += (
            session.query(func.count(AllocationQueue.id))
            .filter(AllocationQueue.id.in_(chunk), AllocationQueue.status == QueueStatus.COMPLETED)
            .scalar()
            or 0
        )
    return int(allocated)


def _has_other_active_row(session, row) -> bool:
    """An ERROR row can't reopen while a newer active row holds its key."""
    from Web.models import ACTIVE_QUEUE_STATUSES, AllocationQueue

    if row.orderline_id is None:
        query = session.query(AllocationQueue.id).filter(
            AllocationQueue.orderline_id.is_(None),
            AllocationQueue.product_id == row.product_id,
            AllocationQueue.owner_id == row.owner_id,
            AllocationQueue.to_location_id == row.to_location_id,
            AllocationQueue.allocation_type == row.allocation_type,
        )
    else:
        query = session.query(AllocationQueue.id).filter(
            AllocationQueue.orderline_id == row.orderline_id,
            AllocationQueue.wave_assignment_id.is_(None) if row.wave_assignment_id is None
            else AllocationQueue.wave_assignment_id == row.wave_assignment_id,
        )
    return query.filter(AllocationQueue.id != row.id,
                        AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES))).first() is not None


def _failed_groups(session, *, products=None, template_id=None, older_than=None):
    """Distinct (product, owner, template, type) groups of FAILED rows."""
    from Web.models import AllocationQueue, QueueStatus
    from sqlalchemy import tuple_

    query = session.query(
        AllocationQueue.product_id, AllocationQueue.owner_id,
        AllocationQueue.allocation_template_id, AllocationQueue.allocation_type,
    ).filter(AllocationQueue.status == QueueStatus.FAILED)
    if products is not None:
        if not products:
            return []
        query = query.filter(tuple_(AllocationQueue.product_id, AllocationQueue.owner_id).in_(products))
    if template_id is not None:
        query = query.filter(AllocationQueue.allocation_template_id == template_id)
    if older_than is not None:
        query = query.group_by(
            AllocationQueue.product_id, AllocationQueue.owner_id,
            AllocationQueue.allocation_template_id, AllocationQueue.allocation_type,
        ).having(func.max(func.coalesce(AllocationQueue.last_attempt_at, AllocationQueue.created_at)) <= older_than)
        return [tuple(row) for row in query.all()]
    return [tuple(row) for row in query.distinct().all()]


def _group_filter(query, product_id, owner_id, template_id, allocation_type):
    from Web.models import AllocationQueue

    query = query.filter(AllocationQueue.product_id == product_id, AllocationQueue.owner_id == owner_id)
    query = query.filter(
        AllocationQueue.allocation_template_id.is_(None) if template_id is None
        else AllocationQueue.allocation_template_id == template_id
    )
    return query.filter(
        AllocationQueue.allocation_type.is_(None) if allocation_type is None
        else AllocationQueue.allocation_type == allocation_type
    )


def probe_group(product_id, owner_id, template_id, allocation_type, reason, *, stamp_rest: bool = True) -> Dict[str, int]:
    """Reopen one group's FAILED rows in priority order until one still falls short."""
    from Web.database import db
    from Web.models import AllocationQueue, QueueStatus, utc_now
    from .requests import reopen_queue_row

    session = db.session
    result = {"reopened": 0, "allocated": 0}
    tried: List[int] = []
    while result["reopened"] < MAX_ROWS_PER_GROUP:
        limit = min(PROBE_BATCH_LIMIT, MAX_ROWS_PER_GROUP - result["reopened"])
        candidates = (
            _group_filter(session.query(AllocationQueue), product_id, owner_id, template_id, allocation_type)
            .filter(AllocationQueue.status == QueueStatus.FAILED,
                    AllocationQueue.id.notin_(tried) if tried else True)
            .order_by(AllocationQueue.priority.asc(), AllocationQueue.created_at.asc(), AllocationQueue.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
            .all()
        )
        # Take rows while the stock now free could cover them, plus the row
        # that crosses it (it may allocate in part); always at least one.
        free = free_stock_estimate(session, product_id, owner_id, flag=_flag_for(allocation_type))
        rows, covered = [], 0
        for row in candidates:
            rows.append(row)
            covered += max(int(row.requested_quantity or 0), 1)
            if covered >= free:
                break
        if not rows:
            break
        for row in rows:
            reopen_queue_row(row, reason)
            tried.append(int(row.id))
        ids = [int(row.id) for row in rows]
        session.commit()
        result["reopened"] += len(ids)
        _allocate_reopened(session, rows)
        session.expire_all()
        statuses = {
            row_id: status for row_id, status in
            session.query(AllocationQueue.id, AllocationQueue.status).filter(AllocationQueue.id.in_(ids)).all()
        }
        result["allocated"] += sum(1 for status in statuses.values() if status == QueueStatus.COMPLETED)
        if any(status != QueueStatus.COMPLETED for status in statuses.values()):
            break  # stock (or the rule's eligible stock) has run out for this group
    else:
        return result
    if stamp_rest:
        # The rest of the group were evaluated against the same stock: note it
        # so the sweep's age check doesn't pick them straight back up.
        (
            _group_filter(session.query(AllocationQueue), product_id, owner_id, template_id, allocation_type)
            .filter(AllocationQueue.status == QueueStatus.FAILED,
                    AllocationQueue.id.notin_(tried) if tried else True)
            .update({AllocationQueue.last_attempt_at: utc_now()}, synchronize_session=False)
        )
        session.commit()
    return result


def free_stock_estimate(session, product_id, owner_id, *, flag: str = "pick_from") -> int:
    """Units of this product and owner not reserved, in locations with ``flag`` set.

    ``flag`` is ``pick_from`` for order lines and ``replenish_from`` for
    replenishment. Only a hint for templates (a rule may look elsewhere): it
    sizes probe batches, never fewer than one row, and the allocator still
    locks and rechecks every line.
    """
    from Web.models import Allocations, ConditionCode, Inventory, LocationLocks, Locations, LocationTypes
    from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES

    reserved = (
        session.query(Allocations.inventory_id, func.sum(Allocations.quantity).label("quantity"))
        .filter(Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .group_by(Allocations.inventory_id)
        .subquery()
    )
    free = Inventory.quantity - func.coalesce(reserved.c.quantity, 0)
    total = (
        session.query(func.coalesce(func.sum(func.greatest(free, 0)), 0))
        .select_from(Inventory)
        .join(Locations, Locations.id == Inventory.location_id)
        .join(LocationTypes, LocationTypes.id == Locations.location_type_id)
        .outerjoin(LocationLocks, LocationLocks.id == Locations.location_lock_id)
        .outerjoin(ConditionCode, ConditionCode.code == Inventory.condition_code)
        .outerjoin(reserved, reserved.c.inventory_id == Inventory.id)
        .filter(
            Inventory.product_id == product_id,
            Inventory.owner_id == owner_id,
            Inventory.quantity > 0,
            getattr(LocationTypes, flag).is_(True),
            or_(Locations.location_lock_id.is_(None), LocationLocks.out_lock.is_(False)),
            or_(ConditionCode.code.is_(None), ConditionCode.allocatable.is_(True)),
        )
        .scalar()
    )
    return int(total or 0)


def _allocate_reopened(session, rows) -> None:
    """Run the allocator over just-reopened rows (order lines and replenishment)."""
    from Web.engine.allocation.allocate_orders import allocate_orders

    if rows is None:
        allocate_orders(batch_size=500)
        return
    line_ids = sorted({row.orderline_id for row in rows if row.orderline_id})
    if line_ids:
        allocate_orders(batch_size=max(len(line_ids) * 4, 1), orderline_ids=line_ids)
    replen_ids = [int(row.id) for row in rows if not row.orderline_id]
    if replen_ids:
        from Web.engine.movement.generate_replenishments import process_replenishment_queue_rows

        process_replenishment_queue_rows(replen_ids)


# ---------------------------------------------------------------------------
#  Scheduled sweep (the safety net)
# ---------------------------------------------------------------------------

def sweep_failed_requests(*, max_age_minutes: int = 60, max_groups: int = 200) -> Dict[str, int]:
    """Probe FAILED groups that have a recorded change, or haven't been tried for a while.

    Evidence of a change since a group was last tried: stock movements
    (``inventory_transaction_log``), released or cancelled allocations
    (``allocations.last_updated``) and template or rule edits
    (``updated_at``). Lifted locks (a released lock no longer names its
    locations), location, location-type and condition edits leave nothing to
    match, so groups not tried for ``max_age_minutes`` are probed anyway.
    """
    from Web.database import db
    from Web.models import utc_now

    session = db.session
    cutoff = utc_now() - timedelta(minutes=int(max_age_minutes))
    groups: Dict[Tuple[str, str, Optional[int], Optional[str]], str] = {}
    for key in _groups_with_evidence(session):
        groups.setdefault(key, "Stock or rules changed since the last attempt (scheduled sweep)")
    for key in _failed_groups(session, older_than=cutoff):
        groups.setdefault(key, f"Not tried for {int(max_age_minutes)} minutes (scheduled sweep)")
    report = {"groups": 0, "reopened": 0, "allocated": 0, "groups_found": len(groups)}
    for (product_id, owner_id, template_id, allocation_type), reason in list(groups.items())[:max_groups]:
        result = probe_group(product_id, owner_id, template_id, allocation_type, reason)
        report["groups"] += 1
        report["reopened"] += result["reopened"]
        report["allocated"] += result["allocated"]
    return report


def _evidence_query():
    """FAILED groups with a recorded change since they were last tried.

    Built from the models, not raw SQL, so it follows the session's
    ``schema_translate_map`` (isolated test schemas, per-site schemas).
    """
    from sqlalchemy import exists, select
    from Web.models import (
        AllocationQueue, AllocationSearchRules, AllocationTemplateSequences, AllocationTemplates,
        Allocations, Inventory, InventoryTransactionLog, QueueStatus,
    )

    failed = select(
        AllocationQueue.product_id, AllocationQueue.owner_id,
        AllocationQueue.allocation_template_id, AllocationQueue.allocation_type,
        func.min(func.coalesce(AllocationQueue.last_attempt_at, AllocationQueue.created_at)).label("since"),
    ).where(AllocationQueue.status == QueueStatus.FAILED).group_by(
        AllocationQueue.product_id, AllocationQueue.owner_id,
        AllocationQueue.allocation_template_id, AllocationQueue.allocation_type,
    ).cte("failed")
    stock_moved = exists().where(
        InventoryTransactionLog.to_product_id == failed.c.product_id,
        InventoryTransactionLog.changed_at > failed.c.since,
    )
    stock_released = select(Allocations.id).join(Inventory, Inventory.id == Allocations.inventory_id).where(
        Allocations.status.in_(("RELEASED", "CANCELLED")), Allocations.last_updated > failed.c.since,
        Inventory.product_id == failed.c.product_id, Inventory.owner_id == failed.c.owner_id,
    ).exists()
    template_edited = exists().where(
        AllocationTemplates.id == failed.c.allocation_template_id,
        AllocationTemplates.updated_at > failed.c.since,
    )
    rule_edited = select(AllocationTemplateSequences.id).join(
        AllocationSearchRules, AllocationSearchRules.id == AllocationTemplateSequences.allocation_search_rule_id,
    ).where(
        AllocationTemplateSequences.allocation_template_id == failed.c.allocation_template_id,
        AllocationSearchRules.updated_at > failed.c.since,
    ).exists()
    return select(
        failed.c.product_id, failed.c.owner_id, failed.c.allocation_template_id, failed.c.allocation_type,
    ).where(or_(stock_moved, stock_released, template_edited, rule_edited))


def _groups_with_evidence(session):
    try:
        with session.begin_nested():
            rows = session.execute(_evidence_query()).fetchall()
        return [tuple(row) for row in rows]
    except Exception:
        logger.warning("Allocation sweep could not read change evidence; using the age check only", exc_info=True)
        return []
