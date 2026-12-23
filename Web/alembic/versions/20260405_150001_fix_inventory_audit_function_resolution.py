"""fix inventory audit function resolution

Revision ID: 20260405_150001
Revises: 20260405_120001
Create Date: 2026-04-05 15:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260405_150001"
down_revision: Union[str, Sequence[str], None] = "20260405_120001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LEGACY_TRIGGER_NAMES = (
    "inventory_insert_trigger",
    "inventory_update_trigger",
    "inventory_delete_trigger",
)


CANONICAL_FUNCTION_SQL = {
    "inventory_insert_log": """
CREATE OR REPLACE FUNCTION public.inventory_insert_log(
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
    to_product_id,
    to_location_id,
    to_container_id,
    to_receipt_id,
    to_quantity,
    new_row
  )
  VALUES (
    tx_id,
    'INSERT',
    (new_row->>'id')::bigint,
    action_ctx->>'change_type',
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
    new_row->>'product_id',
    new_row->>'location_id',
    new_row->>'container_id',
    new_row->>'receipt_id',
    CASE WHEN new_row ? 'quantity' THEN (new_row->>'quantity')::bigint ELSE NULL END,
    new_row
  );
END;
$$ LANGUAGE plpgsql;
""".strip(),
    "inventory_update_log": """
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
    action_ctx->>'change_type',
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
    "inventory_delete_log": """
CREATE OR REPLACE FUNCTION public.inventory_delete_log(
  old_row jsonb,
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
    from_location_id,
    from_container_id,
    from_receipt_id,
    from_quantity,
    old_row
  )
  VALUES (
    tx_id,
    'DELETE',
    (old_row->>'id')::bigint,
    action_ctx->>'change_type',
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
    old_row->>'location_id',
    old_row->>'container_id',
    old_row->>'receipt_id',
    CASE WHEN old_row ? 'quantity' THEN (old_row->>'quantity')::bigint ELSE NULL END,
    old_row
  );
END;
$$ LANGUAGE plpgsql;
""".strip(),
}


WRAPPER_SQL = {
    "inventory_txlog_insert": """
CREATE OR REPLACE FUNCTION public.inventory_txlog_insert_fn() RETURNS trigger AS $$
BEGIN
    PERFORM public.inventory_insert_log(
        to_jsonb(NEW),
        txid_current(),
        session_user,
        current_setting('application_name', true)
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""".strip(),
    "inventory_txlog_update": """
CREATE OR REPLACE FUNCTION public.inventory_txlog_update_fn() RETURNS trigger AS $$
BEGIN
    PERFORM public.inventory_update_log(
        to_jsonb(OLD),
        to_jsonb(NEW),
        txid_current(),
        session_user,
        current_setting('application_name', true)
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""".strip(),
    "inventory_txlog_delete": """
CREATE OR REPLACE FUNCTION public.inventory_txlog_delete_fn() RETURNS trigger AS $$
BEGIN
    PERFORM public.inventory_delete_log(
        to_jsonb(OLD),
        txid_current(),
        session_user,
        current_setting('application_name', true)
    );
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
""".strip(),
}


def _drop_legacy_inventory_triggers(bind) -> None:
    for trigger_name in LEGACY_TRIGGER_NAMES:
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {trigger_name} ON wms.inventory;"))
        bind.execute(sa.text(f"DROP FUNCTION IF EXISTS wms.{trigger_name}_fn();"))

    bind.execute(
        sa.text(
            """
            UPDATE engine.automation_triggers
            SET enabled = FALSE,
                updated_at = CURRENT_TIMESTAMP
            WHERE trigger_name = ANY(:trigger_names)
            """
        ).bindparams(sa.bindparam("trigger_names", type_=sa.ARRAY(sa.String()))),
        {"trigger_names": list(LEGACY_TRIGGER_NAMES)},
    )


def _drop_legacy_inventory_log_functions(bind) -> None:
    bind.execute(sa.text("DROP FUNCTION IF EXISTS wms.inventory_insert_log(jsonb, bigint, text, text);"))
    bind.execute(sa.text("DROP FUNCTION IF EXISTS wms.inventory_update_log(jsonb, jsonb, bigint, text, text);"))
    bind.execute(sa.text("DROP FUNCTION IF EXISTS wms.inventory_delete_log(jsonb, bigint, text, text);"))


def _apply_canonical_functions(bind) -> None:
    for function_name, sql in CANONICAL_FUNCTION_SQL.items():
        bind.execute(sa.text(sql))
        bind.execute(
            sa.text(
                """
                UPDATE engine.automation_functions
                SET sql = :sql
                WHERE function_name = :function_name
                """
            ),
            {"sql": sql, "function_name": function_name},
        )


def _apply_canonical_wrappers_and_triggers(bind) -> None:
    for trigger_name, sql in WRAPPER_SQL.items():
        bind.execute(sa.text(sql))

    bind.execute(sa.text("DROP TRIGGER IF EXISTS inventory_txlog_insert ON wms.inventory;"))
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER inventory_txlog_insert
            AFTER INSERT ON wms.inventory
            FOR EACH ROW EXECUTE FUNCTION public.inventory_txlog_insert_fn();
            """
        )
    )

    bind.execute(sa.text("DROP TRIGGER IF EXISTS inventory_txlog_update ON wms.inventory;"))
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER inventory_txlog_update
            AFTER UPDATE ON wms.inventory
            FOR EACH ROW EXECUTE FUNCTION public.inventory_txlog_update_fn();
            """
        )
    )

    bind.execute(sa.text("DROP TRIGGER IF EXISTS inventory_txlog_delete ON wms.inventory;"))
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER inventory_txlog_delete
            AFTER DELETE ON wms.inventory
            FOR EACH ROW EXECUTE FUNCTION public.inventory_txlog_delete_fn();
            """
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    _drop_legacy_inventory_triggers(bind)
    _apply_canonical_functions(bind)
    _drop_legacy_inventory_log_functions(bind)
    _apply_canonical_wrappers_and_triggers(bind)


def downgrade() -> None:
    bind = op.get_bind()
    _drop_legacy_inventory_log_functions(bind)
