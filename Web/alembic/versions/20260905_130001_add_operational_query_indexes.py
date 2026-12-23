"""Add indexes for high-volume operational queries.

Revision ID: 20260905_130001
Revises: 20260905_120001
Create Date: 2026-09-05 13:00:01

The IF NOT EXISTS clauses let development databases adopt indexes that were
created ahead of the migration for volume testing.
"""

from alembic import op


revision = "20260905_130001"
down_revision = "20260905_120001"
branch_labels = None
depends_on = None


INDEX_STATEMENTS = (
    "CREATE INDEX IF NOT EXISTS ix_wms_orders_status_creation_date "
    "ON wms.orders (status, creation_date)",
    "CREATE INDEX IF NOT EXISTS ix_wms_orders_ship_by_date "
    "ON wms.orders (ship_by_date)",
    "CREATE INDEX IF NOT EXISTS ix_wms_orderlines_order_id "
    "ON wms.orderlines (order_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_orderlines_product_id "
    "ON wms.orderlines (product_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_inventory_product_owner "
    "ON wms.inventory (product_id, owner_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_wave_orders_order_id "
    "ON wms.wave_orders (order_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_wave_orders_wave_id "
    "ON wms.wave_orders (wave_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_task_detail_orderline_id "
    "ON wms.task_detail (orderline_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_task_detail_allocation_id "
    "ON wms.task_detail (allocation_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_outbound_shipment_lines_orderline_id "
    "ON wms.outbound_shipment_lines (orderline_id)",
    "CREATE INDEX IF NOT EXISTS ix_wms_allocation_queue_pending_priority_created "
    "ON wms.allocation_queue (priority, created_at) "
    "WHERE orderline_id IS NOT NULL AND status = 'UNPROCESSED'",
)

INDEX_NAMES = (
    "ix_wms_allocation_queue_pending_priority_created",
    "ix_wms_outbound_shipment_lines_orderline_id",
    "ix_wms_task_detail_allocation_id",
    "ix_wms_task_detail_orderline_id",
    "ix_wms_wave_orders_wave_id",
    "ix_wms_wave_orders_order_id",
    "ix_wms_orderlines_product_id",
    "ix_wms_orderlines_order_id",
    "ix_wms_inventory_product_owner",
    "ix_wms_orders_ship_by_date",
    "ix_wms_orders_status_creation_date",
)


def upgrade():
    for statement in INDEX_STATEMENTS:
        op.execute(statement)


def downgrade():
    for index_name in INDEX_NAMES:
        op.execute(f"DROP INDEX IF EXISTS wms.{index_name}")
