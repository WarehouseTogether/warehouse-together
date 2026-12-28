"""The record of agent conversations, for finding out why one went wrong.

A row is written before each model call and completed after it, so a step that
never came back is still there, marked WORKING. Logging must never stop an
agent: if it fails, the reason goes to the web server log and work carries on.

``agent_log_days`` on the Parameters page sets how long rows and saved
conversations are kept. The default is 30 days, and 0 keeps neither.
"""

from datetime import datetime, timedelta, timezone
import json
import logging
import re

from sqlalchemy import delete, insert, select, update

from Web.database import db
from Web.models import AgentLog, GlobalSettings

SETTING = "agent_log_days"
DEFAULT_DAYS = 30
MAX_TEXT = 8000
# Enough of each result to see what the agent saw, without storing whole pages again.
MAX_RESULT = 4000

table = AgentLog.__table__
logger = logging.getLogger(__name__)


def conversation_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9-]{16,64}", value):
        raise ValueError("Unknown conversation.")
    return value


def days_kept(connection):
    saved = connection.scalar(select(GlobalSettings.value).where(GlobalSettings.key == SETTING))
    text = str(saved if saved is not None else "").strip()
    return int(text) if text.isdecimal() else DEFAULT_DAYS


def _text(value):
    # PostgreSQL text cannot hold a null character.
    return str(value).replace("\x00", "")[:MAX_TEXT] if value else None


def _calls(entries):
    kept = []
    for entry in entries or []:
        result = json.dumps(entry.get("result"), default=str)
        kept.append({"name": entry.get("name"), "arguments": entry.get("query"),
                     "result": entry.get("result") if len(result) <= MAX_RESULT else result[:MAX_RESULT] + "…"})
    return json.loads(json.dumps(kept, default=str).replace("\\u0000", "")) or None


def start(event, page_name, user_id, conversation, run_id=None, model=None, request=None, asked_by=None):
    """Write the row for a step that is about to run. Returns its id, or None when it was not logged."""
    try:
        with db.engine.begin() as connection:
            days = days_kept(connection)
            if not days:
                return None
            now = datetime.now(timezone.utc)
            seen = select(table.c.id).where(table.c.conversation_id == conversation)
            if connection.scalar(seen.limit(1)) is None:
                connection.execute(delete(table).where(table.c.started_at < now - timedelta(days=days)))
            if run_id and connection.scalar(seen.where(table.c.run_id == run_id).limit(1)) is not None:
                request = None  # Already recorded on the first step of this run.
            return connection.scalar(insert(table).values(
                conversation_id=conversation, run_id=run_id, page_name=page_name, user_id=user_id, event=event, asked_by=_text(asked_by),
                status="WORKING", model=model, request=_text(request), started_at=now,
            ).returning(table.c.id))
    except Exception:
        logger.warning("Could not log an agent step", exc_info=True)
        return None


def finish(row_id, status, *, reply=None, calls=None, error=None, tokens=None):
    if row_id is None:
        return
    try:
        with db.engine.begin() as connection:
            connection.execute(update(table).where(table.c.id == row_id).values(
                status=status, reply=_text(reply), calls=_calls(calls), error=_text(error), tokens=tokens,
                finished_at=datetime.now(timezone.utc),
            ))
    except Exception:
        logger.warning("Could not log an agent step", exc_info=True)
