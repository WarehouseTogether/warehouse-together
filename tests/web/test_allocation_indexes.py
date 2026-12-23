import importlib

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from Web.models import Allocations


ACTIVE_INDEXES = {
    "ix_wms_allocations_active_inventory_id": "inventory_id",
    "ix_wms_allocations_active_orderline_id": "orderline_id",
}


def test_allocations_declares_partial_indexes_for_active_lookups():
    indexes = {index.name: index for index in Allocations.__table__.indexes}

    for index_name, column_name in ACTIVE_INDEXES.items():
        index = indexes[index_name]
        assert [column.name for column in index.columns] == [column_name]

        sql = str(
            CreateIndex(index).compile(dialect=postgresql.dialect())
        )
        assert "WHERE status IN ('ALLOCATED', 'COMMITTED')" in sql


def test_active_allocation_index_migration_matches_model(monkeypatch):
    migration = importlib.import_module(
        "Web.alembic.versions.20260822_140001_remove_committed_allocation_status"
    )
    created_indexes = []
    dropped_indexes = []
    statements = []

    monkeypatch.setattr(
        migration,
        "_table_exists",
        lambda schema, table_name: (schema, table_name) == ("wms", "allocations"),
    )
    monkeypatch.setattr(migration, "_index_exists", lambda _index_name: True)
    monkeypatch.setattr(
        migration.op,
        "create_index",
        lambda *args, **kwargs: created_indexes.append((args, kwargs)),
    )
    monkeypatch.setattr(
        migration.op,
        "drop_index",
        lambda *args, **kwargs: dropped_indexes.append((args, kwargs)),
    )
    monkeypatch.setattr(migration.op, "execute", statements.append)

    migration.upgrade()

    assert migration.down_revision == "20260822_130001"
    assert [args[0] for args, _kwargs in dropped_indexes] == list(ACTIVE_INDEXES)
    assert [args[0] for args, _kwargs in created_indexes] == list(ACTIVE_INDEXES)
    assert [args[2] for args, _kwargs in created_indexes] == [
        [column_name] for column_name in ACTIVE_INDEXES.values()
    ]
    assert all(kwargs["schema"] == "wms" for _args, kwargs in created_indexes)
    assert all(
        str(kwargs["postgresql_where"])
        == "status = 'ALLOCATED'"
        for _args, kwargs in created_indexes
    )
    assert any("UPDATE wms.allocations" in str(statement) for statement in statements)
