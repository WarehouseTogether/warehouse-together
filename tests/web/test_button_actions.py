import sys
import unittest
from pathlib import Path


WEB_ROOT = Path(__file__).resolve().parents[2] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.page_system.rendering.helpers.button_actions import (  # noqa: E402
    build_action_parameters,
    resolve_button_action,
    resolve_input_mapping_values,
    validate_selection_requirement,
)


class ButtonActionsHelpersTest(unittest.TestCase):
    class _Logger:
        def debug(self, *args, **kwargs):
            return None

        info = warning = error = exception = debug

    def test_resolve_form_button_prefers_nested_action(self):
        config = {
            "form_structure": [
                {
                    "type": "button",
                    "id": "save_btn",
                    "button_label": "Save",
                    "action": {
                        "type": "sql",
                        "sql": "UPDATE receipts SET status = 'nested'",
                        "on_success": {"message": "Saved", "refresh": "page"},
                    },
                }
            ]
        }

        resolved = resolve_button_action(config, "Form", "save_btn")

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.action["type"], "sql")
        self.assertEqual(resolved.action["sql"], "UPDATE receipts SET status = 'nested'")
        self.assertEqual(resolved.action["on_success"]["message"], "Saved")
        self.assertEqual(resolved.action["on_success"]["refresh"], "page")

    def test_resolve_form_button_preserves_whitelisted_operation_name(self):
        config = {
            "form_structure": [
                {
                    "type": "button",
                    "id": "move_btn",
                    "action": {
                        "type": "operation",
                        "operation": "inventory.move_loose_layer",
                        "input": {
                            "inventory_id": {"type": "url_param", "value": "inventory_id"},
                        },
                    },
                }
            ]
        }

        resolved = resolve_button_action(config, "Form", "move_btn")

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.action["type"], "operation")
        self.assertEqual(resolved.action["operation"], "inventory.move_loose_layer")

    def test_form_button_preserves_navigation_and_refresh(self):
        config = {
            "form_structure": [
                {
                    "type": "button",
                    "id": "save_btn",
                    "action": {
                        "type": "sql",
                        "sql": "UPDATE receipts SET status = 'DONE' WHERE receipt_id = :receipt_id",
                        "on_success": {
                            "refresh": "close_and_refresh",
                            "navigate": {
                                "page": "receipt_detail", "open_mode": "modal",
                                "params": {"receipt_id": {"type": "form_field", "value": "receipt_id"}},
                            },
                        },
                    },
                }
            ]
        }

        resolved = resolve_button_action(config, "Form", "save_btn")

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.action["type"], "sql")
        self.assertEqual(resolved.action["on_success"]["refresh"], "close_and_refresh")
        self.assertEqual(resolved.action["on_success"]["navigate"]["page"], "receipt_detail")
        self.assertEqual(resolved.action["on_success"]["navigate"]["open_mode"], "modal")

    def test_form_button_preserves_sql_then_request(self):
        config = {
            "form_structure": [
                {
                    "type": "button",
                    "id": "lock_btn",
                    "action": {
                        "type": "sql",
                        "sql": "SELECT ARRAY[:location_id]::text[] AS location_ids",
                        "request": {
                            "method": "POST", "url": "/api/location-locks",
                            "json_mapping": {"location_ids": {"type": "action_result", "value": "location_ids"}},
                        },
                    },
                }
            ]
        }

        resolved = resolve_button_action(config, "Form", "lock_btn")

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.action["type"], "sql")
        self.assertNotIn("legacy_request", resolved.action)
        self.assertEqual(resolved.action["request"]["url"], "/api/location-locks")

    def test_table_button_defaults_to_single_selection(self):
        config = {
            "elements": {
                "table": {
                    "buttons": {
                        "release": {
                            "title": "Release",
                            "action": {
                                "type": "sql",
                                "sql": "UPDATE orders SET released = true WHERE id = :id",
                            },
                        }
                    }
                }
            }
        }

        resolved = resolve_button_action(config, "Table", "release")

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.action["selection"], "single")

    def test_build_action_parameters_supports_selected_rows_mapping(self):
        config = {
            "elements": {
                "table": {
                    "buttons": {
                        "release": {
                            "title": "Release",
                            "action": {
                                "type": "sql",
                                "sql": "UPDATE orders SET released = true WHERE id = ANY(:order_ids)",
                                "selection": "multiple",
                                "input": {
                                    "order_ids": {"type": "selected_rows", "value": "id"},
                                    "warehouse_id": {"type": "url_param", "value": "warehouse_id"},
                                },
                            },
                        }
                    }
                }
            }
        }
        resolved = resolve_button_action(config, "Table", "release")

        params = build_action_parameters(
            resolved,
            {"warehouse_id": 7},
            {},
            {"id": 10, "status": "OPEN"},
            [{"id": 10}, {"id": 11}],
            logger=self._Logger(),
        )

        self.assertEqual(params["warehouse_id"], 7)
        self.assertEqual(params["order_ids"], [10, 11])
        self.assertEqual(params["id"], 10)

    def test_resolve_input_mapping_values_supports_row_aliases(self):
        mapped = resolve_input_mapping_values(
            {
                "status": {"type": "selected_row", "value": "status"},
                "order_ids": {"type": "selected_rows", "value": "id"},
                "mode": {"type": "literal", "value": "release"},
            },
            url_params={},
            form_data={},
            selected_row={"id": 10, "status": "OPEN"},
            selected_rows=[{"id": 10}, {"id": 11}],
            action_result=None,
        )

        self.assertEqual(mapped["status"], "OPEN")
        self.assertEqual(mapped["order_ids"], [10, 11])
        self.assertEqual(mapped["mode"], "release")

    def test_validate_selection_requirement(self):
        self.assertEqual(
            validate_selection_requirement("single", {}, [{"id": 1}, {"id": 2}]),
            "This action requires exactly one selected row.",
        )
        self.assertEqual(
            validate_selection_requirement("multiple", {}, []),
            "This action requires one or more selected rows.",
        )
        self.assertIsNone(
            validate_selection_requirement("none", {"id": 1}, [{"id": 1}]),
        )


if __name__ == "__main__":
    unittest.main()
