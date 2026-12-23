"""Shared stock locks. Locks belong to the caller's transaction until commit.

Normal writers acquire containers, locations, lots, then inventory. Callers
already holding later locks pass nowait when acquiring an earlier lock: they
must not wait in reverse order indefinitely. For locations that wait is
bounded (``OUT_OF_ORDER_LOCATION_WAIT_MS``) rather than refused at once, so a
move queues briefly behind another one instead of failing; a real lock-order
cycle still fails fast, before PostgreSQL's deadlock detector would act.

Location rows are locked in two modes:

- **shared** (``FOR SHARE``, the default) by every stock writer: moves, picks,
  packing, receipts, adjustments, dispatch and production. Writers don't
  exclude each other, so any number can move stock through one location at
  once; stock rows and container contents have their own locks. What a writer
  needs from the location (its IN/OUT lock, its type) can't change under it.
- **exclusive** (``FOR UPDATE``) by operations on the whole location: count
  posting, IN/OUT lock changes and dynamic replenishment's destination scope.
  They wait for writers in flight and keep new ones out until they commit.

A transaction must not take a shared lock on a location and later an
exclusive one: two such transactions deadlock. Whole-location operations lock
exclusively first, before any write.

Demand rows follow one order too: orders, then order lines, each set in a
single statement sorted by id, then waves. Never lock a wave and then its
orders, or orders one at a time in another order: those were the deadlocks
between allocation, clustering, picking and shipping. Code that must look at a
wave first reads it unlocked, locks orders and lines, then locks the wave and
checks it again. Demand locks come before the stock locks above.

One rule shared locks no longer serialize: a location holds each product for
one owner. Two writers placing one product for different owners into a
location that has none could both pass the check; this is accepted as rare.
"""

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from Web.models import InventoryLots, Locations


# Long enough to queue behind a typical stock move (~150 ms); short enough
# that a lock-order cycle fails before PostgreSQL's 1 s deadlock_timeout.
OUT_OF_ORDER_LOCATION_WAIT_MS = 300


class LockContentionError(ValueError):
    """Another operation holds the rows (NOWAIT refused or wait timed out); retrying can succeed. APIs answer 409."""


def refresh_locked(query):
    """Refresh preloaded ORM values after waiting for another writer."""
    refresh = getattr(query, "populate_existing", None)
    return refresh() if refresh is not None else query


def _is_postgresql(session) -> bool:
    bind = session.get_bind()
    return getattr(getattr(bind, "dialect", None), "name", "") == "postgresql"


def _locked_rows(session, query, *, nowait, subject, shared=False, wait_ms=None):
    """Lock the rows ``query`` selects.

    ``nowait`` refuses at once if another transaction holds them, or, with
    ``wait_ms``, waits at most that long. Either way contention raises
    ``LockContentionError`` after rolling back.
    """
    bounded = bool(nowait and wait_ms is not None and _is_postgresql(session))
    previous_timeout = None
    if bounded:
        # Flush first so only the lock query runs under the short timeout.
        session.flush()
        previous_timeout = session.execute(
            text("SELECT current_setting('lock_timeout'), set_config('lock_timeout', :timeout, true)"),
            {"timeout": f"{int(wait_ms)}ms"},
        ).first()[0]
    try:
        rows = refresh_locked(query.with_for_update(read=shared, nowait=nowait and not bounded)).all()
    except OperationalError as exc:
        # 55P03: NOWAIT refused, or the lock_timeout above expired.
        if getattr(exc.orig, "pgcode", None) != "55P03":
            raise
        session.rollback()
        raise LockContentionError(f"{subject} is being changed by another operation; refresh and try again") from exc
    if bounded:
        session.execute(text("SELECT set_config('lock_timeout', :timeout, true)"), {"timeout": previous_timeout})
    return rows


def lock_locations(session, location_ids, *, nowait=False, exclusive=False):
    """Lock location rows in id order: shared for stock writers, ``exclusive`` for whole-location work.

    ``nowait`` is for callers already holding later locks: they wait at most
    ``OUT_OF_ORDER_LOCATION_WAIT_MS``, then get ``LockContentionError``.
    """
    ids = sorted({str(value) for value in location_ids if value is not None})
    rows = _locked_rows(
        session,
        session.query(Locations).filter(Locations.id.in_(ids)).order_by(Locations.id),
        nowait=nowait,
        subject="Location",
        shared=not exclusive,
        wait_ms=OUT_OF_ORDER_LOCATION_WAIT_MS,
    )
    by_id = {str(row.id): row for row in rows}
    if any(value not in by_id for value in ids):
        raise ValueError("Locations not found: " + ", ".join(value for value in ids if value not in by_id))
    return by_id


def lock_lots(session, lot_ids, *, nowait=False):
    ids = sorted({int(value) for value in lot_ids if value is not None})
    if not ids:
        return {}
    rows = _locked_rows(
        session,
        session.query(InventoryLots).filter(InventoryLots.id.in_(ids)).order_by(InventoryLots.id),
        nowait=nowait,
        subject="Lot",
    )
    by_id = {int(row.id): row for row in rows}
    if any(value not in by_id for value in ids):
        raise ValueError("Inventory lot not found")
    return by_id


# Deadlock, lock not available (NOWAIT), lock or statement timeout, serialization failure.
LOCK_CONTENTION_SQLSTATES = frozenset({"40P01", "55P03", "57014", "40001"})


def is_lock_contention(error):
    """Whether a database error means another writer held the stock; retrying can succeed."""
    if isinstance(error, LockContentionError):
        return True
    return getattr(getattr(error, "orig", None), "pgcode", None) in LOCK_CONTENTION_SQLSTATES
