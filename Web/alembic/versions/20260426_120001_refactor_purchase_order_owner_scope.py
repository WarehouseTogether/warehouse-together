"""refactor purchase order owner scope

Revision ID: 20260426_120001
Revises: 20260419_120001
Create Date: 2026-04-26 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260426_120001"
down_revision = "20260419_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str, schema: str) -> bool:
    return table_name in _inspector().get_table_names(schema=schema)


def _column_exists(table_name: str, column_name: str, schema: str) -> bool:
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=schema))


def _fk_exists(table_name: str, fk_name: str, schema: str) -> bool:
    return any(fk.get("name") == fk_name for fk in _inspector().get_foreign_keys(table_name, schema=schema))


def _index_exists(table_name: str, index_name: str, schema: str) -> bool:
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=schema))


def _drop_fk_if_exists(table_name: str, fk_name: str) -> None:
    if _fk_exists(table_name, fk_name, SCHEMA):
        op.drop_constraint(fk_name, table_name, schema=SCHEMA, type_="foreignkey")


def _drop_index_if_exists(table_name: str, index_name: str) -> None:
    if _index_exists(table_name, index_name, SCHEMA):
        op.drop_index(index_name, table_name=table_name, schema=SCHEMA)


def upgrade() -> None:
    bind = op.get_bind()

    if not _table_exists("purchase_orders", SCHEMA) or not _table_exists("purchase_order_lines", SCHEMA):
        return

    if not _column_exists("purchase_orders", "owner_id", SCHEMA):
        op.add_column("purchase_orders", sa.Column("owner_id", sa.Text(), nullable=True), schema=SCHEMA)

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.purchase_orders AS po
            SET owner_id = src.owner_id
            FROM (
                SELECT
                    pol.purchase_order_id,
                    MIN(pol.owner_id) AS owner_id
                FROM {SCHEMA}.purchase_order_lines AS pol
                WHERE pol.owner_id IS NOT NULL
                GROUP BY pol.purchase_order_id
                HAVING COUNT(DISTINCT pol.owner_id) = 1
            ) AS src
            WHERE po.id = src.purchase_order_id
              AND po.owner_id IS NULL
            """
        )
    )

    if _column_exists("purchase_orders", "client_id", SCHEMA):
        bind.execute(
            sa.text(
                f"""
                UPDATE {SCHEMA}.purchase_orders AS po
                SET owner_id = src.owner_id
                FROM (
                    SELECT
                        o.client_id,
                        MIN(o.id) AS owner_id
                    FROM {SCHEMA}.owners AS o
                    WHERE o.active = true
                    GROUP BY o.client_id
                    HAVING COUNT(*) = 1
                ) AS src
                WHERE po.client_id = src.client_id
                  AND po.owner_id IS NULL
                """
            )
        )

    mixed_owner_pos = bind.execute(
        sa.text(
            f"""
            SELECT pol.purchase_order_id
            FROM {SCHEMA}.purchase_order_lines AS pol
            WHERE pol.owner_id IS NOT NULL
            GROUP BY pol.purchase_order_id
            HAVING COUNT(DISTINCT pol.owner_id) > 1
            ORDER BY pol.purchase_order_id
            """
        )
    ).scalars().all()
    if mixed_owner_pos:
        sample = ", ".join(mixed_owner_pos[:10])
        raise RuntimeError(
            "Cannot migrate purchase orders to a single header owner because some purchase orders "
            f"have mixed line owners. Resolve these purchase orders first: {sample}"
        )

    unresolved_pos = bind.execute(
        sa.text(
            f"""
            SELECT id
            FROM {SCHEMA}.purchase_orders
            WHERE owner_id IS NULL
            ORDER BY id
            """
        )
    ).scalars().all()
    if unresolved_pos:
        sample = ", ".join(unresolved_pos[:10])
        raise RuntimeError(
            "Cannot migrate purchase orders to a header owner because some purchase orders do not "
            f"have a resolvable owner. Resolve these purchase orders first: {sample}"
        )

    if not _fk_exists("purchase_orders", "fk_wms_purchase_orders_owner_id", SCHEMA):
        op.create_foreign_key(
            "fk_wms_purchase_orders_owner_id",
            "purchase_orders",
            "owners",
            ["owner_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
    if not _index_exists("purchase_orders", "ix_wms_purchase_orders_owner_id", SCHEMA):
        op.create_index(
            "ix_wms_purchase_orders_owner_id",
            "purchase_orders",
            ["owner_id"],
            unique=False,
            schema=SCHEMA,
        )
    op.alter_column("purchase_orders", "owner_id", nullable=False, schema=SCHEMA)

    _drop_fk_if_exists("purchase_order_lines", "fk_wms_purchase_order_lines_owner_id")
    _drop_index_if_exists("purchase_order_lines", "ix_wms_purchase_order_lines_owner_id")
    _drop_fk_if_exists("purchase_orders", "fk_wms_purchase_orders_client_id")
    _drop_index_if_exists("purchase_orders", "ix_wms_purchase_orders_client_id")

    if _column_exists("purchase_order_lines", "owner_id", SCHEMA):
        op.drop_column("purchase_order_lines", "owner_id", schema=SCHEMA)
    if _column_exists("purchase_orders", "client_id", SCHEMA):
        op.drop_column("purchase_orders", "client_id", schema=SCHEMA)


def downgrade() -> None:
    bind = op.get_bind()

    if not _table_exists("purchase_orders", SCHEMA):
        return

    if not _column_exists("purchase_orders", "client_id", SCHEMA):
        op.add_column("purchase_orders", sa.Column("client_id", sa.Text(), nullable=True), schema=SCHEMA)
    if not _column_exists("purchase_order_lines", "owner_id", SCHEMA):
        op.add_column("purchase_order_lines", sa.Column("owner_id", sa.Text(), nullable=True), schema=SCHEMA)

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.purchase_orders AS po
            SET client_id = o.client_id
            FROM {SCHEMA}.owners AS o
            WHERE po.owner_id = o.id
              AND po.client_id IS NULL
            """
        )
    )
    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.purchase_order_lines AS pol
            SET owner_id = po.owner_id
            FROM {SCHEMA}.purchase_orders AS po
            WHERE pol.purchase_order_id = po.id
              AND pol.owner_id IS NULL
            """
        )
    )

    if not _fk_exists("purchase_orders", "fk_wms_purchase_orders_client_id", SCHEMA):
        op.create_foreign_key(
            "fk_wms_purchase_orders_client_id",
            "purchase_orders",
            "clients",
            ["client_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
    if not _index_exists("purchase_orders", "ix_wms_purchase_orders_client_id", SCHEMA):
        op.create_index(
            "ix_wms_purchase_orders_client_id",
            "purchase_orders",
            ["client_id"],
            unique=False,
            schema=SCHEMA,
        )
    if not _fk_exists("purchase_order_lines", "fk_wms_purchase_order_lines_owner_id", SCHEMA):
        op.create_foreign_key(
            "fk_wms_purchase_order_lines_owner_id",
            "purchase_order_lines",
            "owners",
            ["owner_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
    if not _index_exists("purchase_order_lines", "ix_wms_purchase_order_lines_owner_id", SCHEMA):
        op.create_index(
            "ix_wms_purchase_order_lines_owner_id",
            "purchase_order_lines",
            ["owner_id"],
            unique=False,
            schema=SCHEMA,
        )

    op.alter_column("purchase_orders", "client_id", nullable=False, schema=SCHEMA)
    op.alter_column("purchase_order_lines", "owner_id", nullable=False, schema=SCHEMA)

    _drop_fk_if_exists("purchase_orders", "fk_wms_purchase_orders_owner_id")
    _drop_index_if_exists("purchase_orders", "ix_wms_purchase_orders_owner_id")
    if _column_exists("purchase_orders", "owner_id", SCHEMA):
        op.drop_column("purchase_orders", "owner_id", schema=SCHEMA)
