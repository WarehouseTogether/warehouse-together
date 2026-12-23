"""add inbound schedule planning flows

Revision ID: 20260512_140001
Revises: 20260512_130001
Create Date: 2026-05-12 14:00:01.000000

"""

import json

from alembic import op
import sqlalchemy as sa


revision = "20260512_140001"
down_revision = "20260512_130001"
branch_labels = None
depends_on = None

ENGINE_SCHEMA = "engine"
RECEIVING_FOLDER = "Receiving"
GOODS_IN_DIARY_FOLDER = "Goods In Diary"


def _folder_id(folder_name: str) -> int:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(
            f"""
            SELECT id
            FROM {ENGINE_SCHEMA}.page_folders
            WHERE name = :name
            ORDER BY id
            LIMIT 1
            """
        ),
        {"name": folder_name},
    ).first()
    if row:
        return int(row.id)

    row = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_folders (name, weight, icon)
            VALUES (:name, 40, :icon)
            RETURNING id
            """
        ),
        {"name": folder_name, "icon": "calendar-days"},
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
            "version": "Add inbound schedule planning flow",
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


def _model_select(
    name: str,
    label: str,
    model_name: str,
    display_attr: str,
    value_attr: str = "id",
    *,
    required: bool = False,
    read_only: bool = False,
    auto_populate=None,
) -> dict:
    field = {
        "type": "model_select",
        "name": name,
        "label": label,
        "model_name": model_name,
        "attribute": display_attr,
        "model_select_value_attr": value_attr,
        "model_select_order_by": display_attr,
        "model_select_order": "asc",
        "model_select_limit": 1000,
    }
    if required:
        field["required"] = True
    if read_only:
        field["readOnly"] = True
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _scheduled_shipment_form_config() -> dict:
    return {
        "type": "form",
        "header": {"title": "Add Scheduled Inbound Shipment"},
        "parameters": {
            "schedule_date": {"type": "string", "required": False},
            "planned_start_at": {"type": "string", "required": False},
            "planned_end_at": {"type": "string", "required": False},
            "receiving_slot_id": {"type": "string", "required": False},
            "status": {"type": "string", "required": False},
        },
        "load_sql": (
            "SELECT "
            "'' AS txt_reference, "
            "'' AS client_id, "
            "'Delivery' AS sel_type, "
            ":planned_start_at AS planned_start_at, "
            ":planned_end_at AS planned_end_at, "
            ":receiving_slot_id AS receiving_slot_id, "
            "COALESCE(NULLIF(:status, ''), 'OPEN') AS txt_status, "
            "'' AS indicative_quantity"
        ),
        "form_structure": [
            {
                "type": "guid",
                "name": "txt_id",
                "label": "Shipment ID",
                "placeholder": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                "required": True,
            },
            {"type": "text", "name": "txt_reference", "label": "Reference", "required": False, "autoPopulateColumn": "txt_reference"},
            _model_select("client_id", "Client", "Clients", "name", "id", required=True, auto_populate="client_id"),
            {
                "type": "select",
                "name": "sel_type",
                "label": "Type",
                "required": True,
                "options": [
                    {"value": "Delivery", "label": "Delivery"},
                    {"value": "Return", "label": "Return"},
                    {"value": "Transfer", "label": "Transfer"},
                ],
                "autoPopulateColumn": "sel_type",
            },
            {"type": "text", "name": "txt_status", "label": "Status", "readOnly": True, "autoPopulateColumn": "txt_status"},
            {"type": "datetime", "name": "planned_start_at", "label": "Planned start", "required": True, "autoPopulateColumn": "planned_start_at"},
            {"type": "datetime", "name": "planned_end_at", "label": "Planned end", "required": False, "autoPopulateColumn": "planned_end_at"},
            _model_select("receiving_slot_id", "Receiving slot", "ReceivingSlots", "name", "id", read_only=True, auto_populate="receiving_slot_id"),
            {"type": "number", "name": "indicative_quantity", "label": "Indicative quantity", "required": False, "min": 0, "autoPopulateColumn": "indicative_quantity"},
            {
                "type": "button",
                "name": "btn_save",
                "id": "btn_save",
                "button_label": "Create scheduled shipment",
                "variant": "primary",
                "action_sql": (
                    "INSERT INTO wms.inbound_shipments "
                    "(id, reference, client_id, type, status, planned_start_at, planned_end_at, receiving_slot_id, indicative_quantity) "
                    "VALUES ("
                    ":txt_id, NULLIF(:txt_reference, ''), :client_id, :sel_type, :txt_status, "
                    "NULLIF(:planned_start_at, '')::timestamptz, "
                    "NULLIF(:planned_end_at, '')::timestamptz, "
                    "NULLIF(:receiving_slot_id, ''), "
                    "NULLIF(CAST(:indicative_quantity AS text), '')::integer"
                    ")"
                ),
                "on_success_forward": {
                    "target_page_name": "inbound_schedule",
                    "open_mode": "direct",
                    "parameter_mappings": {
                        "date": {"type": "url_param", "value": "schedule_date"},
                    },
                },
            },
        ],
    }


def _link_existing_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Link Existing Inbound Shipment"},
        "parameters": {
            "schedule_date": {"type": "string", "required": False},
            "planned_start_at": {"type": "string", "required": True},
            "planned_end_at": {"type": "string", "required": False},
            "receiving_slot_id": {"type": "string", "required": False},
        },
        "elements": {
            "table": {
                "type": "sql-table",
                "sql": (
                    "SELECT "
                    "i.id, "
                    "i.reference, "
                    "COALESCE(c.name, i.client_id) AS client, "
                    "i.type, "
                    "i.status, "
                    "i.planned_start_at, "
                    "i.indicative_quantity "
                    "FROM wms.inbound_shipments i "
                    "LEFT JOIN wms.clients c ON c.id = i.client_id "
                    "WHERE i.receiving_slot_id IS NULL "
                    "AND COALESCE(i.status, 'OPEN') NOT IN ('CLOSED', 'CANCELLED') "
                    "ORDER BY COALESCE(i.planned_start_at, now()), i.reference NULLS LAST"
                ),
                "columns": {
                    "id": _column("Shipment ID", sort_order=1, visible=False),
                    "reference": _column("Reference", sort_order=2),
                    "client": _column("Client", sort_order=3),
                    "type": _column("Type", sort_order=4),
                    "status": _column("Status", sort_order=5),
                    "planned_start_at": _column("Existing Planned Start", "datetime", 6),
                    "indicative_quantity": _column("Indicative Quantity", "int4", 7),
                },
                "buttons": {
                    "btn_link_to_slot": {
                        "display_mode": "LINE_SELECTED",
                        "title": "Link to selected slot",
                        "icon": "mdi-link",
                        "sort_order": 1,
                        "selection": "single",
                        "action_sql": (
                            "UPDATE wms.inbound_shipments "
                            "SET receiving_slot_id = NULLIF(:receiving_slot_id, ''), "
                            "planned_start_at = NULLIF(:planned_start_at, '')::timestamptz, "
                            "planned_end_at = NULLIF(:planned_end_at, '')::timestamptz "
                            "WHERE id = :id "
                            "AND receiving_slot_id IS NULL "
                            "RETURNING id"
                        ),
                        "on_success": {
                            "message": "Shipment linked to schedule",
                            "navigate": {
                                "page": "inbound_schedule",
                                "open_mode": "direct",
                                "params": {
                                    "date": {"type": "url_param", "value": "schedule_date"},
                                },
                            },
                        },
                    },
                },
            }
        },
    }


def _schedule_config() -> dict:
    return {
        "type": "inbound_schedule",
        "header": {"title": "Inbound Schedule"},
        "parameters": {},
        "default_view": "horizontal",
        "day_start": "06:00",
        "day_end": "18:00",
        "quantity_unit_label": "plt",
        "shipment_link": None,
        "default_status": "OPEN",
        "statuses": [
            {"value": "OPEN", "label": "Open", "color": "slate"},
            {"value": "DUE", "label": "Due", "color": "amber"},
            {"value": "ARRIVED", "label": "Arrived", "color": "sky"},
            {"value": "RECEIVING", "label": "Receiving", "color": "indigo"},
            {"value": "ON_HOLD", "label": "On hold", "color": "red"},
            {"value": "CLOSED", "label": "Closed", "color": "green"},
            {"value": "CANCELLED", "label": "Cancelled", "color": "slate"},
        ],
        "slot_click_actions": {
            "new_shipment_page": "add_scheduled_inbound_shipment",
            "link_existing_page": "schedule_existing_inbound_shipment",
            "default_duration_minutes": 60,
        },
    }


def upgrade() -> None:
    receiving_folder_id = _folder_id(RECEIVING_FOLDER)
    diary_folder_id = _folder_id(GOODS_IN_DIARY_FOLDER)

    _upsert_page(
        receiving_folder_id,
        name="add_scheduled_inbound_shipment",
        alias="Add Scheduled Inbound Shipment",
        page_type="NewForm",
        config=_scheduled_shipment_form_config(),
        visible=False,
        weight=3,
    )
    _upsert_page(
        receiving_folder_id,
        name="schedule_existing_inbound_shipment",
        alias="Link Existing Inbound Shipment",
        page_type="Table",
        config=_link_existing_config(),
        visible=False,
        weight=4,
    )
    _upsert_page(
        diary_folder_id,
        name="inbound_schedule",
        alias="Inbound Schedule",
        page_type="inbound_schedule",
        config=_schedule_config(),
        visible=True,
        weight=99,
    )


def downgrade() -> None:
    bind = op.get_bind()
    for page_name in ["add_scheduled_inbound_shipment", "schedule_existing_inbound_shipment"]:
        bind.execute(
            sa.text(
                f"""
                DELETE FROM {ENGINE_SCHEMA}.page_versions
                WHERE page_id IN (
                    SELECT id FROM {ENGINE_SCHEMA}.pages WHERE name = :page_name
                )
                """
            ),
            {"page_name": page_name},
        )
        bind.execute(
            sa.text(f"DELETE FROM {ENGINE_SCHEMA}.pages WHERE name = :page_name"),
            {"page_name": page_name},
        )
