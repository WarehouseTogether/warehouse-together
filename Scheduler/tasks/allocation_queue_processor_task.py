"""Allocation Queue Processor scheduled task."""
from datetime import datetime
import logging

from Scheduler.decorators import scheduled_task
from Scheduler.utils import make_api_post_request

logger = logging.getLogger(__name__)


@scheduled_task(
    name="Allocation Queue Processor",
    description=(
        "Processes queued allocation rows in priority order, and is the safety-net sweep for FAILED rows: "
        "each run re-tries FAILED groups with a recorded change, or not tried since the previous run."
    ),
)
def allocation_queue_processor(config):
    """Sweep FAILED rows, then process queued rows, via the allocations API.

    Stock changes normally reopen FAILED rows straight away. This run catches
    what they missed (a web restart or crash, bulk SQL, a lock lift, a custom
    rule's data): a FAILED group is re-tried once its last attempt is older
    than this job's own interval, so the sweep follows the scheduler setting.
    """
    configured_batch_size = int(
        config.get(
            'batch_size',
            default=100,
            type='Integer',
            description='Maximum number of queue rows to process in one API batch (1–500).',
        )
        or 100
    )
    # Existing installations may retain larger batches from allocate-all.
    # Keep scheduled processing compatible with the bounded executions API.
    batch_size = max(1, min(configured_batch_size, 500))
    if batch_size != configured_batch_size:
        logger.warning(
            "[Allocation Queue Processor] Configured batch_size=%s is outside the API range 1–500; using %s",
            configured_batch_size,
            batch_size,
        )

    sweep_max_groups = int(
        config.get(
            'sweep_max_groups',
            default=200,
            type='Integer',
            description='Maximum FAILED product/owner/template groups re-tried per run (1–5000).',
        )
        or 200
    )
    sweep_max_groups = max(1, min(sweep_max_groups, 5000))
    # The sweep's "not tried for" age is this job's own interval.
    interval_seconds = getattr(config, 'interval_seconds', None)
    if not isinstance(interval_seconds, int) or interval_seconds <= 0:
        interval_seconds = 3600  # interval unknown: re-try hourly
    sweep_max_age_minutes = max(1, min(-(-interval_seconds // 60), 10080))

    logger.info(
        "[Allocation Queue Processor] Starting at %s with batch_size=%s, sweep age=%s min, sweep groups=%s",
        datetime.utcnow(),
        batch_size,
        sweep_max_age_minutes,
        sweep_max_groups,
    )

    return make_api_post_request(
        api_path="/api/allocations/executions",
        task_name_for_logging="Allocation Queue Processor",
        success_return_message_prefix="Allocation queue processing API call successful",
        timeout=60,
        payload={
            "batch_size": batch_size,
            "max_batches": 20,
            "sweep_max_age_minutes": sweep_max_age_minutes,
            "sweep_max_groups": sweep_max_groups,
        },
    )
