"""default inbound_receipts.status OPEN

Revision ID: cbc3e79d238f
Revises: 43f2cd673e29
Create Date: 2026-02-15 19:38:17.472049

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cbc3e79d238f'
down_revision: Union[str, None] = '43f2cd673e29'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Backfill any existing rows
    op.execute("UPDATE wms.inbound_receipts SET status = 'OPEN' WHERE status IS NULL")

    # Make status non-nullable and set DB-level default
    op.alter_column(
        'inbound_receipts',
        'status',
        existing_type=sa.String(),
        nullable=False,
        server_default=sa.text("'OPEN'"),
        schema='wms',
    )


def downgrade() -> None:
    op.alter_column(
        'inbound_receipts',
        'status',
        existing_type=sa.String(),
        nullable=True,
        server_default=None,
        schema='wms',
    )
