"""seed the returns receiving location

Revision ID: 20260818_120001
Revises: 20260817_120001
Create Date: 2026-08-18 12:00:01
"""

from alembic import op


revision = "20260818_120001"
down_revision = "20260817_120001"
branch_labels = None
depends_on = None

LOCATION_ID = "RETURNS-IN"
ZONE_ID = "RECV"
LOCATION_TYPE_ID = "RETURNS_QC"


def upgrade():
    # These reference rows are normally part of a configured warehouse, but a
    # fresh schema has no operational location master data yet. Seed conservative
    # non-pickable defaults so this migration is valid in both install paths.
    op.execute(
        f"""
        INSERT INTO wms.zones (id, description)
        VALUES ('{ZONE_ID}', 'Receiving')
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO wms.location_types (
            id,
            name,
            explode_container,
            pick_from,
            replenish_from,
            ship_from,
            merge_inventory_entries,
            allow_negative_inventory
        )
        VALUES (
            '{LOCATION_TYPE_ID}',
            'Returns Inspection',
            false,
            false,
            false,
            false,
            true,
            false
        )
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO wms.locations (
            id,
            zone_id,
            location_type_id
        )
        VALUES (
            '{LOCATION_ID}',
            '{ZONE_ID}',
            '{LOCATION_TYPE_ID}'
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade():
    # Reference/master data may have existed before this idempotent migration,
    # so provenance cannot be established safely during downgrade.
    pass
