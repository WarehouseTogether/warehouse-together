"""add inbound schedule slots

Revision ID: 20260512_120001
Revises: 20260510_130001
Create Date: 2026-05-12 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20260512_120001"
down_revision = "20260510_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return inspect(op.get_bind())


def _offline_mode() -> bool:
    return bool(getattr(op.get_context(), "as_sql", False))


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


def _fk_exists(table_name: str, constraint_name: str, default_when_offline: bool = False) -> bool:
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


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if not _column_exists(table_name, column.name):
        op.add_column(table_name, column, schema=SCHEMA)


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str]) -> None:
    if not _index_exists(table_name, index_name):
        op.create_index(index_name, table_name, columns, schema=SCHEMA)


def upgrade() -> None:
    if not _table_exists("receiving_slots"):
        op.create_table(
            "receiving_slots",
            sa.Column("id", sa.Text(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.PrimaryKeyConstraint("id"),
            schema=SCHEMA,
        )

    _create_index_if_missing("ix_wms_receiving_slots_active_sort", "receiving_slots", ["active", "sort_order"])

    _add_column_if_missing("inbound_shipments", sa.Column("planned_start_at", sa.DateTime(timezone=True), nullable=True))
    _add_column_if_missing("inbound_shipments", sa.Column("planned_end_at", sa.DateTime(timezone=True), nullable=True))
    _add_column_if_missing("inbound_shipments", sa.Column("receiving_slot_id", sa.Text(), nullable=True))
    _add_column_if_missing("inbound_shipments", sa.Column("indicative_quantity", sa.Integer(), nullable=True))

    if not _fk_exists("inbound_shipments", "fk_wms_inbound_shipments_receiving_slot_id"):
        op.create_foreign_key(
            "fk_wms_inbound_shipments_receiving_slot_id",
            "inbound_shipments",
            "receiving_slots",
            ["receiving_slot_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )

    _create_index_if_missing("ix_wms_inbound_shipments_planned_start_at", "inbound_shipments", ["planned_start_at"])
    _create_index_if_missing("ix_wms_inbound_shipments_receiving_slot_id", "inbound_shipments", ["receiving_slot_id"])


def downgrade() -> None:
    if _index_exists("inbound_shipments", "ix_wms_inbound_shipments_receiving_slot_id", default_when_offline=True):
        op.drop_index("ix_wms_inbound_shipments_receiving_slot_id", table_name="inbound_shipments", schema=SCHEMA)
    if _index_exists("inbound_shipments", "ix_wms_inbound_shipments_planned_start_at", default_when_offline=True):
        op.drop_index("ix_wms_inbound_shipments_planned_start_at", table_name="inbound_shipments", schema=SCHEMA)
    if _fk_exists("inbound_shipments", "fk_wms_inbound_shipments_receiving_slot_id", default_when_offline=True):
        op.drop_constraint("fk_wms_inbound_shipments_receiving_slot_id", "inbound_shipments", schema=SCHEMA, type_="foreignkey")

    for column_name in ["indicative_quantity", "receiving_slot_id", "planned_end_at", "planned_start_at"]:
        if _column_exists("inbound_shipments", column_name, default_when_offline=True):
            op.drop_column("inbound_shipments", column_name, schema=SCHEMA)

    if _table_exists("receiving_slots", default_when_offline=True):
        op.drop_table("receiving_slots", schema=SCHEMA)
