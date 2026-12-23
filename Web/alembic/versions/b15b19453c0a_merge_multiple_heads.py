"""merge_multiple_heads

Revision ID: b15b19453c0a
Revises: 1e5f9b6e4d2a, 20260207_163107, a1b2c3d4e5f6
Create Date: 2026-02-07 21:52:47.449772

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b15b19453c0a'
down_revision: Union[str, None] = ('1e5f9b6e4d2a', '20260207_163107', 'a1b2c3d4e5f6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
