"""add ship_from to location types

Revision ID: 20260404_210001
Revises: 20260404_200001
Create Date: 2026-04-04 21:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260404_210001"
down_revision: Union[str, Sequence[str], None] = "20260404_200001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"
TABLE_NAME = "location_types"
COLUMN_NAME = "ship_from"


def _has_column(inspector, table_name: str, column_name: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=WMS_SCHEMA)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_column(inspector, TABLE_NAME, COLUMN_NAME):
        op.add_column(
            TABLE_NAME,
            sa.Column(COLUMN_NAME, sa.Boolean(), nullable=True, server_default=sa.false()),
            schema=WMS_SCHEMA,
        )

    op.execute(
        sa.text(
            f"""
            UPDATE {WMS_SCHEMA}.{TABLE_NAME}
            SET {COLUMN_NAME} = FALSE
            WHERE {COLUMN_NAME} IS NULL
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
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_column(inspector, TABLE_NAME, COLUMN_NAME):
        op.drop_column(TABLE_NAME, COLUMN_NAME, schema=WMS_SCHEMA)
