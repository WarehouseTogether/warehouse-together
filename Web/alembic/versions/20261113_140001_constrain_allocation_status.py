"""Constrain allocation status to the known values.

Allocations are released only through the inventory service's
``release_allocations``; this constraint stops any other writer storing a
status the application doesn't know. Allowed: ALLOCATED, COMMITTED,
RELEASED, CANCELLED, and SHIPPED (legacy only; shipping now deletes the row).

Forward behaviour: rows with any other status are reported and the upgrade
stops, so they can be reviewed rather than silently rewritten. Then the CHECK
constraint is added and validated.

Locks and duration: ADD CONSTRAINT scans ``wms.allocations`` once under an
exclusive lock. Shipped allocations are deleted, so the table holds only open
work and the scan takes seconds. Runs in maintenance mode with the release.
Interrupted run: one transaction; retry. Recovery: restore the backup, or
``downgrade()``, which drops the constraint.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261113_140001"
down_revision = "20261113_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "allocations"
NAME = "ck_allocations_status"
STATUSES = ("ALLOCATED", "COMMITTED", "RELEASED", "CANCELLED", "SHIPPED")
ALLOWED = ", ".join(f"'{status}'" for status in STATUSES)


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE, schema=SCHEMA):
        return
    unknown = bind.execute(sa.text(
        f"SELECT status, count(*) FROM wms.allocations WHERE status NOT IN ({ALLOWED}) GROUP BY status"
    )).fetchall()
    if unknown:
        raise RuntimeError(
            "Allocations have unknown statuses; review them before upgrading: "
            + ", ".join(f"{status} ({count})" for status, count in unknown)
        )
    op.create_check_constraint(NAME, TABLE, f"status IN ({ALLOWED})", schema=SCHEMA)


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE, schema=SCHEMA):
        op.drop_constraint(NAME, TABLE, schema=SCHEMA, type_="check")
