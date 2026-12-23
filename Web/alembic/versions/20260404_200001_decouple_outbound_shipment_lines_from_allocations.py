"""decouple outbound shipment lines from live allocations

Revision ID: 20260404_200001
Revises: 20260404_120001
Create Date: 2026-04-04 20:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260404_200001"
down_revision: Union[str, Sequence[str], None] = "20260404_120001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"
LINE_TABLE = "outbound_shipment_lines"
ALLOCATION_FK = "fk_outbound_shipment_lines_allocation_id"


def _has_foreign_key(inspector, table_name: str, constraint_name: str) -> bool:
    return constraint_name in {
        foreign_key["name"]
        for foreign_key in inspector.get_foreign_keys(table_name, schema=WMS_SCHEMA)
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_foreign_key(inspector, LINE_TABLE, ALLOCATION_FK):
        op.drop_constraint(ALLOCATION_FK, LINE_TABLE, schema=WMS_SCHEMA, type_="foreignkey")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_foreign_key(inspector, LINE_TABLE, ALLOCATION_FK):
        op.create_foreign_key(
            ALLOCATION_FK,
            LINE_TABLE,
            "allocations",
            ["allocation_id"],
            ["id"],
            source_schema=WMS_SCHEMA,
            referent_schema=WMS_SCHEMA,
        )
