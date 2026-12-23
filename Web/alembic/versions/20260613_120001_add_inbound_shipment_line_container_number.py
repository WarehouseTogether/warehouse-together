"""add inbound shipment line container number

Revision ID: 20260613_120001
Revises: 20260607_120001
Create Date: 2026-06-13 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20260613_120001"
down_revision = "20260607_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return inspect(op.get_bind())


def _offline_mode() -> bool:
    return bool(getattr(op.get_context(), "as_sql", False))


def _table_exists(table_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    return table_name in _inspector().get_table_names(schema=SCHEMA)


def _column_exists(table_name: str, column_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    if not _table_exists(table_name):
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def upgrade() -> None:
    if not _column_exists("inbound_shipment_lines", "container_number"):
        op.add_column("inbound_shipment_lines", sa.Column("container_number", sa.Text(), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    if _column_exists("inbound_shipment_lines", "container_number", default_when_offline=True):
        op.drop_column("inbound_shipment_lines", "container_number", schema=SCHEMA)
