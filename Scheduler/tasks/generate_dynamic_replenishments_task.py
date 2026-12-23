"""Generate dynamic replenishments scheduled task."""
from datetime import datetime
import logging

from Scheduler.decorators import scheduled_task
from Scheduler.utils import make_api_post_request

logger = logging.getLogger(__name__)


def _normalize_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


@scheduled_task(
    name="Generate Dynamic Replenishments",
    description="Analyzes eligible order demand and creates dynamic replenishment tasks into pickable ground locations."
)
def generate_dynamic_replenishments(config=None):
    """Generate dynamic replenishment tasks via API call to the web application."""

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
        order_statuses_to_consider = str(
            config.get(
                "order_statuses_to_consider",
                default="",
                type="String",
                description="Optional comma-separated order statuses to consider. Blank means all order statuses.",
            )
            or ""
        )
        only_consider_orders_in_waves = _normalize_bool(
            config.get(
                "only_consider_orders_in_waves",
                default=True,
                type="Boolean",
                description="Only consider orders that belong to a wave.",
            )
        )
        wave_statuses_to_consider = str(
            config.get(
                "wave_statuses_to_consider",
                default="",
                type="String",
                description="Optional comma-separated wave statuses to consider when waved-only is enabled. Blank means all wave statuses.",
            )
            or ""
        )
        area_id = str(
            config.get(
                "area_id",
                default="",
                type="String",
                description="Optional area id limiting dynamic destination locations. Blank means all pickable locations.",
            )
            or ""
        ).strip()
        max_skus_per_location = int(
            config.get(
                "max_skus_per_location",
                default=1,
                type="Integer",
                description="Maximum distinct product ids allowed in a dynamic destination location.",
            )
            or 1
        )
        destination_strategy = str(
            config.get(
                "destination_strategy",
                default="TOP_UP_FIRST",
                type="String",
                options=["TOP_UP_FIRST", "EMPTY_FIRST", "SORT_SEQUENCE"],
                description="Dynamic destination strategy: top up same SKU first, choose empty first, or use sort sequence only.",
            )
            or "TOP_UP_FIRST"
        ).strip().upper()
        batch_size = int(
            config.get(
                "batch_size",
                default=500,
                type="Integer",
                description="Maximum demand groups to process in one run.",
            )
            or 500
        )
        max_units_per_location = int(
            config.get(
                "max_units_per_location",
                default=0,
                type="Integer",
                description="Maximum units of a product sent to one destination; the rest spills to the next location. 0 means no cap.",
            )
            or 0
        )
    else:
        task_header_status = "RELEASED"
        task_detail_status = "RELEASED"
        allocation_template_id = 0
        order_statuses_to_consider = ""
        only_consider_orders_in_waves = True
        wave_statuses_to_consider = ""
        area_id = ""
        max_skus_per_location = 1
        destination_strategy = "TOP_UP_FIRST"
        batch_size = 500
        max_units_per_location = 0

    logger.info("[Generate Dynamic Replenishments Task] Starting at %s", datetime.utcnow())
    logger.info(
        "[Generate Dynamic Replenishments Task] Configuration: order_statuses=%s only_waved=%s wave_statuses=%s area_id=%s max_skus=%s destination_strategy=%s task_header_status=%s task_detail_status=%s allocation_template_id=%s batch_size=%s",
        order_statuses_to_consider,
        only_consider_orders_in_waves,
        wave_statuses_to_consider,
        area_id or None,
        max_skus_per_location,
        destination_strategy,
        task_header_status,
        task_detail_status,
        allocation_template_id or None,
        batch_size,
    )

    payload = {
        "task_header_status": task_header_status,
        "task_detail_status": task_detail_status,
        "order_statuses_to_consider": order_statuses_to_consider,
        "only_consider_orders_in_waves": only_consider_orders_in_waves,
        "wave_statuses_to_consider": wave_statuses_to_consider,
        "area_id": area_id or None,
        "max_skus_per_location": max(1, max_skus_per_location),
        "destination_strategy": destination_strategy,
        "batch_size": max(1, batch_size),
    }
    if max_units_per_location > 0:
        payload["max_units_per_location"] = max_units_per_location
    if allocation_template_id > 0:
        payload["allocation_template_id"] = allocation_template_id

    return make_api_post_request(
        api_path="/api/replenishments/generate-dynamic",
        task_name_for_logging="Generate Dynamic Replenishments Task",
        success_return_message_prefix="Dynamic replenishments API call successful",
        timeout=300,
        payload=payload,
    )
