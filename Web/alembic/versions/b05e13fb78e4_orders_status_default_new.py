"""orders status default NEW

Revision ID: b05e13fb78e4
Revises: 0908a1137d7d
Create Date: 2025-10-05 21:50:02.898206

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b05e13fb78e4'
down_revision: Union[str, None] = '0908a1137d7d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Set server default to 'NEW' for future inserts
    op.alter_column(
        'orders',
        'status',
        existing_type=sa.String(),
        existing_nullable=False,
        server_default='NEW'
    )


def downgrade() -> None:
    # Revert server default to prior value 'new'
    op.alter_column(
        'orders',
        'status',
        existing_type=sa.String(),
        existing_nullable=False,
        server_default='new'
    )
