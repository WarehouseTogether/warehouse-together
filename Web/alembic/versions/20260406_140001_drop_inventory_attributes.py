"""drop legacy inventory attributes column

Revision ID: 20260406_140001
Revises: 20260406_120001
Create Date: 2026-04-06 14:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260406_140001"
down_revision: Union[str, Sequence[str], None] = "20260406_120001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"


def _has_table(inspector, table_name: str, schema: str) -> bool:
    return inspector.has_table(table_name, schema=schema)


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=schema)}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    if not _has_table(inspector, "inventory", WMS_SCHEMA):
        return
    if not _has_column(inspector, "inventory", "attributes", WMS_SCHEMA):
        return

    op.drop_column("inventory", "attributes", schema=WMS_SCHEMA)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "inventory", WMS_SCHEMA):
        return
    if _has_column(inspector, "inventory", "attributes", WMS_SCHEMA):
        return

    op.add_column(
        "inventory",
        sa.Column("attributes", sa.JSON(), nullable=True),
        schema=WMS_SCHEMA,
    )
