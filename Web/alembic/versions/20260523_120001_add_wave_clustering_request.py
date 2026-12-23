"""add wave clustering request marker

Revision ID: 20260523_120001
Revises: 20260517_140001
Create Date: 2026-05-23 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260523_120001"
down_revision = "20260517_140001"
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


def _index_exists(index_name: str) -> bool:
    if not _table_exists("waves"):
        return False
    return any(
        index["name"] == index_name
        for index in _inspector().get_indexes("waves", schema=SCHEMA)
    )


def upgrade() -> None:
    if _table_exists("waves") and not _column_exists("waves", "clustering_requested_at"):
        op.add_column(
            "waves",
            sa.Column("clustering_requested_at", sa.DateTime(timezone=True), nullable=True),
            schema=SCHEMA,
        )

    if _table_exists("waves") and not _index_exists("ix_waves_clustering_requested_pending"):
        op.create_index(
            "ix_waves_clustering_requested_pending",
            "waves",
            ["priority", "created_at", "id"],
            schema=SCHEMA,
            postgresql_where=sa.text("clustering_requested_at IS NOT NULL"),
        )


def downgrade() -> None:
    if _index_exists("ix_waves_clustering_requested_pending"):
        op.drop_index(
            "ix_waves_clustering_requested_pending",
            table_name="waves",
            schema=SCHEMA,
        )
    if _column_exists("waves", "clustering_requested_at"):
        op.drop_column("waves", "clustering_requested_at", schema=SCHEMA)
