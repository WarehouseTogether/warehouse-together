"""add reason code types

Revision ID: 20260426_130001
Revises: 20260426_120001
Create Date: 2026-04-26 13:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260426_130001"
down_revision = "20260426_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"

# Only contexts where reason codes are validated today (adjust_inventory, location locks).
REASON_CODE_TYPES = (
    ("ADJUSTMENT_POSITIVE", "Positive stock adjustment", 10),
    ("ADJUSTMENT_NEGATIVE", "Negative stock adjustment", 20),
    ("LOCATION_LOCK", "Location lock", 30),
    ("SHORT_PICK", "Short pick exception", 40),
)


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str, schema: str) -> bool:
    return table_name in _inspector().get_table_names(schema=schema)


def _index_exists(table_name: str, index_name: str, schema: str) -> bool:
    return any(index.get("name") == index_name for index in _inspector().get_indexes(table_name, schema=schema))


def _create_reason_code_types_table() -> None:
    op.create_table(
        "reason_code_types",
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("code"),
        schema=SCHEMA,
    )


def _create_reason_code_type_links_table() -> None:
    op.create_table(
        "reason_code_type_links",
        sa.Column("reason_code", sa.String(length=100), nullable=False),
        sa.Column("type_code", sa.String(length=100), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["reason_code"],
            [f"{SCHEMA}.reason_codes.code"],
            name="fk_reason_code_type_links_reason_code",
        ),
        sa.ForeignKeyConstraint(
            ["type_code"],
            [f"{SCHEMA}.reason_code_types.code"],
            name="fk_reason_code_type_links_type_code",
        ),
        sa.PrimaryKeyConstraint("reason_code", "type_code"),
        schema=SCHEMA,
    )


def _seed_reason_code_types(bind) -> None:
    bind.execute(
        sa.text(
            f"""
            INSERT INTO {SCHEMA}.reason_code_types (code, description, sort_order, active, updated_at)
            VALUES (:code, :description, :sort_order, TRUE, CURRENT_TIMESTAMP)
            ON CONFLICT (code) DO UPDATE
            SET description = EXCLUDED.description,
                sort_order = EXCLUDED.sort_order,
                active = TRUE,
                updated_at = CURRENT_TIMESTAMP
            """
        ),
        [
            {"code": code, "description": description, "sort_order": sort_order}
            for code, description, sort_order in REASON_CODE_TYPES
        ],
    )


def _seed_default_reason_code_links(bind) -> None:
    bind.execute(
        sa.text(
            f"""
            INSERT INTO {SCHEMA}.reason_code_type_links (reason_code, type_code, active, updated_at)
            SELECT defaults.reason_code, defaults.type_code, TRUE, CURRENT_TIMESTAMP
            FROM (
                VALUES
                    ('DAMAGE', 'ADJUSTMENT_NEGATIVE'),
                    ('DAMAGE', 'LOCATION_LOCK'),
                    ('SHORT_PICK', 'SHORT_PICK')
            ) AS defaults(reason_code, type_code)
            JOIN {SCHEMA}.reason_codes rc ON rc.code = defaults.reason_code
            JOIN {SCHEMA}.reason_code_types rct ON rct.code = defaults.type_code
            ON CONFLICT (reason_code, type_code) DO NOTHING
            """
        )
    )


def _backfill_custom_reason_code_links(bind) -> None:
    # Custom codes: allow adjustments and location locks until operators refine links per code.
    bind.execute(
        sa.text(
            f"""
            INSERT INTO {SCHEMA}.reason_code_type_links (reason_code, type_code, active, updated_at)
            SELECT rc.code, rct.code, TRUE, CURRENT_TIMESTAMP
            FROM {SCHEMA}.reason_codes rc
            CROSS JOIN {SCHEMA}.reason_code_types rct
            WHERE rc.code NOT IN ('DAMAGE', 'SHORT_PICK')
              AND rct.code IN ('ADJUSTMENT_POSITIVE', 'ADJUSTMENT_NEGATIVE', 'LOCATION_LOCK')
            ON CONFLICT (reason_code, type_code) DO NOTHING
            """
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    if not _table_exists("reason_codes", SCHEMA):
        return

    if not _table_exists("reason_code_types", SCHEMA):
        _create_reason_code_types_table()

    if not _table_exists("reason_code_type_links", SCHEMA):
        _create_reason_code_type_links_table()

    if not _index_exists("reason_code_type_links", "ix_reason_code_type_links_type_code", SCHEMA):
        op.create_index(
            "ix_reason_code_type_links_type_code",
            "reason_code_type_links",
            ["type_code"],
            unique=False,
            schema=SCHEMA,
        )

    _seed_reason_code_types(bind)
    _seed_default_reason_code_links(bind)
    _backfill_custom_reason_code_links(bind)


def downgrade() -> None:
    if _table_exists("reason_code_type_links", SCHEMA):
        if _index_exists("reason_code_type_links", "ix_reason_code_type_links_type_code", SCHEMA):
            op.drop_index("ix_reason_code_type_links_type_code", table_name="reason_code_type_links", schema=SCHEMA)
        op.drop_table("reason_code_type_links", schema=SCHEMA)

    if _table_exists("reason_code_types", SCHEMA):
        op.drop_table("reason_code_types", schema=SCHEMA)
