"""Weekly usage report from an installation to the Warehouse Together team.

On by default, with an off switch at Admin -> Global Settings -> Usage reports.
Nothing is sent until an administrator has been shown the notice for a day, and
never from the public demo, a debug server, or when ``WT_USAGE_REPORTS=off``.

``build_report`` is the complete list of what is sent. Add nothing that could
identify a company, a person, a product or a site, and keep
docs/operations/usage-reports.md in step.

The choices are separate ``engine.global_settings`` rows, so that the scheduler
saving a result can never undo an administrator turning reports off.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from flask import current_app
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from Web.database import db
from Web.models import (
    Allocations,
    CountResult,
    DataRun,
    DeploymentHistory,
    GlobalSettings,
    Inspections,
    Journeys,
    Orders,
    OutboundShipments,
    Receipts,
    User,
    Waves,
    WorkOrder,
    utc_now,
)

# The PostHog project key. It can only add events, not read them, so it is safe
# to publish. While it is empty the whole feature is dormant.
PROJECT_KEY = ""
ENDPOINT = "https://eu.i.posthog.com/i/v0/e/"
EVENT = "weekly usage report"

SEND_EVERY = timedelta(days=7)
NOTICE_PERIOD = timedelta(days=1)
RETRY_AFTER = timedelta(days=1)
TIMEOUT_SECONDS = 10

OFF_KEY = "usage_reports_off"
SHOWN_KEY = "usage_reports_notice_shown"
DISMISSED_KEY = "usage_reports_notice_dismissed"
ID_KEY = "usage_reports_installation_id"
RESULT_KEY = "usage_reports_last_result"

ROOT = Path(__file__).resolve().parents[2]
USER_BANDS = (5, 20, 50, 200)
ORDER_BANDS = (100, 1_000, 10_000, 100_000)
FEATURES = {
    "receiving": Receipts.received_date,
    "waves": Waves.created_at,
    "picking": Allocations.picked_at,
    "shipping": OutboundShipments.shipped_at,
    "journeys": Journeys.created_at,
    "counts": CountResult.counted_at,
    "inspections": Inspections.completed_at,
    "work_orders": WorkOrder.created_at,
    "file_imports": DataRun.loaded_at,
}

logger = logging.getLogger(__name__)


def _get(key: str) -> str | None:
    return db.session.execute(select(GlobalSettings.value).where(GlobalSettings.key == key)).scalar_one_or_none()


def _set(key: str, value: str | None, description: str = "Managed on the Usage reports page.") -> None:
    row = db.session.query(GlobalSettings).filter_by(key=key).first()
    if value is None:
        if row:
            db.session.delete(row)
    elif row:
        row.value = value
    else:
        db.session.add(GlobalSettings(key=key, value=value, description=description))
    db.session.commit()


def _set_once(key: str, value: str) -> None:
    """Keep the first value when two people or services arrive together."""
    if _get(key) is None:
        try:
            _set(key, value)
        except IntegrityError:
            db.session.rollback()


def blocked_by() -> str | None:
    """Why this installation never reports, whatever is chosen on screen."""
    if not PROJECT_KEY:
        return "not_configured"
    if current_app.config.get("DEMO_MODE"):
        return "demo"
    if current_app.config.get("DEBUG"):
        return "debug"
    if os.getenv("WT_USAGE_REPORTS", "on").strip().lower() in {"off", "0", "false", "no"}:
        return "environment"
    return None


def is_on() -> bool:
    return blocked_by() is None and _get(OFF_KEY) is None


def turn_off() -> None:
    _set_once(OFF_KEY, "true")
    _set_once(DISMISSED_KEY, "true")


def turn_on() -> None:
    _set(OFF_KEY, None)


def notice_shown() -> None:
    _set_once(SHOWN_KEY, utc_now().isoformat())


def dismiss_notice() -> None:
    _set_once(DISMISSED_KEY, "true")


def installation_id() -> str:
    _set_once(ID_KEY, str(uuid.uuid4()))
    return str(_get(ID_KEY))


def _band(count: int, edges: tuple[int, ...]) -> str:
    if not count:
        return "0"
    low = 1
    for high in edges:
        if count <= high:
            return f"{low}-{high}"
        low = high + 1
    return f"over {edges[-1]}"


def _version() -> str:
    try:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"
    return version if re.fullmatch(r"\d+\.\d+\.\d+", version) else "custom"


def _failing_jobs() -> list[str]:
    """Built-in scheduler jobs whose latest run failed. Jobs a site has added or renamed are not named."""
    state_dir = Path(os.getenv("WT_MAINTENANCE_FILE", "logs/maintenance")).parent
    try:
        history = json.loads((state_dir / "scheduler-history.json").read_text(encoding="utf-8"))
        manifest = json.loads((ROOT / "deployment/engine_setup/manifest.json").read_text(encoding="utf-8"))
        built_in = {job["func_ref"] for job in manifest["scheduled_jobs"]}
        failing = {entry["func"] for entry in history.values() if entry.get("failures")}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return []
    return sorted(ref.rpartition(":")[2] for ref in failing & built_in)


def build_report() -> dict[str, Any]:
    """Everything that is sent, apart from the random installation ID."""
    now = utc_now()
    week, month = now - timedelta(days=7), now - timedelta(days=30)
    recent_orders = (
        select(Orders.id).where(Orders.creation_date >= month).limit(ORDER_BANDS[-1] + 1).subquery()
    )
    users = db.session.scalar(select(func.count()).select_from(User).where(User.active.is_(True)))
    orders = db.session.scalar(select(func.count()).select_from(recent_orders))
    last = db.session.execute(
        select(DeploymentHistory.operation, DeploymentHistory.status).order_by(DeploymentHistory.id.desc()).limit(1)
    ).first()
    mode = os.getenv("WT_DATABASE_MODE", "").strip()
    return {
        "version": _version(),
        "last_deployment": last.operation if last and last.operation in {"install", "upgrade", "restore"} else "none",
        "last_deployment_succeeded": bool(last and last.status == "success"),
        "database": mode if mode in {"local", "external"} else "unknown",
        "active_users": _band(users or 0, USER_BANDS),
        "orders_last_30_days": _band(orders or 0, ORDER_BANDS),
        "used_last_7_days": [
            name
            for name, column in FEATURES.items()
            if db.session.execute(select(column).where(column >= week).limit(1)).first()
        ],
        "failing_jobs": _failing_jobs(),
    }


def _last_result() -> dict[str, Any]:
    try:
        result = json.loads(_get(RESULT_KEY) or "{}")
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


def _passed(stamp: str | None, wait: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp or "")
    except ValueError:
        return False
    return utc_now() >= (then if then.tzinfo else then.replace(tzinfo=timezone.utc)) + wait


def status() -> dict[str, Any]:
    blocked = blocked_by()
    result = _last_result()
    return {
        "blocked_by": blocked,
        "on": is_on(),
        "show_notice": is_on() and _get(DISMISSED_KEY) is None,
        "installation_id": _get(ID_KEY),
        "sent_at": result.get("sent_at"),
        "sent": result.get("report"),
        "next_report": None if blocked == "not_configured" else build_report(),
    }


def _why_not_now() -> str | None:
    blocked = blocked_by()
    if blocked:
        return blocked
    if _get(OFF_KEY) is not None:
        return "off"
    shown = _get(SHOWN_KEY)
    if shown is None:
        return "notice_not_shown"
    if not _passed(shown, NOTICE_PERIOD):
        return "notice_period"
    result = _last_result()
    if result.get("sent_at") and not _passed(result["sent_at"], SEND_EVERY):
        return "not_due"
    if result.get("tried_at") and not _passed(result["tried_at"], RETRY_AFTER):
        return "retry_later"
    return None


def send_if_due() -> dict[str, Any]:
    """Send this week's report when it is due. A failure is logged and tried again the next day."""
    reason = _why_not_now()
    if reason:
        return {"sent": False, "reason": reason}
    report, sender = build_report(), installation_id()
    # Building takes a moment on a busy database; honour an off switch pressed meanwhile.
    db.session.rollback()
    if not is_on():
        return {"sent": False, "reason": "off"}
    result = {**_last_result(), "tried_at": utc_now().isoformat()}
    try:
        response = requests.post(
            ENDPOINT,
            json={
                "api_key": PROJECT_KEY,
                "event": EVENT,
                "distinct_id": sender,
                "properties": {
                    **report,
                    # No profile, no location lookup, and a placeholder instead of the sender's address.
                    "$process_person_profile": False,
                    "$geoip_disable": True,
                    "$ip": "0.0.0.0",
                },
            },
            timeout=TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        sent = response.status_code == 200
    except requests.RequestException:
        sent = False
    if sent:
        result = {"sent_at": utc_now().isoformat(), "report": report}
    else:
        logger.info("The usage report could not be sent. It will be tried again tomorrow.")
    _set(RESULT_KEY, json.dumps(result))
    return {"sent": sent, "reason": None if sent else "unreachable"}
