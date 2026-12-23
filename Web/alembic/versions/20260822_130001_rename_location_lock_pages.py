"""rename location hold pages to location locks

Revision ID: 20260822_130001
Revises: 20260822_120001
Create Date: 2026-08-22 13:00:01
"""

from alembic import op
from sqlalchemy import text


revision = "20260822_130001"
down_revision = "20260822_120001"
branch_labels = None
depends_on = None


PAGE_RENAMES = (
    ("edit_location_hold", "edit_location_lock", "Edit Hold", "Apply Location Lock"),
    ("location_hold_detail", "location_lock_detail", "Hold details", "Location Lock Details"),
    ("location_hold_status", "location_lock_status", "Location Hold Status", "Location Lock Status"),
    ("release_location_hold", "release_location_lock", "Release hold", "Release Location Lock"),
    ("stock_location_holds", "location_locks", "Location Holds", "Location Locks"),
)


def _table_exists(schema: str, table_name: str) -> bool:
    bind = op.get_bind()
    return bool(
        bind.execute(
            text("SELECT to_regclass(:qualified_name) IS NOT NULL"),
            {"qualified_name": f"{schema}.{table_name}"},
        ).scalar()
    )


def _rename_pages(renames) -> None:
    if not _table_exists("engine", "pages"):
        return

    for old_name, new_name, alias in renames:
        op.execute(
            text(
                """
                UPDATE engine.pages
                SET name = :new_name,
                    alias = :alias
                WHERE name = :old_name
                  AND NOT EXISTS (
                      SELECT 1 FROM engine.pages existing WHERE existing.name = :new_name
                  )
                """
            ).bindparams(old_name=old_name, new_name=new_name, alias=alias)
        )

    if _table_exists("engine", "page_catalog_state"):
        for old_name, new_name, _alias in renames:
            op.execute(
                text(
                    """
                    UPDATE engine.page_catalog_state
                    SET page_name = :new_name
                    WHERE page_name = :old_name
                      AND NOT EXISTS (
                          SELECT 1
                          FROM engine.page_catalog_state existing
                          WHERE existing.page_name = :new_name
                      )
                    """
                ).bindparams(old_name=old_name, new_name=new_name)
            )


def upgrade() -> None:
    if _table_exists("engine", "page_folders"):
        op.execute(
            """
            UPDATE engine.page_folders
            SET name = 'Location Locks'
            WHERE name = 'Holds'
              AND NOT EXISTS (
                  SELECT 1 FROM engine.page_folders WHERE name = 'Location Locks'
              )
            """
        )
    _rename_pages(
        tuple(
            (old_name, new_name, new_alias)
            for old_name, new_name, _old_alias, new_alias in PAGE_RENAMES
        )
    )


def downgrade() -> None:
    reverse_renames = tuple(
        (new_name, old_name, old_alias)
        for old_name, new_name, old_alias, _new_alias in PAGE_RENAMES
    )
    _rename_pages(reverse_renames)
    if _table_exists("engine", "page_folders"):
        op.execute(
            """
            UPDATE engine.page_folders
            SET name = 'Holds'
            WHERE name = 'Location Locks'
              AND NOT EXISTS (
                  SELECT 1 FROM engine.page_folders WHERE name = 'Holds'
              )
            """
        )
