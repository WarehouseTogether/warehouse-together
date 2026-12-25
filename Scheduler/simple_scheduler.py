from __future__ import annotations

"""Lightweight replacement for APScheduler.

This module implements a very small subset of scheduling features:
  * Interval jobs (seconds)
  * Pause / resume / remove / run-now
  * Hot-reload of task modules each execution

Originally implemented under Web/scheduler, now moved into the
`Scheduler` package unchanged (except for import paths).
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import importlib
import logging
import threading
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional
import inspect
import json
from pathlib import Path
import time

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Job model
# ---------------------------------------------------------------------------


@dataclass
class Job:
    id: str
    func_ref: str  # e.g. "Scheduler.tasks:my_task"
    trigger: str = "interval"
    seconds: int = 60
    args: List[Any] = field(default_factory=list)
    kwargs: Dict[str, Any] = field(default_factory=dict)
    paused: bool = False
    next_run_time: datetime = field(init=False)
    running: bool = field(init=False, default=False)
    last_success: Optional[datetime] = field(init=False, default=None)
    consecutive_failures: int = field(init=False, default=0)

    started_at: Optional[datetime] = field(init=False, default=None)
    history: list = field(init=False, default_factory=list)

    def __post_init__(self):
        if self.trigger != "interval":
            raise ValueError("Only 'interval' trigger supported")
        if self.seconds <= 0:
            raise ValueError("seconds must be positive")
        self.next_run_time = datetime.utcnow() + timedelta(seconds=self.seconds)

    @property
    def callable(self) -> Callable[..., Any]:
        module_path, func_name = self.func_ref.split(":", 1)
        module: ModuleType = importlib.import_module(module_path)
        return getattr(module, func_name)

    def should_run(self, now: datetime) -> bool:
        return not self.paused and not self.running and now >= self.next_run_time

    def record_next(self):
        self.next_run_time = datetime.utcnow() + timedelta(seconds=self.seconds)

    def reserve(self, *, force: bool = False, now: Optional[datetime] = None) -> bool:
        """Mark the job as in-flight and reserve its next scheduled run."""
        if now is None:
            now = datetime.utcnow()
        if self.running:
            return False
        if not force and (self.paused or now < self.next_run_time):
            return False
        self.started_at = now
        self.running = True
        return True

    def mark_finished(self):
        self.started_at = None
        self.running = False
        self.record_next()


# ---------------------------------------------------------------------------
# Scheduler implementation
# ---------------------------------------------------------------------------


class SimpleScheduler:
    """Extremely lightweight scheduler running in a background thread."""

    def __init__(self, poll_interval: float = 1.0, app=None, enforce_task_allowlist: bool = False, history_path=None):
        self.jobs: Dict[str, Job] = {}
        self._lock = threading.RLock()
        self.poll_interval = poll_interval
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.app = app  # Store Flask app for context
        self.enforce_task_allowlist = enforce_task_allowlist

        self.history_path = Path(history_path) if history_path else None
        self.history_available = True
        self.history = {}
        if self.history_path and self.history_path.exists():
            try:
                saved = json.loads(self.history_path.read_text())
                if isinstance(saved, dict):
                    self.history = saved
            except (ValueError, OSError):
                self.history_available = False
                logger.exception("Cannot load scheduler history")

    def _checkpoint(self, job, pending=None):
        if not self.history_path or self.jobs.get(job.id) is not job:
            return
        self.history[job.id] = dict(func=job.func_ref, runs=job.history, failures=job.consecutive_failures,
                                    success=job.last_success.isoformat() if job.last_success else None,
                                    pending=pending)
        self._save_history()

    def _record_run(self, job, started, elapsed, manual, failure, summary):
        # Called under the scheduler lock. Persist only safe fields, never task payloads.
        entry = dict(started=started.isoformat() + "Z", duration_ms=round(elapsed * 1000),
                     manual=manual, error=failure, summary=summary)
        previous = job.history
        if self._found_nothing(entry) and previous and self._found_nothing(previous[0]):
            # A job that checks every few seconds would push real runs out of the list.
            previous = previous[1:]
        job.history = [entry, *previous[:19]]
        self._checkpoint(job)

    @staticmethod
    def _found_nothing(entry):
        return not entry["error"] and not entry["manual"] and entry["summary"] == {"waves_processed": 0}

    def _save_history(self):
        if not self.history_path:
            return
        try:
            self.history_path.parent.mkdir(exist_ok=True, parents=True)
            temp = self.history_path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.history))
            temp.replace(self.history_path)
            self.history_available = True
        except OSError:
            self.history_available = False
            logger.exception("Cannot save scheduler history")

    def _validate_func_ref(self, func_ref: str) -> None:
        """Ensure daemon-managed jobs only reference registered scheduler tasks."""
        if not self.enforce_task_allowlist:
            return
        from .decorators import job_registry

        allowed_refs = {
            metadata.get("func_ref")
            for metadata in job_registry.values()
            if isinstance(metadata, dict)
        }
        if func_ref not in allowed_refs:
            raise ValueError(f"Scheduler task '{func_ref}' is not registered in the task library")

    # Life-cycle ---------------------------------------------------------

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set())

    def start(self, daemon: bool = True):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="simple-scheduler", daemon=daemon)
        self._thread.start()
        logger.info("SimpleScheduler started")

    def shutdown(self, wait: bool = True):
        if not self._thread:
            return
        logger.info("Stopping SimpleScheduler …")
        self._stop_event.set()
        if wait:
            self._thread.join(timeout=5)
        logger.info("SimpleScheduler stopped")

    # CRUD ---------------------------------------------------------------

    def add_job(
        self,
        id: str,
        func: str,
        seconds: int,
        args: Optional[List[Any]] = None,
        kwargs: Optional[Dict[str, Any]] = None,
        replace_existing: bool = False,
        trigger: str = "interval",
    ) -> Job:
        if trigger != "interval":
            raise ValueError("Only 'interval' trigger supported")
        if seconds <= 0:
            raise ValueError("seconds must be positive")
        self._validate_func_ref(func)
        with self._lock:
            if id in self.jobs and self.jobs[id].running:
                raise RuntimeError("Cannot replace a running job")
            if id in self.jobs and not replace_existing:
                raise ValueError(f"Job '{id}' already exists – pass replace_existing=True to override")
            job = Job(id=id, func_ref=func, seconds=seconds, args=args or [], kwargs=kwargs or {}, trigger=trigger)
            saved = self.history.get(id)
            if isinstance(saved, dict) and saved.get("func") == func:
                try:
                    job.last_success = datetime.fromisoformat(saved["success"]) if saved["success"] else None
                    job.consecutive_failures = int(saved["failures"])
                    job.history = list(saved["runs"])[:20]
                    if saved.get("pending"):
                        # A restart cannot establish whether the preceding transaction committed.
                        interrupted = dict(saved["pending"], error="Interrupted · outcome unknown", duration_ms=None)
                        job.history = [interrupted, *job.history[:19]]
                        job.consecutive_failures += 1
                except (ValueError, TypeError, KeyError):
                    logger.warning("Invalid history for %s", id)
            self.jobs[id] = job
            logger.info("Job '%s' registered (every %ss)", id, seconds)
            return job

    def remove_job(self, id: str):
        with self._lock:
            if id in self.jobs:
                del self.jobs[id]
                self.history.pop(id, None)
                self._save_history()
                logger.info("Job '%s' removed", id)
            else:
                raise KeyError(id)

    def pause_job(self, id: str):
        with self._lock:
            job = self.jobs[id]
            job.paused = True
            logger.info("Job '%s' paused", id)

    def resume_job(self, id: str):
        with self._lock:
            job = self.jobs[id]
            job.paused = False
            # Resume on a fresh cadence instead of immediately replaying overdue runs.
            job.record_next()
            logger.info("Job '%s' resumed", id)

    def get_jobs(self) -> List[Job]:
        with self._lock:
            return list(self.jobs.values())

    def run_job(self, id: str):
        with self._lock:
            job = self.jobs[id]
            if not job.reserve(force=True):
                raise RuntimeError(f"Job '{id}' is already running")
        self._run_job_once(job, manual=True)

    # Update --------------------------------------------------------------

    def update_job(self, id: str, *, seconds: Optional[int] = None, trigger: Optional[str] = None) -> Job:
        """Update mutable fields of a job in-place.

        Currently only interval seconds are supported. If seconds is provided and
        positive, updates the job and recalculates the next run time relative to now.
        """
        with self._lock:
            if id not in self.jobs:
                raise KeyError(id)
            job = self.jobs[id]
            if trigger is not None and trigger != "interval":
                raise ValueError("Only 'interval' trigger supported")
            if seconds is not None:
                if seconds <= 0:
                    raise ValueError("seconds must be positive")
                job.seconds = seconds
                # Reset the next run time based on new cadence
                job.record_next()
            return job

    def rename_job(self, old_id: str, new_id: str, *, replace_existing: bool = False) -> Job:
        """Rename a job's identifier.

        When renaming, preserve all other attributes. If the destination ID exists
        and replace_existing is False, raise ValueError.
        """
        with self._lock:
            if old_id not in self.jobs:
                raise KeyError(old_id)
            if new_id == old_id:
                return self.jobs[old_id]
            if new_id in self.jobs and not replace_existing:
                raise ValueError(f"Job '{new_id}' already exists – pass replace_existing=True to override")
            job = self.jobs.pop(old_id)
            job.id = new_id
            self.jobs[new_id] = job
            self.history.pop(new_id, None)
            if old_id in self.history:
                self.history[new_id] = self.history.pop(old_id)
            self._save_history()
            logger.info("Job '%s' renamed to '%s'", old_id, new_id)
            return job

    # Internal loop ------------------------------------------------------

    def _run_loop(self):
        while not self._stop_event.is_set():
            now = datetime.utcnow()
            with self._lock:
                due = [j for j in self.jobs.values() if j.reserve(now=now)]
            for job in due:
                self._run_job_async(job)
            self._stop_event.wait(self.poll_interval)

    def _run_job_async(self, job: Job):
        threading.Thread(target=self._run_job_once, args=(job,), daemon=True).start()

    def _run_job_once(self, job: Job, *, manual=False):
        started = datetime.utcnow()
        clock = time.monotonic()
        failure = summary = None
        with self._lock:
            self._checkpoint(job, pending=dict(started=started.isoformat() + "Z", manual=manual))
        try:
            # If we have a Flask app, use its context for DB access
            if self.app:
                with self.app.app_context():
                    result = self._execute_job(job)
            else:
                result = self._execute_job(job)
                
            if isinstance(result, dict):
                summary = {key: value for key, value in result.items()
                           if key in ("issues", "orders_checked", "waves_checked", "waves_processed", "recovered", "processed")
                           and isinstance(value, int)}
            job.last_success = datetime.utcnow()
            job.consecutive_failures = 0
            logger.info("Job '%s' executed", job.id)
        except Exception as exc:  # pylint: disable=broad-except
            failure = type(exc).__name__
            job.consecutive_failures += 1
            logger.exception("Job '%s' raised exception", job.id)
            if manual:
                raise RuntimeError(f"Job '{job.id}' failed. Check the scheduler log.")
        finally:
            with self._lock:
                job.mark_finished()
                self._record_run(job, started, time.monotonic() - clock, manual, failure, summary)
    
    def _execute_job(self, job: Job):
        """Execute the job function with appropriate parameters."""
        self._validate_func_ref(job.func_ref)
        module_path, func_name = job.func_ref.split(":", 1)
        module: ModuleType = importlib.import_module(module_path)
        importlib.reload(module)
        
        # Get the function
        func = getattr(module, func_name)
        
        # Check if function accepts settings parameter by inspecting its signature
        sig = inspect.signature(func)
        
        # If function has a 'config' parameter, pass the settings manager
        if 'config' in sig.parameters:
            # Hot-reload scheduler support code as well as task modules. The
            # daemon can run for days while task setting contracts evolve.
            settings_module = importlib.import_module("Scheduler.settings_manager")
            importlib.reload(settings_module)
            settings = settings_module.SchedulerSettingsManager(job.id)
            result = func(*job.args, config=settings, **job.kwargs)
        else:
            # Original behavior for functions without config parameter
            result = func(*job.args, **job.kwargs)
        if isinstance(result, dict) and result.get("success") is False:
            raise RuntimeError(result.get("error") or result.get("errors") or "Task reported failure")
        return result
