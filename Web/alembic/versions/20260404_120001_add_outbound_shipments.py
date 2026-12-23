"""add outbound shipment header and line fields

Revision ID: 20260404_120001
Revises: 20260403_120001, 20260402_120001
Create Date: 2026-04-04 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260404_120001"
down_revision: Union[str, Sequence[str], None] = ("20260403_120001", "20260402_120001")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"


def _has_table(inspector, table_name: str) -> bool:
    return inspector.has_table(table_name, schema=WMS_SCHEMA)


def _has_column(inspector, table_name: str, column_name: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=WMS_SCHEMA)}


def _has_index(inspector, table_name: str, index_name: str) -> bool:
    return index_name in {index["name"] for index in inspector.get_indexes(table_name, schema=WMS_SCHEMA)}


def _has_unique_constraint(inspector, table_name: str, constraint_name: str) -> bool:
    return constraint_name in {
        constraint["name"]
        for constraint in inspector.get_unique_constraints(table_name, schema=WMS_SCHEMA)
    }


def _has_foreign_key(inspector, table_name: str, constraint_name: str) -> bool:
    return constraint_name in {
        foreign_key["name"]
        for foreign_key in inspector.get_foreign_keys(table_name, schema=WMS_SCHEMA)
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "outbound_shipments"):
        op.create_table(
            "outbound_shipments",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("reference", sa.String(), nullable=False),
            sa.Column("type", sa.String(), nullable=True),
            sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'OPEN'")),
            sa.Column("carrier", sa.String(), nullable=True),
            sa.Column("service_level", sa.String(), nullable=True),
            sa.Column("tracking_reference", sa.String(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("reference", name="uq_outbound_shipments_reference"),
            schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    if not _has_index(inspector, "outbound_shipments", "ix_wms_outbound_shipments_status"):
        op.create_index(
            "ix_wms_outbound_shipments_status",
            "outbound_shipments",
            ["status"],
            unique=False,
            schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    if not _has_table(inspector, "outbound_shipment_lines"):
        op.create_table(
            "outbound_shipment_lines",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("outbound_shipment_id", sa.String(), nullable=True),
            sa.Column("allocation_id", sa.BigInteger(), nullable=True),
            sa.Column("orderline_id", sa.String(), nullable=True),
            sa.Column("quantity", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'OPEN'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source_inventory_id_snapshot", sa.BigInteger(), nullable=True),
            sa.Column("source_location_id_snapshot", sa.String(), nullable=True),
            sa.Column("source_container_id_snapshot", sa.String(), nullable=True),
            sa.Column("root_container_id_snapshot", sa.String(), nullable=True),
            sa.Column("order_id_snapshot", sa.String(), nullable=True),
            sa.Column("product_id_snapshot", sa.Text(), nullable=True),
            sa.Column("receipt_id_snapshot", sa.Text(), nullable=True),
            sa.Column("attributes_snapshot", sa.JSON(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    line_columns = {
        "outbound_shipment_id": sa.Column("outbound_shipment_id", sa.String(), nullable=True),
        "allocation_id": sa.Column("allocation_id", sa.BigInteger(), nullable=True),
        "orderline_id": sa.Column("orderline_id", sa.String(), nullable=True),
        "quantity": sa.Column("quantity", sa.Integer(), nullable=True),
        "status": sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'OPEN'")),
        "created_at": sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        "shipped_at": sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        "source_inventory_id_snapshot": sa.Column("source_inventory_id_snapshot", sa.BigInteger(), nullable=True),
        "source_location_id_snapshot": sa.Column("source_location_id_snapshot", sa.String(), nullable=True),
        "source_container_id_snapshot": sa.Column("source_container_id_snapshot", sa.String(), nullable=True),
        "root_container_id_snapshot": sa.Column("root_container_id_snapshot", sa.String(), nullable=True),
        "order_id_snapshot": sa.Column("order_id_snapshot", sa.String(), nullable=True),
        "product_id_snapshot": sa.Column("product_id_snapshot", sa.Text(), nullable=True),
        "receipt_id_snapshot": sa.Column("receipt_id_snapshot", sa.Text(), nullable=True),
        "attributes_snapshot": sa.Column("attributes_snapshot", sa.JSON(), nullable=True),
    }
    for column_name, column in line_columns.items():
        if not _has_column(inspector, "outbound_shipment_lines", column_name):
            op.add_column("outbound_shipment_lines", column, schema=WMS_SCHEMA)
            inspector = sa.inspect(bind)

    if not _has_foreign_key(inspector, "outbound_shipment_lines", "fk_outbound_shipment_lines_outbound_shipment_id"):
        op.create_foreign_key(
            "fk_outbound_shipment_lines_outbound_shipment_id",
            "outbound_shipment_lines",
            "outbound_shipments",
            ["outbound_shipment_id"],
            ["id"],
            source_schema=WMS_SCHEMA,
            referent_schema=WMS_SCHEMA,
            ondelete="CASCADE",
        )
        inspector = sa.inspect(bind)

    if not _has_foreign_key(inspector, "outbound_shipment_lines", "fk_outbound_shipment_lines_allocation_id"):
        op.create_foreign_key(
            "fk_outbound_shipment_lines_allocation_id",
            "outbound_shipment_lines",
            "allocations",
            ["allocation_id"],
            ["id"],
            source_schema=WMS_SCHEMA,
            referent_schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    if not _has_foreign_key(inspector, "outbound_shipment_lines", "fk_outbound_shipment_lines_orderline_id"):
        op.create_foreign_key(
            "fk_outbound_shipment_lines_orderline_id",
            "outbound_shipment_lines",
            "orderlines",
            ["orderline_id"],
            ["id"],
            source_schema=WMS_SCHEMA,
            referent_schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    if not _has_unique_constraint(inspector, "outbound_shipment_lines", "uq_outbound_shipment_lines_allocation_id"):
        op.create_unique_constraint(
            "uq_outbound_shipment_lines_allocation_id",
            "outbound_shipment_lines",
            ["allocation_id"],
            schema=WMS_SCHEMA,
        )
        inspector = sa.inspect(bind)

    if not _has_index(inspector, "outbound_shipment_lines", "ix_outbound_shipment_lines_shipment_status"):
        op.create_index(
            "ix_outbound_shipment_lines_shipment_status",
            "outbound_shipment_lines",
            ["outbound_shipment_id", "status"],
            unique=False,
            schema=WMS_SCHEMA,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "outbound_shipment_lines"):
        if _has_index(inspector, "outbound_shipment_lines", "ix_outbound_shipment_lines_shipment_status"):
            op.drop_index("ix_outbound_shipment_lines_shipment_status", table_name="outbound_shipment_lines", schema=WMS_SCHEMA)
            inspector = sa.inspect(bind)

        if _has_unique_constraint(inspector, "outbound_shipment_lines", "uq_outbound_shipment_lines_allocation_id"):
            op.drop_constraint(
                "uq_outbound_shipment_lines_allocation_id",
                "outbound_shipment_lines",
                schema=WMS_SCHEMA,
                type_="unique",
            )
            inspector = sa.inspect(bind)

        for fk_name in (
            "fk_outbound_shipment_lines_orderline_id",
            "fk_outbound_shipment_lines_allocation_id",
            "fk_outbound_shipment_lines_outbound_shipment_id",
        ):
            if _has_foreign_key(inspector, "outbound_shipment_lines", fk_name):
                op.drop_constraint(fk_name, "outbound_shipment_lines", schema=WMS_SCHEMA, type_="foreignkey")
                inspector = sa.inspect(bind)

        for column_name in (
            "attributes_snapshot",
            "receipt_id_snapshot",
            "product_id_snapshot",
            "order_id_snapshot",
            "root_container_id_snapshot",
            "source_container_id_snapshot",
            "source_location_id_snapshot",
            "source_inventory_id_snapshot",
            "shipped_at",
            "created_at",
            "status",
            "quantity",
            "orderline_id",
            "allocation_id",
            "outbound_shipment_id",
        ):
            if _has_column(inspector, "outbound_shipment_lines", column_name):
                op.drop_column("outbound_shipment_lines", column_name, schema=WMS_SCHEMA)
                inspector = sa.inspect(bind)

    if _has_table(inspector, "outbound_shipments"):
        if _has_index(inspector, "outbound_shipments", "ix_wms_outbound_shipments_status"):
            op.drop_index("ix_wms_outbound_shipments_status", table_name="outbound_shipments", schema=WMS_SCHEMA)
            inspector = sa.inspect(bind)
        op.drop_table("outbound_shipments", schema=WMS_SCHEMA)
