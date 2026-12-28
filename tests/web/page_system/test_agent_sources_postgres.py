"""An agent's own SQL against PostgreSQL. Set WT_ASSISTANT_TEST_DATABASE_URL to an empty test database."""

from datetime import date
import os

import pytest
from sqlalchemy import create_engine, text
from types import SimpleNamespace

from Web.page_system import agent_sources

URL = os.getenv("WT_ASSISTANT_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="WT_ASSISTANT_TEST_DATABASE_URL is not set")
SECRET = "example-secret"


@pytest.fixture
def database(monkeypatch):
    engine = create_engine(URL)
    with engine.begin() as connection:
        if connection.scalar(text("SELECT count(*) FROM pg_namespace WHERE nspname IN ('engine', 'wms')")):
            pytest.fail("WT_ASSISTANT_TEST_DATABASE_URL must be an empty test database")
        for sql in (
            "CREATE SCHEMA engine", "CREATE SCHEMA wms",
            "CREATE TABLE wms.items (sku text PRIMARY KEY, qty int CHECK (qty >= 0), due date)",
            "CREATE TABLE wms.moves (id int, sku text REFERENCES wms.items)",
            "CREATE TABLE wms.orderlines (id int)",
            f"INSERT INTO wms.items SELECT 'A:' || n || '%', n, '2026-01-31' FROM generate_series(1, 150) n",
            "CREATE TABLE engine.global_settings (key text, value text)",
            f"INSERT INTO engine.global_settings VALUES ('google_api_key', '{SECRET}')",
            "CREATE TABLE engine.agent_conversations (state text)",
            "CREATE VIEW wms.sneaky AS SELECT value FROM engine.global_settings",
            "CREATE FUNCTION wms.take() RETURNS int LANGUAGE sql AS 'UPDATE wms.items SET qty = 0 RETURNING 1'",
        ):
            connection.execute(text(sql.replace(":", r"\:")))
    monkeypatch.setattr(agent_sources, "db", SimpleNamespace(engine=engine))
    yield engine
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA wms CASCADE"))
        connection.execute(text("DROP SCHEMA engine CASCADE"))
    engine.dispose()


def test_a_select_gives_rows_and_says_when_there_are_more(database):
    result = agent_sources.query({"sql": "SELECT sku, qty::text AS q, due FROM wms.items WHERE sku LIKE 'A:1%' ORDER BY qty LIMIT 1;"})
    assert result["rows"][0]["sku"] == "A:1%" and str(date(2026, 1, 31)) in str(result["rows"][0]["due"])
    assert "note" not in result
    many = agent_sources.query({"sql": "SELECT * FROM wms.items", "limit": 5000})
    assert len(many["rows"]) == 100 and "more than 100" in many["note"]


@pytest.mark.parametrize("sql", [
    "UPDATE wms.items SET qty = 0", "SELECT 1) q; COMMIT; UPDATE wms.items SET qty = 0; SELECT * FROM (SELECT 1",
    "WITH x AS (UPDATE wms.items SET qty = 0 RETURNING 1) SELECT * FROM x", "SELECT wms.take()", "SELECT * FROM wms.items FOR UPDATE",
    "SELECT value FROM engine.global_settings", "SELECT * FROM wms.sneaky", "SELECT (SELECT value FROM engine.global_settings LIMIT 1) FROM wms.items",
    "SELECT state FROM engine.agent_conversations", "SELECT query_to_xml('select value from engine.global_settings', true, true, '')",
    "SELECT * FROM ts_stat('select to_tsvector(value) from engine.global_settings')",
    "SELECT pg_terminate_backend(1)", 'SELECT "pg_advisory_lock"/**/(1)', "SELECT pg_read_file('/etc/passwd')", "SELECT * FROM pg_stats",
    "SELECT set_config('transaction_read_only', 'off', false)", "SELECT rolpassword FROM pg_authid",
    "COPY wms.items TO '/tmp/x'", "SELECT 1/0", "SELECT nothing FROM wms.items", "",
])
def test_nothing_is_changed_and_no_secret_is_read(database, sql):
    with pytest.raises(agent_sources.ToolError) as error:
        agent_sources.query({"sql": sql})
    assert SECRET not in str(error.value)
    with database.connect() as connection:
        assert connection.scalar(text("SELECT sum(qty) FROM wms.items")) == 11325


def test_the_structure_comes_from_the_database_without_private_tables(database):
    assert list(agent_sources.schema({"words": "items"})["tables"]) == ["wms.items"]
    assert list(agent_sources.schema({"words": "order lines"})["tables"]) == ["wms.orderlines"]
    table = agent_sources.schema({"table": "items"})
    assert table["columns"]["sku"] == "text not null"
    assert any("qty >= 0" in rule for rule in table["rules"]) and table["used_by"] == ["wms.moves"]
    assert "global_settings" in agent_sources.schema({"table": "wms.sneaky"})["view"]
    for private in ("engine.global_settings", "engine.agent_conversations", "public.user", "pg_authid"):
        with pytest.raises(agent_sources.ToolError):
            agent_sources.schema({"table": private})
