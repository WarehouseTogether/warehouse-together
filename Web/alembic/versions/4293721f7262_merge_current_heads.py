"""merge current heads

Revision ID: 4293721f7262
Revises: 20260401_01, 20260402_120001
Create Date: 2026-04-02 11:02:32.655357

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4293721f7262'
down_revision: Union[str, None] = ('20260401_01', '20260402_120001')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
