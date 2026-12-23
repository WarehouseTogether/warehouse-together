"""rename adjustment reason code types back to positive negative

Revision ID: 20260426_170001
Revises: 20260426_160001
Create Date: 2026-04-26 17:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "20260426_170001"
down_revision = "20260426_160001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
OLD_TO_NEW = {
    "ADJUSTMENT_INCREASE": ("ADJUSTMENT_POSITIVE", "Positive stock adjustment", 10),
    "ADJUSTMENT_DECREASE": ("ADJUSTMENT_NEGATIVE", "Negative stock adjustment", 20),
}


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name, schema=SCHEMA)


def upgrade() -> None:
    if not _has_table("reason_code_types") or not _has_table("reason_code_type_links"):
        return

    bind = op.get_bind()
    for old_code, (new_code, description, sort_order) in OLD_TO_NEW.items():
        bind.execute(
            sa.text(
                f"""
                INSERT INTO {SCHEMA}.reason_code_types (code, description, sort_order, active, updated_at)
                VALUES (:new_code, :description, :sort_order, TRUE, CURRENT_TIMESTAMP)
                ON CONFLICT (code) DO UPDATE
                SET description = EXCLUDED.description,
                    sort_order = EXCLUDED.sort_order,
                    active = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                """
            ),
            {"new_code": new_code, "description": description, "sort_order": sort_order},
        )
        bind.execute(
            sa.text(
                f"""
                INSERT INTO {SCHEMA}.reason_code_type_links (reason_code, type_code, active, updated_at)
                SELECT reason_code, :new_code, active, CURRENT_TIMESTAMP
                FROM {SCHEMA}.reason_code_type_links
                WHERE type_code = :old_code
                ON CONFLICT DO NOTHING
                """
            ),
            {"old_code": old_code, "new_code": new_code},
        )
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {SCHEMA}.reason_code_type_links
                WHERE type_code = :old_code
                """
            ),
            {"old_code": old_code},
        )
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {SCHEMA}.reason_code_types
                WHERE code = :old_code
                """
            ),
            {"old_code": old_code},
        )


def downgrade() -> None:
    if not _has_table("reason_code_types") or not _has_table("reason_code_type_links"):
        return

    bind = op.get_bind()
    for old_code, (new_code, description, sort_order) in OLD_TO_NEW.items():
        bind.execute(
            sa.text(
                f"""
                INSERT INTO {SCHEMA}.reason_code_types (code, description, sort_order, active, updated_at)
                VALUES (:old_code, :description, :sort_order, TRUE, CURRENT_TIMESTAMP)
                ON CONFLICT (code) DO UPDATE
                SET description = EXCLUDED.description,
                    sort_order = EXCLUDED.sort_order,
                    active = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                """
            ),
            {"old_code": old_code, "description": description, "sort_order": sort_order},
        )
        bind.execute(
            sa.text(
                f"""
                INSERT INTO {SCHEMA}.reason_code_type_links (reason_code, type_code, active, updated_at)
                SELECT reason_code, :old_code, active, CURRENT_TIMESTAMP
                FROM {SCHEMA}.reason_code_type_links
                WHERE type_code = :new_code
                ON CONFLICT DO NOTHING
                """
            ),
            {"old_code": old_code, "new_code": new_code},
        )
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {SCHEMA}.reason_code_type_links
                WHERE type_code = :new_code
                """
            ),
            {"new_code": new_code},
        )
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {SCHEMA}.reason_code_types
                WHERE code = :new_code
                """
            ),
            {"new_code": new_code},
        )
