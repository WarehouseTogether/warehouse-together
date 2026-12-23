"""add owner to replenishment triggers

Revision ID: 20260508_120001
Revises: 20260426_170001
Create Date: 2026-05-08 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "20260508_120001"
down_revision = "20260426_170001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
TABLE = "replenishment_trigger_levels"


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=SCHEMA)


def _has_column(table_name: str, column_name: str) -> bool:
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _has_fk(table_name: str, fk_name: str) -> bool:
    return any(fk.get("name") == fk_name for fk in _inspector().get_foreign_keys(table_name, schema=SCHEMA))


def _has_index(table_name: str, index_name: str) -> bool:
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=SCHEMA))


def _has_unique(table_name: str, constraint_name: str) -> bool:
    return any(
        constraint.get("name") == constraint_name
        for constraint in _inspector().get_unique_constraints(table_name, schema=SCHEMA)
    )


def _drop_unique_if_exists(table_name: str, constraint_name: str) -> None:
    if _has_unique(table_name, constraint_name):
        op.drop_constraint(constraint_name, table_name, schema=SCHEMA, type_="unique")


def _drop_fk_if_exists(table_name: str, fk_name: str) -> None:
    if _has_fk(table_name, fk_name):
        op.drop_constraint(fk_name, table_name, schema=SCHEMA, type_="foreignkey")


def _drop_index_if_exists(table_name: str, index_name: str) -> None:
    if _has_index(table_name, index_name):
        op.drop_index(index_name, table_name=table_name, schema=SCHEMA)


def upgrade() -> None:
    if not _has_table(TABLE):
        return

    bind = op.get_bind()

    if not _has_column(TABLE, "owner_id"):
        op.add_column(TABLE, sa.Column("owner_id", sa.Text(), nullable=True), schema=SCHEMA)

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.{TABLE} AS rtl
            SET owner_id = src.owner_id
            FROM (
                SELECT
                    location_id,
                    product_id,
                    MIN(owner_id) AS owner_id
                FROM {SCHEMA}.inventory
                WHERE owner_id IS NOT NULL
                GROUP BY location_id, product_id
                HAVING COUNT(DISTINCT owner_id) = 1
            ) AS src
            WHERE rtl.location_id = src.location_id
              AND rtl.item_id = src.product_id
              AND rtl.owner_id IS NULL
            """
        )
    )

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.{TABLE} AS rtl
            SET owner_id = src.owner_id
            FROM (
                SELECT
                    p.id AS product_id,
                    MIN(o.id) AS owner_id
                FROM {SCHEMA}.products AS p
                JOIN {SCHEMA}.owners AS o
                  ON o.client_id = p.client_id
                 AND o.active = TRUE
                GROUP BY p.id
                HAVING COUNT(*) = 1
            ) AS src
            WHERE rtl.item_id = src.product_id
              AND rtl.owner_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM {SCHEMA}.inventory AS inv
                  WHERE inv.location_id = rtl.location_id
                    AND inv.product_id = rtl.item_id
                    AND inv.owner_id IS NOT NULL
                  GROUP BY inv.location_id, inv.product_id
                  HAVING COUNT(DISTINCT inv.owner_id) > 1
              )
            """
        )
    )

    _drop_unique_if_exists(TABLE, "_location_item_uc")

    if not _has_fk(TABLE, "fk_wms_replenishment_trigger_levels_owner_id"):
        op.create_foreign_key(
            "fk_wms_replenishment_trigger_levels_owner_id",
            TABLE,
            "owners",
            ["owner_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )

    if not _has_index(TABLE, "ix_wms_replenishment_trigger_levels_owner_id"):
        op.create_index(
            "ix_wms_replenishment_trigger_levels_owner_id",
            TABLE,
            ["owner_id"],
            unique=False,
            schema=SCHEMA,
        )

    if not _has_unique(TABLE, "_location_item_owner_uc"):
        op.create_unique_constraint(
            "_location_item_owner_uc",
            TABLE,
            ["location_id", "item_id", "owner_id"],
            schema=SCHEMA,
        )

    unresolved = bind.execute(
        sa.text(
            f"""
            SELECT id, location_id, item_id
            FROM {SCHEMA}.{TABLE}
            WHERE owner_id IS NULL
            ORDER BY id
            LIMIT 20
            """
        )
    ).fetchall()
    if unresolved:
        sample = ", ".join(
            f"id={row.id} location={row.location_id} product={row.item_id}" for row in unresolved
        )
        print(
            "Replenishment trigger owner backfill left unresolved rows; "
            f"these legacy rows will require explicit owner_id before strict not-null enforcement: {sample}"
        )


def downgrade() -> None:
    if not _has_table(TABLE) or not _has_column(TABLE, "owner_id"):
        return

    _drop_unique_if_exists(TABLE, "_location_item_owner_uc")
    _drop_index_if_exists(TABLE, "ix_wms_replenishment_trigger_levels_owner_id")
    _drop_fk_if_exists(TABLE, "fk_wms_replenishment_trigger_levels_owner_id")

    if not _has_unique(TABLE, "_location_item_uc"):
        op.create_unique_constraint(
            "_location_item_uc",
            TABLE,
            ["location_id", "item_id"],
            schema=SCHEMA,
        )

    op.drop_column(TABLE, "owner_id", schema=SCHEMA)
