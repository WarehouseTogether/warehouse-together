"""Add handset process installs table.

Revision ID: 20260125_01
Revises:
Create Date: 2026-01-25
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260125_01"
down_revision = "c9ff5b5b469b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "handset_process_installs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("process_id", sa.BigInteger(), sa.ForeignKey("engine.handset_processes.id"), nullable=False),
        sa.Column("menu_path", sa.String(), nullable=True),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("active", sa.Boolean(), nullable=True, server_default=sa.text("true")),
        sa.Column("settings", sa.JSON(), nullable=True),
        sa.schema.CreateSchema("engine", if_not_exists=True),
        schema="engine",
    )
    op.create_index(
        "ix_handset_process_installs_process_id",
        "handset_process_installs",
        ["process_id"],
        unique=False,
        schema="engine",
    )
    op.create_index(
        "ix_handset_process_installs_menu_path",
        "handset_process_installs",
        ["menu_path"],
        unique=False,
        schema="engine",
    )

    op.create_table(
        "roles_handset_process_installs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("install_id", sa.Integer(), sa.ForeignKey("engine.handset_process_installs.id")),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("role.id")),
        schema="engine",
    )


def downgrade() -> None:
    op.drop_table("roles_handset_process_installs", schema="engine")
    op.drop_index("ix_handset_process_installs_menu_path", table_name="handset_process_installs", schema="engine")
    op.drop_index("ix_handset_process_installs_process_id", table_name="handset_process_installs", schema="engine")
    op.drop_table("handset_process_installs", schema="engine")

