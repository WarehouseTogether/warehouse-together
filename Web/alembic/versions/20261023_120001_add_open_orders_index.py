"""add partial index for uncancelled orders

Wave candidate queries scope order-line balances to uncancelled orders before
aggregating. Without this index PostgreSQL scans every cancelled order to do so.

Revision ID: 20261023_120001
Revises: 20261018_120001
Create Date: 2026-10-23 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20261023_120001"
down_revision = "20261018_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "orders"
INDEX = "ix_wms_orders_open_id"


def _index_exists() -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLE, schema=SCHEMA):
        return False
    return any(index["name"] == INDEX for index in inspector.get_indexes(TABLE, schema=SCHEMA))


def upgrade() -> None:
    if _index_exists() or not sa.inspect(op.get_bind()).has_table(TABLE, schema=SCHEMA):
        return
    # Orders is a busy table; build concurrently outside the migration transaction.
    with op.get_context().autocommit_block():
        op.create_index(
            INDEX,
            TABLE,
            ["id"],
            unique=False,
            schema=SCHEMA,
            postgresql_where=sa.text("cancelled_at IS NULL"),
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    if not _index_exists():
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA, postgresql_concurrently=True)
