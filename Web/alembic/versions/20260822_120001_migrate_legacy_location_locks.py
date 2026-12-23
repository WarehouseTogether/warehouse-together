"""migrate legacy locks to location locks

Revision ID: 20260822_120001
Revises: 20260818_120001
Create Date: 2026-08-22 12:00:01
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20260822_120001"
down_revision = "20260818_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return table_name in _inspector().get_table_names(schema=SCHEMA)


def _column_exists(table_name: str, column_name: str) -> bool:
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _constraint_exists(table_name: str, constraint_name: str) -> bool:
    inspector = _inspector()
    constraints = (
        inspector.get_check_constraints(table_name, schema=SCHEMA)
        + inspector.get_foreign_keys(table_name, schema=SCHEMA)
        + inspector.get_unique_constraints(table_name, schema=SCHEMA)
    )
    primary_key = inspector.get_pk_constraint(table_name, schema=SCHEMA)
    return any(constraint.get("name") == constraint_name for constraint in constraints + [primary_key])


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=SCHEMA))


def upgrade() -> None:
    legacy_table_exists = _table_exists("locks")
    location_table_exists = _table_exists("location_locks")

    if legacy_table_exists and not location_table_exists:
        if _column_exists("locks", "type"):
            op.execute(
                """
                DELETE FROM wms.locks lk
                WHERE lk.type = 'INVENTORY'
                  AND NOT EXISTS (
                      SELECT 1 FROM wms.locations l WHERE l.lock_id = lk.id
                  )
                """
            )

        op.add_column("locks", sa.Column("in_lock", sa.Boolean(), nullable=True), schema=SCHEMA)
        op.add_column("locks", sa.Column("out_lock", sa.Boolean(), nullable=True), schema=SCHEMA)
        op.execute(
            """
            UPDATE wms.locks lk
            SET in_lock = EXISTS (
                    SELECT 1
                    FROM wms.locations l
                    WHERE l.lock_id = lk.id
                      AND l.lock_status IN ('IN', 'FULL')
                ),
                out_lock = EXISTS (
                    SELECT 1
                    FROM wms.locations l
                    WHERE l.lock_id = lk.id
                      AND l.lock_status IN ('OUT', 'FULL')
                )
            """
        )
        # Released legacy locks no longer retain their old direction. Preserve
        # those audit rows with the conservative representation of both flags.
        op.execute(
            """
            UPDATE wms.locks
            SET in_lock = true,
                out_lock = true
            WHERE NOT COALESCE(in_lock, false)
              AND NOT COALESCE(out_lock, false)
            """
        )
        op.alter_column("locks", "in_lock", nullable=False, schema=SCHEMA)
        op.alter_column("locks", "out_lock", nullable=False, schema=SCHEMA)

        if _constraint_exists("locations", "ck_locations_lock_state_consistent"):
            op.drop_constraint("ck_locations_lock_state_consistent", "locations", schema=SCHEMA, type_="check")
        if _constraint_exists("locations", "ck_locations_lock_status"):
            op.drop_constraint("ck_locations_lock_status", "locations", schema=SCHEMA, type_="check")
        if _constraint_exists("locations", "fk_locations_lock_id"):
            op.drop_constraint("fk_locations_lock_id", "locations", schema=SCHEMA, type_="foreignkey")
        if _index_exists("locations", "ix_locations_lock_status"):
            op.drop_index("ix_locations_lock_status", table_name="locations", schema=SCHEMA)
        if _index_exists("locations", "ix_locations_lock_id"):
            op.drop_index("ix_locations_lock_id", table_name="locations", schema=SCHEMA)

        if _constraint_exists("locks", "ck_locks_type"):
            op.drop_constraint("ck_locks_type", "locks", schema=SCHEMA, type_="check")
        if _column_exists("locks", "type"):
            op.drop_column("locks", "type", schema=SCHEMA)

        op.rename_table("locks", "location_locks", schema=SCHEMA)
        op.execute(
            """
            DO $$
            BEGIN
                IF to_regclass('wms.locks_id_seq') IS NOT NULL
                   AND to_regclass('wms.location_locks_id_seq') IS NULL THEN
                    ALTER SEQUENCE wms.locks_id_seq RENAME TO location_locks_id_seq;
                END IF;
            END
            $$
            """
        )
        if _constraint_exists("location_locks", "locks_pkey"):
            op.execute(
                "ALTER TABLE wms.location_locks RENAME CONSTRAINT locks_pkey TO location_locks_pkey"
            )
        if _constraint_exists("location_locks", "ck_locks_status"):
            op.execute(
                "ALTER TABLE wms.location_locks RENAME CONSTRAINT ck_locks_status TO ck_location_locks_status"
            )
        for old_name, new_name in (
            ("locks_reason_code_fkey", "location_locks_reason_code_fkey"),
            ("locks_created_by_user_id_fkey", "location_locks_created_by_user_id_fkey"),
            ("locks_released_by_user_id_fkey", "location_locks_released_by_user_id_fkey"),
        ):
            if _constraint_exists("location_locks", old_name):
                op.execute(
                    f"ALTER TABLE wms.location_locks RENAME CONSTRAINT {old_name} TO {new_name}"
                )

        op.create_check_constraint(
            "ck_location_locks_has_direction",
            "location_locks",
            "in_lock OR out_lock",
            schema=SCHEMA,
        )

        op.alter_column(
            "locations",
            "lock_id",
            new_column_name="location_lock_id",
            existing_type=sa.BigInteger(),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            "fk_locations_location_lock_id",
            "locations",
            "location_locks",
            ["location_lock_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
        op.create_index(
            "ix_locations_location_lock_id",
            "locations",
            ["location_lock_id"],
            unique=False,
            schema=SCHEMA,
        )
        op.drop_column("locations", "lock_status", schema=SCHEMA)


def downgrade() -> None:
    if not _table_exists("location_locks") or _table_exists("locks"):
        return

    op.add_column(
        "locations",
        sa.Column("lock_status", sa.String(length=20), nullable=False, server_default="NONE"),
        schema=SCHEMA,
    )
    op.execute(
        """
        UPDATE wms.locations l
        SET lock_status = CASE
            WHEN lk.in_lock AND lk.out_lock THEN 'FULL'
            WHEN lk.in_lock THEN 'IN'
            ELSE 'OUT'
        END
        FROM wms.location_locks lk
        WHERE lk.id = l.location_lock_id
        """
    )
    op.drop_index("ix_locations_location_lock_id", table_name="locations", schema=SCHEMA)
    op.drop_constraint(
        "fk_locations_location_lock_id",
        "locations",
        schema=SCHEMA,
        type_="foreignkey",
    )
    op.alter_column(
        "locations",
        "location_lock_id",
        new_column_name="lock_id",
        existing_type=sa.BigInteger(),
        schema=SCHEMA,
    )
    op.drop_constraint(
        "ck_location_locks_has_direction",
        "location_locks",
        schema=SCHEMA,
        type_="check",
    )
    op.add_column(
        "location_locks",
        sa.Column("type", sa.String(length=20), nullable=False, server_default="LOCATION"),
        schema=SCHEMA,
    )
    op.drop_column("location_locks", "out_lock", schema=SCHEMA)
    op.drop_column("location_locks", "in_lock", schema=SCHEMA)
    op.rename_table("location_locks", "locks", schema=SCHEMA)
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('wms.location_locks_id_seq') IS NOT NULL
               AND to_regclass('wms.locks_id_seq') IS NULL THEN
                ALTER SEQUENCE wms.location_locks_id_seq RENAME TO locks_id_seq;
            END IF;
        END
        $$
        """
    )
    if _constraint_exists("locks", "location_locks_pkey"):
        op.execute("ALTER TABLE wms.locks RENAME CONSTRAINT location_locks_pkey TO locks_pkey")
    if _constraint_exists("locks", "ck_location_locks_status"):
        op.execute("ALTER TABLE wms.locks RENAME CONSTRAINT ck_location_locks_status TO ck_locks_status")
    for old_name, new_name in (
        ("location_locks_reason_code_fkey", "locks_reason_code_fkey"),
        ("location_locks_created_by_user_id_fkey", "locks_created_by_user_id_fkey"),
        ("location_locks_released_by_user_id_fkey", "locks_released_by_user_id_fkey"),
    ):
        if _constraint_exists("locks", old_name):
            op.execute(f"ALTER TABLE wms.locks RENAME CONSTRAINT {old_name} TO {new_name}")
    op.create_check_constraint("ck_locks_type", "locks", "type IN ('LOCATION', 'INVENTORY')", schema=SCHEMA)
    op.create_foreign_key(
        "fk_locations_lock_id",
        "locations",
        "locks",
        ["lock_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_locations_lock_status",
        "locations",
        "lock_status IN ('NONE', 'IN', 'OUT', 'FULL')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_locations_lock_state_consistent",
        "locations",
        "((lock_status = 'NONE') AND (lock_id IS NULL)) OR ((lock_status <> 'NONE') AND (lock_id IS NOT NULL))",
        schema=SCHEMA,
    )
    op.create_index("ix_locations_lock_status", "locations", ["lock_status"], schema=SCHEMA)
    op.create_index("ix_locations_lock_id", "locations", ["lock_id"], schema=SCHEMA)
    op.alter_column("locations", "lock_status", server_default=None, schema=SCHEMA)
    op.alter_column("locks", "type", server_default=None, schema=SCHEMA)
