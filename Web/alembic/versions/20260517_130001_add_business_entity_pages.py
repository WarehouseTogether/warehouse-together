"""add business entity configuration pages

Revision ID: 20260517_130001
Revises: 20260517_120001
Create Date: 2026-05-17 13:00:01.000000
"""

import json

from alembic import op
import sqlalchemy as sa


revision = "20260517_130001"
down_revision = "20260517_120001"
branch_labels = None
depends_on = None

ENGINE_SCHEMA = "engine"
CONFIG_FOLDER = "Configuration"
BUSINESS_ENTITIES_FOLDER = "Business Entities"

PAGE_NAMES = [
    "clients",
    "add_client",
    "edit_client",
    "owners",
    "add_owner",
    "edit_owner",
]


def _ensure_folder(name: str, *, weight: int, icon: str, parent_id=None) -> int:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_folders (name, weight, icon, parent_id)
            VALUES (:name, :weight, :icon, :parent_id)
            ON CONFLICT (name) DO UPDATE
            SET weight = EXCLUDED.weight,
                icon = EXCLUDED.icon,
                parent_id = EXCLUDED.parent_id
            RETURNING id
            """
        ),
        {"name": name, "weight": weight, "icon": icon, "parent_id": parent_id},
    ).first()
    return int(row.id)


def _folder_id() -> int:
    config_id = _ensure_folder(CONFIG_FOLDER, weight=23, icon="settings")
    return _ensure_folder(BUSINESS_ENTITIES_FOLDER, weight=99, icon="users", parent_id=config_id)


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
            "version": "Add business entity configuration pages",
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


def _row_param(column: str) -> dict:
    return {"type": "table_column", "value": column}


def _modal_link(page: str, parameters=None) -> dict:
    link = {"link_page": page, "open_mode": "modal"}
    if parameters:
        link["parameters"] = parameters
    return link


def _button(title: str, icon: str, sort_order: int, **extra) -> dict:
    payload = {
        "display_mode": extra.pop("display_mode", "ROW_SELECTED"),
        "title": title,
        "icon": icon,
        "sort_order": sort_order,
    }
    payload.update(extra)
    return payload


def _sql_action(sql: str, *, confirm: str = None, message: str = None) -> dict:
    action = {
        "type": "sql",
        "selection": "single",
        "sql": sql,
        "on_success": {"refresh": "table"},
    }
    if confirm:
        action["confirm"] = confirm
    if message:
        action["on_success"]["message"] = message
    return action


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
    read_only: bool = False,
    order_by=None,
) -> dict:
    field = {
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
    if read_only:
        field["readOnly"] = True
    return field


def _clients_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Clients"},
        "parameters": {},
        "elements": {
            "table": {
                "sql": "SELECT id, name, active FROM wms.clients ORDER BY name, id",
                "columns": {
                    "id": _column("Client ID", sort_order=1),
                    "name": _column("Client", sort_order=2),
                    "active": _column("Active", "bool", 3),
                },
                "buttons": {
                    "btn_add_client": _button(
                        "Add Client",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        link=_modal_link("add_client"),
                    ),
                    "btn_edit_client": _button(
                        "Edit",
                        "mdi-pencil",
                        2,
                        link=_modal_link("edit_client", {"client_id": _row_param("id")}),
                    ),
                    "btn_inactivate_client": _button(
                        "Make Inactive",
                        "mdi-close-circle",
                        3,
                        action=_sql_action(
                            "UPDATE wms.clients SET active = false WHERE id = :id",
                            confirm="Make this client inactive?",
                            message="Client marked inactive",
                        ),
                    ),
                    "btn_delete_client": _button(
                        "Delete",
                        "mdi-delete",
                        4,
                        colour="#dc2626",
                        action=_sql_action(
                            (
                                "DO $$ BEGIN "
                                "IF EXISTS (SELECT 1 FROM wms.owners WHERE client_id = :id) THEN "
                                "RAISE EXCEPTION 'Client % has owners and cannot be deleted. Make it inactive instead.', :id; "
                                "END IF; "
                                "DELETE FROM wms.clients WHERE id = :id; "
                                "END $$"
                            ),
                            confirm="Delete this client? This is only allowed when it is not used.",
                            message="Client deleted",
                        ),
                    ),
                },
            }
        },
    }


def _add_client_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Client"},
        "parameters": {},
        "load_sql": "",
        "form_structure": [
            _text("txt_client_id", "Client ID", required=True, placeholder="CLIENT-1"),
            _text("txt_name", "Client Name", required=True, placeholder="Client name"),
            _checkbox(default=True),
            _submit(
                "Add Client",
                (
                    "DO $$ BEGIN "
                    "IF EXISTS (SELECT 1 FROM wms.clients WHERE id = upper(:txt_client_id)) THEN "
                    "RAISE EXCEPTION 'Client % already exists.', upper(:txt_client_id); "
                    "END IF; "
                    "INSERT INTO wms.clients (id, name, active) "
                    "VALUES (upper(:txt_client_id), :txt_name, :chk_active); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_client_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Client"},
        "parameters": {"client_id": {"type": "string", "required": True}},
        "load_sql": (
            "SELECT id AS txt_client_id, name AS txt_name, active AS chk_active "
            "FROM wms.clients WHERE id = :client_id"
        ),
        "form_structure": [
            _text("txt_client_id", "Client ID", read_only=True),
            _text("txt_name", "Client Name", required=True),
            _checkbox(),
            _submit(
                "Save Changes",
                "UPDATE wms.clients SET name = :txt_name, active = :chk_active WHERE id = :txt_client_id",
            ),
        ],
    }


def _owners_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Owners"},
        "parameters": {},
        "elements": {
            "table": {
                "sql": (
                    "SELECT o.id, o.client_id, c.name AS client_name, o.name, o.active "
                    "FROM wms.owners o "
                    "JOIN wms.clients c ON c.id = o.client_id "
                    "ORDER BY c.name, o.name, o.id"
                ),
                "columns": {
                    "id": _column("Owner ID", sort_order=1),
                    "client_id": _column("Client ID", sort_order=2, visible=False),
                    "client_name": _column("Client", sort_order=3),
                    "name": _column("Owner", sort_order=4),
                    "active": _column("Active", "bool", 5),
                },
                "buttons": {
                    "btn_add_owner": _button(
                        "Add Owner",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        link=_modal_link("add_owner"),
                    ),
                    "btn_edit_owner": _button(
                        "Edit",
                        "mdi-pencil",
                        2,
                        link=_modal_link("edit_owner", {"owner_id": _row_param("id")}),
                    ),
                    "btn_inactivate_owner": _button(
                        "Make Inactive",
                        "mdi-close-circle",
                        3,
                        action=_sql_action(
                            "UPDATE wms.owners SET active = false WHERE id = :id",
                            confirm="Make this owner inactive?",
                            message="Owner marked inactive",
                        ),
                    ),
                    "btn_delete_owner": _button(
                        "Delete",
                        "mdi-delete",
                        4,
                        colour="#dc2626",
                        action=_sql_action(
                            "DELETE FROM wms.owners WHERE id = :id",
                            confirm="Delete this owner? This is only allowed when it is not used.",
                            message="Owner deleted",
                        ),
                    ),
                },
            }
        },
    }


def _add_owner_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Owner"},
        "parameters": {},
        "load_sql": "",
        "form_structure": [
            _text("txt_owner_id", "Owner ID", required=True, placeholder="OWNER-1"),
            _model_select("client_id", "Client", "Clients", "name", "id"),
            _text("txt_name", "Owner Name", required=True, placeholder="Owner name"),
            _checkbox(default=True),
            _submit(
                "Add Owner",
                (
                    "DO $$ BEGIN "
                    "IF EXISTS (SELECT 1 FROM wms.owners WHERE id = upper(:txt_owner_id)) THEN "
                    "RAISE EXCEPTION 'Owner % already exists.', upper(:txt_owner_id); "
                    "END IF; "
                    "INSERT INTO wms.owners (id, client_id, name, active) "
                    "VALUES (upper(:txt_owner_id), :client_id, :txt_name, :chk_active); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_owner_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Owner"},
        "parameters": {"owner_id": {"type": "string", "required": True}},
        "load_sql": (
            "SELECT id AS txt_owner_id, client_id, name AS txt_name, active AS chk_active "
            "FROM wms.owners WHERE id = :owner_id"
        ),
        "form_structure": [
            _text("txt_owner_id", "Owner ID", read_only=True),
            _model_select("client_id", "Client", "Clients", "name", "id", read_only=True),
            _text("txt_name", "Owner Name", required=True),
            _checkbox(),
            _submit(
                "Save Changes",
                (
                    "UPDATE wms.owners "
                    "SET name = :txt_name, active = :chk_active "
                    "WHERE id = :txt_owner_id AND client_id = :client_id"
                ),
            ),
        ],
    }


PAGES = [
    ("clients", "Clients", "Table", _clients_config(), True, 1),
    ("add_client", "Add Client", "Form", _add_client_config(), False, 2),
    ("edit_client", "Edit Client", "Form", _edit_client_config(), False, 3),
    ("owners", "Owners", "Table", _owners_config(), True, 4),
    ("add_owner", "Add Owner", "Form", _add_owner_config(), False, 5),
    ("edit_owner", "Edit Owner", "Form", _edit_owner_config(), False, 6),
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
