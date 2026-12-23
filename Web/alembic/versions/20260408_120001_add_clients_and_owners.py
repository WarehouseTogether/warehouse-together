"""add clients and owners with ownership scoping

Revision ID: 20260408_120001
Revises: 20260222_130001, 20260406_140001
Create Date: 2026-04-08 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260408_120001"
down_revision: Union[str, Sequence[str], None] = ("20260222_130001", "20260406_140001")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"
DEFAULT_CLIENT_ID = "DEFAULT"
DEFAULT_OWNER_ID = "DEFAULT"


def _has_table(inspector, table_name: str, schema: str) -> bool:
    return inspector.has_table(table_name, schema=schema)


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=schema)}


def _has_index(inspector, table_name: str, index_name: str, schema: str) -> bool:
    return any(index.get("name") == index_name for index in inspector.get_indexes(table_name, schema=schema))


def _has_foreign_key(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    return any(
        foreign_key.get("name") == constraint_name
        for foreign_key in inspector.get_foreign_keys(table_name, schema=schema)
    )


def _has_unique_constraint(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    return any(
        constraint.get("name") == constraint_name
        for constraint in inspector.get_unique_constraints(table_name, schema=schema)
    )


def _add_column_if_missing(table_name: str, column: sa.Column, *, schema: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if _has_table(inspector, table_name, schema) and not _has_column(inspector, table_name, column.name, schema):
        op.add_column(table_name, column, schema=schema)


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str], *, schema: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if _has_table(inspector, table_name, schema) and not _has_index(inspector, table_name, index_name, schema):
        op.create_index(index_name, table_name, columns, unique=False, schema=schema)


def _create_fk_if_missing(
    constraint_name: str,
    source_table: str,
    referent_table: str,
    local_cols: list[str],
    remote_cols: list[str],
    *,
    schema: str,
) -> None:
    inspector = sa.inspect(op.get_bind())
    if _has_table(inspector, source_table, schema) and not _has_foreign_key(inspector, source_table, constraint_name, schema):
        op.create_foreign_key(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
            source_schema=schema,
            referent_schema=schema,
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "clients", WMS_SCHEMA):
        op.create_table(
            "clients",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            schema=WMS_SCHEMA,
        )

    if not _has_table(inspector, "owners", WMS_SCHEMA):
        op.create_table(
            "owners",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("client_id", sa.Text(), nullable=False),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            schema=WMS_SCHEMA,
        )

    _create_index_if_missing("ix_wms_owners_client_id", "owners", ["client_id"], schema=WMS_SCHEMA)
    _create_fk_if_missing(
        "fk_wms_owners_client_id",
        "owners",
        "clients",
        ["client_id"],
        ["id"],
        schema=WMS_SCHEMA,
    )

    bind.execute(
        sa.text(
            f"""
            INSERT INTO {WMS_SCHEMA}.clients (id, name, active)
            VALUES (:client_id, :name, true)
            ON CONFLICT (id) DO UPDATE
            SET name = EXCLUDED.name
            """
        ),
        {"client_id": DEFAULT_CLIENT_ID, "name": "Default Client"},
    )
    bind.execute(
        sa.text(
            f"""
            INSERT INTO {WMS_SCHEMA}.owners (id, client_id, name, active)
            VALUES (:owner_id, :client_id, :name, true)
            ON CONFLICT (id) DO UPDATE
            SET client_id = EXCLUDED.client_id,
                name = EXCLUDED.name
            """
        ),
        {
            "owner_id": DEFAULT_OWNER_ID,
            "client_id": DEFAULT_CLIENT_ID,
            "name": "Default Owner",
        },
    )

    _add_column_if_missing("products", sa.Column("client_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("orders", sa.Column("client_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("orderlines", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("purchase_orders", sa.Column("client_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("purchase_order_lines", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("inbound_shipments", sa.Column("client_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("inbound_shipment_lines", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("inbound_receipts", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("inventory_lots", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("inventory", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("allocation_queue", sa.Column("owner_id", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    _add_column_if_missing("outbound_shipment_lines", sa.Column("owner_id_snapshot", sa.Text(), nullable=True), schema=WMS_SCHEMA)

    backfill_client_targets = [
        ("products", "client_id"),
        ("orders", "client_id"),
        ("purchase_orders", "client_id"),
        ("inbound_shipments", "client_id"),
    ]
    for table_name, column_name in backfill_client_targets:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_column(inspector, table_name, column_name, WMS_SCHEMA):
            bind.execute(
                sa.text(
                    f"UPDATE {WMS_SCHEMA}.{table_name} "
                    f"SET {column_name} = :client_id "
                    f"WHERE {column_name} IS NULL"
                ),
                {"client_id": DEFAULT_CLIENT_ID},
            )

    backfill_owner_targets = [
        ("orderlines", "owner_id"),
        ("purchase_order_lines", "owner_id"),
        ("inbound_shipment_lines", "owner_id"),
        ("inbound_receipts", "owner_id"),
        ("inventory_lots", "owner_id"),
        ("inventory", "owner_id"),
        ("allocation_queue", "owner_id"),
        ("outbound_shipment_lines", "owner_id_snapshot"),
    ]
    for table_name, column_name in backfill_owner_targets:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_column(inspector, table_name, column_name, WMS_SCHEMA):
            bind.execute(
                sa.text(
                    f"UPDATE {WMS_SCHEMA}.{table_name} "
                    f"SET {column_name} = :owner_id "
                    f"WHERE {column_name} IS NULL"
                ),
                {"owner_id": DEFAULT_OWNER_ID},
            )

    fk_specs = [
        ("fk_wms_products_client_id", "products", "clients", ["client_id"], ["id"]),
        ("fk_wms_orders_client_id", "orders", "clients", ["client_id"], ["id"]),
        ("fk_wms_orderlines_owner_id", "orderlines", "owners", ["owner_id"], ["id"]),
        ("fk_wms_purchase_orders_client_id", "purchase_orders", "clients", ["client_id"], ["id"]),
        ("fk_wms_purchase_order_lines_owner_id", "purchase_order_lines", "owners", ["owner_id"], ["id"]),
        ("fk_wms_inbound_shipments_client_id", "inbound_shipments", "clients", ["client_id"], ["id"]),
        ("fk_wms_inbound_shipment_lines_owner_id", "inbound_shipment_lines", "owners", ["owner_id"], ["id"]),
        ("fk_wms_inbound_receipts_owner_id", "inbound_receipts", "owners", ["owner_id"], ["id"]),
        ("fk_wms_inventory_lots_owner_id", "inventory_lots", "owners", ["owner_id"], ["id"]),
        ("fk_wms_inventory_owner_id", "inventory", "owners", ["owner_id"], ["id"]),
        ("fk_wms_allocation_queue_owner_id", "allocation_queue", "owners", ["owner_id"], ["id"]),
        ("fk_wms_outbound_shipment_lines_owner_id_snapshot", "outbound_shipment_lines", "owners", ["owner_id_snapshot"], ["id"]),
    ]
    for constraint_name, source_table, referent_table, local_cols, remote_cols in fk_specs:
        _create_fk_if_missing(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
            schema=WMS_SCHEMA,
        )

    index_specs = [
        ("ix_wms_products_client_id", "products", ["client_id"]),
        ("ix_wms_orders_client_id", "orders", ["client_id"]),
        ("ix_wms_orderlines_owner_id", "orderlines", ["owner_id"]),
        ("ix_wms_purchase_orders_client_id", "purchase_orders", ["client_id"]),
        ("ix_wms_purchase_order_lines_owner_id", "purchase_order_lines", ["owner_id"]),
        ("ix_wms_inbound_shipments_client_id", "inbound_shipments", ["client_id"]),
        ("ix_wms_inbound_shipment_lines_owner_id", "inbound_shipment_lines", ["owner_id"]),
        ("ix_wms_inbound_receipts_owner_id", "inbound_receipts", ["owner_id"]),
        ("ix_wms_inventory_lots_owner_id", "inventory_lots", ["owner_id"]),
        ("ix_wms_inventory_owner_id", "inventory", ["owner_id"]),
        ("ix_wms_allocation_queue_owner_id", "allocation_queue", ["owner_id"]),
        ("ix_wms_outbound_shipment_lines_owner_id_snapshot", "outbound_shipment_lines", ["owner_id_snapshot"]),
    ]
    for index_name, table_name, columns in index_specs:
        _create_index_if_missing(index_name, table_name, columns, schema=WMS_SCHEMA)

    inspector = sa.inspect(bind)
    if _has_table(inspector, "inventory_lots", WMS_SCHEMA):
        if _has_unique_constraint(inspector, "inventory_lots", "uq_inventory_lots_product_lot_code", WMS_SCHEMA):
            op.drop_constraint(
                "uq_inventory_lots_product_lot_code",
                "inventory_lots",
                schema=WMS_SCHEMA,
                type_="unique",
            )
        inspector = sa.inspect(bind)
        if not _has_unique_constraint(inspector, "inventory_lots", "uq_inventory_lots_owner_product_lot_code", WMS_SCHEMA):
            op.create_unique_constraint(
                "uq_inventory_lots_owner_product_lot_code",
                "inventory_lots",
                ["owner_id", "product_id", "lot_code"],
                schema=WMS_SCHEMA,
            )

    non_nullable_columns = [
        ("owners", "client_id"),
        ("products", "client_id"),
        ("orders", "client_id"),
        ("orderlines", "owner_id"),
        ("purchase_orders", "client_id"),
        ("purchase_order_lines", "owner_id"),
        ("inbound_shipments", "client_id"),
        ("inbound_shipment_lines", "owner_id"),
        ("inbound_receipts", "owner_id"),
        ("inventory_lots", "owner_id"),
        ("inventory", "owner_id"),
        ("allocation_queue", "owner_id"),
        ("outbound_shipment_lines", "owner_id_snapshot"),
    ]
    for table_name, column_name in non_nullable_columns:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_column(inspector, table_name, column_name, WMS_SCHEMA):
            op.alter_column(table_name, column_name, nullable=False, schema=WMS_SCHEMA)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "inventory_lots", WMS_SCHEMA):
        if _has_unique_constraint(inspector, "inventory_lots", "uq_inventory_lots_owner_product_lot_code", WMS_SCHEMA):
            op.drop_constraint(
                "uq_inventory_lots_owner_product_lot_code",
                "inventory_lots",
                schema=WMS_SCHEMA,
                type_="unique",
            )
        inspector = sa.inspect(bind)
        if not _has_unique_constraint(inspector, "inventory_lots", "uq_inventory_lots_product_lot_code", WMS_SCHEMA):
            op.create_unique_constraint(
                "uq_inventory_lots_product_lot_code",
                "inventory_lots",
                ["product_id", "lot_code"],
                schema=WMS_SCHEMA,
            )

    fk_names = [
        ("outbound_shipment_lines", "fk_wms_outbound_shipment_lines_owner_id_snapshot"),
        ("allocation_queue", "fk_wms_allocation_queue_owner_id"),
        ("inventory", "fk_wms_inventory_owner_id"),
        ("inventory_lots", "fk_wms_inventory_lots_owner_id"),
        ("inbound_receipts", "fk_wms_inbound_receipts_owner_id"),
        ("inbound_shipment_lines", "fk_wms_inbound_shipment_lines_owner_id"),
        ("inbound_shipments", "fk_wms_inbound_shipments_client_id"),
        ("purchase_order_lines", "fk_wms_purchase_order_lines_owner_id"),
        ("purchase_orders", "fk_wms_purchase_orders_client_id"),
        ("orderlines", "fk_wms_orderlines_owner_id"),
        ("orders", "fk_wms_orders_client_id"),
        ("products", "fk_wms_products_client_id"),
        ("owners", "fk_wms_owners_client_id"),
    ]
    for table_name, constraint_name in fk_names:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_foreign_key(inspector, table_name, constraint_name, WMS_SCHEMA):
            op.drop_constraint(constraint_name, table_name, schema=WMS_SCHEMA, type_="foreignkey")

    index_names = [
        ("outbound_shipment_lines", "ix_wms_outbound_shipment_lines_owner_id_snapshot"),
        ("allocation_queue", "ix_wms_allocation_queue_owner_id"),
        ("inventory", "ix_wms_inventory_owner_id"),
        ("inventory_lots", "ix_wms_inventory_lots_owner_id"),
        ("inbound_receipts", "ix_wms_inbound_receipts_owner_id"),
        ("inbound_shipment_lines", "ix_wms_inbound_shipment_lines_owner_id"),
        ("inbound_shipments", "ix_wms_inbound_shipments_client_id"),
        ("purchase_order_lines", "ix_wms_purchase_order_lines_owner_id"),
        ("purchase_orders", "ix_wms_purchase_orders_client_id"),
        ("orderlines", "ix_wms_orderlines_owner_id"),
        ("orders", "ix_wms_orders_client_id"),
        ("products", "ix_wms_products_client_id"),
        ("owners", "ix_wms_owners_client_id"),
    ]
    for table_name, index_name in index_names:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_index(inspector, table_name, index_name, WMS_SCHEMA):
            op.drop_index(index_name, table_name=table_name, schema=WMS_SCHEMA)

    columns_to_drop = [
        ("outbound_shipment_lines", "owner_id_snapshot"),
        ("allocation_queue", "owner_id"),
        ("inventory", "owner_id"),
        ("inventory_lots", "owner_id"),
        ("inbound_receipts", "owner_id"),
        ("inbound_shipment_lines", "owner_id"),
        ("inbound_shipments", "client_id"),
        ("purchase_order_lines", "owner_id"),
        ("purchase_orders", "client_id"),
        ("orderlines", "owner_id"),
        ("orders", "client_id"),
        ("products", "client_id"),
    ]
    for table_name, column_name in columns_to_drop:
        inspector = sa.inspect(bind)
        if _has_table(inspector, table_name, WMS_SCHEMA) and _has_column(inspector, table_name, column_name, WMS_SCHEMA):
            op.drop_column(table_name, column_name, schema=WMS_SCHEMA)

    inspector = sa.inspect(bind)
    if _has_table(inspector, "owners", WMS_SCHEMA):
        op.drop_table("owners", schema=WMS_SCHEMA)
    inspector = sa.inspect(bind)
    if _has_table(inspector, "clients", WMS_SCHEMA):
        op.drop_table("clients", schema=WMS_SCHEMA)
