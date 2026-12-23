"""Let new allocation demand go ahead of retries.

The allocator now processes never-attempted queue rows before retried ones at
the same priority, and reopens FAILED rows only after a backoff based on
``attempt_count`` and ``last_attempt_at`` (columns that already exist and
that the allocator now writes on every attempt).

Forward behaviour: the pending-row index
``ix_wms_allocation_queue_pending_priority_created`` is rebuilt on
``(priority, (attempt_count > 0), created_at)`` so that order stays an index
scan. No data changes; existing rows keep ``attempt_count = 0`` and are
treated as new demand.

Locks and duration: the index covers only UNPROCESSED order-line rows, a small
working set, so the rebuild is brief. It runs in maintenance mode like the
rest of the release. Interrupted run: one transaction; retry the upgrade.
Recovery: restore the backup, or run ``downgrade()``, which restores the
previous index.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261113_130001"
down_revision = "20261113_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "allocation_queue"
INDEX = "ix_wms_allocation_queue_pending_priority_created"
PREDICATE = "orderline_id IS NOT NULL AND status = 'UNPROCESSED'"


def _rebuild(columns) -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLE, schema=SCHEMA):
        return
    if any(index["name"] == INDEX for index in inspector.get_indexes(TABLE, schema=SCHEMA)):
        op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
    op.create_index(INDEX, TABLE, columns, unique=False, schema=SCHEMA, postgresql_where=sa.text(PREDICATE))


def upgrade() -> None:
    _rebuild(["priority", sa.text("(attempt_count > 0)"), "created_at"])


def downgrade() -> None:
    _rebuild(["priority", "created_at"])
