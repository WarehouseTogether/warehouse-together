from importlib import import_module

from Web.models import (
    AllocationQueue,
    Inventory,
    Orderlines,
    Orders,
    OutboundShipmentLines,
    TaskDetail,
    WaveOrderlines,
)


MIGRATION = "Web.alembic.versions.20260905_130001_add_operational_query_indexes"


def _index_names(model):
    return {index.name for index in model.__table__.indexes}


def test_high_volume_indexes_are_declared_in_models():
    assert "ix_wms_orders_status_creation_date" in _index_names(Orders)
    assert "ix_wms_orders_ship_by_date" in _index_names(Orders)
    assert "ix_wms_orderlines_order_id" in _index_names(Orderlines)
    assert "ix_wms_orderlines_product_id" in _index_names(Orderlines)
    assert "ix_wms_inventory_product_owner" in _index_names(Inventory)
    assert "ix_wave_orderlines_orderline_id" in _index_names(WaveOrderlines)
    assert any(constraint.name == "uq_wave_orderlines_wave_line" for constraint in WaveOrderlines.__table__.constraints)
    assert "ix_wms_task_detail_orderline_id" in _index_names(TaskDetail)
    assert "ix_wms_task_detail_allocation_id" in _index_names(TaskDetail)
    assert "ix_wms_outbound_shipment_lines_orderline_id" in _index_names(OutboundShipmentLines)
    assert "ix_wms_allocation_queue_pending_priority_created" in _index_names(AllocationQueue)


def test_high_volume_index_migration_is_idempotent(monkeypatch):
    migration = import_module(MIGRATION)
    statements = []
    monkeypatch.setattr(migration.op, "execute", statements.append)

    migration.upgrade()

    assert migration.down_revision == "20260905_120001"
    assert len(statements) == len(migration.INDEX_STATEMENTS)
    assert all("CREATE INDEX IF NOT EXISTS" in statement for statement in statements)
