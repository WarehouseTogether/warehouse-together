import json
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(relative_path):
    with (CATALOG_ROOT / relative_path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _button(config):
    return next(field for field in config["form_structure"] if field.get("type") == "button")


class InboundSchedulePageConfigTest(unittest.TestCase):
    def test_edit_inbound_shipment_saves_through_schedule_patch(self):
        config = _config("pages/receiving/edit_inbound_shipment.json")
        button = _button(config)
        rest = button["action"]["request"]

        self.assertNotIn("action_sql", button)
        self.assertEqual(rest["method"], "PATCH")
        self.assertEqual(rest["url"], "/api/inbound-shipments/{shipment_id}")
        self.assertEqual(
            rest["path_mapping"]["shipment_id"],
            {"type": "url_param", "value": "shipment_id"},
        )
        self.assertEqual(
            rest["json_mapping"],
            {
                "client_id": {"type": "form_field", "value": "client_id"},
                "indicative_quantity": {"type": "form_field", "value": "indicative_quantity"},
                "planned_end_at": {"type": "form_field", "value": "planned_end_at"},
                "planned_start_at": {"type": "form_field", "value": "planned_start_at"},
                "receiving_slot_id": {"type": "form_field", "value": "receiving_slot_id"},
                "reference": {"type": "form_field", "value": "txt_reference"},
                "status": {"type": "form_field", "value": "sel_status"},
                "type": {"type": "form_field", "value": "sel_type"},
            },
        )

    def test_scheduled_create_uses_validated_api_and_link_retains_slot_guard(self):
        action = _button(_config("pages/receiving/add_scheduled_inbound_shipment.json"))["action"]
        create = action["request"]
        self.assertNotIn("sql", action)
        self.assertEqual((create["method"], create["url"]), ("POST", "/api/inbound-shipments"))
        for name in ("receiving_slot_id", "planned_start_at", "planned_end_at"):
            self.assertEqual(create["json_mapping"][name], {"type": "form_field", "value": name})
        link = _config("pages/receiving/schedule_existing_inbound_shipment.json")
        link_sql = link["elements"]["table"]["buttons"]["btn_link_to_slot"]["action"]["sql"]

        self.assertIn("Receiving slot is already booked by", link_sql)
        self.assertIn("receiving_slot_id = v_slot_id", link_sql)
        self.assertIn("v_slot_id IS NOT NULL", link_sql)

    def test_scheduled_create_passes_stable_identifier_and_reference(self):
        create = _button(_config("pages/receiving/add_scheduled_inbound_shipment.json"))["action"]["request"]

        self.assertEqual(create["json_mapping"]["id"], {"type": "form_field", "value": "txt_id"})
        self.assertEqual(create["json_mapping"]["reference"], {"type": "form_field", "value": "txt_reference"})

    def test_link_existing_keeps_target_start_separate_from_row_data(self):
        link = _config("pages/receiving/schedule_existing_inbound_shipment.json")
        table = link["elements"]["table"]

        self.assertIn("existing_planned_start_at", table["columns"])
        self.assertNotIn("planned_start_at", table["columns"])
        self.assertIn("i.planned_start_at AS existing_planned_start_at", table["sql"])

    def test_link_existing_can_recover_partially_scheduled_shipments(self):
        link = _config("pages/receiving/schedule_existing_inbound_shipment.json")
        table = link["elements"]["table"]
        action_sql = table["buttons"]["btn_link_to_slot"]["action"]["sql"]

        self.assertIn("i.receiving_slot_id IS NULL OR i.planned_start_at IS NULL", table["sql"])
        self.assertIn("receiving_slot_id IS NULL OR planned_start_at IS NULL", action_sql)


if __name__ == "__main__":
    unittest.main()
