"""add carrier accounts and services

Revision ID: 20260510_120001
Revises: 20260509_140001
Create Date: 2026-05-10 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260510_120001"
down_revision = "20260509_140001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=SCHEMA)


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _index_exists(table_name: str, index_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=SCHEMA))


def _foreign_key_exists(table_name: str, constraint_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(
        foreign_key.get("name") == constraint_name
        for foreign_key in _inspector().get_foreign_keys(table_name, schema=SCHEMA)
    )


def _unique_constraint_exists(table_name: str, constraint_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(
        constraint.get("name") == constraint_name
        for constraint in _inspector().get_unique_constraints(table_name, schema=SCHEMA)
    )


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str]) -> None:
    if _table_exists(table_name) and not _index_exists(table_name, index_name):
        op.create_index(index_name, table_name, columns, unique=False, schema=SCHEMA)


def _create_unique_if_missing(constraint_name: str, table_name: str, columns: list[str]) -> None:
    if _table_exists(table_name) and not _unique_constraint_exists(table_name, constraint_name):
        op.create_unique_constraint(constraint_name, table_name, columns, schema=SCHEMA)


def _create_fk_if_missing(
    constraint_name: str,
    source_table: str,
    referent_table: str,
    local_cols: list[str],
    remote_cols: list[str],
) -> None:
    if _table_exists(source_table) and not _foreign_key_exists(source_table, constraint_name):
        op.create_foreign_key(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )


def _seed_carriers() -> None:
    op.get_bind().execute(
        sa.text(
            f"""
            INSERT INTO {SCHEMA}.carriers (code, name, adapter_key, active)
            VALUES
                ('DHL', 'DHL', 'dhl', true),
                ('UPS', 'UPS', 'ups', true),
                ('DPD', 'DPD', 'dpd', true),
                ('YODEL', 'Yodel', 'yodel', true)
            ON CONFLICT (code) DO UPDATE
            SET name = EXCLUDED.name,
                adapter_key = EXCLUDED.adapter_key,
                active = EXCLUDED.active
            """
        )
    )


def upgrade() -> None:
    if not _table_exists("carriers"):
        op.create_table(
            "carriers",
            sa.Column("code", sa.String(length=50), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("adapter_key", sa.String(length=50), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.PrimaryKeyConstraint("code"),
            schema=SCHEMA,
        )

    _seed_carriers()

    if not _table_exists("carrier_accounts"):
        op.create_table(
            "carrier_accounts",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("client_id", sa.Text(), nullable=False),
            sa.Column("carrier_code", sa.String(length=50), nullable=False),
            sa.Column(
                "config",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["client_id"], [f"{SCHEMA}.clients.id"], name="fk_wms_carrier_accounts_client_id"),
            sa.ForeignKeyConstraint(["carrier_code"], [f"{SCHEMA}.carriers.code"], name="fk_wms_carrier_accounts_carrier_code"),
            sa.UniqueConstraint("client_id", "id", name="uq_wms_carrier_accounts_client_id_id"),
            sa.UniqueConstraint("client_id", "name", name="uq_wms_carrier_accounts_client_name"),
            schema=SCHEMA,
        )
    else:
        _create_fk_if_missing("fk_wms_carrier_accounts_client_id", "carrier_accounts", "clients", ["client_id"], ["id"])
        _create_fk_if_missing("fk_wms_carrier_accounts_carrier_code", "carrier_accounts", "carriers", ["carrier_code"], ["code"])
        _create_unique_if_missing("uq_wms_carrier_accounts_client_id_id", "carrier_accounts", ["client_id", "id"])
        _create_unique_if_missing("uq_wms_carrier_accounts_client_name", "carrier_accounts", ["client_id", "name"])

    _create_index_if_missing("ix_wms_carrier_accounts_client_id", "carrier_accounts", ["client_id"])
    _create_index_if_missing("ix_wms_carrier_accounts_carrier_code", "carrier_accounts", ["carrier_code"])

    if not _table_exists("carrier_services"):
        op.create_table(
            "carrier_services",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("client_id", sa.Text(), nullable=False),
            sa.Column("carrier_account_id", sa.BigInteger(), nullable=False),
            sa.Column("code", sa.String(length=100), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("carrier_service_code", sa.String(length=100), nullable=True),
            sa.Column(
                "config",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["client_id"], [f"{SCHEMA}.clients.id"], name="fk_wms_carrier_services_client_id"),
            sa.ForeignKeyConstraint(
                ["client_id", "carrier_account_id"],
                [f"{SCHEMA}.carrier_accounts.client_id", f"{SCHEMA}.carrier_accounts.id"],
                name="fk_wms_carrier_services_client_account",
            ),
            sa.UniqueConstraint("client_id", "id", name="uq_wms_carrier_services_client_id_id"),
            sa.UniqueConstraint("client_id", "code", name="uq_wms_carrier_services_client_code"),
            schema=SCHEMA,
        )
    else:
        _create_fk_if_missing("fk_wms_carrier_services_client_id", "carrier_services", "clients", ["client_id"], ["id"])
        _create_fk_if_missing(
            "fk_wms_carrier_services_client_account",
            "carrier_services",
            "carrier_accounts",
            ["client_id", "carrier_account_id"],
            ["client_id", "id"],
        )
        _create_unique_if_missing("uq_wms_carrier_services_client_id_id", "carrier_services", ["client_id", "id"])
        _create_unique_if_missing("uq_wms_carrier_services_client_code", "carrier_services", ["client_id", "code"])

    _create_index_if_missing("ix_wms_carrier_services_client_id", "carrier_services", ["client_id"])
    _create_index_if_missing("ix_wms_carrier_services_account_id", "carrier_services", ["carrier_account_id"])

    if _table_exists("orders") and not _column_exists("orders", "carrier_service_id"):
        op.add_column(
            "orders",
            sa.Column("carrier_service_id", sa.BigInteger(), nullable=True),
            schema=SCHEMA,
        )
    _create_index_if_missing("ix_wms_orders_carrier_service_id", "orders", ["carrier_service_id"])
    _create_fk_if_missing(
        "fk_wms_orders_client_carrier_service",
        "orders",
        "carrier_services",
        ["client_id", "carrier_service_id"],
        ["client_id", "id"],
    )


def downgrade() -> None:
    if _table_exists("orders") and _foreign_key_exists("orders", "fk_wms_orders_client_carrier_service"):
        op.drop_constraint("fk_wms_orders_client_carrier_service", "orders", schema=SCHEMA, type_="foreignkey")
    if _table_exists("orders") and _index_exists("orders", "ix_wms_orders_carrier_service_id"):
        op.drop_index("ix_wms_orders_carrier_service_id", table_name="orders", schema=SCHEMA)
    if _column_exists("orders", "carrier_service_id"):
        op.drop_column("orders", "carrier_service_id", schema=SCHEMA)

    if _table_exists("carrier_services"):
        op.drop_table("carrier_services", schema=SCHEMA)
    if _table_exists("carrier_accounts"):
        op.drop_table("carrier_accounts", schema=SCHEMA)
    if _table_exists("carriers"):
        op.drop_table("carriers", schema=SCHEMA)
