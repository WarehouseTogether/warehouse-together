"""add location locks

Revision ID: 20260419_120001
Revises: 20260411_120001
Create Date: 2026-04-19 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260419_120001"
down_revision = "20260411_120001"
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


def _check_exists(table_name: str, check_name: str, schema: str) -> bool:
    return any(check.get("name") == check_name for check in _inspector().get_check_constraints(table_name, schema=schema))


def _index_exists(table_name: str, index_name: str, schema: str) -> bool:
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=schema))


def upgrade() -> None:
    if not _table_exists("location_locks", SCHEMA):
        op.create_table(
            "location_locks",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("reason_code", sa.String(length=100), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False),
            sa.Column("reference", sa.String(length=255), nullable=True),
            sa.Column("in_lock", sa.Boolean(), nullable=False),
            sa.Column("out_lock", sa.Boolean(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("created_by_user_id", sa.Integer(), nullable=True),
            sa.Column("created_by_username", sa.String(length=255), nullable=True),
            sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("released_by_user_id", sa.Integer(), nullable=True),
            sa.Column("released_by_username", sa.String(length=255), nullable=True),
            sa.CheckConstraint(
                "in_lock OR out_lock",
                name="ck_location_locks_has_direction",
            ),
            sa.CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name="ck_location_locks_status"),
            sa.ForeignKeyConstraint(["reason_code"], [f"{SCHEMA}.reason_codes.code"]),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["user.id"]),
            sa.ForeignKeyConstraint(["released_by_user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
            schema=SCHEMA,
        )

    if not _column_exists("locations", "location_lock_id", SCHEMA):
        op.add_column(
            "locations",
            sa.Column("location_lock_id", sa.BigInteger(), nullable=True),
            schema=SCHEMA,
        )

    if not _fk_exists("locations", "fk_locations_location_lock_id", SCHEMA):
        op.create_foreign_key(
            "fk_locations_location_lock_id",
            "locations",
            "location_locks",
            ["location_lock_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
        )
    if not _index_exists("locations", "ix_locations_location_lock_id", SCHEMA):
        op.create_index(
            "ix_locations_location_lock_id",
            "locations",
            ["location_lock_id"],
            unique=False,
            schema=SCHEMA,
        )

    if _column_exists("location_locks", "status", SCHEMA):
        op.alter_column("location_locks", "status", server_default=None, schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_locations_location_lock_id", table_name="locations", schema=SCHEMA)
    op.drop_constraint("fk_locations_location_lock_id", "locations", schema=SCHEMA, type_="foreignkey")
    op.drop_column("locations", "location_lock_id", schema=SCHEMA)
    op.drop_table("location_locks", schema=SCHEMA)
