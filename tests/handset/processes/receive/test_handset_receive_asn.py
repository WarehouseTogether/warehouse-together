import sys
import unittest
from pathlib import Path


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Receive import receive_asn


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.prompts = []
        self.alerts = []

    async def handset_input(self, prompt, type="input", options=None):
        self.prompts.append((prompt, type, options))
        return self.responses.pop(0)

    async def alert(self, message, **request_fields):
        self.alerts.append(str(message))


class ReceiveASNHandsetTest(unittest.IsolatedAsyncioTestCase):
    def test_filters_only_open_lines_on_scanned_container(self):
        shipment = {
            "lines": [
                {"id": "1", "container_number": "LPN-1", "status": "OPEN", "remaining_quantity": 4},
                {"id": "2", "container_number": "LPN-1", "status": "CLOSED", "remaining_quantity": 0},
                {"id": "3", "container_number": "LPN-2", "status": "OPEN", "remaining_quantity": 2},
            ]
        }

        self.assertEqual([line["id"] for line in receive_asn._receivable_lines(shipment, "lpn-1")], ["1"])

    def test_summary_shows_expected_received_and_proposed(self):
        summary = receive_asn.build_summary(
            {"reference": "ASN-1", "client_id": "CLIENT-1"},
            "LPN-1",
            [{
                "product_id": "SKU-1",
                "product": {"description": "Widget"},
                "expected_quantity": 10,
                "received_quantity": 4,
                "remaining_quantity": 6,
                "expected_attributes": {"lot_code": "LOT-1"},
            }],
        )

        self.assertIn("SKU-1 - Widget | Exp 10 | Rcvd 4 | Now 6", summary)
        self.assertIn("Lot: LOT-1", summary)

    async def test_adjust_quantity_blocks_over_receipt(self):
        client = _FakeClient(["7", "5"])
        lines = [{"product_id": "SKU-1", "remaining_quantity": 5}]

        adjusted = await receive_asn._adjust_quantities(client, lines, True)

        self.assertEqual(adjusted[0]["proposed_quantity"], 5)
        self.assertIn("between 1 and 5", client.alerts[0])

    async def test_pre_advised_values_become_receipt_payload(self):
        client = _FakeClient()
        payloads = await receive_asn._prepare_line_payloads(
            client,
            None,
            [{
                "id": "LINE-1",
                "product_id": "SKU-1",
                "remaining_quantity": 3,
                "expected_attributes": {
                    "lot_code": "LOT-1",
                    "expiry_date": "2027-03-31",
                    "attributes": {"origin": "GB"},
                },
            }],
            use_pre_advised_attributes=True,
            confirm_pre_advised_attributes=False,
            allow_attribute_override=False,
        )

        self.assertEqual(payloads[0]["quantity"], 3)
        self.assertEqual(payloads[0]["expiry_date"], "2027-03-31")
        self.assertEqual(payloads[0]["lot"]["attributes"], {"origin": "GB"})


if __name__ == "__main__":
    unittest.main()
