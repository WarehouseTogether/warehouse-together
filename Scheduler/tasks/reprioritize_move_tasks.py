"""Reprioritize move tasks based on failed allocations scheduled task."""
from datetime import datetime
import logging

from Scheduler.decorators import scheduled_task

logger = logging.getLogger(__name__)

@scheduled_task(
    name="Reprioritize Move Tasks",
    description="Finds replenishment tasks that are blocking order allocations and boosts their priority so they are completed faster."
)
def reprioritize_move_tasks(config=None):
    """Reprioritize REPLENISHMENT tasks based on failed allocations via API call to the web application.
    
    This task finds failed allocation queue entries and bumps the priority of related
    REPLENISHMENT tasks to help resolve stock issues that are causing allocation failures.
    """
    
    # Get configuration options (with defaults for backward compatibility)
    if config:
        enable_detailed_logging = config.get('enable_detailed_logging', default=True, type="Boolean", description="Enable detailed logging for debugging")
        blocked_allocation_replen_priority = config.get('blocked_allocation_replen_priority', default=70, type="Integer", description="Set replenishments to this priority when they are blocking an allocation (default - 70)")
        max_tasks_to_process = config.get('max_tasks_to_process', default=1000, type="Integer", description="Maximum number of tasks to process in one run")
    else:
        # Fallback for when config is not available (backward compatibility)
        enable_detailed_logging = True
        blocked_allocation_replen_priority = 70
        max_tasks_to_process = 1000
    
    if enable_detailed_logging:
        logger.info("[Reprioritize Move Tasks] Starting at %s", datetime.utcnow())
        logger.info(f"Configuration: blocked_allocation_priority={blocked_allocation_replen_priority}, max_tasks={max_tasks_to_process}")
    
    # This is scheduling policy, not a public warehouse operation. The
    # scheduler already runs inside the Web application/database context.
    from Web.database import db
    from Web.engine.tasks.priorities import reprioritize_failed_allocations
    try:
        result = reprioritize_failed_allocations(
            target_priority=blocked_allocation_replen_priority,
            task_types=['REPLENISHMENT'], max_tasks=max_tasks_to_process,
        )
        db.session.commit()
        return result['message']
    except Exception:
        db.session.rollback()
        raise
