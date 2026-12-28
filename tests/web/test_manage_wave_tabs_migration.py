"""The lists Manage Wave shows as tabs open for the groups that could already open Manage Wave."""

import importlib

from sqlalchemy import create_engine, text

migration = importlib.import_module("Web.alembic.versions.20261227_120001_manage_wave_tabs_access")


def test_groups_keep_working_on_the_tabs_and_nobody_else_gains_access(monkeypatch):
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS engine"))
        connection.execute(text("CREATE TABLE engine.pages (id INTEGER PRIMARY KEY, name TEXT)"))
        connection.execute(text("CREATE TABLE engine.page_permissions (page_id INTEGER, role_id INTEGER, PRIMARY KEY (page_id, role_id))"))
        connection.execute(text("INSERT INTO engine.pages VALUES (1, 'wave_order_selection'), (2, 'wave_orders'), (3, 'wave_lines'), (4, 'orders')"))
        connection.execute(text("INSERT INTO engine.page_permissions VALUES (1, 10), (1, 11), (2, 10), (3, 12), (4, 13)"))
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        for _ in range(2):
            migration.upgrade()
            held = {tuple(row) for row in connection.execute(text("SELECT page_id, role_id FROM engine.page_permissions"))}
            assert held == {(1, 10), (1, 11), (2, 10), (2, 11), (3, 10), (3, 11), (3, 12), (4, 13)}
    engine.dispose()
