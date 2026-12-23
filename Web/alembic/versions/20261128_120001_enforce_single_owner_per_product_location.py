"""Enforce one owner per product per location in the database.

Stock writers now share the location row lock (``FOR SHARE``) instead of
taking it exclusively, so moves through one location run concurrently. The
exclusive lock was also what stopped two writers placing one product for
different owners into a location at once: both could pass the application
check. An exclusion constraint on ``wms.inventory`` closes that race, and
same-owner writers never conflict on it. Retired rows (zero quantity, or no
location) are exempt, as in the application check.

Forward behaviour: installs the ``btree_gist`` extension (trusted since
PostgreSQL 13, so the database owner can install it) and adds
``ex_inventory_one_owner_per_product``. It first checks for existing
violations and stops, listing them, if there are any: they must be resolved
(moved or adjusted) before the constraint can be added.
Locks and duration: adding the constraint builds a gist index while holding a
lock that blocks inventory writes, for a time proportional to the number of
live stock rows (seconds for typical tables). Run it in a quiet period.
Interrupted run: one transaction; retry. Recovery: ``downgrade()`` drops the
constraint and leaves the extension installed.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261128_120001"
down_revision = "20261122_120001"
branch_labels = None
depends_on = None

CONSTRAINT = "ex_inventory_one_owner_per_product"


def upgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conname = :name AND conrelid = 'wms.inventory'::regclass"),
        {"name": CONSTRAINT},
    ).first()
    if exists:
        return
    conflicts = bind.execute(sa.text("""
        SELECT location_id, product_id, string_agg(DISTINCT owner_id, ', ' ORDER BY owner_id) AS owners
        FROM wms.inventory
        WHERE quantity <> 0 AND location_id IS NOT NULL
        GROUP BY location_id, product_id
        HAVING count(DISTINCT owner_id) > 1
        ORDER BY location_id, product_id
        LIMIT 50
    """)).all()
    if conflicts:
        listed = "; ".join(f"{row.location_id} / {row.product_id}: {row.owners}" for row in conflicts)
        raise RuntimeError(
            "Locations already hold a product for more than one owner; resolve these before upgrading "
            f"(location / product: owners): {listed}"
        )
    # Keep in step with Web.models.single_owner_constraint_sql (create_all installs).
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(f"""
        ALTER TABLE wms.inventory ADD CONSTRAINT {CONSTRAINT}
            EXCLUDE USING gist (location_id WITH =, product_id WITH =, owner_id WITH <>)
            WHERE (quantity <> 0 AND location_id IS NOT NULL)
    """)


def downgrade() -> None:
    op.execute(f"ALTER TABLE wms.inventory DROP CONSTRAINT IF EXISTS {CONSTRAINT}")
