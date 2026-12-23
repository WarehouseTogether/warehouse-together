"""add_auto_allocate_to_waves

Revision ID: c345f2c9c2ea
Revises: c1f2e3d4e5f6
Create Date: 2025-10-12 23:00:33.677068

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c345f2c9c2ea'
down_revision: Union[str, None] = 'c1f2e3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add auto_allocate column to waves table
    op.add_column('waves', sa.Column('auto_allocate', sa.Boolean(), nullable=True))

    # Set default value for existing rows
    op.execute('UPDATE waves SET auto_allocate = FALSE WHERE auto_allocate IS NULL')

    # Make column non-nullable with default
    op.alter_column('waves', 'auto_allocate', nullable=False, server_default=sa.false())


def downgrade() -> None:
    # Remove auto_allocate column from waves table
    op.drop_column('waves', 'auto_allocate')
