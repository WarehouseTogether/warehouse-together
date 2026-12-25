"""Move a wave to its next step as soon as its own state allows it.

A wave's state says what comes next, and each step looks only at that state:

- allocated, with no pick tasks yet: request clustering (``auto_cluster``);
- every reservation has a pick task: release (``auto_release``).

So no step knows about the one before or after it. Each can be automatic or
manual on its own, and it makes no difference whether a person, an API call or
a scheduled job did the step before. The choices are copied from the wave
profile when the wave is created. (``auto_allocate`` acts when orders are
added; see ``change_membership``.)

Every status change passes through ``recompute_wave_status``, which registers a
wave that is due a step. The worker that allocates after a commit then takes
the step (``Web.engine.allocation.opportunities``), and the scheduled
Allocation Queue Processor takes any step that was missed. The clustering
itself stays with the clustering jobs, which hold each strategy's rules.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional
from uuid import uuid4

from sqlalchemy import or_

from Web.database import db
from Web.models import Waves

logger = logging.getLogger(__name__)

ACTOR = "automatic-wave-steps"
MAX_WAVES_PER_SWEEP = 500


def next_step(wave: Waves, readiness: Dict[str, bool]) -> Optional[str]:
    """The status to request for this wave now, or None to leave it as it is."""
    if wave.released_at or wave.cancelled_at or wave.closed_at:
        return None
    if not readiness["all_orderlines_allocated"] or readiness["clustering_requested"]:
        return None
    if readiness["all_orderlines_have_pick_task"]:
        return "RELEASED" if wave.auto_release else None
    return "CLUSTERING" if wave.auto_cluster else None


def advance_wave(wave_id: int) -> Optional[str]:
    """Take the wave's next automatic step, if one is due, and commit it.

    Never raises: a wave that can't move yet is looked at again by the
    scheduled queue processor.
    """
    from Web.engine.integration.requests import record_request
    from Web.engine.lifecycle.signals import compute_wave_readiness

    from .commands import WaveOperationError, change_status, locked_wave

    try:
        # Decide under the lock: a person or another process may have moved it on.
        wave = locked_wave(wave_id)
        step = next_step(wave, compute_wave_readiness(wave))
        if step is None:
            db.session.rollback()
            return None
        # Kept with the other wave commands, so the history shows what did it.
        record_request(
            db.session, ACTOR, f"WAVE:{wave_id}", uuid4().hex, {"status": step},
            lambda: change_status(wave_id, step), status_code=200,
        )  # fmt: skip
        logger.info("Wave %s moved to %s automatically", wave_id, step)
        return step
    except WaveOperationError as error:
        db.session.rollback()
        logger.info("Wave %s can't take its next automatic step yet: %s", wave_id, error)
    except Exception:
        db.session.rollback()
        logger.exception("Automatic step for wave %s failed; the queue processor will try again", wave_id)
    return None


def advance_due_waves(limit: int = MAX_WAVES_PER_SWEEP) -> int:
    """Take every step that is due but was missed, such as after a restart."""
    ids = [
        row.id
        for row in db.session.query(Waves.id)
        .filter(
            or_(Waves.auto_cluster.is_(True), Waves.auto_release.is_(True)),
            Waves.released_at.is_(None),
            Waves.cancelled_at.is_(None),
            Waves.closed_at.is_(None),
            Waves.clustering_requested_at.is_(None),
        )
        .order_by(Waves.priority, Waves.id)
        .limit(limit)
    ]
    db.session.rollback()
    return sum(advance_wave(wave_id) is not None for wave_id in ids)
