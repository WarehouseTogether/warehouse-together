import unittest

from Web.page_system.operations import (
    build_initial_page_config,
    canonicalize_page_type,
    merge_reconciled_columns,
    parse_parameter_spec,
    summarize_page_config,
)


class PageOpsHelpersTest(unittest.TestCase):
    def test_canonicalize_page_type_maps_known_aliases(self):
        self.assertEqual(canonicalize_page_type("table"), "Table")
        self.assertEqual(canonicalize_page_type("newform"), "Form")
        self.assertEqual(canonicalize_page_type("process flow"), "process_flow")
        self.assertEqual(canonicalize_page_type("work bench"), "workbench")

    def test_dashboard_page_types(self):
        for kind in ("widget", "dashboard"):
            self.assertEqual(canonicalize_page_type(kind.title()), kind)
            self.assertIn(kind, build_initial_page_config(kind, "Example"))

    def test_build_initial_page_config_for_table_has_expected_shape(self):
        config = build_initial_page_config("Table", "Location Locks")
        self.assertEqual(config["type"], "Table")
        self.assertEqual(config["header"]["title"], "Location Locks")
        self.assertEqual(config["elements"]["table"]["columns"], {})
        self.assertEqual(config["elements"]["table"]["buttons"], {})

    def test_build_initial_page_config_for_workbench_has_composition_shape(self):
        config = build_initial_page_config("workbench", "Order Lines Workbench")

        self.assertEqual(config["type"], "workbench")
        self.assertEqual(config["header"]["title"], "Order Lines Workbench")
        self.assertEqual(config["workbench"]["layout"], {"desktop": "split", "form_width": "medium"})
        self.assertEqual(config["workbench"]["form"]["parameters"], {})
        self.assertFalse(config["workbench"]["table"]["show_actions"])
        self.assertEqual(config["workbench"]["validation"]["source"], "form_load")
        self.assertEqual(config["workbench"]["validation"]["child"], "form")

    def test_merge_reconciled_columns_preserves_existing_order_and_visibility(self):
        existing = {
            "location_id": {"title": "Location", "visible": True, "sort_order": 2},
            "out_lock": {"title": "OUT lock", "visible": False, "sort_order": 1},
        }
        proposed = {
            "out_lock": {"title": "out_lock", "visible": True, "type": "boolean"},
            "location_id": {"title": "location_id", "visible": True, "type": "text"},
            "reason_code": {"title": "reason_code", "visible": True, "type": "text"},
        }

        merged = merge_reconciled_columns(existing, proposed)

        self.assertEqual(list(merged.keys()), ["out_lock", "location_id", "reason_code"])
        self.assertFalse(merged["out_lock"]["visible"])
        self.assertEqual(merged["out_lock"]["type"], "boolean")
        self.assertEqual(merged["reason_code"]["sort_order"], 3)

    def test_parse_parameter_spec_supports_type_and_default(self):
        name, spec = parse_parameter_spec("limit:int=50")
        self.assertEqual(name, "limit")
        self.assertEqual(spec, {"type": "int", "default": 50})

    def test_parse_parameter_spec_defaults_to_string_type(self):
        name, spec = parse_parameter_spec("owner_id=ACME")
        self.assertEqual(name, "owner_id")
        self.assertEqual(spec, {"type": "string", "default": "ACME"})

    def test_summarize_page_config_counts_table_features(self):
        summary = summarize_page_config(
            {
                "type": "Table",
                "header": {"title": "Location Locks"},
                "parameters": {"owner_id": {"type": "string"}},
                "elements": {
                    "table": {
                        "sql": "select 1",
                        "columns": {"location_id": {}, "out_lock": {}},
                        "buttons": {"open": {}},
                    }
                },
            }
        )

        self.assertTrue(summary["table"]["has_sql"])
        self.assertEqual(summary["table"]["column_count"], 2)
        self.assertEqual(summary["table"]["button_count"], 1)
        self.assertEqual(summary["parameter_names"], ["owner_id"])


if __name__ == "__main__":
    unittest.main()
