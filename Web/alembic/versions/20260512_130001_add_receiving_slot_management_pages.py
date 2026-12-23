"""add receiving slot management pages

Revision ID: 20260512_130001
Revises: 20260512_120002
Create Date: 2026-05-12 13:00:01.000000

"""

import json

from alembic import op
import sqlalchemy as sa


revision = "20260512_130001"
down_revision = "20260512_120002"
branch_labels = None
depends_on = None

ENGINE_SCHEMA = "engine"
GOODS_IN_DIARY_FOLDER = "Goods In Diary"

PAGE_NAMES = [
    "receiving_slots",
    "add_receiving_slot",
    "edit_receiving_slot",
]


def _folder_id() -> int:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_folders (name, weight, icon)
            VALUES (:name, 40, :icon)
            ON CONFLICT (name) DO UPDATE
            SET icon = EXCLUDED.icon
            RETURNING id
            """
        ),
        {"name": GOODS_IN_DIARY_FOLDER, "icon": "calendar-days"},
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
            "version": "Add receiving slot management pages",
            "data": json.dumps(config),
        },
    )


def _column(title: str, column_type: str = "text", sort_order: int = 1, visible: bool = True, link=None) -> dict:
    payload = {
        "title": title,
        "link": link or "",
        "visible": visible,
        "type": column_type,
        "sort_order": sort_order,
    }
    return payload


def _row_param(column: str) -> dict:
    return {"type": "table_column", "value": column}


def _modal_link(page: str, parameters=None) -> dict:
    link = {"link_page": page, "open_mode": "modal"}
    if parameters:
        link["parameters"] = parameters
    return link


def _button(title: str, icon: str, sort_order: int, **extra) -> dict:
    payload = {
        "display_mode": extra.pop("display_mode", "LINE_SELECTED"),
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


def _text(name: str, label: str, *, required: bool = False, read_only: bool = False, placeholder=None, auto_populate=None) -> dict:
    field = {"type": "text", "name": name, "label": label}
    if required:
        field["required"] = True
    if read_only:
        field["readOnly"] = True
    if placeholder:
        field["placeholder"] = placeholder
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _number(name: str, label: str, *, required: bool = False, auto_populate=None) -> dict:
    field = {"type": "number", "name": name, "label": label}
    if required:
        field["required"] = True
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _checkbox(name: str = "chk_active", label: str = "Active", auto_populate=None) -> dict:
    field = {"type": "checkbox", "name": name, "label": label}
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _slots_config() -> dict:
    edit_link = _modal_link("edit_receiving_slot", {"slot_id": _row_param("id")})
    return {
        "type": "Table",
        "header": {"title": "Receiving Slots"},
        "parameters": {},
        "elements": {
            "table": {
                "sql": (
                    "SELECT rs.id, rs.name, rs.active, rs.sort_order, "
                    "COUNT(s.id) FILTER (WHERE COALESCE(s.status, 'OPEN') NOT IN ('CLOSED', 'CANCELLED')) AS open_shipments "
                    "FROM wms.receiving_slots rs "
                    "LEFT JOIN wms.inbound_shipments s ON s.receiving_slot_id = rs.id "
                    "GROUP BY rs.id, rs.name, rs.active, rs.sort_order "
                    "ORDER BY rs.sort_order, rs.name"
                ),
                "columns": {
                    "id": _column("Slot ID", sort_order=1, link=edit_link),
                    "name": _column("Slot Name", sort_order=2),
                    "active": _column("Active", "bool", 3),
                    "sort_order": _column("Sort Order", "int4", 4),
                    "open_shipments": _column("Open Shipments", "int8", 5),
                },
                "buttons": {
                    "btn_add_slot": _button(
                        "Add Slot",
                        "mdi-plus",
                        1,
                        display_mode="ALWAYS",
                        color="primary",
                        link=_modal_link("add_receiving_slot"),
                    ),
                    "btn_edit_slot": _button(
                        "Edit Slot",
                        "mdi-pencil",
                        2,
                        link=edit_link,
                    ),
                    "btn_delete_slot": _button(
                        "Delete Slot",
                        "mdi-delete",
                        3,
                        colour="#dc2626",
                        action={
                            "type": "sql",
                            "selection": "single",
                            "confirm": {
                                "message": (
                                    "Delete the selected receiving slot? Any inbound shipments currently associated "
                                    "with this slot will become disassociated."
                                )
                            },
                            "sql": (
                                "WITH disassociated AS ("
                                "UPDATE wms.inbound_shipments "
                                "SET receiving_slot_id = NULL "
                                "WHERE receiving_slot_id = :id "
                                "RETURNING id"
                                "), deleted AS ("
                                "DELETE FROM wms.receiving_slots "
                                "WHERE id = :id "
                                "RETURNING id"
                                ") "
                                "SELECT COUNT(*) AS disassociated_shipments FROM disassociated"
                            ),
                            "on_success": {
                                "refresh": "table",
                                "message": "Receiving slot deleted. Associated shipments have been disassociated.",
                            },
                        },
                    ),
                },
            }
        },
    }


def _add_slot_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Add Receiving Slot"},
        "parameters": {},
        "load_sql": "SELECT true AS chk_active, 0 AS sort_order",
        "form_structure": [
            _text("slot_id", "Slot ID", required=True, placeholder="GOODS_IN_01"),
            _text("slot_name", "Slot Name", required=True, placeholder="Door 1"),
            _checkbox(auto_populate="chk_active"),
            _number("sort_order", "Sort Order", required=True, auto_populate="sort_order"),
            _submit(
                "Add Slot",
                (
                    "DO $$ BEGIN "
                    "IF EXISTS (SELECT 1 FROM wms.receiving_slots WHERE id = upper(:slot_id)) THEN "
                    "RAISE EXCEPTION 'Receiving slot % already exists.', upper(:slot_id); "
                    "END IF; "
                    "INSERT INTO wms.receiving_slots (id, name, active, sort_order) "
                    "VALUES (upper(:slot_id), :slot_name, :chk_active, COALESCE(:sort_order, 0)); "
                    "END $$"
                ),
            ),
        ],
    }


def _edit_slot_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Receiving Slot"},
        "parameters": {"slot_id": {"type": "string", "required": True}},
        "load_sql": (
            "SELECT id AS slot_id, name AS slot_name, active AS chk_active, sort_order "
            "FROM wms.receiving_slots WHERE id = :slot_id"
        ),
        "form_structure": [
            _text("slot_id", "Slot ID", read_only=True, auto_populate="slot_id"),
            _text("slot_name", "Slot Name", required=True, auto_populate="slot_name"),
            _checkbox(auto_populate="chk_active"),
            _number("sort_order", "Sort Order", required=True, auto_populate="sort_order"),
            _submit(
                "Save Changes",
                (
                    "UPDATE wms.receiving_slots "
                    "SET name = :slot_name, active = :chk_active, sort_order = COALESCE(:sort_order, 0) "
                    "WHERE id = :slot_id"
                ),
            ),
        ],
    }


PAGES = [
    ("receiving_slots", "Receiving Slots", "Table", _slots_config(), True, 41),
    ("add_receiving_slot", "Add Receiving Slot", "Form", _add_slot_config(), False, 42),
    ("edit_receiving_slot", "Edit Receiving Slot", "Form", _edit_slot_config(), False, 43),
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
