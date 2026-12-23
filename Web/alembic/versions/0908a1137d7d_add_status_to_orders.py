"""add status to orders

Revision ID: 0908a1137d7d
Revises: 063f4fabdcd1
Create Date: 2025-10-05 20:23:14.655857

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0908a1137d7d'
down_revision: Union[str, None] = '063f4fabdcd1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add column with a server default so existing rows get populated
    op.add_column(
        'orders',
        sa.Column('status', sa.String(), nullable=True, server_default='new')
    )
    # Backfill any NULLs explicitly in case the database didn't apply the default retroactively
    op.execute("UPDATE orders SET status = 'new' WHERE status IS NULL")
    # Enforce NOT NULL
    op.alter_column('orders', 'status', existing_type=sa.String(), nullable=False)


def downgrade() -> None:
    # Drop the column; no other table changes here
    op.drop_column('orders', 'status')
