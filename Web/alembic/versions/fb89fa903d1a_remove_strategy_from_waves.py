"""remove_strategy_from_waves

Revision ID: fb89fa903d1a
Revises: 02ef71249856
Create Date: 2025-10-19 10:56:19.521189

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fb89fa903d1a'
down_revision: Union[str, None] = '02ef71249856'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop the index on strategy column if it exists
    op.drop_index('ix_waves_strategy', table_name='waves', if_exists=True)

    # Drop the strategy column from waves table
    op.drop_column('waves', 'strategy')


def downgrade() -> None:
    # Re-add the strategy column with default value
    op.add_column('waves',
        sa.Column('strategy',
                  sa.Enum('BULK', 'MULTI', 'SINGLE', name='wave_strategy_enum'),
                  nullable=True,
                  server_default='BULK')
    )

    # Re-create the index
    op.create_index('ix_waves_strategy', 'waves', ['strategy'])
