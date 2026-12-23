"""Mark picked and packed reservations as COMMITTED.

An allocation is now ALLOCATED while its stock is still where it was reserved,
and COMMITTED once a pick has moved the units or a carton has been closed with
them. Only COMMITTED stock is protected from stock adjustments and counts:
ALLOCATED stock, even with a pick task, is taken back and its order line
queued for allocation again. Both statuses are active reservations.

COMMITTED replaces ``allocations.picked_at`` as the "picked" marker. The
application no longer reads or writes ``picked_at``; the column stays until a
later release removes it (expand/migrate/contract, see
docs/operations/migration-policy.md).

Forward behaviour
-----------------
1. Backfill: active ALLOCATED order reservations become COMMITTED when
   ``picked_at`` is set or their stock sits in a closed carton (a container
   with ``packing_close``, or any container nested in one). Short-pick holds
   are never committed.
2. The two partial "active allocation" indexes are rebuilt on
   ``status IN ('ALLOCATED', 'COMMITTED')``.

Representation-changing, so it runs in maintenance mode like every other
release. Shipped allocations are deleted, so ``wms.allocations`` holds only
open work: the backfill is one UPDATE over that table and the index rebuilds
take its write lock for seconds at most.

Interrupted run: the revision runs in one transaction, so an interruption
leaves the database as it was and the upgrade can simply be retried.

Recovery: restore the pre-upgrade backup and run the previous application
version. ``downgrade()`` is also safe: COMMITTED rows return to ALLOCATED
with ``picked_at`` filled where it was empty, so the previous release still
sees them as picked.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261113_120001"
down_revision = "20261108_120001"
branch_labels = None
depends_on = None


SCHEMA = "wms"
TABLE = "allocations"
ACTIVE_PREDICATE = "status IN ('ALLOCATED', 'COMMITTED')"
PREVIOUS_ACTIVE_PREDICATE = "status = 'ALLOCATED'"
INDEXES = (
    ("ix_wms_allocations_active_inventory_id", ["inventory_id"]),
    ("ix_wms_allocations_active_orderline_id", ["orderline_id"]),
)


def _table_exists(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name, schema=SCHEMA)


def _replace_active_indexes(predicate: str) -> None:
    existing = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(TABLE, schema=SCHEMA)}
    for index_name, columns in INDEXES:
        if index_name in existing:
            op.drop_index(index_name, table_name=TABLE, schema=SCHEMA)
        op.create_index(
            index_name,
            TABLE,
            columns,
            unique=False,
            schema=SCHEMA,
            postgresql_where=sa.text(predicate),
        )


BACKFILL_SQL = """
WITH RECURSIVE packed AS (
    SELECT c.id FROM wms.containers c WHERE c.packing_close IS NOT NULL
    UNION
    SELECT c.id FROM wms.containers c JOIN packed p ON c.parent_container_id = p.id
)
UPDATE wms.allocations a
SET status = 'COMMITTED'
FROM wms.inventory i
WHERE a.inventory_id = i.id
  AND a.status = 'ALLOCATED'
  AND a.allocation_type IS DISTINCT FROM 'SHORT_HOLD'
  AND (a.picked_at IS NOT NULL OR i.container_id IN (SELECT id FROM packed))
"""


def _mark_committed(connection) -> None:
    connection.execute(sa.text(BACKFILL_SQL))


def upgrade() -> None:
    if not _table_exists(TABLE):
        return
    _mark_committed(op.get_bind())
    _replace_active_indexes(ACTIVE_PREDICATE)


def downgrade() -> None:
    if not _table_exists(TABLE):
        return
    op.execute(
        sa.text(
            "UPDATE wms.allocations "
            "SET picked_at = COALESCE(picked_at, last_updated, allocation_date, now()), status = 'ALLOCATED' "
            "WHERE status = 'COMMITTED'"
        )
    )
    _replace_active_indexes(PREVIOUS_ACTIVE_PREDICATE)
