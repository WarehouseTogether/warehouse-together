#!/usr/bin/env python3
"""
Standalone Flask application for the scheduler daemon.
This runs the scheduler as a separate service.
"""

import os
from pathlib import Path
from .minimal_app import create_minimal_app
from .simple_scheduler import SimpleScheduler
from .models import load_jobs_into_scheduler, ensure_schema
from .api import create_api_blueprint
from .config import get_scheduler_daemon_host, get_scheduler_daemon_port
from .port_guard import assert_port_available
from Web.logging_config import init_service_logger, get_scheduler_logger

# Initialize centralized logging system
init_service_logger("scheduler")
logger = get_scheduler_logger(__name__)
logger.info("Starting Scheduler Daemon")

# Get port from environment variables
port = get_scheduler_daemon_port()

# Refuse to start over another service. Process supervision should stop stale
# scheduler instances; this daemon must never kill an arbitrary port owner.
if __name__ == "__main__":
    try:
        assert_port_available(port)
    except RuntimeError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc

# Create Flask app and scheduler instances
app = create_minimal_app()
state_dir = Path(os.getenv("WT_MAINTENANCE_FILE", "logs/maintenance")).parent
scheduler = SimpleScheduler(app=app, enforce_task_allowlist=True, history_path=state_dir / "scheduler-history.json")

# First ensure the schema exists
ensure_schema(app)

# Now setup and start the scheduler within app context
with app.app_context():
    load_jobs_into_scheduler(scheduler)

# Register REST API blueprint for scheduler operations
app.register_blueprint(create_api_blueprint(scheduler))

# Start the scheduler in a background thread
scheduler.start(daemon=True)

# Get port from environment variables
host = get_scheduler_daemon_host()
port = get_scheduler_daemon_port()

logger.info(f"Scheduler daemon initialised – listening on http://{host}:{port} …")

if __name__ == "__main__":
    from waitress import serve

    serve(app, host=host, port=port, threads=4)
