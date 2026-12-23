"""add is_template to handset_processes

Revision ID: dc8f58ae4ee8
Revises: 0ff0284ec522
Create Date: 2025-12-31 18:26:02.208286

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dc8f58ae4ee8'
down_revision: Union[str, None] = '0ff0284ec522'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add is_template column to handset_processes table
    op.add_column('handset_processes', sa.Column('is_template', sa.Boolean(), nullable=False, server_default='false'))


def downgrade() -> None:
    # Remove is_template column from handset_processes table
    op.drop_column('handset_processes', 'is_template')
