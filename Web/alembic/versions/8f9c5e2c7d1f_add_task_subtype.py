"""add task subtype to task header

Revision ID: 8f9c5e2c7d1f
Revises: eed86a9cacaa
Create Date: 2026-02-01 10:12:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '8f9c5e2c7d1f'
down_revision: Union[str, None] = 'eed86a9cacaa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'task_header',
        sa.Column('task_subtype', sa.String(length=50), nullable=True),
        schema='wms'
    )


def downgrade() -> None:
    op.drop_column('task_header', 'task_subtype', schema='wms')
