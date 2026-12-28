"""Saved conversations, so an agent page still has them after a reload.

The browser owns a running conversation and saves it here. Each belongs to one
person, and nobody else can list or open it, administrators included: what
administrators can read is the log. Both are kept for ``agent_log_days``.
"""

from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from Web.database import db
from Web.models import AgentConversation
from Web.page_system import agent_log

MAX_STATE = 2_000_000
MAX_LISTED = 30
table = AgentConversation.__table__


def _mine(page_name, user_id):
    return (table.c.page_name == page_name) & (table.c.user_id == user_id)


def listed(page_name, user_id):
    query = select(table.c.id, table.c.title, table.c.asked_by, table.c.params, table.c.updated_at)
    query = query.where(_mine(page_name, user_id)).order_by(table.c.updated_at.desc()).limit(MAX_LISTED)
    with db.engine.connect() as connection:
        return [{**row, "updated_at": row["updated_at"].isoformat()} for row in connection.execute(query).mappings()]


def load(conversation, page_name, user_id):
    query = select(table.c.state).where(_mine(page_name, user_id), table.c.id == conversation)
    with db.engine.connect() as connection:
        return connection.scalar(query)


def save(conversation, page_name, user_id, body):
    """Save a conversation. Returns False when this site keeps none."""
    state, params = body.get("state"), body.get("params") or {}
    if not isinstance(state, dict) or not isinstance(params, dict):
        raise ValueError("Unknown conversation.")
    # PostgreSQL JSON cannot hold a null character.
    text = json.dumps(state).replace("\\u0000", "")
    if len(text) > MAX_STATE:
        # What was looked up can be looked up again. What was said cannot.
        helpers = state.get("helpers") if isinstance(state.get("helpers"), dict) else {}
        for thread in (state.get("thread"), *helpers.values()):
            if isinstance(thread, dict):
                thread["history"] = []
        text = json.dumps(state).replace("\\u0000", "")
        if len(text) > MAX_STATE:
            raise ValueError("This conversation is too long to save. Start a new one.")
    now = datetime.now(timezone.utc)
    values = {
        "id": conversation, "page_name": page_name, "user_id": user_id, "state": json.loads(text), "updated_at": now,
        "title": str(body.get("title") or "Conversation").replace("\x00", "")[:120],
        "asked_by": str(body["askedBy"])[:200] if body.get("askedBy") else None,
        "params": {str(k)[:100]: str(v)[:500] for k, v in list(params.items())[:20]},
    }
    with db.engine.begin() as connection:
        days = agent_log.days_kept(connection)
        if not days:
            return False
        connection.execute(delete(table).where(table.c.updated_at < now - timedelta(days=days)))
        new = insert(table).values(values)
        # An id already used by someone else, or on another page, is left alone.
        saved = connection.execute(new.on_conflict_do_update(
            index_elements=[table.c.id], set_={"state": new.excluded.state, "updated_at": now}, where=_mine(page_name, user_id),
        ))
        if not saved.rowcount:
            raise ValueError("Unknown conversation.")
    return True


def remove(conversation, page_name, user_id):
    with db.engine.begin() as connection:
        connection.execute(delete(table).where(_mine(page_name, user_id), table.c.id == conversation))
