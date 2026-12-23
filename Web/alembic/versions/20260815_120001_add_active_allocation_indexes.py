"""add partial indexes for active allocations

Revision ID: 20260815_120001
Revises: 20260725_120001
Create Date: 2026-08-15 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260815_120001"
down_revision = "20260725_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "allocations"
ACTIVE_PREDICATE = "status IN ('ALLOCATED', 'COMMITTED')"
INDEXES = (
    ("ix_wms_allocations_active_inventory_id", ["inventory_id"]),
    ("ix_wms_allocations_active_orderline_id", ["orderline_id"]),
)


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists() -> bool:
    return _inspector().has_table(TABLE, schema=SCHEMA)


def _index_exists(index_name: str) -> bool:
    if not _table_exists():
        return False
    return any(
        index["name"] == index_name
        for index in _inspector().get_indexes(TABLE, schema=SCHEMA)
    )


def upgrade() -> None:
    if not _table_exists():
        return

    missing_indexes = [
        (index_name, columns)
        for index_name, columns in INDEXES
        if not _index_exists(index_name)
    ]
    if not missing_indexes:
        return

    # These indexes may be added to a busy allocation ledger. PostgreSQL's
    # concurrent build avoids blocking normal inserts and updates, and Alembic's
    # autocommit block keeps CREATE INDEX CONCURRENTLY outside a transaction.
    with op.get_context().autocommit_block():
        for index_name, columns in missing_indexes:
            op.create_index(
                index_name,
                TABLE,
                columns,
                unique=False,
                schema=SCHEMA,
                postgresql_where=sa.text(ACTIVE_PREDICATE),
                postgresql_concurrently=True,
            )


def downgrade() -> None:
    existing_indexes = [
        index_name
        for index_name, _columns in reversed(INDEXES)
        if _index_exists(index_name)
    ]
    if not existing_indexes:
        return

    with op.get_context().autocommit_block():
        for index_name in existing_indexes:
            op.drop_index(
                index_name,
                table_name=TABLE,
                schema=SCHEMA,
                postgresql_concurrently=True,
            )
