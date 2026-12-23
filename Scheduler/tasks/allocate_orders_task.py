"""Allocate orders scheduled task."""
from datetime import datetime
import logging

from Scheduler.decorators import scheduled_task
from Scheduler.utils import make_api_post_request

logger = logging.getLogger(__name__)

@scheduled_task(
    name="Allocate Orders",
    description="Automatically allocates available stock to outstanding orders based on allocation priority rules."
)
def allocate_orders():
    """Allocate orders via API call to the web application."""
    
    logger.info("[Allocate Orders Task] Starting at %s", datetime.utcnow())
    
    return make_api_post_request(
        api_path="/api/allocations/executions",
        task_name_for_logging="Allocate Orders Task",
        success_return_message_prefix="Order allocation API call successful",
        timeout=60,
        payload={"max_batches": 20}
    ) 