"""backfill outbound shipment lot-based attribute snapshots

Revision ID: 20260406_120001
Revises: 20260405_160001
Create Date: 2026-04-06 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260406_120001"
down_revision: Union[str, Sequence[str], None] = "20260405_160001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"


def _has_table(inspector, table_name: str, schema: str) -> bool:
    return inspector.has_table(table_name, schema=schema)


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=schema)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "outbound_shipment_lines", WMS_SCHEMA):
        return
    if not _has_table(inspector, "inventory_lots", WMS_SCHEMA):
        return
    if not _has_column(inspector, "outbound_shipment_lines", "lot_id_snapshot", WMS_SCHEMA):
        return
    if not _has_column(inspector, "outbound_shipment_lines", "attributes_snapshot", WMS_SCHEMA):
        return

    op.execute(
        """
        UPDATE wms.outbound_shipment_lines AS line
        SET attributes_snapshot = lot.attributes::json
        FROM wms.inventory_lots AS lot
        WHERE line.lot_id_snapshot = lot.id
          AND (
              line.attributes_snapshot IS NULL
              OR line.attributes_snapshot::jsonb = '{}'::jsonb
          )
        """
    )


def downgrade() -> None:
    pass
