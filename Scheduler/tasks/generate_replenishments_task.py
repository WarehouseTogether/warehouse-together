"""Generate replenishments scheduled task."""
from datetime import datetime
import logging

from Scheduler.decorators import scheduled_task
from Scheduler.utils import make_api_post_request

logger = logging.getLogger(__name__)

@scheduled_task(
    name="Generate Replenishments",
    description="Analyzes stock levels in pick faces and triggers replenishment tasks from bulk storage when levels fall below thresholds."
)
def generate_replenishments(config=None):
    """Generate replenishment tasks via API call to the web application."""

    if config:
        task_header_status = str(
            config.get(
                "task_header_status",
                default="RELEASED",
                type="String",
                description="Status to set for generated replenishment task headers (PLANNED or RELEASED)",
            )
        ).strip().upper()
        task_detail_status = str(
            config.get(
                "task_detail_status",
                default="RELEASED",
                type="String",
                description="Status to set for generated replenishment task details (PLANNED or RELEASED)",
            )
        ).strip().upper()
        allocation_template_id = int(
            config.get(
                "allocation_template_id",
                default=0,
                type="Integer",
                description="Optional engine allocation template id used to reserve replenishment source stock",
            )
            or 0
        )
    else:
        task_header_status = "RELEASED"
        task_detail_status = "RELEASED"
        allocation_template_id = 0

    logger.info("[Generate Replenishments Task] Starting at %s", datetime.utcnow())
    logger.info(
        "[Generate Replenishments Task] Configuration: task_header_status=%s, task_detail_status=%s, allocation_template_id=%s",
        task_header_status,
        task_detail_status,
        allocation_template_id or None,
    )

    payload = {
        "task_header_status": task_header_status,
        "task_detail_status": task_detail_status,
    }
    if allocation_template_id > 0:
        payload["allocation_template_id"] = allocation_template_id

    return make_api_post_request(
        api_path="/api/replenishments/generate-min-max",
        task_name_for_logging="Generate Replenishments Task",
        success_return_message_prefix="Replenishments API call successful",
        timeout=300,
        payload=payload,
    )
