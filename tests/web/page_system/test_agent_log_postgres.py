"""The agent conversation log and the supplied pages that show it, on PostgreSQL."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from types import SimpleNamespace

from Web.page_system import agent_history, agent_log

URL = os.getenv("WT_ASSISTANT_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="WT_ASSISTANT_TEST_DATABASE_URL is not set")
PAGES = Path(agent_log.__file__).parent / "catalog/pages/agents"


@contextmanager
def inside(connection):
    with connection.begin_nested():
        yield connection


@pytest.fixture
def log(monkeypatch):
    """A connection whose tables are temporary copies, undone at the end."""
    engine = create_engine(URL)
    with engine.connect() as connection:
        outer = connection.begin()
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS engine"))
        connection.execute(text("DROP TABLE IF EXISTS engine.agent_log, engine.agent_conversations, engine.global_settings CASCADE"))
        connection.execute(text('CREATE TABLE IF NOT EXISTS public."user" (id bigint, username text, email text)'))
        for table in (agent_log.table, agent_history.table, agent_log.GlobalSettings.__table__):
            table.create(connection)
        monkeypatch.setattr(agent_log, "db", SimpleNamespace(engine=SimpleNamespace(begin=lambda: inside(connection), connect=lambda: inside(connection))))
        monkeypatch.setattr(agent_history, "db", agent_log.db)
        yield connection
        outer.rollback()
    engine.dispose()


def page_rows(connection, name, **params):
    sql = json.loads((PAGES / f"{name}.json").read_text())["elements"]["table"]["sql"]
    return [dict(row) for row in connection.execute(text(sql), params).mappings()]


def test_a_conversation_can_be_followed_from_start_to_finish(log):
    one = "a" * 32
    row = agent_log.start("STEP", "headless_wms", 1, one, "r1", "m", "What is due\x00 in?")
    agent_log.finish(row, "CONTINUED", reply="Checking", tokens=10, calls=[
        {"name": "read", "query": '{"page": "purchase_orders"}', "result": {"error": "Unknown parameters"}},
        {"name": "read", "query": "{}", "result": {"rows": ["x" * 9000]}},
    ])
    agent_log.start("STEP", "headless_wms", 1, one, "r1", "m", "What is due in?")
    summary = page_rows(log, "admin_agent_conversations")[0]
    assert (summary["first_request"], summary["steps"], summary["failed_lookups"]) == ("What is due in?", 2, 1)
    assert summary["status"] == "WORKING" and summary["tokens"] == 10
    log.execute(text("UPDATE engine.agent_log SET started_at = now() - interval '1 hour' WHERE status = 'WORKING'"))
    assert page_rows(log, "admin_agent_conversations")[0]["status"] == "NO_ANSWER"
    steps = page_rows(log, "admin_agent_conversation", conversation_id=one)
    assert [s["request"] for s in steps] == ["What is due in?", None]
    assert steps[0]["problem"] == "Unknown parameters" and "purchase_orders" in steps[0]["looked_up"]


def test_old_conversations_go_and_the_log_can_be_turned_off(log):
    agent_log.start("STEP", "a", 1, "a" * 32)
    log.execute(text("UPDATE engine.agent_log SET started_at = :old"), {"old": datetime.now(timezone.utc) - timedelta(days=40)})
    agent_log.start("STEP", "a", 1, "b" * 32)
    assert log.scalar(text("SELECT string_agg(conversation_id, ',') FROM engine.agent_log")) == "b" * 32
    log.execute(text("INSERT INTO engine.global_settings (key, value) VALUES ('agent_log_days', '0')"))
    assert agent_log.start("STEP", "a", 1, "c" * 32) is None


def state(text, history=()):
    return {"thread": {"items": [{"kind": "user", "text": text}], "history": list(history)}, "helpers": {}}


def test_a_saved_conversation_belongs_to_one_person_and_one_page(log):
    one = "a" * 32
    assert agent_history.save(one, "helper", 1, {"title": "Hi", "state": state("Hi\x00"), "params": {"order_id": "SO-1"}})
    agent_history.save(one, "helper", 1, {"title": "Ignored", "state": state("Hi again")})
    listed = agent_history.listed("helper", 1)
    assert [(c["id"], c["title"], c["params"]) for c in listed] == [(one, "Hi", {"order_id": "SO-1"})]
    assert agent_history.load(one, "helper", 1)["thread"]["items"][0]["text"] == "Hi again"
    for page, user in (("helper", 2), ("other", 1)):
        assert agent_history.load(one, page, user) is None and not agent_history.listed(page, user)
        with pytest.raises(ValueError):
            agent_history.save(one, page, user, {"state": state("Mine now")})
        agent_history.remove(one, page, user)
    assert agent_history.load(one, "helper", 1)["thread"]["items"][0]["text"] == "Hi again"
    agent_history.remove(one, "helper", 1)
    assert not agent_history.listed("helper", 1)


def test_long_and_old_conversations_and_the_off_switch(log, monkeypatch):
    monkeypatch.setattr(agent_history, "MAX_STATE", 500)
    agent_history.save("a" * 32, "helper", 1, {"state": state("Hi", ["x" * 600])})
    assert agent_history.load("a" * 32, "helper", 1) == state("Hi")
    with pytest.raises(ValueError, match="too long"):
        agent_history.save("a" * 32, "helper", 1, {"state": state("x" * 600)})
    log.execute(text("UPDATE engine.agent_conversations SET updated_at = now() - interval '40 days'"))
    agent_history.save("b" * 32, "helper", 1, {"state": state("New")})
    assert [c["id"] for c in agent_history.listed("helper", 1)] == ["b" * 32]
    log.execute(text("INSERT INTO engine.global_settings (key, value) VALUES ('agent_log_days', '0')"))
    assert agent_history.save("c" * 32, "helper", 1, {"state": state("New")}) is False
