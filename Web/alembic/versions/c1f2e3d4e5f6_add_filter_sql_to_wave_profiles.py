"""Add filter_sql to WaveProfiles and remove filter_criteria

Revision ID: c1f2e3d4e5f6
Revises: b980b4481613
Create Date: 2025-10-12 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c1f2e3d4e5f6'
down_revision: Union[str, None] = 'b980b4481613'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the new filter_sql column
    op.add_column('wave_profiles', sa.Column('filter_sql', sa.Text(), nullable=True))

    # Drop the old filter_criteria column
    op.drop_column('wave_profiles', 'filter_criteria')


def downgrade() -> None:
    # Restore filter_criteria column
    op.add_column('wave_profiles', sa.Column('filter_criteria', postgresql.JSON(astext_type=sa.Text()), nullable=True))

    # Remove filter_sql column
    op.drop_column('wave_profiles', 'filter_sql')
