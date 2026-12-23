"""remove the committed allocation status

Revision ID: 20260822_140001
Revises: 20260822_130001
Create Date: 2026-08-22 14:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_140001"
down_revision = "20260822_130001"
branch_labels = None
depends_on = None


SCHEMA = "wms"
TABLE = "allocations"
ACTIVE_PREDICATE = "status = 'ALLOCATED'"
LEGACY_ACTIVE_PREDICATE = "status IN ('ALLOCATED', 'COMMITTED')"
INDEXES = (
    ("ix_wms_allocations_active_inventory_id", ["inventory_id"]),
    ("ix_wms_allocations_active_orderline_id", ["orderline_id"]),
)
LEGACY_CONTAINER_MOVE_POLICY = "disallow_if_container_contains_allocated_or_committed_stock"
CONTAINER_MOVE_POLICY = "disallow_if_container_contains_allocated_stock"
CONTAINER_MOVE_POLICY_DESCRIPTION = (
    "Move-block policy for allocated stock in the scanned container hierarchy. "
    "Allowed values: allow_all_stock_moves, "
    "disallow_if_container_contains_allocated_stock."
)


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(schema: str, table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=schema)


def _index_exists(index_name: str) -> bool:
    if not _table_exists(SCHEMA, TABLE):
        return False
    return any(
        index["name"] == index_name
        for index in _inspector().get_indexes(TABLE, schema=SCHEMA)
    )


def _replace_active_indexes(predicate: str) -> None:
    if not _table_exists(SCHEMA, TABLE):
        return

    for index_name, columns in INDEXES:
        if _index_exists(index_name):
            op.drop_index(index_name, table_name=TABLE, schema=SCHEMA)
        op.create_index(
            index_name,
            TABLE,
            columns,
            unique=False,
            schema=SCHEMA,
            postgresql_where=sa.text(predicate),
        )


def _replace_stored_container_move_policy() -> None:
    for schema, table_name in (
        ("engine", "handset_processes"),
        ("engine", "handset_process_installs"),
    ):
        if not _table_exists(schema, table_name):
            continue
        op.execute(
            sa.text(
                f"""
                UPDATE {schema}.{table_name}
                SET settings = jsonb_set(
                    settings::jsonb,
                    '{{prevent_move_if_allocated}}',
                    COALESCE(settings::jsonb -> 'prevent_move_if_allocated', '{{}}'::jsonb)
                    || jsonb_build_object(
                        'default', CASE
                            WHEN settings #>> '{{prevent_move_if_allocated,default}}' = :legacy_policy
                            THEN :current_policy
                            ELSE COALESCE(
                                settings #>> '{{prevent_move_if_allocated,default}}',
                                :current_policy
                            )
                        END,
                        'value', CASE
                            WHEN settings #>> '{{prevent_move_if_allocated,value}}' = :legacy_policy
                            THEN :current_policy
                            ELSE COALESCE(
                                settings #>> '{{prevent_move_if_allocated,value}}',
                                :current_policy
                            )
                        END,
                        'options', jsonb_build_array(
                            'allow_all_stock_moves',
                            :current_policy
                        ),
                        'description', :description
                    ),
                    true
                )::json
                WHERE settings::jsonb ? 'prevent_move_if_allocated'
                """
            ).bindparams(
                legacy_policy=LEGACY_CONTAINER_MOVE_POLICY,
                current_policy=CONTAINER_MOVE_POLICY,
                description=CONTAINER_MOVE_POLICY_DESCRIPTION,
            )
        )


def upgrade() -> None:
    if _table_exists(SCHEMA, TABLE):
        op.execute(
            sa.text(
                "UPDATE wms.allocations SET status = 'ALLOCATED' WHERE status = 'COMMITTED'"
            )
        )
        _replace_active_indexes(ACTIVE_PREDICATE)
    _replace_stored_container_move_policy()


def downgrade() -> None:
    # Allocation rows are deliberately left as ALLOCATED: there is no reliable
    # way to infer which reservations would previously have been COMMITTED.
    _replace_active_indexes(LEGACY_ACTIVE_PREDICATE)
