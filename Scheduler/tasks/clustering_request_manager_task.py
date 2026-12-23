"""Clustering Request Manager scheduled task."""
import logging
from datetime import datetime, timezone

from sqlalchemy import func

from Scheduler.decorators import scheduled_task

logger = logging.getLogger(__name__)


@scheduled_task(
    name="Clustering Request Manager",
    description="Marks eligible allocated waves as pending clustering based on configured wave filters.",
)
def clustering_request_manager(config):
    """
    Monitor configured wave filters and request clustering by stamping the wave
    header. This task only creates pending work; clustering workers create the
    pick/container tasks.
    """
    from Web.database import db
    from Web.models import Orders, Orderlines, WaveOrderlines, Waves
    from Web.engine.lifecycle import update_wave_header
    from Web.engine.lifecycle.signals import compute_wave_signals

    def _parse_csv_setting(raw_value):
        return [item.strip().upper() for item in str(raw_value or "").split(",") if item.strip()]

    target_wave_statuses = _parse_csv_setting(
        config.get(
            "wave_statuses_to_request",
            default="ALLOCATED",
            type="String",
            description="Comma-separated wave statuses eligible for clustering request.",
        )
    )
    target_wave_strategy_ids = _parse_csv_setting(
        config.get(
            "wave_strategy_ids",
            default="",
            type="String",
            description="Optional comma-separated wave strategy ids to require.",
        )
    )
    target_wave_profile_ids = _parse_csv_setting(
        config.get(
            "wave_profile_ids",
            default="",
            type="String",
            description="Optional comma-separated wave profile ids to require.",
        )
    )
    target_order_types = _parse_csv_setting(
        config.get(
            "order_types",
            default="",
            type="String",
            description="Optional comma-separated order types to require.",
        )
    )
    batch_size = int(
        config.get(
            "batch_size",
            default=100,
            type="Integer",
            description="Maximum number of waves to stamp in one run.",
        )
        or 100
    )

    query = db.session.query(Waves).filter(Waves.clustering_requested_at.is_(None))

    if target_wave_statuses:
        query = query.filter(func.upper(Waves.status).in_(target_wave_statuses))
    if target_wave_strategy_ids:
        query = query.filter(func.upper(Waves.wave_strategy_id).in_(target_wave_strategy_ids))
    if target_wave_profile_ids:
        query = query.filter(func.upper(Waves.wave_profile_id).in_(target_wave_profile_ids))
    if target_order_types:
        query = (
            query.join(WaveOrderlines, WaveOrderlines.wave_id == Waves.id)
            .join(Orderlines, Orderlines.id == WaveOrderlines.orderline_id)
            .join(Orders, Orders.id == Orderlines.order_id)
            .filter(func.upper(Orders.order_type).in_(target_order_types))
            .distinct()
        )

    candidates = (
        query.order_by(Waves.priority.asc(), Waves.created_at.asc(), Waves.id.asc())
        .limit(batch_size)
        .all()
    )

    requested = 0
    skipped = 0
    now = datetime.now(timezone.utc)
    for wave in candidates:
        signals = compute_wave_signals(wave)
        if not signals.get("all_orderlines_allocated"):
            skipped += 1
            continue
        if signals.get("pick_tasks_cover_allocations"):
            skipped += 1
            continue
        update_wave_header(
            int(wave.id),
            {"clustering_requested_at": now},
            lock=False,
        )
        requested += 1

    db.session.commit()
    logger.info(
        "[Clustering Request Manager] Requested clustering for %s wave(s), skipped %s.",
        requested,
        skipped,
    )

    return {
        "success": True,
        "clustering_requested": requested,
        "waves_skipped": skipped,
        "wave_statuses_checked": target_wave_statuses,
        "wave_strategy_ids_checked": target_wave_strategy_ids,
        "wave_profile_ids_checked": target_wave_profile_ids,
        "order_types_checked": target_order_types,
    }
