"""add handset_process_categories table

Revision ID: a1b2c3d4e5f6
Revises: 7f88b1a03295
Create Date: 2026-02-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '7f88b1a03295'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create the lookup table
    op.create_table(
        'handset_process_categories',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
        schema='engine'
    )

    # Seed from existing distinct categories
    op.execute(
        """
        INSERT INTO engine.handset_process_categories (name, sort_order)
        SELECT category, ROW_NUMBER() OVER (ORDER BY category) - 1
        FROM (
            SELECT DISTINCT category
            FROM engine.handset_processes
            WHERE category IS NOT NULL AND category != ''
        ) sub
        """
    )


def downgrade() -> None:
    op.drop_table('handset_process_categories', schema='engine')
