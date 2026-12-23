import json
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(relative_path):
    with (CATALOG_ROOT / relative_path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _button(config):
    return next(field for field in config["form_structure"] if field.get("type") == "button")


class SuspensePageConfigTest(unittest.TestCase):
    def test_workbench_lists_exact_nonzero_inventory_rows(self):
        config = _config("pages/inventory/suspense_workbench.json")
        table = config["elements"]["table"]
        sql = table["sql"]

        self.assertIn("i.id AS inventory_id", sql)
        self.assertIn("i.quantity <> 0", sql)
        self.assertIn("COALESCE(i.container_id, '') AS container_id", sql)
        self.assertNotIn("SUM(i.quantity)", sql)
        self.assertNotIn("GROUP BY", sql)
        self.assertNotIn("accept_all", table["buttons"])
        self.assertEqual(
            table["buttons"]["resolve"]["link"]["parameters"],
            {"inventory_id": {"type": "table_column", "value": "inventory_id"}},
        )

    def test_resolver_uses_standard_direct_adjustment_with_a_stale_guard(self):
        config = _config("pages/inventory/suspense_resolve.json")
        button = _button(config)
        action_rest = button["action"]["request"]
        mapping = action_rest["json_mapping"]

        self.assertEqual(set(config["parameters"]), {"inventory_id"})
        self.assertIn("WHERE i.id = CAST(:inventory_id AS BIGINT)", config["load_sql"])
        self.assertIn("i.quantity <> 0", config["load_sql"])
        self.assertEqual(action_rest["url"], "/api/inventory/adjust")
        self.assertEqual(mapping["reconciliation_mode"], {"type": "literal", "value": "DIRECT"})
        self.assertEqual(mapping["selection_mode"], {"type": "literal", "value": "STRICT"})
        self.assertEqual(mapping["inventory_id"], {"type": "action_result", "value": "inventory_id"})
        self.assertEqual(
            mapping["expected_quantity"],
            {"type": "action_result", "value": "expected_quantity"},
        )
        self.assertIn("-CAST(:current_quantity AS BIGINT) AS quantity_change", button["action"]["sql"])
        self.assertNotIn("/api/inventory/suspense", json.dumps(config))
        self.assertEqual(
            button["action"]["on_success"]["navigate"]["page"],
            "suspense_workbench",
        )


if __name__ == "__main__":
    unittest.main()
