from __future__ import annotations

"""Tests for the source-controlled configurable-page catalog."""

import json
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from Web.page_system.catalog.core import (
    CATALOG_SCHEMA_VERSION,
    CATALOG_PAGE_ROLES,
    _desired_pages,
    _slug,
    _sorted_role_names,
    _validate_workbench_config,
    config_hash,
    load_manifest,
    validate_catalog,
)


class PageCatalogCoreTests(unittest.TestCase):
    def _write_catalog(
        self,
        root: Path,
        *,
        name: str = "items",
        alias: str = "Items",
        page_type: str = "Table",
        active: bool = True,
        create_config: bool = True,
        roles: list[str] | str | None = None,
    ) -> Path:
        config_path = root / "pages" / "items.json"
        config = {"type": page_type, "title": alias}
        if page_type.lower() == "table":
            config["elements"] = {"table": {"columns": {}, "buttons": {}, "sql": ""}}
        if create_config:
            config_path.parent.mkdir(parents=True)
            config_path.write_text(json.dumps(config), encoding="utf-8")
        manifest_path = root / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "catalog_schema": CATALOG_SCHEMA_VERSION,
                    "folders": [
                        {
                            "name": "Items",
                            "pages": [
                                {
                                    "name": name,
                                    "alias": alias,
                                    "type": page_type,
                                    "active": active,
                                    "config": "pages/items.json",
                                    "hash": config_hash(config),
                                    "roles": ["stock_control"] if roles is None else roles,
                                }
                            ],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return manifest_path

    def test_config_hash_is_stable_for_equivalent_json(self) -> None:
        left = {"columns": [{"name": "sku", "width": Decimal("10")}], "title": "Items"}
        right = {"title": "Items", "columns": [{"width": 10, "name": "sku"}]}

        self.assertEqual(config_hash(left), config_hash(right))

    def test_slug_preserves_safe_page_path_characters(self) -> None:
        self.assertEqual(_slug(" Goods In / Diary "), "goods-in-diary")
        self.assertEqual(_slug("Item.UOM_v2"), "item.uom_v2")
        self.assertEqual(_slug(""), "unnamed")

    def test_role_names_sort_case_insensitively_for_idempotent_sync(self) -> None:
        self.assertEqual(_sorted_role_names(["Receiving", "admin", "user"]), ["admin", "Receiving", "user"])

    def test_manifest_schema_is_validated(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            manifest_path.write_text(json.dumps({"catalog_schema": 999, "folders": []}), encoding="utf-8")

            with self.assertRaises(ValueError):
                load_manifest(manifest_path)

    def test_desired_pages_rejects_hash_mismatch(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "pages" / "items.json"
            config_path.parent.mkdir()
            config_path.write_text(json.dumps({"type": "Table", "title": "Items"}), encoding="utf-8")
            manifest_path = root / "manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "catalog_schema": CATALOG_SCHEMA_VERSION,
                        "folders": [
                            {
                                "name": "Items",
                                "pages": [
                                    {
                                        "name": "items",
                                        "config": "pages/items.json",
                                        "hash": "sha256:not-the-real-hash",
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            manifest = load_manifest(manifest_path)
            with self.assertRaises(ValueError):
                list(_desired_pages(manifest, manifest_path))

    def test_current_catalog_is_valid(self) -> None:
        manifest = validate_catalog()

        self.assertGreater(sum(len(folder.get("pages", [])) for folder in manifest["folders"]), 0)

    def test_workbench_schema_requires_valid_mapped_permissioned_children(self) -> None:
        page_entries = {
            "workbench": {"type": "workbench", "active": True, "roles": ["superuser"]},
            "add_line": {"type": "NewForm", "active": True, "roles": ["superuser"]},
            "lines": {"type": "Table", "active": True, "roles": ["superuser"]},
        }
        config = {
            "type": "workbench",
            "parameters": {"order_id": {"type": "string", "required": True}},
            "workbench": {
                "layout": {
                    "desktop": "rows",
                    "form_width": "medium",
                    "section_style": "flat",
                    "form_content_width": "full",
                    "show_section_headers": False,
                },
                "validation": {
                    "source": "form_load",
                    "child": "form",
                    "field": "txt_order_id",
                    "matches_parent_parameter": "order_id",
                    "message": "Order is unavailable.",
                },
                "form": {
                    "page": "add_line",
                    "title": "Add a Line",
                    "parameters": {"order_id": {"type": "url_param", "value": "order_id"}},
                },
                "table": {
                    "page": "lines",
                    "title": "Lines",
                    "parameters": {"Order_ID": {"type": "url_param", "value": "order_id"}},
                    "show_actions": False,
                },
            },
        }
        loaded_configs = {
            "workbench": config,
            "add_line": {
                "type": "Form",
                "load_sql": "select id from orders where id = :order_id",
                "form_structure": [{"name": "txt_order_id", "autoPopulateColumn": "id"}],
            },
            "lines": {"type": "Table"},
        }

        self.assertEqual(
            _validate_workbench_config("workbench", page_entries["workbench"], config, page_entries, loaded_configs),
            [],
        )

        config["workbench"]["form"]["parameters"]["order_id"]["value"] = "unknown"
        page_entries["lines"]["roles"] = ["operative"]
        errors = _validate_workbench_config(
            "workbench", page_entries["workbench"], config, page_entries, loaded_configs
        )

        self.assertTrue(any("unknown parent parameter" in error for error in errors))
        self.assertTrue(any("unavailable to roles ['superuser']" in error for error in errors))

    def test_workbench_schema_accepts_canonical_and_legacy_desktop_layouts(self) -> None:
        page_entries = {
            "workbench": {"type": "workbench", "active": True, "roles": ["superuser"]},
            "add_line": {"type": "NewForm", "active": True, "roles": ["superuser"]},
            "lines": {"type": "Table", "active": True, "roles": ["superuser"]},
        }
        config = {
            "type": "workbench",
            "parameters": {"order_id": {"type": "string", "required": True}},
            "workbench": {
                "layout": {"desktop": "rows", "form_width": "medium"},
                "validation": {
                    "source": "form_load",
                    "child": "form",
                    "field": "txt_order_id",
                    "matches_parent_parameter": "order_id",
                    "message": "Order is unavailable.",
                },
                "form": {
                    "page": "add_line",
                    "title": "Add a Line",
                    "parameters": {"order_id": {"type": "url_param", "value": "order_id"}},
                },
                "table": {
                    "page": "lines",
                    "title": "Lines",
                    "parameters": {"Order_ID": {"type": "url_param", "value": "order_id"}},
                    "show_actions": False,
                },
            },
        }
        loaded_configs = {
            "workbench": config,
            "add_line": {
                "type": "Form",
                "load_sql": "select id from orders where id = :order_id",
                "form_structure": [{"name": "txt_order_id", "autoPopulateColumn": "id"}],
            },
            "lines": {"type": "Table"},
        }

        for desktop in ("rows", "columns", "stack", "split"):
            config["workbench"]["layout"]["desktop"] = desktop
            self.assertFalse(
                any(
                    "unsupported desktop layout" in error
                    for error in _validate_workbench_config(
                        "workbench", page_entries["workbench"], config, page_entries, loaded_configs
                    )
                ),
                desktop,
            )

        config["workbench"]["layout"]["desktop"] = "floating"
        self.assertTrue(
            any(
                "unsupported desktop layout" in error
                for error in _validate_workbench_config(
                    "workbench", page_entries["workbench"], config, page_entries, loaded_configs
                )
            )
        )

        config["workbench"]["layout"]["desktop"] = "rows"
        config["workbench"]["layout"]["section_style"] = "floating"
        config["workbench"]["layout"]["form_content_width"] = "overflowing"
        config["workbench"]["layout"]["show_section_headers"] = "sometimes"
        presentation_errors = _validate_workbench_config(
            "workbench", page_entries["workbench"], config, page_entries, loaded_configs
        )
        self.assertTrue(any("unsupported section style" in error for error in presentation_errors))
        self.assertTrue(any("unsupported form content width" in error for error in presentation_errors))
        self.assertTrue(any("invalid show section headers setting" in error for error in presentation_errors))

    def test_current_catalog_has_complete_intentional_group_coverage(self) -> None:
        manifest = validate_catalog()
        pages = {
            page["name"]: page
            for folder in manifest["folders"]
            for page in folder.get("pages", [])
            if page.get("active") is True
        }
        pages_by_role = {role: set() for role in CATALOG_PAGE_ROLES}
        self.assertGreaterEqual(len(pages), 218)
        for page in pages.values():
            self.assertTrue(page["roles"], page["name"])
            for role in page["roles"]:
                pages_by_role[role].add(page["name"])

        daily_work = {
            "inbound_schedule", "inbound_process_overview", "purchase_orders",
            "receipts", "receive_all_po", "stock_for_putaway", "complete_putaway",
            "complete_container_putaway", "Replenishment Queue", "view_open_replens",
            "pick_tasks", "pack_bench", "outbound_shipments", "ship_outbound_shipment",
            "inventory_by_location", "view_item", "lbl_licence_plate",
        }
        stock_control = {
            "count_task_queue", "count_variances", "suspense_workbench", "suspense_resolve",
            "location_locks", "lock_location", "release_location_lock",
            "inventory_change_condition", "qc_queue", "qc_in_progress", "inspect_stock",
        }
        self.assertTrue(daily_work <= pages_by_role["operative"])
        self.assertTrue(pages_by_role["operative"] <= pages_by_role["stock_control"])
        self.assertTrue(pages_by_role["stock_control"] <= pages_by_role["superuser"])
        self.assertTrue(stock_control <= pages_by_role["stock_control"])
        self.assertFalse(stock_control & pages_by_role["operative"])
        self.assertFalse(pages_by_role["admin"] & pages_by_role["superuser"])

    def test_configuration_pages_do_not_grant_stock_control_or_operative(self) -> None:
        manifest = validate_catalog()
        configuration_folders = {
            "Business Entities", "Carriers", "Equipment", "Reason Codes", "Inspections",
            "Condition Codes",
        }
        for folder in manifest["folders"]:
            for page in folder.get("pages", []):
                if folder["name"] == "Users" or page["name"] in {
                    "view_wave_profiles", "wave_profile_new", "wave_profile_edit",
                }:
                    self.assertEqual(page["roles"], ["admin"], page["name"])
                elif folder["name"] in configuration_folders or page["name"] in {
                    "items", "edit_item", "add_item", "archive_item", "locations",
                    "edit_location", "create_location", "create_location_single",
                    "location_types", "replenishment_rules", "Create_Min_Max", "edit_min_max",
                    "frm_create_container", "tbl_container_types", "bom_create", "bom_edit",
                }:
                    self.assertEqual(page["roles"], ["superuser"], page["name"])

    def test_role_metadata_does_not_change_page_config_hash(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=["operative"])
            manifest = load_manifest(manifest_path)
            receiver_hash = list(_desired_pages(manifest, manifest_path))[0][3]
            manifest["folders"][0]["pages"][0]["roles"] = ["stock_control", "superuser"]

            changed_roles_hash = list(_desired_pages(manifest, manifest_path))[0][3]

            self.assertEqual(changed_roles_hash, receiver_hash)

    def test_catalog_validation_accepts_matching_hash(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = self._write_catalog(root)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            config = json.loads((root / "pages" / "items.json").read_text(encoding="utf-8"))
            manifest["folders"][0]["pages"][0]["hash"] = config_hash(config)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            self.assertEqual(validate_catalog(manifest_path), manifest)

    def test_catalog_validation_rejects_hash_mismatch(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["folders"][0]["pages"][0]["hash"] = "sha256:" + ("0" * 64)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Hash mismatch for items"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_missing_hash(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            del manifest["folders"][0]["pages"][0]["hash"]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "has no config hash"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_empty_hash(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["folders"][0]["pages"][0]["hash"] = ""
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "has invalid config hash"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_malformed_hash(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["folders"][0]["pages"][0]["hash"] = "sha256:not-a-digest"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "has invalid config hash"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_missing_config(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), create_config=False)

            with self.assertRaisesRegex(ValueError, "config is missing"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_empty_roles(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=[])

            with self.assertRaisesRegex(ValueError, "has no built-in role assignments"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_malformed_roles_collection(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles="operative")

            with self.assertRaisesRegex(ValueError, "has malformed roles; expected a list"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_malformed_role_assignment(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=[" operative"])

            with self.assertRaisesRegex(ValueError, "has malformed role assignment"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_duplicate_role_assignment(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=["operative", "operative"])

            with self.assertRaisesRegex(ValueError, "has duplicate role assignment"):
                validate_catalog(manifest_path)

    def test_catalog_validation_accepts_admin_only_pages(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=["admin"])
            self.assertEqual(validate_catalog(manifest_path)["folders"][0]["pages"][0]["roles"], ["admin"])

    def test_catalog_validation_rejects_legacy_or_unknown_catalog_roles(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), roles=["receiver", "made_up_role"])
            with self.assertRaises(ValueError) as raised:
                validate_catalog(manifest_path)
            self.assertIn("has unsupported built-in role 'receiver'", str(raised.exception))
            self.assertIn("has unsupported built-in role 'made_up_role'", str(raised.exception))

    def test_catalog_validation_rejects_unreferenced_file(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = self._write_catalog(root)
            (root / "pages" / "orphan.sql").write_text("SELECT 1;", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "unreferenced catalog file"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_test_named_entry(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), name="items_test")

            with self.assertRaisesRegex(ValueError, "test-named production entry"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_inactive_page(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), active=False)

            with self.assertRaisesRegex(ValueError, "not explicitly active"):
                validate_catalog(manifest_path)

    def test_catalog_validation_rejects_unsupported_page_type(self) -> None:
        with TemporaryDirectory() as tmp:
            manifest_path = self._write_catalog(Path(tmp), page_type="UnsupportedPageType")

            with self.assertRaisesRegex(ValueError, "unsupported type"):
                validate_catalog(manifest_path)


if __name__ == "__main__":
    unittest.main()
