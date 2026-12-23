"""remove receiving slot location

Revision ID: 20260512_120002
Revises: 20260512_120001
Create Date: 2026-05-12 12:00:02.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20260512_120002"
down_revision = "20260512_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _offline_mode() -> bool:
    return bool(getattr(op.get_context(), "as_sql", False))


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    return table_name in _inspector().get_table_names(schema=SCHEMA)


def _column_exists(table_name: str, column_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    if not _table_exists(table_name):
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _constraint_exists(table_name: str, constraint_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    if not _table_exists(table_name):
        return False
    return any(fk.get("name") == constraint_name for fk in _inspector().get_foreign_keys(table_name, schema=SCHEMA))


def _index_exists(table_name: str, index_name: str, default_when_offline: bool = False) -> bool:
    if _offline_mode():
        return default_when_offline
    if not _table_exists(table_name):
        return False
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=SCHEMA))


def upgrade() -> None:
    if _index_exists("receiving_slots", "ix_wms_receiving_slots_location_id", default_when_offline=True):
        op.drop_index("ix_wms_receiving_slots_location_id", table_name="receiving_slots", schema=SCHEMA)
    if _constraint_exists("receiving_slots", "fk_wms_receiving_slots_location_id", default_when_offline=True):
        op.drop_constraint("fk_wms_receiving_slots_location_id", "receiving_slots", schema=SCHEMA, type_="foreignkey")
    if _column_exists("receiving_slots", "location_id", default_when_offline=True):
        op.drop_column("receiving_slots", "location_id", schema=SCHEMA)


def downgrade() -> None:
    if not _column_exists("receiving_slots", "location_id"):
        op.add_column("receiving_slots", sa.Column("location_id", sa.Text(), nullable=True), schema=SCHEMA)
    if not _constraint_exists("receiving_slots", "fk_wms_receiving_slots_location_id"):
        op.create_foreign_key(
            "fk_wms_receiving_slots_location_id",
            "receiving_slots",
            "locations",
            ["location_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
    if not _index_exists("receiving_slots", "ix_wms_receiving_slots_location_id"):
        op.create_index("ix_wms_receiving_slots_location_id", "receiving_slots", ["location_id"], schema=SCHEMA)
