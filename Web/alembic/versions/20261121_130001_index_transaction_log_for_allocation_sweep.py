"""Index stock history by product and time for the allocation retry sweep.

The sweep asks "has stock of this product changed since this FAILED request
was last tried?" against ``wms.inventory_transaction_log``. This index answers
that with a short range scan per product instead of reading every change since
the oldest FAILED request.

Forward behaviour: one btree index on ``(to_product_id, changed_at)``; no data
changes. Locks and duration: CREATE INDEX blocks writes to the log (and so to
``wms.inventory``) while it builds; the log holds a row per stock change, so
this takes seconds to minutes. It runs in maintenance mode with the release.
Interrupted run: one transaction; retry. Recovery: ``downgrade()`` drops it.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261121_130001"
down_revision = "20261121_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "inventory_transaction_log"
INDEX = "ix_inventory_transaction_log_to_product_changed_at"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLE, schema=SCHEMA):
        return
    if any(index["name"] == INDEX for index in inspector.get_indexes(TABLE, schema=SCHEMA)):
        return
    op.create_index(INDEX, TABLE, ["to_product_id", "changed_at"], unique=False, schema=SCHEMA)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(TABLE, schema=SCHEMA) and any(
        index["name"] == INDEX for index in inspector.get_indexes(TABLE, schema=SCHEMA)
    ):
        op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
