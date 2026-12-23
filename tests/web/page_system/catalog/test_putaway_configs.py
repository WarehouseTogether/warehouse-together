import json
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(relative_path):
    with (CATALOG_ROOT / relative_path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _button(config):
    return next(field for field in config["form_structure"] if field.get("type") == "button")


class PutawayPageConfigTest(unittest.TestCase):
    def test_stock_queue_exposes_distinct_container_and_loose_journeys(self):
        config = _config("pages/putaway/stock_for_putaway.json")
        table = config["elements"]["table"]
        sql = table["sql"]

        self.assertIn("'Container / LPN'::text AS putaway_mode", sql)
        self.assertIn("'Loose stock'::text AS putaway_mode", sql)
        self.assertIn("WITH RECURSIVE container_hierarchy", sql)
        self.assertIn("hierarchy.root_id AS container_id", sql)
        self.assertIn("JOIN inventory i ON i.container_id = hierarchy.container_id", sql)
        self.assertIn("GROUP BY hierarchy.root_id, ct.id", sql)
        self.assertIn("HAVING COUNT(DISTINCT i.location_id) = 1", sql)
        self.assertNotIn("GROUP BY i.container_id", sql)
        self.assertIn("i.id AS inventory_id", sql)
        self.assertIn("i.container_id IS NULL", sql)
        self.assertIn("status IN ('ALLOCATED', 'COMMITTED')", sql)
        self.assertTrue(table["columns"]["putaway_mode"]["visible"])

        container_link = table["buttons"]["putaway_container"]["link"]
        self.assertEqual(container_link["link_page"], "complete_container_putaway")
        self.assertEqual(
            container_link["parameters"]["container_id"],
            {"type": "table_column", "value": "container_id"},
        )
        loose_link = table["buttons"]["putaway_loose"]["link"]
        self.assertEqual(loose_link["link_page"], "complete_putaway")
        self.assertEqual(
            loose_link["parameters"]["inventory_id"],
            {"type": "table_column", "value": "inventory_id"},
        )

    def test_loose_putaway_targets_one_uncontainerized_layer_via_service_operation(self):
        config = _config("pages/putaway/complete_putaway.json")
        button = _button(config)
        action = button["action"]

        self.assertEqual(set(config["parameters"]), {"inventory_id"})
        self.assertIn("WHERE i.id = CAST(:inventory_id AS BIGINT)", config["load_sql"])
        self.assertIn("AND i.container_id IS NULL", config["load_sql"])
        self.assertIn("l.location_type_id = 'RECV'", config["load_sql"])
        self.assertEqual(action["type"], "operation")
        self.assertEqual(action["operation"], "inventory.move_loose_layer")
        self.assertNotIn("action_sql", button)
        self.assertEqual(action["on_success"]["navigate"]["page"], "stock_for_putaway")
        self.assertEqual(action["input"]["inventory_id"], {"type": "url_param", "value": "inventory_id"})
        self.assertEqual(action["input"]["quantity_to_move"], {"type": "form_field", "value": "num_quantity"})

    def test_container_putaway_snapshots_entire_hierarchy_via_service_operation(self):
        config = _config("pages/putaway/complete_container_putaway.json")
        button = _button(config)
        action = button["action"]

        self.assertEqual(set(config["parameters"]), {"container_id"})
        self.assertIn("WITH RECURSIVE container_tree", config["load_sql"])
        self.assertIn("c.parent_container_id IS NULL", config["load_sql"])
        self.assertIn("JOIN inventory i ON i.container_id = tree.id", config["load_sql"])
        self.assertIn("COUNT(DISTINCT i.location_id) = 1", config["load_sql"])
        self.assertIn("MIN(l.location_type_id) = 'RECV'", config["load_sql"])
        self.assertEqual(action["type"], "operation")
        self.assertEqual(action["operation"], "inventory.move_container")
        self.assertNotIn("action_sql", button)
        self.assertEqual(action["on_success"]["navigate"]["page"], "stock_for_putaway")
        self.assertEqual(action["input"]["container_id"], {"type": "url_param", "value": "container_id"})
        self.assertEqual(
            action["input"]["expected_inventory_ids"],
            {"type": "form_field", "value": "txt_expected_inventory_ids"},
        )

    def test_identity_and_stale_check_fields_are_read_only(self):
        loose = _config("pages/putaway/complete_putaway.json")
        loose_fields = {field.get("name"): field for field in loose["form_structure"]}

        for field_name in (
            "txt_inventory_id",
            "txt_sku",
            "txt_owner",
            "txt_location",
            "txt_container",
            "txt_receipt",
            "txt_lot",
            "txt_expected_lot_id",
            "num_expected_quantity",
            "num_expected_available_quantity",
        ):
            self.assertTrue(loose_fields[field_name]["readOnly"], field_name)
        self.assertEqual(loose_fields["num_quantity"]["min"], 1)
        self.assertTrue(loose_fields["txt_new_location"]["required"])

        container = _config("pages/putaway/complete_container_putaway.json")
        container_fields = {field.get("name"): field for field in container["form_structure"]}
        for field_name in (
            "txt_container_id",
            "txt_source_location_id",
            "txt_expected_inventory_ids",
            "num_expected_total_quantity",
        ):
            self.assertTrue(container_fields[field_name]["readOnly"], field_name)
        self.assertEqual(
            container_fields["sel_allocation_policy"]["options"][0]["value"],
            "disallow_if_container_contains_allocated_stock",
        )
        self.assertTrue(container_fields["txt_new_location"]["required"])


if __name__ == "__main__":
    unittest.main()
