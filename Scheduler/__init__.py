from __future__ import annotations

"""Scheduler package – standalone, outside the main Web app.

Contains the lightweight scheduler, REST API, tasks (dynamically discovered),
and persistence models.
"""

import sys
import logging # Make sure logging is configured early if discovery uses it
import os
from pathlib import Path

# Configure basic logging for the daemon startup if not already configured elsewhere
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- Path setup --- 
# Keep the legacy top-level Web modules importable while they are migrated to
# package-qualified imports.
# This must happen *before* discovery or importing modules that rely on these paths.

PROJECT_ROOT = Path(__file__).resolve().parent.parent  # Parent of Scheduler/ is project root
WEB_DIR = PROJECT_ROOT / "Web"

logger.debug(f"PROJECT_ROOT for daemon: {PROJECT_ROOT}")
logger.debug(f"WEB_DIR for daemon: {WEB_DIR}")

if str(WEB_DIR) not in sys.path:
    sys.path.insert(0, str(WEB_DIR))
    logger.debug(f"Added to sys.path: {WEB_DIR}")

# --- Core component re-exports --- 
from .decorators import job_registry, scheduled_task  # Decorator and registry
from .simple_scheduler import SimpleScheduler      # Core scheduler class
from .discovery import discover_tasks              # Task discovery function

# --- Dynamic Task Discovery --- 
# Updated to look in the new Scheduler/tasks directory
TASKS_PKG_DIR = Path(__file__).resolve().parent / "tasks"
# Python import prefix for modules in that directory.
TASKS_MODULE_PREFIX = "Scheduler.tasks"

# Skip task discovery during testing to prevent model import conflicts
if os.getenv('PYTEST_DISABLE_SCHEDULER_DISCOVERY') == '1' or os.getenv('FLASK_ENV') == 'testing':
    logger.info("Skipping task discovery during testing to prevent model import conflicts")
    # Initialize empty job registry for testing
    from .decorators import job_registry
    job_registry.clear()
else:
    logger.info("Initiating dynamic task discovery...")
    discover_tasks(TASKS_PKG_DIR, TASKS_MODULE_PREFIX)
    logger.info(f"Task discovery finished. Current job registry: {job_registry}")
