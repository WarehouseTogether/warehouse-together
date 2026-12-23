"""enforce location type not null

Revision ID: 1e5f9b6e4d2a
Revises: 8f9c5e2c7d1f
Create Date: 2026-02-01 11:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '1e5f9b6e4d2a'
down_revision: Union[str, None] = '8f9c5e2c7d1f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO wms.location_types (id, name, explode_container, pick_from, replenish_from, merge_inventory_entries)
        VALUES ('UNSPEC', 'Unspecified', false, true, true, true)
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        """
        UPDATE wms.locations
        SET location_type_id = 'UNSPEC'
        WHERE location_type_id IS NULL
        """
    )
    op.alter_column(
        'locations',
        'location_type_id',
        existing_type=sa.Text(),
        nullable=False,
        schema='wms'
    )


def downgrade() -> None:
    op.alter_column(
        'locations',
        'location_type_id',
        existing_type=sa.Text(),
        nullable=True,
        schema='wms'
    )
