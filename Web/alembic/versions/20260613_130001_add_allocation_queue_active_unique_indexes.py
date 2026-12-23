"""add allocation queue active unique indexes

Revision ID: 20260613_130001
Revises: 20260613_120001
Create Date: 2026-06-13 13:00:01.000000
"""

from alembic import op


revision = "20260613_130001"
down_revision = "20260613_120001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_wms_allocation_queue_active_orderline
        ON wms.allocation_queue (orderline_id)
        WHERE orderline_id IS NOT NULL
          AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_wms_allocation_queue_active_replenishment_demand
        ON wms.allocation_queue (product_id, owner_id, to_location_id)
        WHERE orderline_id IS NULL
          AND allocation_type = 'REPLENISHMENT'
          AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS wms.uq_wms_allocation_queue_active_replenishment_demand")
    op.execute("DROP INDEX IF EXISTS wms.uq_wms_allocation_queue_active_orderline")
