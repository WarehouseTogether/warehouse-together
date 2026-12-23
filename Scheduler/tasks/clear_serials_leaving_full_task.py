"""Clear serials left on stock after a product leaves FULL serial capture."""
import logging

from Scheduler.decorators import scheduled_task

logger = logging.getLogger(__name__)


@scheduled_task(
    name="Clear Serials After Leaving FULL",
    description=(
        "For products no longer in FULL serial capture, clears serial numbers on lines outside packed "
        "cartons in short batches, then merges the affected locations. Idempotent and resumable."
    ),
)
def clear_serials_leaving_full(config):
    from Web.database import db
    from Web.engine.inventory import serial_mode_sweep

    batch_size = int(
        config.get(
            "batch_size",
            default=serial_mode_sweep.DEFAULT_BATCH_SIZE,
            type="Integer",
            description="Serial lines cleared per transaction (each batch briefly holds the product's serial locks).",
        )
        or serial_mode_sweep.DEFAULT_BATCH_SIZE
    )
    merge = config.get(
        "merge_locations",
        default=True,
        type="Boolean",
        description="Merge the cleared lines' locations straight away (otherwise they merge at the next merge).",
    )
    if isinstance(merge, str):
        merge = merge.strip().lower() not in ("false", "0", "no", "")
    try:
        result = serial_mode_sweep.clear_serials_left_full(batch_size=batch_size, merge=bool(merge))
    finally:
        db.session.remove()
    logger.info(
        "[Clear Serials After Leaving FULL] Cleared %s serial line(s) across %s product(s).",
        result["cleared"], result["products"],
    )
    return {"success": True, **result}
