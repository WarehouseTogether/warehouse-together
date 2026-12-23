import importlib

import sqlalchemy as sa

from Web.engine.lifecycle.config import DEFAULT_LIFECYCLE_CONFIG


migration = importlib.import_module("Web.alembic.versions.20261122_120001_widen_wave_and_queue_status")


class _Inspector:
    def __init__(self, columns):
        self.columns = columns

    def has_table(self, table, schema=None):
        return table in self.columns

    def get_columns(self, table, schema=None):
        return [self.columns[table]]


def _run(monkeypatch, columns):
    altered = []
    monkeypatch.setattr(migration.op, "get_bind", lambda: None)
    monkeypatch.setattr(migration.sa, "inspect", lambda _bind: _Inspector(columns))
    monkeypatch.setattr(migration.op, "alter_column", lambda *args, **kwargs: altered.append((args, kwargs)))
    migration.upgrade()
    return altered


def test_migration_widens_bounded_status_columns(monkeypatch):
    altered = _run(monkeypatch, {
        "waves": {"name": "status", "type": sa.VARCHAR(11), "nullable": True},
        "allocation_queue": {"name": "status", "type": sa.VARCHAR(11), "nullable": True},
    })

    assert [args[:2] for args, _ in altered] == [("waves", "status"), ("allocation_queue", "status")]
    for _args, kwargs in altered:
        assert kwargs["schema"] == "wms"
        assert getattr(kwargs["type_"], "length", None) is None


def test_migration_skips_columns_that_are_already_unbounded(monkeypatch):
    altered = _run(monkeypatch, {"waves": {"name": "status", "type": sa.VARCHAR(), "nullable": True}})

    assert altered == []


def test_wave_model_status_holds_every_lifecycle_status():
    from Web.models import Waves

    statuses = {
        str(rule.get("status") or "")
        for section in DEFAULT_LIFECYCLE_CONFIG.values()
        for rule in section.get("rules", [])
    }
    assert "COMPLETE_WITH_SHORTS" in statuses
    length = getattr(Waves.__table__.c.status.type, "length", None)
    assert length is None or length >= max(map(len, statuses))
