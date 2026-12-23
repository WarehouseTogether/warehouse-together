"""default ship_from false and backfill existing location types

Revision ID: 20260404_211001
Revises: 20260404_210001
Create Date: 2026-04-04 21:10:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260404_211001"
down_revision: Union[str, Sequence[str], None] = "20260404_210001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"
TABLE_NAME = "location_types"
COLUMN_NAME = "ship_from"


def upgrade() -> None:
    op.execute(
        sa.text(
            f"""
            UPDATE {WMS_SCHEMA}.{TABLE_NAME}
            SET {COLUMN_NAME} = FALSE
            """
        )
    )

    op.alter_column(
        TABLE_NAME,
        COLUMN_NAME,
        schema=WMS_SCHEMA,
        nullable=False,
        server_default=sa.false(),
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            f"""
            UPDATE {WMS_SCHEMA}.{TABLE_NAME}
            SET {COLUMN_NAME} = TRUE
            """
        )
    )

    op.alter_column(
        TABLE_NAME,
        COLUMN_NAME,
        schema=WMS_SCHEMA,
        nullable=False,
        server_default=sa.true(),
    )
