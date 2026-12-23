"""add inventory traceability model

Revision ID: 20260405_160001
Revises: 20260405_150001
Create Date: 2026-04-05 16:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260405_160001"
down_revision: Union[str, Sequence[str], None] = "20260405_150001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=schema)}


def _has_table(inspector, table_name: str, schema: str) -> bool:
    return inspector.has_table(table_name, schema=schema)


def _has_index(inspector, table_name: str, index_name: str, schema: str) -> bool:
    return any(index.get("name") == index_name for index in inspector.get_indexes(table_name, schema=schema))


def _has_unique_constraint(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    return any(
        constraint.get("name") == constraint_name
        for constraint in inspector.get_unique_constraints(table_name, schema=schema)
    )


def _has_foreign_key(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    return any(
        foreign_key.get("name") == constraint_name
        for foreign_key in inspector.get_foreign_keys(table_name, schema=schema)
    )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "products", WMS_SCHEMA):
        if not _has_column(inspector, "products", "lot_tracked", WMS_SCHEMA):
            op.add_column(
                "products",
                sa.Column("lot_tracked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "products", "expiry_tracked", WMS_SCHEMA):
            op.add_column(
                "products",
                sa.Column("expiry_tracked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "products", "minimum_life_on_receipt", WMS_SCHEMA):
            op.add_column(
                "products",
                sa.Column("minimum_life_on_receipt", sa.Integer(), nullable=True),
                schema=WMS_SCHEMA,
            )

    if _has_table(inspector, "attributes", WMS_SCHEMA):
        if not _has_column(inspector, "attributes", "data_type", WMS_SCHEMA):
            op.add_column(
                "attributes",
                sa.Column("data_type", sa.Text(), nullable=False, server_default=sa.text("'text'")),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "attributes", "config", WMS_SCHEMA):
            op.add_column(
                "attributes",
                sa.Column(
                    "config",
                    postgresql.JSONB(astext_type=sa.Text()),
                    nullable=False,
                    server_default=sa.text("'{}'::jsonb"),
                ),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "attributes", "active", WMS_SCHEMA):
            op.add_column(
                "attributes",
                sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
                schema=WMS_SCHEMA,
            )

    if _has_table(inspector, "group_attributes", WMS_SCHEMA):
        if not _has_column(inspector, "group_attributes", "capture_on_receipt", WMS_SCHEMA):
            op.add_column(
                "group_attributes",
                sa.Column("capture_on_receipt", sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "group_attributes", "required_on_receipt", WMS_SCHEMA):
            op.add_column(
                "group_attributes",
                sa.Column("required_on_receipt", sa.Boolean(), nullable=False, server_default=sa.text("false")),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "group_attributes", "display_order", WMS_SCHEMA):
            op.add_column(
                "group_attributes",
                sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
                schema=WMS_SCHEMA,
            )

        if _has_column(inspector, "attributes", "capture_on_receipt", WMS_SCHEMA):
            op.execute(
                """
                UPDATE wms.group_attributes AS ga
                SET capture_on_receipt = COALESCE(attr.capture_on_receipt, false)
                FROM wms.attributes AS attr
                WHERE ga.attribute_id = attr.id
                """
            )
        if _has_column(inspector, "attributes", "mandatory_on_receipt", WMS_SCHEMA):
            op.execute(
                """
                UPDATE wms.group_attributes AS ga
                SET required_on_receipt = COALESCE(attr.mandatory_on_receipt, false)
                FROM wms.attributes AS attr
                WHERE ga.attribute_id = attr.id
                """
            )

    if not _has_table(inspector, "inventory_lots", WMS_SCHEMA):
        op.create_table(
            "inventory_lots",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("product_id", sa.Text(), nullable=False),
            sa.Column("lot_code", sa.Text(), nullable=False),
            sa.Column(
                "attributes",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["product_id"], [f"{WMS_SCHEMA}.products.id"]),
            sa.UniqueConstraint("product_id", "lot_code", name="uq_inventory_lots_product_lot_code"),
            schema=WMS_SCHEMA,
        )
        op.create_index(
            "ix_wms_inventory_lots_product_id",
            "inventory_lots",
            ["product_id"],
            unique=False,
            schema=WMS_SCHEMA,
        )

    inspector = sa.inspect(bind)

    if _has_table(inspector, "inventory", WMS_SCHEMA):
        if not _has_column(inspector, "inventory", "lot_id", WMS_SCHEMA):
            op.add_column(
                "inventory",
                sa.Column("lot_id", sa.BigInteger(), nullable=True),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "inventory", "expiry_date", WMS_SCHEMA):
            op.add_column(
                "inventory",
                sa.Column("expiry_date", sa.Date(), nullable=True),
                schema=WMS_SCHEMA,
            )
        inspector = sa.inspect(bind)
        if not _has_index(inspector, "inventory", "ix_wms_inventory_lot_id", WMS_SCHEMA):
            op.create_index("ix_wms_inventory_lot_id", "inventory", ["lot_id"], unique=False, schema=WMS_SCHEMA)
        if not _has_foreign_key(inspector, "inventory", "fk_wms_inventory_lot_id", WMS_SCHEMA):
            op.create_foreign_key(
                "fk_wms_inventory_lot_id",
                "inventory",
                "inventory_lots",
                ["lot_id"],
                ["id"],
                source_schema=WMS_SCHEMA,
                referent_schema=WMS_SCHEMA,
            )

    if _has_table(inspector, "outbound_shipment_lines", WMS_SCHEMA):
        if not _has_column(inspector, "outbound_shipment_lines", "lot_id_snapshot", WMS_SCHEMA):
            op.add_column(
                "outbound_shipment_lines",
                sa.Column("lot_id_snapshot", sa.BigInteger(), nullable=True),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "outbound_shipment_lines", "lot_code_snapshot", WMS_SCHEMA):
            op.add_column(
                "outbound_shipment_lines",
                sa.Column("lot_code_snapshot", sa.Text(), nullable=True),
                schema=WMS_SCHEMA,
            )
        if not _has_column(inspector, "outbound_shipment_lines", "expiry_date_snapshot", WMS_SCHEMA):
            op.add_column(
                "outbound_shipment_lines",
                sa.Column("expiry_date_snapshot", sa.Date(), nullable=True),
                schema=WMS_SCHEMA,
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "outbound_shipment_lines", WMS_SCHEMA):
        if _has_column(inspector, "outbound_shipment_lines", "expiry_date_snapshot", WMS_SCHEMA):
            op.drop_column("outbound_shipment_lines", "expiry_date_snapshot", schema=WMS_SCHEMA)
        if _has_column(inspector, "outbound_shipment_lines", "lot_code_snapshot", WMS_SCHEMA):
            op.drop_column("outbound_shipment_lines", "lot_code_snapshot", schema=WMS_SCHEMA)
        if _has_column(inspector, "outbound_shipment_lines", "lot_id_snapshot", WMS_SCHEMA):
            op.drop_column("outbound_shipment_lines", "lot_id_snapshot", schema=WMS_SCHEMA)

    if _has_table(inspector, "inventory", WMS_SCHEMA):
        if _has_foreign_key(inspector, "inventory", "fk_wms_inventory_lot_id", WMS_SCHEMA):
            op.drop_constraint("fk_wms_inventory_lot_id", "inventory", schema=WMS_SCHEMA, type_="foreignkey")
        if _has_index(inspector, "inventory", "ix_wms_inventory_lot_id", WMS_SCHEMA):
            op.drop_index("ix_wms_inventory_lot_id", table_name="inventory", schema=WMS_SCHEMA)
        if _has_column(inspector, "inventory", "expiry_date", WMS_SCHEMA):
            op.drop_column("inventory", "expiry_date", schema=WMS_SCHEMA)
        if _has_column(inspector, "inventory", "lot_id", WMS_SCHEMA):
            op.drop_column("inventory", "lot_id", schema=WMS_SCHEMA)

    if _has_table(inspector, "inventory_lots", WMS_SCHEMA):
        if _has_index(inspector, "inventory_lots", "ix_wms_inventory_lots_product_id", WMS_SCHEMA):
            op.drop_index("ix_wms_inventory_lots_product_id", table_name="inventory_lots", schema=WMS_SCHEMA)
        op.drop_table("inventory_lots", schema=WMS_SCHEMA)

    if _has_table(inspector, "group_attributes", WMS_SCHEMA):
        if _has_column(inspector, "group_attributes", "display_order", WMS_SCHEMA):
            op.drop_column("group_attributes", "display_order", schema=WMS_SCHEMA)
        if _has_column(inspector, "group_attributes", "required_on_receipt", WMS_SCHEMA):
            op.drop_column("group_attributes", "required_on_receipt", schema=WMS_SCHEMA)
        if _has_column(inspector, "group_attributes", "capture_on_receipt", WMS_SCHEMA):
            op.drop_column("group_attributes", "capture_on_receipt", schema=WMS_SCHEMA)

    if _has_table(inspector, "attributes", WMS_SCHEMA):
        if _has_column(inspector, "attributes", "active", WMS_SCHEMA):
            op.drop_column("attributes", "active", schema=WMS_SCHEMA)
        if _has_column(inspector, "attributes", "config", WMS_SCHEMA):
            op.drop_column("attributes", "config", schema=WMS_SCHEMA)
        if _has_column(inspector, "attributes", "data_type", WMS_SCHEMA):
            op.drop_column("attributes", "data_type", schema=WMS_SCHEMA)

    if _has_table(inspector, "products", WMS_SCHEMA):
        if _has_column(inspector, "products", "minimum_life_on_receipt", WMS_SCHEMA):
            op.drop_column("products", "minimum_life_on_receipt", schema=WMS_SCHEMA)
        if _has_column(inspector, "products", "expiry_tracked", WMS_SCHEMA):
            op.drop_column("products", "expiry_tracked", schema=WMS_SCHEMA)
        if _has_column(inspector, "products", "lot_tracked", WMS_SCHEMA):
            op.drop_column("products", "lot_tracked", schema=WMS_SCHEMA)
