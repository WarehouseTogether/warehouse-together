"""add handset install categories

Revision ID: 20260402_130001
Revises: 4293721f7262
Create Date: 2026-04-02 13:00:01

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260402_130001"
down_revision = "4293721f7262"
branch_labels = None
depends_on = None


ENGINE_SCHEMA = "engine"


def _get_columns(inspector, table_name: str) -> set[str]:
    if not inspector.has_table(table_name, schema=ENGINE_SCHEMA):
        return set()
    return {column["name"] for column in inspector.get_columns(table_name, schema=ENGINE_SCHEMA)}


def _get_indexes(inspector, table_name: str) -> set[str]:
    if not inspector.has_table(table_name, schema=ENGINE_SCHEMA):
        return set()
    return {index["name"] for index in inspector.get_indexes(table_name, schema=ENGINE_SCHEMA)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    process_columns = _get_columns(inspector, "handset_processes")
    if "category" not in process_columns:
        op.add_column(
            "handset_processes",
            sa.Column("category", sa.String(), nullable=True),
            schema=ENGINE_SCHEMA,
        )

    install_columns = _get_columns(sa.inspect(bind), "handset_process_installs")
    if "category" not in install_columns:
        op.add_column(
            "handset_process_installs",
            sa.Column("category", sa.String(), nullable=True),
            schema=ENGINE_SCHEMA,
        )

    op.execute(
        """
        UPDATE engine.handset_process_installs AS installs
           SET menu_path = processes.handset_path
          FROM engine.handset_processes AS processes
         WHERE installs.process_id = processes.id
           AND (installs.menu_path IS NULL OR installs.menu_path = '')
           AND processes.handset_path IS NOT NULL
           AND processes.handset_path != ''
        """
    )
    op.execute(
        """
        UPDATE engine.handset_process_installs AS installs
           SET category = processes.category
          FROM engine.handset_processes AS processes
         WHERE installs.process_id = processes.id
           AND (installs.category IS NULL OR installs.category = '')
           AND processes.category IS NOT NULL
           AND processes.category != ''
        """
    )

    inspector = sa.inspect(bind)
    process_indexes = _get_indexes(inspector, "handset_processes")
    if "ix_handset_processes_category" not in process_indexes:
        op.create_index(
            "ix_handset_processes_category",
            "handset_processes",
            ["category"],
            unique=False,
            schema=ENGINE_SCHEMA,
        )

    install_indexes = _get_indexes(inspector, "handset_process_installs")
    if "ix_handset_process_installs_category" not in install_indexes:
        op.create_index(
            "ix_handset_process_installs_category",
            "handset_process_installs",
            ["category"],
            unique=False,
            schema=ENGINE_SCHEMA,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    install_indexes = _get_indexes(inspector, "handset_process_installs")
    if "ix_handset_process_installs_category" in install_indexes:
        op.drop_index(
            "ix_handset_process_installs_category",
            table_name="handset_process_installs",
            schema=ENGINE_SCHEMA,
        )

    process_indexes = _get_indexes(inspector, "handset_processes")
    if "ix_handset_processes_category" in process_indexes:
        op.drop_index(
            "ix_handset_processes_category",
            table_name="handset_processes",
            schema=ENGINE_SCHEMA,
        )

    install_columns = _get_columns(sa.inspect(bind), "handset_process_installs")
    if "category" in install_columns:
        op.drop_column("handset_process_installs", "category", schema=ENGINE_SCHEMA)

    process_columns = _get_columns(sa.inspect(bind), "handset_processes")
    if "category" in process_columns:
        op.drop_column("handset_processes", "category", schema=ENGINE_SCHEMA)
