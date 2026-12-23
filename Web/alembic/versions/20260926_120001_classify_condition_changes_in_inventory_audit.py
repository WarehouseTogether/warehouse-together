"""Classify inventory condition changes in the existing database audit function.

Replace the existing function in place; keep the same trigger and audit table.
No stock/history backfill is needed. PostgreSQL rolls back interrupted DDL.
"""

from alembic import op
import sqlalchemy as sa

revision = '20260926_120001'
down_revision = '20260925_120001'
branch_labels = None
depends_on = None


CONDITION_CHANGE_TYPE_SQL = """    CASE
      WHEN old_row->>'condition_code' IS DISTINCT FROM new_row->>'condition_code'
        THEN 'CONDITION_CHANGE'
      ELSE action_ctx->>'change_type'
    END,"""

CANONICAL_FUNCTION_SQL = {
    'inventory_update_log': """
CREATE OR REPLACE FUNCTION public.inventory_update_log(
  old_row jsonb,
  new_row jsonb,
  tx_id bigint,
  db_user text,
  app_name text
) RETURNS void AS $$
DECLARE
  actor_ctx jsonb := wms.get_audit_context('wms.audit_actor');
  action_ctx jsonb := wms.get_audit_context('wms.audit_action');
BEGIN
  INSERT INTO wms.inventory_transaction_log (
    transaction_id,
    event_type,
    inventory_id,
    change_type,
    reason_code,
    changed_by_user_id,
    changed_by_username,
    change_source,
    db_username,
    application_name,
    request_id,
    from_product_id,
    to_product_id,
    from_location_id,
    to_location_id,
    from_container_id,
    to_container_id,
    from_receipt_id,
    to_receipt_id,
    from_quantity,
    to_quantity,
    old_row,
    new_row
  )
  VALUES (
    tx_id,
    'UPDATE',
    COALESCE((new_row->>'id')::bigint, (old_row->>'id')::bigint),
    CASE
      WHEN old_row->>'condition_code' IS DISTINCT FROM new_row->>'condition_code'
        THEN 'CONDITION_CHANGE'
      ELSE action_ctx->>'change_type'
    END,
    CASE
      WHEN EXISTS (
        SELECT 1
        FROM wms.reason_codes rc
        WHERE rc.code = action_ctx->>'reason_code'
          AND rc.active IS TRUE
      ) THEN action_ctx->>'reason_code'
      ELSE NULL
    END,
    CASE
      WHEN actor_ctx ? 'user_id' THEN (actor_ctx->>'user_id')::bigint
      ELSE NULL
    END,
    actor_ctx->>'username',
    action_ctx->>'change_source',
    db_user,
    app_name,
    actor_ctx->>'request_id',
    old_row->>'product_id',
    new_row->>'product_id',
    old_row->>'location_id',
    new_row->>'location_id',
    old_row->>'container_id',
    new_row->>'container_id',
    old_row->>'receipt_id',
    new_row->>'receipt_id',
    CASE WHEN old_row ? 'quantity' THEN (old_row->>'quantity')::bigint ELSE NULL END,
    CASE WHEN new_row ? 'quantity' THEN (new_row->>'quantity')::bigint ELSE NULL END,
    old_row,
    new_row
  );
END;
$$ LANGUAGE plpgsql;
""".strip(),
}


def _apply(sql):
    op.execute(sql)
    # Keep the automation editor's saved definition in sync so reapplying it
    # cannot restore the old application-dependent classification.
    op.get_bind().execute(
        sa.text("UPDATE engine.automation_functions SET sql = :sql WHERE function_name = 'inventory_update_log'"),
        {'sql': sql},
    )


def upgrade():
    _apply(CANONICAL_FUNCTION_SQL['inventory_update_log'])


def downgrade():
    # Restore prior classification without deleting any recorded stock history.
    previous = CANONICAL_FUNCTION_SQL['inventory_update_log'].replace(
        CONDITION_CHANGE_TYPE_SQL,
        "    action_ctx->>'change_type',",
    )
    _apply(previous)
