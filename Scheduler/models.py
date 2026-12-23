from __future__ import annotations

"""Database models + persistence helpers for SimpleScheduler jobs."""

from typing import Optional

from flask import current_app, Flask
from sqlalchemy.exc import IntegrityError

# Use Web.database since we've added it to sys.path
from Web.database import db  # SQLAlchemy() instance


class ScheduledJob(db.Model):  # type: ignore[misc]
    __tablename__ = "scheduled_jobs"

    id = db.Column(db.String, primary_key=True)
    func_ref = db.Column(db.String, nullable=False)
    trigger = db.Column(db.String, nullable=False, default="interval")
    seconds = db.Column(db.Integer, nullable=True)
    args_json = db.Column(db.JSON, nullable=False, default=list)
    kwargs_json = db.Column(db.JSON, nullable=False, default=dict)
    paused = db.Column(db.Boolean, nullable=False, default=False)
    settings = db.Column(db.JSON, nullable=True)  # New field for task configuration

    def to_scheduler_kwargs(self):
        return {
            "id": self.id,
            "func": self.func_ref,
            "trigger": self.trigger,
            "seconds": self.seconds,
            "args": self.args_json,
            "kwargs": self.kwargs_json,
            "replace_existing": True,
        }

    @classmethod
    def from_api_payload(cls, data: dict) -> "ScheduledJob":
        return cls(
            id=data["id"],
            func_ref=data["func"],
            trigger=data.get("trigger", "interval"),
            seconds=data.get("seconds"),
            args_json=data.get("args", []),
            kwargs_json=data.get("kwargs", {}),
            paused=False,
            settings=data.get("settings", {}),  # Include settings in creation
        )


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def load_jobs_into_scheduler(scheduler) -> None:
    """Fetch all rows from *scheduled_jobs* and register them with *scheduler*."""
    current_app.logger.info("Loading persisted scheduler jobs from DB…")
    for row in ScheduledJob.query.all():
        try:
            scheduler.add_job(**row.to_scheduler_kwargs())
            if row.paused:
                scheduler.pause_job(row.id)
        except Exception as exc:  # pylint: disable=broad-except
            current_app.logger.error("Failed loading job '%s' from DB: %s", row.id, exc, exc_info=True)
    current_app.logger.info("%d jobs loaded from DB", ScheduledJob.query.count())


def upsert_job_from_payload(payload: dict) -> None:
    """Insert or update a ScheduledJob row from an API payload."""
    row = ScheduledJob.query.get(payload["id"])
    if row is None:
        row = ScheduledJob.from_api_payload(payload)
        db.session.add(row)
    else:
        row.func_ref = payload["func"]
        row.trigger = payload.get("trigger", "interval")
        row.seconds = payload.get("seconds")
        row.args_json = payload.get("args", [])
        row.kwargs_json = payload.get("kwargs", {})
        # Only update settings if provided in payload, otherwise preserve existing
        if "settings" in payload:
            row.settings = payload["settings"]
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise


def delete_job(job_id: str) -> None:
    row = ScheduledJob.query.get(job_id)
    if row:
        db.session.delete(row)
        db.session.commit()


def set_job_paused(job_id: str, paused: bool) -> None:
    row = ScheduledJob.query.get(job_id)
    if row:
        row.paused = paused
        db.session.commit()


def update_job_fields(job_id: str, *, trigger: str | None = None, seconds: int | None = None, func_ref: str | None = None) -> None:
    """Persist updates to a job's mutable fields in the database."""
    row = ScheduledJob.query.get(job_id)
    if not row:
        raise KeyError(job_id)
    if trigger is not None:
        row.trigger = trigger
    if seconds is not None:
        row.seconds = seconds
    if func_ref is not None:
        row.func_ref = func_ref
    db.session.commit()


def rename_job_row(old_id: str, new_id: str, *, replace_existing: bool = False) -> None:
    """Rename a job's primary key. Optionally replace an existing destination."""
    old_row = ScheduledJob.query.get(old_id)
    if not old_row:
        raise KeyError(old_id)
    existing = ScheduledJob.query.get(new_id)
    if existing and not replace_existing:
        raise IntegrityError("Duplicate key", params=None, orig=None)  # signal conflict
    # If replacing, delete destination first to avoid PK conflict
    if existing and replace_existing:
        db.session.delete(existing)
        db.session.flush()
    old_row.id = new_id
    db.session.commit()


# ---------------------------------------------------------------------------
# Schema helper
# ---------------------------------------------------------------------------


def ensure_schema(app: Optional[Flask] = None):
    """Create the *scheduled_jobs* table if it does not yet exist."""
    from sqlalchemy import inspect
    from Scheduler.minimal_app import create_minimal_app
    
    if app is None:
        app = create_minimal_app()
        
    with app.app_context():
        # Now we're in app context so db.engine will work
        inspector = inspect(db.engine)
        if "scheduled_jobs" not in inspector.get_table_names():
            # Ensure the model is registered with this db instance's metadata
            # before calling create_all
            db.create_all()  # creates only missing tables
            print("Created scheduled_jobs table")
        else:
            print("scheduled_jobs table already exists") 