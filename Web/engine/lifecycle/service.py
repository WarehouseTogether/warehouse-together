"""Recompute helpers for waves and orders.

These functions are the integration surface used by other engine modules and
the wave management routes. They:

* Read the current operational state via :mod:`engine.lifecycle.signals`.
* Look up the active rule set via :mod:`engine.lifecycle.config`.
* Pick the most-progressed matching status (last-match-wins).
* Honour ``terminal_statuses`` so cancelled / completed entities are sticky.
* Update the cached ``status`` column on the row(s) without committing - the
  caller is expected to commit as part of the surrounding transaction. This
  avoids fragmenting business operations into multiple commits and matches
  the convention already used by :mod:`engine.tasks.service` and
  :mod:`engine.shipping.service`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence
from sqlalchemy import select

from Web.database import db
from Web.models import (
    Allocations,
    OutboundShipmentLines,
    Orders,
    Orderlines,
    TaskDetail,
    TaskHeader,
    WaveOrderlines,
    Waves,
)

from .config import get_lifecycle_config
from .signals import compute_order_signals, compute_order_signals_many, compute_wave_signals


WAVE_HEADER_MUTABLE_FIELDS = frozenset(
    {
        "name",
        "priority",
        "auto_allocate",
        "auto_cluster",
        "auto_release",
        "wave_profile_id",
        "wave_strategy_id",
        "released_at",
        "cancelled_at",
        "clustering_requested_at",
        "closed_at",
        "close_reason",
        # Kept for legacy callers. Lifecycle recompute remains authoritative.
        "status",
    }
)


# ---------------------------------------------------------------------------
# Rule evaluation
# ---------------------------------------------------------------------------


def _resolve_status_from_rules(
    rules: Sequence[Dict[str, Any]],
    signals: Dict[str, bool],
    fallback: Optional[str],
) -> Optional[str]:
    """Return the last rule status whose ``when`` conditions all match.

    ``rules`` is a list of ``{"status": str, "when": {signal: bool}}``. Rules
    are evaluated top-to-bottom. The last fully-matching rule wins so that
    callers can write rules in lifecycle order. If nothing matches, the
    provided fallback is returned (or ``None`` if there is no fallback).
    """
    chosen: Optional[str] = fallback
    for rule in rules or []:
        when = rule.get("when") or {}
        all_match = True
        for signal_name, expected in when.items():
            actual = signals.get(signal_name)
            if bool(actual) != bool(expected):
                all_match = False
                break
        if all_match:
            status = rule.get("status")
            if isinstance(status, str) and status.strip():
                chosen = status.strip().upper()
    return chosen


def _is_terminal(current_status: Optional[str], terminal_statuses: Sequence[str]) -> bool:
    if not current_status:
        return False
    return current_status.strip().upper() in {s.strip().upper() for s in terminal_statuses or []}


# ---------------------------------------------------------------------------
# Wave recompute
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _settle_assignments(wave_id):
    from Web.engine.waves.demand import assignment_demand

    demand = assignment_demand(wave_ids=[wave_id]).subquery()
    open_work = (
        select(TaskDetail.id)
        .where(
            TaskDetail.wave_assignment_id == demand.c.wave_assignment_id,
            TaskDetail.status.notin_(['COMPLETE', 'SHORT', 'CANCELLED']),
        )
        .correlate(demand)
        .exists()
    )
    open_shipment = (
        select(OutboundShipmentLines.id)
        .where(
            OutboundShipmentLines.wave_assignment_id == demand.c.wave_assignment_id,
            OutboundShipmentLines.status == 'OPEN',
        )
        .correlate(demand)
        .exists()
    )
    ids = select(demand.c.wave_assignment_id).where(
        demand.c.remaining_quantity == 0,
        demand.c.allocated_quantity == 0,
        ~open_work,
        ~open_shipment,
    )
    now = _utcnow()
    for assignment in (
        db.session.query(WaveOrderlines).filter(WaveOrderlines.id.in_(ids), WaveOrderlines.settled_at.is_(None)).all()
    ):
        assignment.settled_at = now
        assignment.version += 1


def recompute_wave_status(wave_id: int, *, config: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Recompute and update the cached status for a single wave.

    Returns the new status (or the unchanged status if it was sticky / no
    rule matched). Returns ``None`` if the wave does not exist.
    """
    wave = db.session.query(Waves).filter(Waves.id == wave_id).with_for_update().populate_existing().first()
    if wave is None:
        return None

    cfg = config or get_lifecycle_config()
    wave_cfg = cfg.get("wave", {}) or {}
    terminal = wave_cfg.get("terminal_statuses", []) or []
    if _is_terminal(wave.status, terminal):
        return wave.status

    _settle_assignments(wave_id)
    signals = compute_wave_signals(wave, wave_config=wave_cfg)
    if signals['all_assignments_finished']:
        now = _utcnow()
        if wave.closed_at is None:
            wave.closed_at = now
            wave.close_reason = wave.close_reason or 'All assigned work accounted for'
    new_status = _resolve_status_from_rules(
        wave_cfg.get("rules", []) or [],
        signals,
        fallback=wave.status,
    )
    if new_status and new_status != (wave.status or "").strip().upper():
        wave.status = new_status
    if wave.auto_cluster or wave.auto_release:
        from Web.engine.allocation.opportunities import register_allocation_opportunity
        from Web.engine.waves.automation import next_step

        if next_step(wave, signals):
            register_allocation_opportunity(db.session, "Wave is due its next step", wave_ids=[wave_id])
    return wave.status


def recompute_for_waves(wave_ids: Iterable[int]) -> Dict[int, Optional[str]]:
    cfg = get_lifecycle_config()
    out: Dict[int, Optional[str]] = {}
    for wave_id in dict.fromkeys(int(w) for w in wave_ids if w is not None):
        out[wave_id] = recompute_wave_status(wave_id, config=cfg)
    return out


def update_wave_header(
    wave_id: int,
    changes: Dict[str, Any],
    *,
    recompute: bool = True,
    lock: bool = True,
) -> Optional[Waves]:
    """Apply allowed wave-header changes and optionally recompute status.

    This is the shared mutation path for explicit wave-level facts that feed
    lifecycle. It does not commit; callers keep transaction ownership.
    """
    unknown = sorted(set(changes or {}) - WAVE_HEADER_MUTABLE_FIELDS)
    if unknown:
        raise ValueError(f"Unsupported wave header field(s): {', '.join(unknown)}")

    refreshes_orders = recompute and bool({"released_at", "cancelled_at"} & set(changes or {}))
    if refreshes_orders:
        # The refresh locks the wave's orders; take them before the wave.
        _lock_wave_orders(wave_id)
    query = db.session.query(Waves).filter(Waves.id == wave_id)
    if lock:
        query = query.with_for_update()
    wave = query.first()
    if wave is None:
        return None

    for field_name, value in (changes or {}).items():
        setattr(wave, field_name, value)

    if recompute:
        if refreshes_orders:
            _refresh_wave_orders(wave_id)
        else:
            recompute_wave_status(wave_id)
    return wave


# ---------------------------------------------------------------------------
# Order recompute
# ---------------------------------------------------------------------------


def _refresh_order_status(order_id: str, *, config: Dict[str, Any]):
    order = db.session.query(Orders).filter(Orders.id == order_id).with_for_update().populate_existing().first()
    if order is None:
        return None, False

    previous = order.status
    cfg = config
    order_cfg = cfg.get("order", {}) or {}
    terminal = order_cfg.get("terminal_statuses", []) or []
    if _is_terminal(order.status, terminal):
        return order.status, False

    signals = compute_order_signals(order)
    new_status = _resolve_status_from_rules(
        order_cfg.get("rules", []) or [],
        signals,
        fallback=order.status,
    )
    if new_status and new_status != (order.status or "").strip().upper():
        order.status = new_status
    return order.status, order.status != previous


def recompute_order_status(order_id: str, *, config: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Persist the affected order and propagate meaningful changes to its waves."""
    cfg = config or get_lifecycle_config()
    status, changed = _refresh_order_status(order_id, config=cfg)
    for wave_id in sorted(_waves_for_orders([order_id])):
        recompute_wave_status(wave_id, config=cfg)
    return status


def recompute_for_orders(order_ids: Iterable[str]) -> Dict[str, Optional[str]]:
    cfg = get_lifecycle_config()
    return _refresh_orders_and_waves(order_ids, config=cfg)["orders"]


def _refresh_orders_and_waves(order_ids, *, config, extra_wave_ids=(), propagate=True):
    ids = sorted({oid for oid in order_ids if oid})
    out: Dict[str, Optional[str]] = {}
    order_cfg = config.get("order", {})
    for offset in range(0, len(ids), 200):
        batch = ids[offset : offset + 200]
        orders = (
            db.session.query(Orders)
            .filter(Orders.id.in_(batch))
            .order_by(
                Orders.id,
            )
            .with_for_update()
            .populate_existing()
            .all()
        )
        active = [order for order in orders if not _is_terminal(order.status, order_cfg.get("terminal_statuses", []))]
        signals = compute_order_signals_many([order.id for order in active])
        for order in orders:
            previous = order.status
            if order.id in signals:
                status = _resolve_status_from_rules(order_cfg.get("rules", []), signals[order.id], previous)
                if status:
                    order.status = status
            out[order.id] = order.status
        for order_id in batch:
            out.setdefault(order_id, None)
    if not propagate:
        return {"orders": out, "waves": {}}
    wave_ids = set(_waves_for_orders(ids)) | set(extra_wave_ids)
    return {"orders": out, "waves": {wid: recompute_wave_status(wid, config=config) for wid in sorted(wave_ids)}}


def _wave_order_ids(wave_id):
    return sorted(
        row[0]
        for row in db.session.query(Orderlines.order_id)
        .join(WaveOrderlines, WaveOrderlines.orderline_id == Orderlines.id)
        .filter(WaveOrderlines.wave_id == wave_id)
        .distinct()
        .all()
    )


def _lock_wave_orders(wave_id):
    """Lock a wave's orders, sorted, before the wave row (orders, lines, then waves)."""
    ids = _wave_order_ids(wave_id)
    if ids:
        db.session.query(Orders.id).filter(Orders.id.in_(ids)).order_by(Orders.id).with_for_update().all()


def _refresh_wave_orders(wave_id):
    ids = _wave_order_ids(wave_id)
    return _refresh_orders_and_waves(ids, config=get_lifecycle_config(), extra_wave_ids=[wave_id])


# ---------------------------------------------------------------------------
# Convenience helpers (called from hook points elsewhere in the engine)
# ---------------------------------------------------------------------------


def _orders_for_orderlines(orderline_ids: Sequence[str]) -> List[str]:
    if not orderline_ids:
        return []
    rows = db.session.query(Orderlines.order_id).filter(Orderlines.id.in_(list(orderline_ids))).distinct().all()
    return [row[0] for row in rows if row[0]]


def _waves_for_orders(order_ids: Sequence[str]) -> List[int]:
    if not order_ids:
        return []
    rows = (
        db.session.query(WaveOrderlines.wave_id)
        .join(Orderlines, Orderlines.id == WaveOrderlines.orderline_id)
        .join(Waves, Waves.id == WaveOrderlines.wave_id)
        .filter(Orderlines.order_id.in_(list(order_ids)), Waves.closed_at.is_(None), Waves.cancelled_at.is_(None))
        .distinct()
        .all()
    )
    return [int(row[0]) for row in rows if row[0] is not None]


def recompute_for_orderlines(orderline_ids: Iterable[str]) -> Dict[str, Any]:
    ids = [oid for oid in dict.fromkeys(orderline_ids) if oid]
    if not ids:
        return {"orders": {}, "waves": {}}
    order_ids = _orders_for_orderlines(ids)
    cfg = get_lifecycle_config()
    return _refresh_orders_and_waves(order_ids, config=cfg)


def recompute_for_allocations(allocation_ids: Iterable[int]) -> Dict[str, Any]:
    ids = [int(aid) for aid in dict.fromkeys(allocation_ids) if aid is not None]
    if not ids:
        return {"orders": {}, "waves": {}}
    rows = db.session.query(Allocations.orderline_id).filter(Allocations.id.in_(ids)).distinct().all()
    orderline_ids = [row[0] for row in rows if row[0]]
    return recompute_for_orderlines(orderline_ids)


def recompute_for_tasks(task_header_ids: Iterable[int]) -> Dict[str, Any]:
    ids = [int(tid) for tid in dict.fromkeys(task_header_ids) if tid is not None]
    if not ids:
        return {"orders": {}, "waves": {}}
    # TaskDetail.orderline_id is populated for pick tasks; fall back to walking
    # via Allocations for tasks whose detail does not store the link directly.
    direct_orderlines = (
        db.session.query(TaskDetail.orderline_id)
        .filter(
            TaskDetail.task_header_id.in_(ids),
            TaskDetail.orderline_id.isnot(None),
        )
        .distinct()
        .all()
    )
    via_alloc = (
        db.session.query(Allocations.orderline_id)
        .join(TaskDetail, TaskDetail.allocation_id == Allocations.id)
        .filter(TaskDetail.task_header_id.in_(ids))
        .distinct()
        .all()
    )
    orderline_ids = {row[0] for row in direct_orderlines if row[0]}
    orderline_ids.update(row[0] for row in via_alloc if row[0])
    order_ids = _orders_for_orderlines(list(orderline_ids))
    wave_ids = [
        row[0]
        for row in db.session.query(TaskHeader.wave_id)
        .filter(TaskHeader.id.in_(ids), TaskHeader.wave_id.isnot(None))
        .distinct()
        .all()
    ]
    return _refresh_orders_and_waves(order_ids, config=get_lifecycle_config(), extra_wave_ids=wave_ids)


def recompute_for_shipment_lines(shipment_line_ids: Iterable[str]) -> Dict[str, Any]:
    ids = [sid for sid in dict.fromkeys(shipment_line_ids) if sid]
    if not ids:
        return {"orders": {}, "waves": {}}
    rows = (
        db.session.query(OutboundShipmentLines.orderline_id).filter(OutboundShipmentLines.id.in_(ids)).distinct().all()
    )
    orderline_ids = [row[0] for row in rows if row[0]]
    return recompute_for_orderlines(orderline_ids)


def recompute_all(*, batch_size: int = 200) -> Dict[str, int]:
    """Recompute every wave and order status. Useful as an admin tool after
    changing the lifecycle config or running data fixes. Caller commits.
    """
    cfg = get_lifecycle_config()

    # Rebuild persisted order labels before waves consume them.
    order_count = 0
    last_order_id = None
    while True:
        query = db.session.query(Orders.id).order_by(Orders.id.asc())
        if last_order_id is not None:
            query = query.filter(Orders.id > last_order_id)
        rows = query.limit(batch_size).all()
        if not rows:
            break
        _refresh_orders_and_waves([row[0] for row in rows], config=cfg, propagate=False)
        order_count += len(rows)
        last_order_id = rows[-1][0]

    wave_count = 0
    last_wave_id: Optional[int] = None
    while True:
        query = db.session.query(Waves.id).order_by(Waves.id.asc())
        if last_wave_id is not None:
            query = query.filter(Waves.id > last_wave_id)
        rows = query.limit(batch_size).all()
        if not rows:
            break
        for (wave_id,) in rows:
            recompute_wave_status(int(wave_id), config=cfg)
            wave_count += 1
            last_wave_id = int(wave_id)

    return {"waves_processed": wave_count, "orders_processed": order_count}


# ---------------------------------------------------------------------------
# Explicit transitions
# ---------------------------------------------------------------------------


def release_wave_tasks(wave_id: int) -> Dict[str, int]:
    """Release planned task headers and details associated with a wave.

    Task headers have explicit wave ownership. Work from another wave is never
    released merely because it shares an order or order line.
    """
    from Web.engine.orders.holds import held_only_task_ids

    paused = held_only_task_ids(db.session, wave_ids=[wave_id])
    headers = [h for h in TaskHeader.query.filter(TaskHeader.wave_id == wave_id).all() if h.id not in paused]
    header_count = 0
    detail_count = 0
    for header in headers:
        if header.status == "PLANNED":
            header.status = "RELEASED"
            header_count += 1
        details = (
            db.session.query(TaskDetail)
            .filter(
                TaskDetail.task_header_id == header.id,
                TaskDetail.status == "PLANNED",
            )
            .all()
        )
        for detail in details:
            detail.status = "RELEASED"
            detail_count += 1

    return {"task_headers_released": header_count, "task_details_released": detail_count}


def mark_wave_released(wave_id: int) -> Optional[Waves]:
    wave = db.session.query(Waves).filter(Waves.id == wave_id).first()
    if wave is None:
        return None
    # Setting released_at writes (and locks) the wave row; take its orders first.
    _lock_wave_orders(wave_id)
    if wave.released_at is None:
        wave.released_at = _utcnow()
    release_wave_tasks(wave_id)
    _refresh_wave_orders(wave_id)
    return wave


def mark_wave_cancelled(wave_id: int) -> Optional[Waves]:
    wave = db.session.query(Waves).filter(Waves.id == wave_id).first()
    if wave is None:
        return None
    # Setting cancelled_at writes (and locks) the wave row; take its orders first.
    _lock_wave_orders(wave_id)
    if wave.cancelled_at is None:
        wave.cancelled_at = _utcnow()
    _refresh_wave_orders(wave_id)
    return wave


def mark_order_cancelled(order_id: str) -> Optional[Orders]:
    order = db.session.query(Orders).filter(Orders.id == order_id).first()
    if order is None:
        return None
    if order.cancelled_at is None:
        order.cancelled_at = _utcnow()
    recompute_order_status(order_id)
    return order


# ---------------------------------------------------------------------------
# Diagnostics (used by the admin UI / API)
# ---------------------------------------------------------------------------


def diagnose_wave(wave_id: int) -> Optional[Dict[str, Any]]:
    wave = db.session.query(Waves).filter(Waves.id == wave_id).first()
    if wave is None:
        return None
    cfg = get_lifecycle_config()
    wave_cfg = cfg.get("wave", {}) or {}
    signals = compute_wave_signals(wave, wave_config=wave_cfg)
    chosen = _resolve_status_from_rules(wave_cfg.get("rules", []) or [], signals, fallback=wave.status)
    matched_rules = [
        rule
        for rule in (wave_cfg.get("rules", []) or [])
        if all(bool(signals.get(name)) == bool(expected) for name, expected in (rule.get("when") or {}).items())
    ]
    return {
        "wave_id": int(wave.id),
        "current_status": wave.status,
        "is_terminal": _is_terminal(wave.status, wave_cfg.get("terminal_statuses", []) or []),
        "released_at": wave.released_at.isoformat() if wave.released_at else None,
        "cancelled_at": wave.cancelled_at.isoformat() if wave.cancelled_at else None,
        "clustering_requested_at": (wave.clustering_requested_at.isoformat() if wave.clustering_requested_at else None),
        "computed_status": chosen,
        "signals": signals,
        "matched_rules": matched_rules,
    }


def diagnose_order(order_id: str) -> Optional[Dict[str, Any]]:
    order = db.session.query(Orders).filter(Orders.id == order_id).first()
    if order is None:
        return None
    cfg = get_lifecycle_config()
    signals = compute_order_signals(order)
    order_cfg = cfg.get("order", {}) or {}
    chosen = _resolve_status_from_rules(order_cfg.get("rules", []) or [], signals, fallback=order.status)
    matched_rules = [
        rule
        for rule in (order_cfg.get("rules", []) or [])
        if all(bool(signals.get(name)) == bool(expected) for name, expected in (rule.get("when") or {}).items())
    ]
    return {
        "order_id": order.id,
        "current_status": order.status,
        "is_terminal": _is_terminal(order.status, order_cfg.get("terminal_statuses", []) or []),
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "computed_status": chosen,
        "signals": signals,
        "matched_rules": matched_rules,
    }


def reconcile_active(batch_size=100):
    """Scheduler only. Commit small batches and leave terminal records untouched."""
    result = {}
    for model, section in ((Orders, "order"), (Waves, "wave")):
        last = None
        checked = 0
        while True:
            config = get_lifecycle_config()
            terminal = config[section].get("terminal_statuses", [])
            query = db.session.query(model.id).filter(~model.status.in_(terminal))
            if last is not None:
                query = query.filter(model.id > last)
            ids = [row[0] for row in query.order_by(model.id).limit(batch_size)]
            if not ids:
                break
            if model is Orders:
                _refresh_orders_and_waves(ids, config=config, propagate=False)
            else:
                for wave_id in ids:
                    recompute_wave_status(wave_id, config=config)
            db.session.commit()
            last = ids[-1]
            checked += len(ids)
        result[section + "s_checked"] = checked
    return result
