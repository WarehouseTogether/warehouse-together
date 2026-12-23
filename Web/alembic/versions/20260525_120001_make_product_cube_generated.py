"""make product cube a generated column

Revision ID: 20260525_120001
Revises: 20260523_120001
Create Date: 2026-05-25 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260525_120001"
down_revision = "20260523_120001"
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


def upgrade() -> None:
    if not _table_exists("products"):
        return

    if _column_exists("products", "cube"):
        op.drop_column("products", "cube", schema=SCHEMA)

    op.add_column(
        "products",
        sa.Column(
            "cube",
            sa.BigInteger(),
            sa.Computed("width::bigint * length::bigint * height::bigint", persisted=True),
            nullable=True,
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    if not _table_exists("products"):
        return

    if _column_exists("products", "cube"):
        op.drop_column("products", "cube", schema=SCHEMA)

    op.add_column(
        "products",
        sa.Column("cube", sa.BigInteger(), nullable=True),
        schema=SCHEMA,
    )
    op.execute(
        """
        UPDATE wms.products
        SET cube = width::bigint * length::bigint * height::bigint
        WHERE width IS NOT NULL
          AND length IS NOT NULL
          AND height IS NOT NULL
        """
    )
