import json
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(relative_path):
    with (CATALOG_ROOT / relative_path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _manifest_pages():
    manifest = _config("manifest.json")
    return {
        page["name"]: page
        for folder in manifest["folders"]
        for page in folder.get("pages", [])
    }


def _button(config):
    return next(field for field in config["form_structure"] if field.get("type") == "button")


class ReturnsPageConfigTest(unittest.TestCase):
    def test_returns_folder_exposes_the_operational_pages(self):
        manifest = _config("manifest.json")
        folder = next(folder for folder in manifest["folders"] if folder["name"] == "Returns")
        pages = {page["name"]: page for page in folder["pages"]}

        self.assertEqual(
            {
                page["name"]
                for page in folder["pages"]
                if page["visible_on_menu"]
            },
            {
                "returns_overview",
                "open_returns",
                "return_authorisation_history",
                "return_receipt_history",
            },
        )
        self.assertEqual(
            pages["open_returns"]["roles"],
            ["shift_manager", "superuser"],
        )
        self.assertEqual(pages["returns_overview"]["roles"], ["shift_manager", "superuser"])
        for page_name in (
            "create_return",
            "return_lines_workbench",
            "add_return_line",
            "return_lines",
            "edit_return",
            "close_return",
            "cancel_return",
        ):
            self.assertFalse(pages[page_name]["visible_on_menu"])
            self.assertEqual(pages[page_name]["roles"], ["shift_manager", "superuser"])

    def test_overview_is_a_shipment_free_return_journey(self):
        config = _config("pages/returns/returns_overview.json")
        nodes = {node["id"]: node for node in config["nodes"]}

        self.assertEqual(config["type"], "process_flow")
        self.assertTrue(config["flow_config"]["fit_view"])
        self.assertEqual(nodes["receive-return"]["type"], "handheld")
        self.assertEqual(nodes["return-lines"]["link_page"], "open_returns")
        self.assertIn("Inbound / Returns / Receive Return", nodes["receive-return"]["description"])
        self.assertEqual(nodes["received-returns"]["link_page"], "return_receipt_history")
        self.assertEqual(nodes["inbound-inspection"]["link_page"], "qc_in_progress")
        self.assertIn("inspection", nodes["inbound-inspection"]["description"].lower())
        self.assertNotIn("shipment", json.dumps(config).lower())

    def test_open_returns_calculates_progress_from_receipts(self):
        config = _config("pages/returns/open_returns.json")
        table = config["elements"]["table"]
        sql = table["sql"]

        self.assertIn("io.type = 'CUSTOMER_RETURN'", sql)
        self.assertIn("UPPER(COALESCE(io.status, 'OPEN')) = 'OPEN'", sql)
        self.assertIn("SELECT inbound_order_line_id, SUM(quantity) AS received_quantity", sql)
        self.assertIn("'Awaiting Receipt'", sql)
        self.assertIn("'Partially Received'", sql)
        self.assertIn("'Ready to Close'", sql)
        self.assertIn("GREATEST(expected_units - received_units, 0)", sql)
        self.assertEqual(
            {button["title"] for button in table["buttons"].values()},
            {
                "Create Return",
                "Manage Return Lines",
                "View Receipt Progress",
                "View Receipts",
                "Edit Return",
                "Close Return",
                "Cancel Return",
            },
        )
        self.assertEqual(
            table["buttons"]["manage_lines"]["link"]["link_page"],
            "return_lines_workbench",
        )
        self.assertEqual(
            table["buttons"]["view_progress"]["link"]["link_page"],
            "return_lines",
        )
        self.assertEqual(
            sorted(column["sort_order"] for column in table["columns"].values()),
            list(range(1, 11)),
        )

    def test_return_authorisation_history_is_terminal_and_read_only(self):
        config = _config("pages/returns/return_authorisation_history.json")
        table = config["elements"]["table"]
        sql = table["sql"]

        self.assertIn("io.type = 'CUSTOMER_RETURN'", sql)
        self.assertIn("IN ('RECEIVED', 'CLOSED', 'CANCELLED')", sql)
        self.assertEqual(
            {button["title"] for button in table["buttons"].values()},
            {"View Receipts"},
        )

    def test_edit_return_only_changes_open_return_arrival_date(self):
        config = _config("pages/returns/edit_return.json")
        action = _button(config)["action"]["sql"]

        self.assertIn("type = 'CUSTOMER_RETURN'", config["load_sql"])
        self.assertIn("FOR UPDATE", action)
        self.assertIn("<> 'OPEN'", action)
        self.assertIn("SET expected_arrival_date", action)
        self.assertNotIn("SET owner_id", action)

    def test_cancel_return_blocks_any_recorded_receipt_and_preserves_audit(self):
        config = _config("pages/returns/cancel_return.json")
        action = _button(config)["action"]["sql"]

        self.assertIn("type = 'CUSTOMER_RETURN'", action)
        self.assertIn("FOR UPDATE", action)
        self.assertIn("receipt_count > 0", action)
        self.assertIn("SET status = 'CANCELLED'", action)
        self.assertIn("closure_date = CURRENT_TIMESTAMP", action)
        self.assertNotIn("DELETE FROM", action)

    def test_create_return_uses_the_return_sequence_and_forwards_to_lines(self):
        config = _config("pages/returns/create_return.json")
        button = _button(config)

        self.assertIn("sr.code = 'ReturnOrderID'", config["load_sql"])
        self.assertIn("'CUSTOMER_RETURN'", button["action"]["sql"])
        self.assertIn("'OPEN'", button["action"]["sql"])
        self.assertIn("active IS TRUE", button["action"]["sql"])
        self.assertEqual(
            button["action"]["on_success"]["navigate"]["page"],
            "return_lines_workbench",
        )
        self.assertEqual(
            button["action"]["on_success"]["navigate"]["params"]["return_id"],
            {"type": "form_field", "value": "txt_return_id"},
        )

    def test_add_return_line_guards_type_lifecycle_owner_and_quantity(self):
        config = _config("pages/returns/add_return_line.json")
        fields = {field.get("name"): field for field in config["form_structure"]}
        action = _button(config)["action"]["sql"]

        self.assertEqual(fields["txt_quantity"]["min"], 1)
        self.assertIn("positive whole number", action)
        self.assertIn("type = 'CUSTOMER_RETURN'", action)
        self.assertIn("FOR UPDATE", action)
        self.assertIn("<> 'OPEN'", action)
        self.assertIn("product_client_id <> owner_client_id", action)
        self.assertIn("gen_random_uuid()", action)
        self.assertIn("type = 'CUSTOMER_RETURN'", config["load_sql"])

    def test_return_lines_workbench_has_complete_child_permissions(self):
        pages = _manifest_pages()
        config = _config("pages/returns/return_lines_workbench.json")

        self.assertEqual(config["type"], "workbench")
        self.assertTrue(config["parameters"]["return_id"]["required"])
        self.assertEqual(config["workbench"]["form"]["page"], "add_return_line")
        self.assertEqual(config["workbench"]["table"]["page"], "return_lines")
        self.assertFalse(config["workbench"]["table"]["show_actions"])
        self.assertEqual(
            config["workbench"]["validation"],
            {
                "source": "form_load",
                "child": "form",
                "field": "txt_return_id",
                "matches_parent_parameter": "return_id",
                "message": "Return was not found or can no longer be changed.",
            },
        )
        for page_name in ("return_lines_workbench", "add_return_line", "return_lines"):
            self.assertEqual(pages[page_name]["roles"], ["shift_manager", "superuser"])

    def test_return_receipt_progress_aggregates_each_line_and_shows_percentage(self):
        config = _config("pages/returns/return_lines.json")
        table = config["elements"]["table"]
        sql = table["sql"]

        self.assertIn("GROUP BY inbound_order_line_id", sql)
        self.assertIn("AS remaining_quantity", sql)
        self.assertIn("AS receiving_percent", sql)
        self.assertIn("AS receipt_status", sql)
        self.assertEqual(table["columns"]["receiving_percent"]["display_type"], "percentage")
        self.assertTrue(table["columns"]["receiving_percent"]["show_progress_bar"])

    def test_return_receipts_combines_history_and_current_inventory_lineage(self):
        config = _config("pages/returns/return_receipt_history.json")
        sql = config["elements"]["table"]["sql"]

        self.assertIn("r.inbound_order_line_id", sql)
        self.assertIn("io.type = 'CUSTOMER_RETURN'", sql)
        self.assertIn("GROUP BY i.receipt_id", sql)
        self.assertIn("AS current_locations", sql)
        self.assertIn("AS current_lots", sql)
        self.assertIn("AS current_expiries", sql)
        self.assertIn("AS disposition_status", sql)
        self.assertIn("'Awaiting Inspection'", sql)
        self.assertNotIn("inbound_shipment", sql)

    def test_close_return_blocks_empty_short_and_over_received_returns(self):
        config = _config("pages/returns/close_return.json")
        action = _button(config)["action"]["sql"]

        self.assertIn("type = 'CUSTOMER_RETURN'", action)
        self.assertIn("FOR UPDATE", action)
        self.assertIn("IF line_count = 0", action)
        self.assertIn("IF received_units < expected_units", action)
        self.assertIn("IF received_units > expected_units", action)
        self.assertIn("UPDATE inbound_orderlines", action)
        self.assertIn("SET status = 'RECEIVED'", action)
        self.assertIn("closure_date = CURRENT_TIMESTAMP", action)
        self.assertEqual(
            _button(config)["action"]["on_success"]["navigate"]["page"],
            "open_returns",
        )


if __name__ == "__main__":
    unittest.main()
