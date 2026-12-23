"""Reallocate order lines right after stock was taken back from them.

An adjustment, count or OUT lock that takes stock from order lines queues
those lines for allocation again and returns them as
``requeued_orderline_ids``. The code that owns the commit (the API endpoint)
then calls ``reallocate_orderlines`` with exactly those lines, after the
commit:

- Only the queue rows of those lines run, never the rest of their orders or
  the wider queue, so the cost follows the size of the change.
- It runs in its own transactions, so a failed allocation can't undo a valid
  count, and the allocator's locks never mix with the adjustment's.
- When a line's wave assignment now holds stock no pick task covers, and its
  wave already has pick work, the wave gets a clustering request. The site's
  clustering job adds the tasks to the same wave (RELEASED when the wave is
  released) with the site's container rules, and itself checks the wave is
  fully allocated before it builds anything.

Anything that can't be allocated stays queued for the scheduled allocator.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

MAX_LINES_PER_RUN = 500


def reallocate_orderlines(orderline_ids: Optional[Iterable[Optional[str]]]) -> Optional[Dict[str, object]]:
    """Allocate these order lines again. Call after the commit that queued them.

    Never raises: on failure the lines stay queued for the scheduled allocator.
    """
    from Web.database import db

    ids = sorted({str(value) for value in (orderline_ids or []) if value})
    if not ids:
        return None
    session = db.session
    result: Dict[str, object] = {"orderline_ids": ids, "allocation": [], "clustering_requested_wave_ids": []}
    try:
        from Web.engine.allocation.allocate_orders import allocate_orders

        for start in range(0, len(ids), MAX_LINES_PER_RUN):
            chunk = ids[start:start + MAX_LINES_PER_RUN]
            # One line has at most one open queue row per wave assignment.
            result["allocation"].append(allocate_orders(batch_size=len(chunk) * 4, orderline_ids=chunk))
        result["clustering_requested_wave_ids"] = request_clustering_for_uncovered_lines(session, ids)
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Immediate reallocation failed; the lines stay queued for the allocator", exc_info=True)
    return result


def request_clustering_for_uncovered_lines(session, orderline_ids: List[str]) -> List[int]:
    """Stamp a clustering request on waves where these lines hold uncovered stock.

    Line-scoped: looks only at these lines' wave assignments, never totals a
    whole wave. A wave is stamped when one of these lines has an ALLOCATED
    reservation no open pick task covers, and the wave already has pick work
    (it was clustered before). Waves not yet clustered follow their normal flow.
    """
    from sqlalchemy import func

    from Web.models import Allocations, TaskDetail, TaskHeader, WaveOrderlines, Waves
    from Web.engine.lifecycle import update_wave_header

    covered = (
        session.query(TaskDetail.id)
        .join(TaskHeader, TaskHeader.id == TaskDetail.task_header_id)
        .filter(
            TaskDetail.allocation_id == Allocations.id,
            func.upper(TaskHeader.task_type) == "PICK",
            TaskHeader.status.notin_(["CANCELLED", "COMPLETE"]),
            TaskDetail.status.notin_(["CANCELLED", "COMPLETE", "SHORT"]),
        )
        .correlate(Allocations)
        .exists()
    )
    wave_ids = sorted({
        int(wave_id)
        for (wave_id,) in session.query(WaveOrderlines.wave_id)
        .join(Allocations, Allocations.wave_assignment_id == WaveOrderlines.id)
        .filter(
            WaveOrderlines.orderline_id.in_(orderline_ids),
            Allocations.status == "ALLOCATED",
            ~covered,
        )
        .distinct()
        .all()
    })
    stamped: List[int] = []
    for wave_id in wave_ids:
        wave = session.query(Waves).filter(Waves.id == wave_id).with_for_update().populate_existing().first()
        if wave is None or wave.cancelled_at or wave.closed_at or wave.clustering_requested_at:
            continue
        has_pick_work = (
            session.query(TaskHeader.id)
            .filter(TaskHeader.wave_id == wave_id, TaskHeader.status != "CANCELLED")
            .first()
            is not None
        )
        if has_pick_work:
            update_wave_header(wave_id, {"clustering_requested_at": datetime.now(timezone.utc)}, lock=False)
            stamped.append(wave_id)
    return stamped
