"""add_default_auto_allocate_to_wave_profiles

Revision ID: 02ef71249856
Revises: c345f2c9c2ea
Create Date: 2025-10-12 23:02:24.448742

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '02ef71249856'
down_revision: Union[str, None] = 'c345f2c9c2ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add default_auto_allocate column to wave_profiles table
    op.add_column('wave_profiles', sa.Column('default_auto_allocate', sa.Boolean(), nullable=True))

    # Set default value for existing rows
    op.execute('UPDATE wave_profiles SET default_auto_allocate = FALSE WHERE default_auto_allocate IS NULL')

    # Make column non-nullable with default
    op.alter_column('wave_profiles', 'default_auto_allocate', nullable=False, server_default=sa.false())


def downgrade() -> None:
    # Remove default_auto_allocate column from wave_profiles table
    op.drop_column('wave_profiles', 'default_auto_allocate')
