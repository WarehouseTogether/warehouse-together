"""add lifecycle tracking columns

Adds nullable timestamp columns used by the configurable lifecycle service:

* ``wms.waves.released_at`` / ``wms.waves.cancelled_at``
* ``wms.orders.cancelled_at``

The wave/order status columns themselves are unchanged - they are still plain
strings - the lifecycle service simply derives them from state. These columns
record explicit human/system decisions (release, cancel) that are not otherwise
visible in tasks or allocations.

Revision ID: 20260516_120001
Revises: 20260512_140001
Create Date: 2026-05-16 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260516_120001"
down_revision = "20260512_140001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=SCHEMA)


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(
        column["name"] == column_name
        for column in _inspector().get_columns(table_name, schema=SCHEMA)
    )


def _add_column_if_missing(table: str, column_name: str, column: sa.Column) -> None:
    if _table_exists(table) and not _column_exists(table, column_name):
        op.add_column(table, column, schema=SCHEMA)


def upgrade() -> None:
    _add_column_if_missing(
        "waves",
        "released_at",
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )
    _add_column_if_missing(
        "waves",
        "cancelled_at",
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    _add_column_if_missing(
        "orders",
        "cancelled_at",
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Backfill released_at for waves whose status implies they are at or past RELEASED.
    # This keeps existing waves from regressing back to CREATED on the first recompute.
    op.execute(
        sa.text(
            """
            UPDATE wms.waves
            SET released_at = COALESCE(released_at, updated_at, created_at, NOW())
            WHERE released_at IS NULL
              AND UPPER(COALESCE(status, '')) IN ('RELEASED', 'READY', 'IN_PROGRESS', 'PICKING', 'PICKED', 'PACKING', 'SHIPPED', 'COMPLETE', 'COMPLETED')
            """
        )
    )


def downgrade() -> None:
    if _column_exists("orders", "cancelled_at"):
        op.drop_column("orders", "cancelled_at", schema=SCHEMA)
    if _column_exists("waves", "cancelled_at"):
        op.drop_column("waves", "cancelled_at", schema=SCHEMA)
    if _column_exists("waves", "released_at"):
        op.drop_column("waves", "released_at", schema=SCHEMA)
