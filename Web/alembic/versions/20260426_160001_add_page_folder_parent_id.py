"""add page folder parent id

Revision ID: 20260426_160001
Revises: 20260426_150001
Create Date: 2026-04-26 16:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "20260426_160001"
down_revision = "20260426_150001"
branch_labels = None
depends_on = None

SCHEMA = "engine"


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name, schema=SCHEMA)


def _has_column(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(column["name"] == column_name for column in inspector.get_columns(table_name, schema=SCHEMA))


def _has_fk(table_name: str, fk_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(fk.get("name") == fk_name for fk in inspector.get_foreign_keys(table_name, schema=SCHEMA))


def _has_index(table_name: str, index_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(index.get("name") == index_name for index in inspector.get_indexes(table_name, schema=SCHEMA))


def upgrade() -> None:
    if not _has_table("page_folders"):
        return

    if not _has_column("page_folders", "parent_id"):
        op.add_column("page_folders", sa.Column("parent_id", sa.BigInteger(), nullable=True), schema=SCHEMA)

    if not _has_fk("page_folders", "fk_engine_page_folders_parent_id"):
        op.create_foreign_key(
            "fk_engine_page_folders_parent_id",
            "page_folders",
            "page_folders",
            ["parent_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="SET NULL",
        )

    if not _has_index("page_folders", "ix_engine_page_folders_parent_id"):
        op.create_index(
            "ix_engine_page_folders_parent_id",
            "page_folders",
            ["parent_id"],
            unique=False,
            schema=SCHEMA,
        )


def downgrade() -> None:
    if not _has_table("page_folders") or not _has_column("page_folders", "parent_id"):
        return

    if _has_index("page_folders", "ix_engine_page_folders_parent_id"):
        op.drop_index("ix_engine_page_folders_parent_id", table_name="page_folders", schema=SCHEMA)

    if _has_fk("page_folders", "fk_engine_page_folders_parent_id"):
        op.drop_constraint(
            "fk_engine_page_folders_parent_id",
            "page_folders",
            schema=SCHEMA,
            type_="foreignkey",
        )

    op.drop_column("page_folders", "parent_id", schema=SCHEMA)
