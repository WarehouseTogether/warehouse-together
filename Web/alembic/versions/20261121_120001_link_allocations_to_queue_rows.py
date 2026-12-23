"""Every order and replenishment allocation links to the queue row that made it.

The queue row holds the line's allocation rules (template, allocation type and
priority). When a short pick or stock reduction releases an allocation, the
row it links to is reopened, so the line keeps its rules instead of falling
back to the default PICK strategy.

Forward behaviour:

1. Allocations without a link (written by older code or seed scripts) are
   linked to the newest queue row for the same order line and wave
   assignment, else the newest row for the same order line.
2. Order allocations still without one get a COMPLETED queue row per order
   line and wave assignment, marked in its log as created by this migration.
   Replenishment allocations get a COMPLETED REPLENISHMENT row per product and
   owner of their stock. No allocation is deleted or changed otherwise.
3. CHECK ``ck_allocations_queue_link`` is added: an allocation with an order
   line, or of type REPLENISHMENT, must have ``allocation_queue_id``. Short-pick
   holds (no order line) are exempt.

Locks and duration: one UPDATE pass over unlinked allocations and one
validating scan of ``wms.allocations`` under an exclusive lock. Shipped
allocations are deleted, so the table holds only open work and this takes
seconds. Runs in maintenance mode with the release.

Interrupted run: one transaction; retry the upgrade. Recovery: restore the
backup, or ``downgrade()``, which drops the constraint and leaves the links
and created queue rows in place (they are valid data either way).
"""

from alembic import op
import sqlalchemy as sa


revision = "20261121_120001"
down_revision = "20261113_140001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "allocations"
NAME = "ck_allocations_queue_link"
CONDITION = (
    "allocation_queue_id IS NOT NULL "
    "OR (orderline_id IS NULL AND upper(coalesce(allocation_type, '')) <> 'REPLENISHMENT')"
)
NEEDS_LINK = (
    "a.allocation_queue_id IS NULL "
    "AND (a.orderline_id IS NOT NULL OR upper(coalesce(a.allocation_type, '')) = 'REPLENISHMENT')"
)
NOTE = "Created by migration 20261121_120001 to link existing allocations to a queue row."


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLE, schema=SCHEMA) or not inspector.has_table("allocation_queue", schema=SCHEMA):
        return

    # 1. Link to an existing row: same line and assignment first, then same line.
    for same_assignment in (True, False):
        assignment_match = "AND q.wave_assignment_id IS NOT DISTINCT FROM a.wave_assignment_id" if same_assignment else ""
        bind.execute(sa.text(f"""
            UPDATE wms.allocations a
               SET allocation_queue_id = (
                   SELECT q.id FROM wms.allocation_queue q
                    WHERE q.orderline_id = a.orderline_id {assignment_match}
                    ORDER BY q.created_at DESC NULLS LAST, q.id DESC
                    LIMIT 1)
             WHERE a.allocation_queue_id IS NULL AND a.orderline_id IS NOT NULL
               AND EXISTS (SELECT 1 FROM wms.allocation_queue q
                            WHERE q.orderline_id = a.orderline_id {assignment_match})
        """))

    # 2a. Order allocations with no queue row at all: one COMPLETED row per key.
    bind.execute(sa.text("""
        INSERT INTO wms.allocation_queue
            (product_id, owner_id, requested_quantity, allocation_type, priority, status,
             created_at, attempt_count, log, orderline_id, wave_assignment_id)
        SELECT DISTINCT ol.product_id, ol.owner_id, 0, 'PICK', 50, 'COMPLETED',
               now(), 0, :note, a.orderline_id, a.wave_assignment_id
          FROM wms.allocations a
          JOIN wms.orderlines ol ON ol.id = a.orderline_id
         WHERE a.allocation_queue_id IS NULL AND a.orderline_id IS NOT NULL
    """), {"note": NOTE})
    bind.execute(sa.text("""
        UPDATE wms.allocations a
           SET allocation_queue_id = (
               SELECT q.id FROM wms.allocation_queue q
                WHERE q.orderline_id = a.orderline_id
                  AND q.wave_assignment_id IS NOT DISTINCT FROM a.wave_assignment_id
                  AND q.log = :note
                ORDER BY q.id DESC LIMIT 1)
         WHERE a.allocation_queue_id IS NULL AND a.orderline_id IS NOT NULL
    """), {"note": NOTE})

    # 2b. Replenishment allocations: one COMPLETED row per product and owner.
    bind.execute(sa.text("""
        INSERT INTO wms.allocation_queue
            (product_id, owner_id, requested_quantity, allocation_type, priority, status,
             created_at, attempt_count, log)
        SELECT DISTINCT i.product_id, i.owner_id, 0, 'REPLENISHMENT', 50, 'COMPLETED', now(), 0, :note
          FROM wms.allocations a
          JOIN wms.inventory i ON i.id = a.inventory_id
         WHERE a.allocation_queue_id IS NULL AND a.orderline_id IS NULL
           AND upper(coalesce(a.allocation_type, '')) = 'REPLENISHMENT'
    """), {"note": NOTE})
    bind.execute(sa.text("""
        UPDATE wms.allocations a
           SET allocation_queue_id = (
               SELECT q.id FROM wms.allocation_queue q
                 JOIN wms.inventory i ON i.product_id = q.product_id AND i.owner_id = q.owner_id
                WHERE i.id = a.inventory_id AND q.orderline_id IS NULL
                  AND q.allocation_type = 'REPLENISHMENT' AND q.log = :note
                ORDER BY q.id DESC LIMIT 1)
         WHERE a.allocation_queue_id IS NULL AND a.orderline_id IS NULL
           AND upper(coalesce(a.allocation_type, '')) = 'REPLENISHMENT'
    """), {"note": NOTE})

    unlinked = bind.execute(sa.text(f"SELECT count(*) FROM wms.allocations a WHERE {NEEDS_LINK}")).scalar()
    if unlinked:
        raise RuntimeError(f"{unlinked} allocations could not be linked to a queue row; review them before upgrading")
    op.create_check_constraint(NAME, TABLE, CONDITION, schema=SCHEMA)


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE, schema=SCHEMA):
        op.drop_constraint(NAME, TABLE, schema=SCHEMA, type_="check")
