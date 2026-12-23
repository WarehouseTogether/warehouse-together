"""In-process coordination for queued print jobs."""

import os
from pathlib import Path
import threading
import time


_print_job_wait_condition = threading.Condition()


def notify_print_job_waiters() -> None:
    """Wake workers waiting for new queued print jobs."""
    with _print_job_wait_condition:
        _print_job_wait_condition.notify_all()

def worker_poll_age(*, record=False):
    """Last worker poll shared by web processes on the same deployment volume."""
    marker = Path(os.getenv("WT_MAINTENANCE_FILE", "logs/maintenance")).parent / "print-worker.poll"
    try:
        if record:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        return max(0, int(time.time() - marker.stat().st_mtime))
    except OSError:
        # Monitoring failure must never prevent a printer from collecting jobs.
        return None
