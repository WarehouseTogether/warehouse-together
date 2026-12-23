import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from marshmallow import ValidationError


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.api.schemas import PrintPageRequestSchema
from Web.engine.printing.service import build_printable_page_payload


class PrintPageRequestSchemaTest(unittest.TestCase):
    def setUp(self):
        self.schema = PrintPageRequestSchema()

    def test_accepts_printer_id(self):
        payload = self.schema.load({"params": {"carton_id": "C1"}, "printer_id": 7, "copies": 2})
        self.assertEqual(payload["printer_id"], 7)
        self.assertIsNone(payload["printer_code"])
        self.assertEqual(payload["copies"], 2)

    def test_accepts_printer_code(self):
        payload = self.schema.load({"params": {"carton_id": "C1"}, "printer_code": "LABEL01"})
        self.assertEqual(payload["printer_code"], "LABEL01")
        self.assertIsNone(payload["printer_id"])
        self.assertEqual(payload["copies"], 1)

    def test_rejects_both_printer_selectors(self):
        with self.assertRaises(ValidationError):
            self.schema.load({"printer_id": 1, "printer_code": "LABEL01"})

    def test_rejects_missing_printer_selector(self):
        with self.assertRaises(ValidationError):
            self.schema.load({"params": {"carton_id": "C1"}})


class BuildPrintablePagePayloadTest(unittest.TestCase):
    def test_builds_label_payload(self):
        page = SimpleNamespace(name="carton_label", alias="Carton Label", type="label")
        config = {
            "type": "label",
            "header": {"title": "Carton Label"},
            "parameters": {
                "carton_id": {
                    "type": "string",
                    "description": "Carton identifier",
                    "default": None,
                    "ignored": "value",
                }
            },
            "label": {
                "media": {"width_mm": 100, "height_mm": 150, "dpmm": 8, "orientation": "portrait"},
                "printing": {"printer_code": "LABEL01", "copies": 1},
            },
        }

        payload = build_printable_page_payload(page, config)

        self.assertEqual(payload["type"], "label")
        self.assertEqual(payload["title"], "Carton Label")
        self.assertEqual(payload["parameters"]["carton_id"]["type"], "string")
        self.assertEqual(payload["label"]["printing"]["printer_code"], "LABEL01")
        self.assertIsNone(payload["report"])

    def test_builds_report_payload(self):
        page = SimpleNamespace(name="packing_slip", alias="Packing Slip", type="report")
        config = {
            "type": "report",
            "parameters": {"order_id": {"type": "string", "description": "Order to print", "default": None}},
            "report": {"template_html": "<div>Hello</div>"},
        }

        payload = build_printable_page_payload(page, config)

        self.assertEqual(payload["type"], "report")
        self.assertTrue(payload["report"]["has_template_html"])
        self.assertIsNone(payload["label"])


if __name__ == "__main__":
    unittest.main()
