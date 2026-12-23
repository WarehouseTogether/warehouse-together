"""inventory audit context refactor with reason code catalog

Revision ID: 20260405_120001
Revises: 20260404_211001
Create Date: 2026-04-05 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "20260405_120001"
down_revision: Union[str, Sequence[str], None] = "20260404_211001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


WMS_SCHEMA = "wms"
ENGINE_SCHEMA = "engine"
LEGACY_TRIGGER_NAMES = (
    "inventory_insert_trigger",
    "inventory_update_trigger",
    "inventory_delete_trigger",
)

CANONICAL_TRIGGER_SPECS = (
    {
        "trigger_name": "inventory_txlog_insert",
        "function_name": "inventory_insert_log",
        "drop_signature": "(jsonb, bigint, text, text)",
        "event": "INSERT",
        "description": "Canonical inventory insert audit trigger",
        "parameters": "to_jsonb(NEW), txid_current(), session_user, current_setting('application_name', true)",
        "sql": """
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
    },
    {
        "trigger_name": "inventory_txlog_update",
        "function_name": "inventory_update_log",
        "drop_signature": "(jsonb, jsonb, bigint, text, text)",
        "event": "UPDATE",
        "description": "Canonical inventory update audit trigger",
        "parameters": "to_jsonb(OLD), to_jsonb(NEW), txid_current(), session_user, current_setting('application_name', true)",
        "sql": """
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
    },
    {
        "trigger_name": "inventory_txlog_delete",
        "function_name": "inventory_delete_log",
        "drop_signature": "(jsonb, bigint, text, text)",
        "event": "DELETE",
        "description": "Canonical inventory delete audit trigger",
        "parameters": "to_jsonb(OLD), txid_current(), session_user, current_setting('application_name', true)",
        "sql": """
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
    },
)


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name, schema=schema)}


def _build_trigger_sql(
    *,
    trigger_name: str,
    table_name: str,
    event: str,
    function_name: str,
    function_parameters: str,
) -> list[str]:
    wrapper_name = f"{trigger_name}_fn"
    function_sql = "\n".join(
        [
            f"CREATE OR REPLACE FUNCTION {wrapper_name}() RETURNS trigger AS $$",
            "BEGIN",
            f"    PERFORM {function_name}({function_parameters});",
            "    IF TG_OP = 'DELETE' THEN",
            "        RETURN OLD;",
            "    END IF;",
            "    RETURN NEW;",
            "END;",
            "$$ LANGUAGE plpgsql;",
        ]
    )
    drop_trigger_sql = f"DROP TRIGGER IF EXISTS {trigger_name} ON {table_name};"
    create_trigger_sql = (
        f"CREATE TRIGGER {trigger_name} AFTER {event} "
        f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION {wrapper_name}();"
    )
    return [function_sql, drop_trigger_sql, create_trigger_sql]


def _drop_canonical_inventory_trigger_artifacts(bind) -> None:
    for spec in CANONICAL_TRIGGER_SPECS:
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {spec['trigger_name']} ON wms.inventory;"))
        bind.execute(sa.text(f"DROP FUNCTION IF EXISTS {spec['trigger_name']}_fn();"))
        bind.execute(
            sa.text(
                f"DROP FUNCTION IF EXISTS {spec['function_name']}{spec['drop_signature']};"
            )
        )


def _disable_legacy_inventory_audit_triggers(bind, inspector) -> None:
    for trigger_name in LEGACY_TRIGGER_NAMES:
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {trigger_name} ON wms.inventory;"))
        bind.execute(sa.text(f"DROP FUNCTION IF EXISTS wms.{trigger_name}_fn();"))

    if inspector.has_table("automation_triggers", schema=ENGINE_SCHEMA):
        bind.execute(
            sa.text(
                """
                UPDATE engine.automation_triggers
                SET enabled = FALSE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE trigger_name = ANY(:trigger_names)
                """
            ).bindparams(sa.bindparam("trigger_names", type_=postgresql.ARRAY(sa.String()))),
            {"trigger_names": list(LEGACY_TRIGGER_NAMES)},
        )


def _create_reason_codes_table() -> None:
    op.create_table(
        "reason_codes",
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("code"),
        schema=WMS_SCHEMA,
    )


def _create_inventory_transaction_log_table() -> None:
    op.create_table(
        "inventory_transaction_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("transaction_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=10), nullable=False),
        sa.Column("inventory_id", sa.BigInteger(), nullable=False),
        sa.Column("change_type", sa.String(length=50), nullable=True),
        sa.Column("reason_code", sa.String(length=100), nullable=True),
        sa.Column("changed_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("changed_by_username", sa.String(length=255), nullable=True),
        sa.Column("change_source", sa.String(length=100), nullable=True),
        sa.Column("db_username", sa.String(length=255), nullable=True),
        sa.Column("application_name", sa.String(length=255), nullable=True),
        sa.Column("request_id", sa.String(length=255), nullable=True),
        sa.Column("from_product_id", sa.Text(), nullable=True),
        sa.Column("to_product_id", sa.Text(), nullable=True),
        sa.Column("from_location_id", sa.String(), nullable=True),
        sa.Column("to_location_id", sa.String(), nullable=True),
        sa.Column("from_container_id", sa.String(), nullable=True),
        sa.Column("to_container_id", sa.String(), nullable=True),
        sa.Column("from_receipt_id", sa.Text(), nullable=True),
        sa.Column("to_receipt_id", sa.Text(), nullable=True),
        sa.Column("from_quantity", sa.BigInteger(), nullable=True),
        sa.Column("to_quantity", sa.BigInteger(), nullable=True),
        sa.Column(
            "quantity_change",
            sa.BigInteger(),
            sa.Computed("COALESCE(to_quantity, 0) - COALESCE(from_quantity, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("old_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "event_type IN ('INSERT', 'UPDATE', 'DELETE')",
            name="ck_inventory_transaction_log_event_type",
        ),
        sa.ForeignKeyConstraint(
            ["reason_code"],
            [f"{WMS_SCHEMA}.reason_codes.code"],
            name="fk_inventory_transaction_log_reason_code",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_transaction_id",
        "inventory_transaction_log",
        ["transaction_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_inventory_id",
        "inventory_transaction_log",
        ["inventory_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_changed_at",
        "inventory_transaction_log",
        ["changed_at"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_changed_by_user_id",
        "inventory_transaction_log",
        ["changed_by_user_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_request_id",
        "inventory_transaction_log",
        ["request_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )


def _seed_reason_codes(bind) -> None:
    bind.execute(
        sa.text(
            """
            INSERT INTO wms.reason_codes (code, description, active)
            VALUES
              ('DAMAGE', 'Damaged inventory adjustment', TRUE),
              ('SHORT_PICK', 'Short pick exception', TRUE)
            """
        )
    )


def _create_audit_context_function(bind) -> None:
    bind.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION wms.get_audit_context(setting_name text)
            RETURNS jsonb
            LANGUAGE plpgsql
            STABLE
            AS $$
            DECLARE
              raw text;
            BEGIN
              raw := current_setting(setting_name, true);
              IF raw IS NULL OR btrim(raw) = '' THEN
                RETURN '{}'::jsonb;
              END IF;
              RETURN raw::jsonb;
            EXCEPTION
              WHEN others THEN
                RETURN '{}'::jsonb;
            END;
            $$;
            """
        )
    )


def _replace_canonical_inventory_automation_rows(bind, inspector) -> None:
    if not inspector.has_table("automation_triggers", schema=ENGINE_SCHEMA):
        return
    if not inspector.has_table("automation_functions", schema=ENGINE_SCHEMA):
        return

    canonical_trigger_names = tuple(spec["trigger_name"] for spec in CANONICAL_TRIGGER_SPECS)
    canonical_function_names = tuple(spec["function_name"] for spec in CANONICAL_TRIGGER_SPECS)

    bind.execute(
        sa.text(
            """
            DELETE FROM engine.automation_functions
            WHERE function_name = ANY(:function_names)
            """
        ).bindparams(sa.bindparam("function_names", type_=postgresql.ARRAY(sa.String())))
        ,
        {"function_names": list(canonical_function_names)},
    )
    bind.execute(
        sa.text(
            """
            DELETE FROM engine.automation_triggers
            WHERE trigger_name = ANY(:trigger_names)
            """
        ).bindparams(sa.bindparam("trigger_names", type_=postgresql.ARRAY(sa.String())))
        ,
        {"trigger_names": list(canonical_trigger_names)},
    )

    for display_weight, spec in enumerate(CANONICAL_TRIGGER_SPECS, start=100):
        trigger_id = bind.execute(
            sa.text(
                """
                INSERT INTO engine.automation_triggers (
                  "table",
                  trigger_function_parameters,
                  name,
                  description,
                  display_weight,
                  trigger_name,
                  table_name,
                  timing,
                  events,
                  enabled,
                  updated_at
                )
                VALUES (
                  :table_name,
                  :function_parameters,
                  :name,
                  :description,
                  :display_weight,
                  :trigger_name,
                  :table_name,
                  'AFTER',
                  :event,
                  TRUE,
                  CURRENT_TIMESTAMP
                )
                RETURNING id
                """
            ),
            {
                "table_name": "wms.inventory",
                "function_parameters": spec["parameters"],
                "name": spec["trigger_name"],
                "description": spec["description"],
                "display_weight": str(display_weight),
                "trigger_name": spec["trigger_name"],
                "event": spec["event"],
            },
        ).scalar()

        bind.execute(
            sa.text(
                """
                INSERT INTO engine.automation_functions (
                  name,
                  function_name,
                  description,
                  trigger_id,
                  sql,
                  active,
                  library,
                  display_sequence
                )
                VALUES (
                  :name,
                  :function_name,
                  :description,
                  :trigger_id,
                  :sql,
                  TRUE,
                  FALSE,
                  0
                )
                """
            ),
            {
                "name": spec["function_name"],
                "function_name": spec["function_name"],
                "description": spec["description"],
                "trigger_id": trigger_id,
                "sql": spec["sql"],
            },
        )

        bind.execute(sa.text(spec["sql"]))
        for stmt in _build_trigger_sql(
            trigger_name=spec["trigger_name"],
            table_name="wms.inventory",
            event=spec["event"],
            function_name=f"public.{spec['function_name']}",
            function_parameters=spec["parameters"],
        ):
            bind.execute(sa.text(stmt))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    _drop_canonical_inventory_trigger_artifacts(bind)
    _disable_legacy_inventory_audit_triggers(bind, inspector)

    if inspector.has_table("inventory_transaction_log", schema=WMS_SCHEMA):
        op.drop_table("inventory_transaction_log", schema=WMS_SCHEMA)
        inspector = sa.inspect(bind)

    if inspector.has_table("reason_codes", schema=WMS_SCHEMA):
        op.drop_table("reason_codes", schema=WMS_SCHEMA)
        inspector = sa.inspect(bind)

    _create_reason_codes_table()
    _seed_reason_codes(bind)
    _create_audit_context_function(bind)
    _create_inventory_transaction_log_table()

    inspector = sa.inspect(bind)
    for column_name in (
        "last_change_source",
        "last_username",
        "last_reason_code",
        "last_change_type",
    ):
        if _has_column(inspector, "inventory", column_name, WMS_SCHEMA):
            op.drop_column("inventory", column_name, schema=WMS_SCHEMA)
            inspector = sa.inspect(bind)

    _replace_canonical_inventory_automation_rows(bind, inspector)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    _drop_canonical_inventory_trigger_artifacts(bind)

    if inspector.has_table("automation_functions", schema=ENGINE_SCHEMA):
        bind.execute(
            sa.text(
                """
                DELETE FROM engine.automation_functions
                WHERE function_name = ANY(:function_names)
                """
            ).bindparams(sa.bindparam("function_names", type_=postgresql.ARRAY(sa.String())))
            ,
            {"function_names": [spec["function_name"] for spec in CANONICAL_TRIGGER_SPECS]},
        )
    if inspector.has_table("automation_triggers", schema=ENGINE_SCHEMA):
        bind.execute(
            sa.text(
                """
                DELETE FROM engine.automation_triggers
                WHERE trigger_name = ANY(:trigger_names)
                """
            ).bindparams(sa.bindparam("trigger_names", type_=postgresql.ARRAY(sa.String())))
            ,
            {"trigger_names": [spec["trigger_name"] for spec in CANONICAL_TRIGGER_SPECS]},
        )

    if inspector.has_table("inventory_transaction_log", schema=WMS_SCHEMA):
        op.drop_table("inventory_transaction_log", schema=WMS_SCHEMA)
        inspector = sa.inspect(bind)

    if inspector.has_table("reason_codes", schema=WMS_SCHEMA):
        op.drop_table("reason_codes", schema=WMS_SCHEMA)
        inspector = sa.inspect(bind)

    for column_name, column in (
        ("last_change_type", sa.Column("last_change_type", sa.String(length=50), nullable=True)),
        ("last_reason_code", sa.Column("last_reason_code", sa.String(length=100), nullable=True)),
        ("last_username", sa.Column("last_username", sa.String(length=255), nullable=True)),
        ("last_change_source", sa.Column("last_change_source", sa.String(length=100), nullable=True)),
    ):
        if not _has_column(inspector, "inventory", column_name, WMS_SCHEMA):
            op.add_column("inventory", column, schema=WMS_SCHEMA)
            inspector = sa.inspect(bind)

    op.execute("DROP FUNCTION IF EXISTS wms.get_audit_context(text)")

    op.create_table(
        "inventory_transaction_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("transaction_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=10), nullable=False),
        sa.Column("inventory_id", sa.BigInteger(), nullable=False),
        sa.Column("change_type", sa.String(length=50), nullable=True),
        sa.Column("reason_code", sa.String(length=100), nullable=True),
        sa.Column("changed_by_username", sa.String(length=255), nullable=True),
        sa.Column("change_source", sa.String(length=100), nullable=True),
        sa.Column("db_username", sa.String(length=255), nullable=True),
        sa.Column("application_name", sa.String(length=255), nullable=True),
        sa.Column("from_product_id", sa.Text(), nullable=True),
        sa.Column("to_product_id", sa.Text(), nullable=True),
        sa.Column("from_location_id", sa.String(), nullable=True),
        sa.Column("to_location_id", sa.String(), nullable=True),
        sa.Column("from_container_id", sa.String(), nullable=True),
        sa.Column("to_container_id", sa.String(), nullable=True),
        sa.Column("from_receipt_id", sa.Text(), nullable=True),
        sa.Column("to_receipt_id", sa.Text(), nullable=True),
        sa.Column("from_quantity", sa.BigInteger(), nullable=True),
        sa.Column("to_quantity", sa.BigInteger(), nullable=True),
        sa.Column(
            "quantity_change",
            sa.BigInteger(),
            sa.Computed("COALESCE(to_quantity, 0) - COALESCE(from_quantity, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("old_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "event_type IN ('INSERT', 'UPDATE', 'DELETE')",
            name="ck_inventory_transaction_log_event_type",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_transaction_id",
        "inventory_transaction_log",
        ["transaction_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_inventory_id",
        "inventory_transaction_log",
        ["inventory_id"],
        unique=False,
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_inventory_transaction_log_changed_at",
        "inventory_transaction_log",
        ["changed_at"],
        unique=False,
        schema=WMS_SCHEMA,
    )
