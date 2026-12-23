"""add item archive and edit flow

Revision ID: 20260525_130001
Revises: 20260525_120001
Create Date: 2026-05-25 13:00:01.000000
"""

import json
from typing import Optional

from alembic import op
import sqlalchemy as sa


revision = "20260525_130001"
down_revision = "20260525_120001"
branch_labels = None
depends_on = None

ENGINE_SCHEMA = "engine"
WMS_SCHEMA = "wms"
ITEMS_FOLDER = "Items"
VERSION_NAME = "Add item edit and archive flow"


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(schema: str, table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=schema)


def _column_exists(schema: str, table_name: str, column_name: str) -> bool:
    if not _table_exists(schema, table_name):
        return False
    return any(
        column["name"] == column_name
        for column in _inspector().get_columns(table_name, schema=schema)
    )


def _folder_id() -> int:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.page_folders (name, weight, icon)
            VALUES (:name, 1, :icon)
            ON CONFLICT (name) DO UPDATE
            SET icon = EXCLUDED.icon
            RETURNING id
            """
        ),
        {"name": ITEMS_FOLDER, "icon": "mdi-cube"},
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
        {"page_id": page_id, "version": VERSION_NAME, "data": json.dumps(config)},
    )


def _drop_page(name: str) -> None:
    bind = op.get_bind()
    row = bind.execute(
        sa.text(f"SELECT id FROM {ENGINE_SCHEMA}.pages WHERE name = :name"),
        {"name": name},
    ).first()
    if not row:
        return
    page_id = int(row.id)
    bind.execute(sa.text(f"DELETE FROM {ENGINE_SCHEMA}.page_versions WHERE page_id = :page_id"), {"page_id": page_id})
    bind.execute(sa.text(f"DELETE FROM {ENGINE_SCHEMA}.pages WHERE id = :page_id"), {"page_id": page_id})


def _column(title: str, column_type: str = "text", sort_order: int = 1, visible: bool = True) -> dict:
    return {"title": title, "link": "", "visible": visible, "type": column_type, "sort_order": sort_order}


def _row_param(column: str) -> dict:
    return {"type": "table_column", "value": column}


def _modal_link(page: str, parameters=None) -> dict:
    link = {"link_page": page, "open_mode": "modal"}
    if parameters:
        link["parameters"] = parameters
    return link


def _button(title: str, sort_order: int, **extra) -> dict:
    payload = {"display_mode": "LINE_SELECTED", "title": title, "sort_order": sort_order}
    payload.update(extra)
    return payload


def _text(name: str, label: str, *, required: bool = False, read_only: bool = False, auto_populate: Optional[str] = None) -> dict:
    field = {"type": "text", "name": name, "label": label}
    if required:
        field["required"] = True
    if read_only:
        field["readOnly"] = True
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _number(name: str, label: str, *, required: bool = True, auto_populate: Optional[str] = None) -> dict:
    field = {"type": "number", "name": name, "label": label, "min": 0, "required": required}
    if auto_populate:
        field["autoPopulateColumn"] = auto_populate
    return field


def _items_config() -> dict:
    return {
        "type": "Table",
        "header": {"title": "Item Master", "header_text": "Show all items & master data"},
        "parameters": {"product_id": {"type": "string", "default": "%"}},
        "elements": {
            "table": {
                "type": "sql-table",
                "sql": (
                    "SELECT id, description, length, width, height, cube, "
                    "ROUND(cube / 1000000000.0, 6) AS cube_m3, weight, "
                    "NOT COALESCE(active, true) AS archived, attribute_group_id "
                    "FROM products WHERE id LIKE :product_id"
                ),
                "columns": {
                    "id": _column("Product ID", "text", 1),
                    "description": _column("Description", "text", 2),
                    "length": _column("Length", "int4", 3),
                    "width": _column("Width", "int4", 4),
                    "height": _column("Height", "int4", 5),
                    "cube": _column("Cube (mm3)", "int8", 6),
                    "cube_m3": _column("Cube (m3)", "numeric", 7),
                    "weight": _column("Weight", "int8", 8),
                    "archived": _column("Archived", "bool", 9),
                    "attribute_group_id": _column("Attribute Group", "int4", 10, visible=False),
                },
                "buttons": {
                    "add_item": {
                        "display_mode": "ALWAYS",
                        "link": {"link_page": "add_item", "parameters": {}},
                        "sort_order": 0,
                        "title": "Add Item",
                    },
                    "edit_item": _button(
                        "Edit Item",
                        1,
                        link=_modal_link("edit_item", {"item_id": _row_param("id")}),
                    ),
                    "archive_item": _button(
                        "Archive Item",
                        2,
                        link=_modal_link("archive_item", {"item_id": _row_param("id")}),
                    ),
                    "btn_1771315456079": _button(
                        "View Barcodes",
                        3,
                        link=_modal_link("item_barcodes", {"product_id": _row_param("id")}),
                    ),
                    "btn_1775034762673": _button(
                        "View UOMs",
                        4,
                        link=_modal_link("item_uom", {"product_id": _row_param("id")}),
                    ),
                },
            }
        },
    }


def _legacy_items_config() -> dict:
    config = _items_config()
    table = config["elements"]["table"]
    table["sql"] = (
        "SELECT id, description, length, width, height, cube, "
        "ROUND(cube / 1000000000.0, 6) as cube_m3, weight, attribute_group_id "
        "FROM products WHERE id LIKE :product_id"
    )
    table["columns"].pop("archived", None)
    table["columns"]["attribute_group_id"]["sort_order"] = 9
    table["buttons"].pop("edit_item", None)
    table["buttons"].pop("archive_item", None)
    table["buttons"]["btn_1775239332072"] = {
        "display_mode": "ALWAYS",
        "link": _modal_link("item_details", {"id": _row_param("id")}),
        "sort_order": 4,
        "title": "Edit Item",
    }
    return config


def _edit_item_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Edit Item", "header_text": "Modify item master data for the selected SKU."},
        "parameters": {"item_id": {"type": "string", "required": True}},
        "load_sql": "SELECT id, description, client_id, length, width, height, weight, active FROM wms.products WHERE id = :item_id",
        "form_structure": [
            _text("txt_id", "SKU", required=True, read_only=True, auto_populate="id"),
            _text("txt_description", "Description", required=True, auto_populate="description"),
            _text("client_id", "Client", read_only=True, auto_populate="client_id"),
            _number("num_length", "Length", auto_populate="length"),
            _number("num_width", "Width", auto_populate="width"),
            _number("num_height", "Height", auto_populate="height"),
            _number("num_weight", "Weight", auto_populate="weight"),
            {"type": "checkbox", "name": "chk_active", "label": "Active", "autoPopulateColumn": "active"},
            {
                "type": "button",
                "name": "btn_save",
                "id": "btn_save",
                "button_label": "Save Changes",
                "variant": "primary",
                "action_sql": (
                    "UPDATE wms.products SET description = :txt_description, length = :num_length, "
                    "width = :num_width, height = :num_height, weight = :num_weight, active = :chk_active "
                    "WHERE id = :txt_id"
                ),
                "on_success_modal_refresh": True,
            },
        ],
    }


def _archive_item_config() -> dict:
    return {
        "type": "Form",
        "header": {"title": "Archive Item", "header_text": "Archive the selected item so it can be hidden from operational views."},
        "parameters": {"item_id": {"type": "string", "required": True}},
        "load_sql": "SELECT id, description FROM wms.products WHERE id = :item_id",
        "form_structure": [
            _text("txt_id", "SKU", required=True, read_only=True, auto_populate="id"),
            _text("txt_description", "Description", read_only=True, auto_populate="description"),
            {
                "type": "button",
                "name": "btn_archive",
                "id": "btn_archive",
                "button_label": "Archive Item",
                "variant": "danger",
                "action_sql": "UPDATE wms.products SET active = false WHERE id = :txt_id",
                "on_success_modal_refresh": True,
            },
        ],
    }


def upgrade() -> None:
    if _table_exists(WMS_SCHEMA, "products") and not _column_exists(WMS_SCHEMA, "products", "active"):
        op.add_column(
            "products",
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            schema=WMS_SCHEMA,
        )

    folder_id = _folder_id()
    _upsert_page(folder_id, name="items", alias="Items", page_type="Table", config=_items_config(), visible=True, weight=1)
    _upsert_page(folder_id, name="edit_item", alias="Edit Item", page_type="Form", config=_edit_item_config(), visible=False, weight=2)
    _upsert_page(folder_id, name="archive_item", alias="Archive Item", page_type="Form", config=_archive_item_config(), visible=False, weight=3)


def downgrade() -> None:
    folder_id = _folder_id()
    _upsert_page(folder_id, name="items", alias="Items", page_type="Table", config=_legacy_items_config(), visible=True, weight=1)
    _drop_page("archive_item")
    _drop_page("edit_item")

    if _table_exists(WMS_SCHEMA, "products") and _column_exists(WMS_SCHEMA, "products", "active"):
        op.drop_column("products", "active", schema=WMS_SCHEMA)
