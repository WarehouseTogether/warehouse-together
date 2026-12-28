import json
import re
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(relative_path):
    with (CATALOG_ROOT / relative_path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _manifest_pages():
    manifest = _config("manifest.json")
    return {page["name"]: page for folder in manifest["folders"] for page in folder.get("pages", [])}


class OrderProcessingPageConfigTest(unittest.TestCase):
    def test_order_lines_counts_only_active_allocations(self):
        config = _config("pages/orders/order_lines.json")
        sql = config["elements"]["table"]["sql"]

        self.assertIn("a.status IN ('ALLOCATED', 'COMMITTED')", sql)
        self.assertIn("orderlines.order_id = :Order_ID", sql)

    def test_waves_open_their_record_with_orders_and_lines(self):
        link = _config("pages/waves/view_waves.json")["elements"]["table"]["columns"]["name"]["link"]
        self.assertEqual(link["link_page"], "wave_order_selection")
        self.assertEqual(link["parameters"]["wave_id"]["value"], "id")

        wave = _config("pages/waves/wave_order_selection.json")
        self.assertEqual(wave["type"], "record")
        self.assertEqual([section["page"] for section in wave["record"]["sections"]], ["wave_orders", "wave_lines"])
        for section in wave["record"]["sections"]:
            self.assertEqual(section["parameters"], {"wave_id": {"type": "url_param", "value": "wave_id"}})

    def test_wave_pages_use_the_engines_wave_commands(self):
        from Web.page_system.rendering.helpers.page_operations import find_page_operation

        used = set()
        for name in ("wave_order_selection", "wave_orders", "wave_available_orders", "wave_defer_balance", "wave_finish", "frm_create_wave"):
            used |= set(re.findall(r'"operation": "([a-z_.]+)"', json.dumps(_config(f"pages/waves/{name}.json"))))
        self.assertIn("waves.create", used)
        self.assertGreater(len(used), 10)
        for operation in used:
            self.assertIsNotNone(find_page_operation(operation), operation)

    def test_buttons_that_change_a_wave_can_be_repeated_safely(self):
        from Web.page_system.rendering.helpers.page_operations import find_page_operation

        for operation in ("create", "add_orders", "remove_orders", "allocate", "cluster", "release", "cancel", "defer", "finish"):
            self.assertTrue(getattr(find_page_operation(f"waves.{operation}"), "recorded", False), operation)

    def test_orders_taken_off_a_wave_leave_its_lists(self):
        for name in ("wave_orders", "wave_lines"):
            sql = _config(f"pages/waves/{name}.json")["elements"]["table"]["sql"]
            self.assertIn("_quantity > 0 OR w.cancelled_at IS NOT NULL OR w.closed_at IS NOT NULL", sql)

    def test_wave_orders_filters_by_wave_id(self):
        config = _config("pages/waves/wave_orders.json")
        sql = config["elements"]["table"]["sql"]

        self.assertIn(
            "ot.wave_id = CAST(NULLIF(BTRIM(:wave_id), '') AS BIGINT)",
            sql,
        )
        self.assertEqual(config["parameters"]["wave_id"]["default"], "")
        self.assertIn("SUM(d.supply_quantity) AS total_quantity", sql)
        self.assertNotIn("SUM(quantity) AS total_quantity", sql)

    def test_unallocated_order_action_is_a_clear_queue_action(self):
        table = _config("pages/allocation/unallocated_orders.json")["elements"]["table"]
        form = _config("pages/allocation/allocate_order.json")

        self.assertEqual(table["buttons"]["allocate"]["title"], "Queue for Allocation")
        self.assertEqual(form["header"]["title"], "Queue Order For Allocation")
        self.assertFalse(any(field.get("type") == "autocomplete" for field in form["form_structure"]))
        action = next(field for field in form["form_structure"] if field.get("type") == "button")
        self.assertEqual(action["button_label"], "Queue For Allocation")

    def test_problem_order_lines_available_stock_excludes_active_allocations(self):
        config = _config("pages/orders/problem_order_lines.json")
        sql = config["elements"]["table"]["sql"]

        self.assertIn("active_inventory_allocations AS", sql)
        self.assertIn("aia.inventory_id = inv.id", sql)
        self.assertIn("inv.quantity - COALESCE(aia.allocated_quantity, 0)", sql)
        self.assertIn("GREATEST(", sql)
        self.assertNotIn("SUM(inv.quantity) AS available_inventory", sql)

    def test_wave_percentage_requires_full_line_quantity(self):
        config = _config("pages/waves/view_waves.json")
        sql = config["elements"]["table"]["sql"]

        self.assertIn("allocated_quantity", sql)
        self.assertIn("d.shipped_quantity", sql)
        self.assertIn("SUM(d.supply_quantity)", sql)
        self.assertIn("d.wave_id = w.id", sql)
        self.assertNotIn("orderlines.fulfilment_quantity", sql)

    def test_remove_wave_action_only_deletes_empty_waves(self):
        config = _config("pages/waves/view_waves.json")
        button = config["elements"]["table"]["buttons"]["btn_remove_empty_wave"]
        sql = button["action"]["sql"]

        self.assertEqual(button["action_type"], "sql")
        self.assertEqual(button["display_mode"], "LINE_SELECTED")
        self.assertEqual(button["action"]["selection"], "single")
        self.assertIn("FROM wms.wave_orderlines", sql)
        self.assertIn("WHERE wave_id = :id", sql)
        self.assertIn("has assignments and cannot be removed", sql)
        self.assertIn("DELETE FROM wms.waves", sql)

    def test_add_orderline_uses_guarded_domain_api(self):
        config = _config("pages/orders/add_orderline.json")
        quantity_field = next(field for field in config["form_structure"] if field.get("name") == "txt_quantity")
        action = next(field for field in config["form_structure"] if field.get("type") == "button")["action"]

        self.assertEqual(quantity_field["min"], 1)
        self.assertEqual(action["type"], "request")
        self.assertEqual(action["request"]["url"], "/api/orders/{order_id}/lines")
        self.assertEqual(action["request"]["method"], "POST")
        self.assertEqual(action["request"]["json_mapping"]["ordered_quantity"]["value"], "txt_quantity")
        self.assertEqual(action["request"]["json_mapping"]["id"]["value"], "line_id")
        self.assertIn("cancelled_at IS NULL", config["load_sql"])
        self.assertIn("COALESCE(status, 'NEW')", config["load_sql"])

    def test_order_lines_workbench_composes_existing_permissioned_children(self):
        pages = _manifest_pages()
        config = _config("pages/orders/order_lines_workbench.json")

        self.assertEqual(config["type"], "workbench")
        self.assertTrue(config["parameters"]["order_id"]["required"])
        self.assertEqual(
            config["workbench"]["layout"],
            {
                "desktop": "rows",
                "form_content_width": "full",
                "form_width": "medium",
                "section_style": "flat",
                "show_section_headers": False,
            },
        )
        self.assertEqual(
            config["workbench"]["validation"],
            {
                "source": "form_load",
                "child": "form",
                "field": "txt_order_id",
                "matches_parent_parameter": "order_id",
                "message": "Order was not found or can no longer be changed.",
            },
        )
        self.assertEqual(config["workbench"]["form"]["page"], "add_orderline")
        self.assertEqual(
            config["workbench"]["form"]["parameters"]["order_id"],
            {"type": "url_param", "value": "order_id"},
        )
        self.assertEqual(config["workbench"]["table"]["page"], "order_lines")
        self.assertEqual(
            config["workbench"]["table"]["parameters"]["Order_ID"],
            {"type": "url_param", "value": "order_id"},
        )
        self.assertFalse(config["workbench"]["table"]["show_actions"])
        self.assertEqual(pages["order_lines_workbench"]["roles"], ["shift_manager", "superuser"])
        self.assertEqual(pages["add_orderline"]["roles"], ["shift_manager", "superuser"])
        self.assertEqual(pages["order_lines"]["roles"], ["shift_manager", "superuser"])
        self.assertNotIn("actions", config)

    def test_order_journey_reads_lines_and_manages_new_orders_in_workbench(self):
        orders = _config("pages/orders/order_headers.json")["elements"]["table"]
        create = _config("pages/orders/create_order.json")
        create_button = next(field for field in create["form_structure"] if field.get("type") == "button")

        self.assertEqual(orders["columns"]["order_id"]["link"]["link_page"], "order_lines")
        self.assertEqual(orders["columns"]["order_id"]["link"]["parameters"]["Order_ID"]["value"], "order_id")
        self.assertEqual(orders["buttons"]["view_lines"]["disabled_when"], {"not": {"source": "row", "field": "status", "op": "eq", "value": "NEW"}})
        self.assertEqual(_config("pages/orders/order_lines.json")["elements"]["table"]["buttons"], {})
        self.assertEqual(orders["buttons"]["view_lines"]["link"]["link_page"], "order_lines_workbench")
        self.assertEqual(orders["buttons"]["create_order"]["link"]["open_mode"], "direct")
        self.assertEqual(create_button["action"]["on_success"]["navigate"]["page"], "order_lines_workbench")
        self.assertEqual(
            create_button["action"]["on_success"]["navigate"]["params"]["order_id"],
            {"type": "form_field", "value": "txt_orderid"},
        )
        self.assertEqual(create_button["action"]["on_success"]["refresh"], "none")

    def test_order_line_children_use_business_facing_labels(self):
        table = _config("pages/orders/order_lines.json")
        add_form = _config("pages/orders/add_orderline.json")
        visible_titles = [
            column["title"] for column in table["elements"]["table"]["columns"].values() if column["visible"]
        ]
        fields = {field.get("name"): field for field in add_form["form_structure"]}

        self.assertEqual(table["header"]["title"], "Order Lines")
        self.assertTrue(all("_" not in title for title in visible_titles))
        self.assertEqual(fields["txt_product"]["placeholder"], "Search for a product")
        self.assertEqual(fields["txt_quantity"]["placeholder"], "Enter quantity")
        self.assertEqual(fields["button_1745782804524"]["button_label"], "Add Line")
        self.assertEqual(add_form["header"]["title"], "Add Order Line")
        self.assertIn("where id = :order_id", add_form["load_sql"].lower())
        self.assertIn("ordered_quantity", table["elements"]["table"]["sql"])
        self.assertIn("fulfilment_quantity", table["elements"]["table"]["sql"])
        self.assertEqual(
            table["elements"]["table"]["columns"]["accepted_short_quantity"]["title"],
            "Accepted Short",
        )


if __name__ == "__main__":
    unittest.main()
