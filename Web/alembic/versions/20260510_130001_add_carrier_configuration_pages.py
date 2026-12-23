"""add carrier configuration pages

Revision ID: 20260510_130001
Revises: 20260510_120001
Create Date: 2026-05-10 13:00:01.000000

"""

import json

from alembic import op
import sqlalchemy as sa


revision = "20260510_130001"
down_revision = "20260510_120001"
branch_labels = None
depends_on = None

ENGINE_SCHEMA = "engine"
CONFIG_FOLDER = "Configuration"


PAGE_NAMES = [
    "carriers",
    "add_carrier",
    "edit_carrier",
    "carrier_accounts",
    "add_carrier_account",
    "edit_carrier_account",
    "carrier_services",
    "add_carrier_service",
    "edit_carrier_service",
]


def _folder_id() -> int:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_folders (name, weight, icon)
            VALUES (:name, 31, :icon)
            ON CONFLICT (name) DO UPDATE
            SET icon = EXCLUDED.icon
            RETURNING id
            """
        ),
        {"name": CONFIG_FOLDER, "icon": "settings"},
    ).first()
    return int(row.id)


def _upsert_page(folder_id: int, *, name: str, alias: str, page_type: str, config: dict, visible: bool, weight: int) -> None:
    bind = op.get_bind()
    page = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.pages (name, alias, weight, folder_id, active, type, visible_on_menu)
            VALUES (:name, :alias, :weight, :folder_id, true, :page_type, :visible)
            ON CONFLICT (name) DO UPDATE
            SET alias = EXCLUDED.alias,
                weight = EXCLUDED.weight,
                folder_id = EXCLUDED.folder_id,
                active = true,
                type = EXCLUDED.type,
                visible_on_menu = EXCLUDED.visible_on_menu
            RETURNING id
            """
        ),
        {
            "name": name,
            "alias": alias,
            "weight": weight,
            "folder_id": folder_id,
            "page_type": page_type,
            "visible": visible,
        },
    ).first()
    page_id = int(page.id)

    bind.execute(
        sa.text(
            f"""
            UPDATE {ENGINE_SCHEMA}.page_versions
            SET live_version = false
            WHERE page_id = :page_id
              AND live_version = true
            """
        ),
        {"page_id": page_id},
    )
    bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_versions (page_id, version, data, live_version)
            VALUES (:page_id, :version, CAST(:data AS json), true)
            """
        ),
        {
            "page_id": page_id,
            "version": "Add carrier configuration pages",
            "data": json.dumps(config),
        },
    )


def _column(title: str, column_type: str = "text", sort_order: int = 1, visible: bool = True) -> dict:
    return {
        "title": title,
        "link": "",
        "visible": visible,
        "type": column_type,
        "sort_order": sort_order,
    }


def _modal_link(page: str, parameters=None) -> dict:
    link = {"link_page": page, "open_mode": "modal"}
    if parameters:
        link["parameters"] = parameters
    return link


def _row_param(column: str) -> dict:
    return {"type": "table_column", "value": column}


def _button(title: str, icon: str, sort_order: int, **extra) -> dict:
    payload = {
        "display_mode": extra.pop("display_mode", "ROW_SELECTED"),
        "title": title,
        "icon": icon,
        "sort_order": sort_order,
    }
    payload.update(extra)
    return payload


def _submit(label: str, sql: str) -> dict:
    return {
        "type": "button",
        "name": "btn_save",
        "id": "btn_save",
        "button_label": label,
        "variant": "primary",
        "action_sql": sql,
        "on_success_modal_refresh": True,
    }


def _text(name: str, label: str, *, required: bool = False, read_only: bool = False, placeholder=None) -> dict:
    field = {"type": "text", "name": name, "label": label}
    if required:
        field["required"] = True
    if read_only:
        field["readOnly"] = True
    if placeholder:
        field["placeholder"] = placeholder
    return field


def _textarea(name: str, label: str, placeholder: str = "{}") -> dict:
    return {"type": "textarea", "name": name, "label": label, "placeholder": placeholder}


def _checkbox(name: str = "chk_active", label: str = "Active", default=None) -> dict:
    field = {"type": "checkbox", "name": name, "label": label}
    if default is not None:
        field["default"] = default
    return field


def _model_select(
    name: str,
    label: str,
    model_name: str,
    display_attr: str,
    value_attr: str,
    *,
    required: bool = True,
    order_by=None,
) -> dict:
    return {
        "type": "model_select",
        "name": name,
        "label": label,
        "model_name": model_name,
        "attribute": display_attr,
        "model_select_value_attr": value_attr,
        "model_select_order_by": order_by or display_attr,
        "model_select_order": "asc",
        "model_select_limit": 1000,
        "required": required,
    }


def _carriers_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Carriers"},
        "parameters": {},
        "elements": {
            "table": {
                "sql": "SELECT code, name, adapter_key, active FROM wms.carriers ORDER BY name, code",
                "columns": {
                    "code": _column("Carrier Code", sort_order=1),
                    "name": _column("Carrier", sort_order=2),
                    "adapter_key": _column("Adapter Key", sort_order=3),
                    "active": _column("Active", "bool", 4),
                },
                "buttons": {
                    "btn_add_carrier": _button(
                        "Add Carrier",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        color="primary",
                        link=_modal_link("add_carrier"),
                    ),
                    "btn_edit_carrier": _button(
                        "Edit",
                        "mdi-pencil",
                        2,
                        link=_modal_link("edit_carrier", {"code": _row_param("code")}),
                    ),
                    "btn_delete_carrier": _button(
                        "Delete",
                        "mdi-delete",
                        3,
                        color="error",
                        confirm="Delete this carrier? This is only allowed when no carrier accounts use it.",
                        action_type="sql",
                        action_sql=(
                            "DO $$ BEGIN "
                            "IF EXISTS (SELECT 1 FROM wms.carrier_accounts WHERE carrier_code = :code) THEN "
                            "RAISE EXCEPTION 'Carrier % is used by carrier accounts and cannot be deleted.', :code; "
                            "END IF; "
                            "DELETE FROM wms.carriers WHERE code = :code; "
                            "END $$"
                        ),
                    ),
                },
            }
        },
    }


def _add_carrier_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Carrier"},
        "parameters": {},
        "load_sql": "",
        "form_structure": [
            _text("txt_code", "Carrier Code", required=True, placeholder="DHL"),
            _text("txt_name", "Carrier Name", required=True, placeholder="DHL"),
            _text("txt_adapter_key", "Adapter Key", required=True, placeholder="dhl"),
            _checkbox(default=True),
            _submit(
                "Add Carrier",
                (
                    "DO $$ BEGIN "
                    "IF EXISTS (SELECT 1 FROM wms.carriers WHERE code = upper(:txt_code)) THEN "
                    "RAISE EXCEPTION 'Carrier % already exists.', upper(:txt_code); "
                    "END IF; "
                    "INSERT INTO wms.carriers (code, name, adapter_key, active) "
                    "VALUES (upper(:txt_code), :txt_name, lower(:txt_adapter_key), :chk_active); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_carrier_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Carrier"},
        "parameters": {"code": {"type": "string", "required": True}},
        "load_sql": (
            "SELECT code AS txt_code, name AS txt_name, adapter_key AS txt_adapter_key, active AS chk_active "
            "FROM wms.carriers WHERE code = :code"
        ),
        "form_structure": [
            _text("txt_code", "Carrier Code", read_only=True),
            _text("txt_name", "Carrier Name", required=True),
            _text("txt_adapter_key", "Adapter Key", required=True),
            _checkbox(),
            _submit(
                "Save Changes",
                (
                    "UPDATE wms.carriers "
                    "SET name = :txt_name, adapter_key = lower(:txt_adapter_key), active = :chk_active "
                    "WHERE code = :txt_code"
                ),
            ),
        ],
    }


def _carrier_accounts_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Carrier Accounts"},
        "parameters": {},
        "elements": {
            "table": {
                "sql": (
                    "SELECT ca.id, ca.client_id, cl.name AS client_name, ca.carrier_code, c.name AS carrier_name, "
                    "ca.name AS account_name, ca.active, ca.config::text AS config "
                    "FROM wms.carrier_accounts ca "
                    "JOIN wms.clients cl ON cl.id = ca.client_id "
                    "JOIN wms.carriers c ON c.code = ca.carrier_code "
                    "ORDER BY cl.name, c.name, ca.name"
                ),
                "columns": {
                    "id": _column("ID", "number", 1, visible=False),
                    "client_id": _column("Client ID", sort_order=2, visible=False),
                    "client_name": _column("Client", sort_order=3),
                    "carrier_code": _column("Carrier Code", sort_order=4, visible=False),
                    "carrier_name": _column("Carrier", sort_order=5),
                    "account_name": _column("Account", sort_order=6),
                    "active": _column("Active", "bool", 7),
                    "config": _column("Config", sort_order=8, visible=False),
                },
                "buttons": {
                    "btn_add_account": _button(
                        "Add Account",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        color="primary",
                        link=_modal_link("add_carrier_account"),
                    ),
                    "btn_edit_account": _button(
                        "Edit",
                        "mdi-pencil",
                        2,
                        link=_modal_link("edit_carrier_account", {"account_id": _row_param("id")}),
                    ),
                    "btn_services": _button(
                        "Services",
                        "mdi-truck-delivery",
                        3,
                        link={
                            "link_page": "carrier_services",
                            "open_mode": "direct",
                            "parameters": {"carrier_account_id": _row_param("id")},
                        },
                    ),
                    "btn_delete_account": _button(
                        "Delete",
                        "mdi-delete",
                        4,
                        color="error",
                        confirm="Delete this carrier account? This is only allowed when it has no services.",
                        action_type="sql",
                        action_sql=(
                            "DO $$ BEGIN "
                            "IF EXISTS (SELECT 1 FROM wms.carrier_services WHERE carrier_account_id = :id) THEN "
                            "RAISE EXCEPTION 'Carrier account % has services and cannot be deleted.', :id; "
                            "END IF; "
                            "DELETE FROM wms.carrier_accounts WHERE id = :id; "
                            "END $$"
                        ),
                    ),
                },
            }
        },
    }


def _add_carrier_account_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Carrier Account"},
        "parameters": {},
        "load_sql": "SELECT '{}'::text AS txt_config",
        "form_structure": [
            _model_select("client_id", "Client", "Clients", "name", "id"),
            _model_select("carrier_code", "Carrier", "Carriers", "name", "code"),
            _text("txt_name", "Account Name", required=True, placeholder="DHL Main Account"),
            _textarea("txt_config", "Config JSON"),
            _checkbox(default=True),
            _submit(
                "Add Account",
                (
                    "DO $$ DECLARE parsed_config jsonb; BEGIN "
                    "parsed_config := COALESCE(NULLIF(:txt_config, ''), '{}')::jsonb; "
                    "IF EXISTS (SELECT 1 FROM wms.carrier_accounts WHERE client_id = :client_id AND name = :txt_name) THEN "
                    "RAISE EXCEPTION 'Carrier account % already exists for client %.', :txt_name, :client_id; "
                    "END IF; "
                    "INSERT INTO wms.carrier_accounts (client_id, carrier_code, name, config, active) "
                    "VALUES (:client_id, :carrier_code, :txt_name, parsed_config, :chk_active); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_carrier_account_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Carrier Account"},
        "parameters": {"account_id": {"type": "integer", "required": True}},
        "load_sql": (
            "SELECT id AS account_id, client_id, carrier_code, name AS txt_name, "
            "COALESCE(config::text, '{}') AS txt_config, active AS chk_active "
            "FROM wms.carrier_accounts WHERE id = :account_id"
        ),
        "form_structure": [
            _text("account_id", "Account ID", read_only=True),
            _model_select("client_id", "Client", "Clients", "name", "id"),
            _model_select("carrier_code", "Carrier", "Carriers", "name", "code"),
            _text("txt_name", "Account Name", required=True),
            _textarea("txt_config", "Config JSON"),
            _checkbox(),
            _submit(
                "Save Changes",
                (
                    "DO $$ DECLARE parsed_config jsonb; BEGIN "
                    "parsed_config := COALESCE(NULLIF(:txt_config, ''), '{}')::jsonb; "
                    "IF EXISTS ("
                    "  SELECT 1 FROM wms.carrier_services "
                    "  WHERE carrier_account_id = :account_id AND client_id <> :client_id"
                    ") THEN "
                    "RAISE EXCEPTION 'Cannot move account % to a different client while it has services.', :account_id; "
                    "END IF; "
                    "IF EXISTS ("
                    "  SELECT 1 FROM wms.carrier_accounts "
                    "  WHERE client_id = :client_id AND name = :txt_name AND id <> :account_id"
                    ") THEN "
                    "RAISE EXCEPTION 'Carrier account % already exists for client %.', :txt_name, :client_id; "
                    "END IF; "
                    "UPDATE wms.carrier_accounts "
                    "SET client_id = :client_id, carrier_code = :carrier_code, name = :txt_name, "
                    "    config = parsed_config, active = :chk_active "
                    "WHERE id = :account_id; "
                    "END $$"
                ),
            ),
        ],
    }


def _carrier_services_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Carrier Services"},
        "parameters": {"carrier_account_id": {"type": "integer", "required": False, "default": None}},
        "elements": {
            "table": {
                "sql": (
                    "SELECT cs.id, cs.client_id, cl.name AS client_name, cs.carrier_account_id, "
                    "ca.name AS carrier_account_name, ca.carrier_code, c.name AS carrier_name, "
                    "cs.code, cs.name, cs.carrier_service_code, cs.active, cs.config::text AS config "
                    "FROM wms.carrier_services cs "
                    "JOIN wms.clients cl ON cl.id = cs.client_id "
                    "JOIN wms.carrier_accounts ca ON ca.id = cs.carrier_account_id "
                    "JOIN wms.carriers c ON c.code = ca.carrier_code "
                    "WHERE (:carrier_account_id IS NULL OR cs.carrier_account_id = :carrier_account_id) "
                    "ORDER BY cl.name, ca.name, cs.name"
                ),
                "columns": {
                    "id": _column("ID", "number", 1, visible=False),
                    "client_id": _column("Client ID", sort_order=2, visible=False),
                    "client_name": _column("Client", sort_order=3),
                    "carrier_account_id": _column("Account ID", "number", 4, visible=False),
                    "carrier_account_name": _column("Account", sort_order=5),
                    "carrier_code": _column("Carrier Code", sort_order=6, visible=False),
                    "carrier_name": _column("Carrier", sort_order=7),
                    "code": _column("Service Code", sort_order=8),
                    "name": _column("Service", sort_order=9),
                    "carrier_service_code": _column("Carrier Service Code", sort_order=10),
                    "active": _column("Active", "bool", 11),
                    "config": _column("Config", sort_order=12, visible=False),
                },
                "buttons": {
                    "btn_add_service": _button(
                        "Add Service",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        color="primary",
                        link=_modal_link("add_carrier_service"),
                    ),
                    "btn_edit_service": _button(
                        "Edit",
                        "mdi-pencil",
                        2,
                        link=_modal_link("edit_carrier_service", {"service_id": _row_param("id")}),
                    ),
                    "btn_delete_service": _button(
                        "Delete",
                        "mdi-delete",
                        3,
                        color="error",
                        confirm="Delete this carrier service? This is only allowed when no orders use it.",
                        action_type="sql",
                        action_sql=(
                            "DO $$ BEGIN "
                            "IF EXISTS (SELECT 1 FROM wms.orders WHERE carrier_service_id = :id) THEN "
                            "RAISE EXCEPTION 'Carrier service % is used by orders and cannot be deleted.', :id; "
                            "END IF; "
                            "DELETE FROM wms.carrier_services WHERE id = :id; "
                            "END $$"
                        ),
                    ),
                },
            }
        },
    }


def _add_carrier_service_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Carrier Service"},
        "parameters": {},
        "load_sql": "SELECT '{}'::text AS txt_config",
        "form_structure": [
            _model_select("carrier_account_id", "Carrier Account", "CarrierAccounts", "name", "id"),
            _text("txt_code", "Service Code", required=True, placeholder="DHL_NEXT_DAY"),
            _text("txt_name", "Service Name", required=True, placeholder="Next Day"),
            _text("txt_carrier_service_code", "Carrier Service Code", placeholder="Provider-specific code"),
            _textarea("txt_config", "Config JSON"),
            _checkbox(default=True),
            _submit(
                "Add Service",
                (
                    "DO $$ DECLARE account_client_id text; parsed_config jsonb; BEGIN "
                    "SELECT client_id INTO account_client_id FROM wms.carrier_accounts WHERE id = :carrier_account_id; "
                    "IF account_client_id IS NULL THEN "
                    "RAISE EXCEPTION 'Carrier account % was not found.', :carrier_account_id; "
                    "END IF; "
                    "parsed_config := COALESCE(NULLIF(:txt_config, ''), '{}')::jsonb; "
                    "IF EXISTS (SELECT 1 FROM wms.carrier_services WHERE client_id = account_client_id AND code = upper(:txt_code)) THEN "
                    "RAISE EXCEPTION 'Carrier service % already exists for client %.', upper(:txt_code), account_client_id; "
                    "END IF; "
                    "INSERT INTO wms.carrier_services "
                    "(client_id, carrier_account_id, code, name, carrier_service_code, config, active) "
                    "VALUES (account_client_id, :carrier_account_id, upper(:txt_code), :txt_name, "
                    "NULLIF(:txt_carrier_service_code, ''), parsed_config, :chk_active); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_carrier_service_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Carrier Service"},
        "parameters": {"service_id": {"type": "integer", "required": True}},
        "load_sql": (
            "SELECT id AS service_id, carrier_account_id, code AS txt_code, name AS txt_name, "
            "carrier_service_code AS txt_carrier_service_code, COALESCE(config::text, '{}') AS txt_config, "
            "active AS chk_active "
            "FROM wms.carrier_services WHERE id = :service_id"
        ),
        "form_structure": [
            _text("service_id", "Service ID", read_only=True),
            _model_select("carrier_account_id", "Carrier Account", "CarrierAccounts", "name", "id"),
            _text("txt_code", "Service Code", required=True),
            _text("txt_name", "Service Name", required=True),
            _text("txt_carrier_service_code", "Carrier Service Code"),
            _textarea("txt_config", "Config JSON"),
            _checkbox(),
            _submit(
                "Save Changes",
                (
                    "DO $$ DECLARE account_client_id text; parsed_config jsonb; BEGIN "
                    "SELECT client_id INTO account_client_id FROM wms.carrier_accounts WHERE id = :carrier_account_id; "
                    "IF account_client_id IS NULL THEN "
                    "RAISE EXCEPTION 'Carrier account % was not found.', :carrier_account_id; "
                    "END IF; "
                    "parsed_config := COALESCE(NULLIF(:txt_config, ''), '{}')::jsonb; "
                    "IF EXISTS ("
                    "  SELECT 1 FROM wms.carrier_services "
                    "  WHERE client_id = account_client_id AND code = upper(:txt_code) AND id <> :service_id"
                    ") THEN "
                    "RAISE EXCEPTION 'Carrier service % already exists for client %.', upper(:txt_code), account_client_id; "
                    "END IF; "
                    "UPDATE wms.carrier_services "
                    "SET client_id = account_client_id, carrier_account_id = :carrier_account_id, "
                    "    code = upper(:txt_code), name = :txt_name, "
                    "    carrier_service_code = NULLIF(:txt_carrier_service_code, ''), "
                    "    config = parsed_config, active = :chk_active "
                    "WHERE id = :service_id; "
                    "END $$"
                ),
            ),
        ],
    }


PAGES = [
    ("carriers", "Carriers", "Table", _carriers_config(), True, 40),
    ("add_carrier", "Add Carrier", "Form", _add_carrier_config(), False, 41),
    ("edit_carrier", "Edit Carrier", "Form", _edit_carrier_config(), False, 42),
    ("carrier_accounts", "Carrier Accounts", "Table", _carrier_accounts_config(), True, 43),
    ("add_carrier_account", "Add Carrier Account", "Form", _add_carrier_account_config(), False, 44),
    ("edit_carrier_account", "Edit Carrier Account", "Form", _edit_carrier_account_config(), False, 45),
    ("carrier_services", "Carrier Services", "Table", _carrier_services_config(), True, 46),
    ("add_carrier_service", "Add Carrier Service", "Form", _add_carrier_service_config(), False, 47),
    ("edit_carrier_service", "Edit Carrier Service", "Form", _edit_carrier_service_config(), False, 48),
]


def upgrade() -> None:
    folder_id = _folder_id()
    for name, alias, page_type, config, visible, weight in PAGES:
        _upsert_page(
            folder_id,
            name=name,
            alias=alias,
            page_type=page_type,
            config=config,
            visible=visible,
            weight=weight,
        )


def downgrade() -> None:
    bind = op.get_bind()
    page_ids = [
        row.id
        for row in bind.execute(
            sa.text(
                f"""
                SELECT id
                FROM {ENGINE_SCHEMA}.pages
                WHERE name = ANY(:page_names)
                """
            ),
            {"page_names": PAGE_NAMES},
        )
    ]
    if page_ids:
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {ENGINE_SCHEMA}.page_versions
                WHERE page_id = ANY(:page_ids)
                """
            ),
            {"page_ids": page_ids},
        )
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {ENGINE_SCHEMA}.pages
                WHERE id = ANY(:page_ids)
                """
            ),
            {"page_ids": page_ids},
        )
