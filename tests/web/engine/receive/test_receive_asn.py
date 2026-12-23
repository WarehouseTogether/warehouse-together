import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.receiving import service as receiving_service


class ASNTraceabilityTest(unittest.TestCase):
    def test_maps_pre_advised_traceability(self):
        values = receiving_service._expected_traceability(
            {
                "lot_code": "LOT-1",
                "expiry_date": "2027-03-31",
                "attributes": {"country_of_origin": "GB"},
            }
        )

        self.assertEqual(values["expiry_date"], "2027-03-31")
        self.assertEqual(
            values["lot"],
            {"lot_code": "LOT-1", "attributes": {"country_of_origin": "GB"}},
        )

    def test_serial_pre_advice_is_compared_separately_from_traceability(self):
        # Serial pre-advice is checked against scanned serials, not lot/expiry values.
        expected = receiving_service._expected_traceability({"serial_numbers": ["SER-1"]})
        self.assertEqual(expected, {"expiry_date": None, "lot": None})
        self.assertEqual(
            receiving_service._expected_serials({"serial_numbers": [" SER-1 ", "(21)ser-2"]}),
            ["SER-1", "ser-2"],
        )

    def test_detects_attribute_override(self):
        expected = receiving_service._expected_traceability(
            {"lot_code": "LOT-1", "attributes": {"quality_grade": "A"}}
        )

        self.assertFalse(
            receiving_service._traceability_values_match(
                expected,
                lot={"lot_code": "LOT-1", "attributes": {"quality_grade": "B"}},
            )
        )


class ASNAtomicReceiptTest(unittest.TestCase):
    def _query_side_effect(self, lines, shipment):
        line_query = MagicMock()
        line_query.filter.return_value.order_by.return_value.with_for_update.return_value.all.return_value = lines

        shipment_query = MagicMock()
        shipment_query.filter.return_value.with_for_update.return_value.one.return_value = shipment

        asn_check_query = MagicMock()
        asn_check_query.filter.return_value.filter.return_value.count.return_value = 0
        return [line_query, shipment_query, asn_check_query]

    def test_rolls_back_all_lines_when_one_receipt_fails(self):
        line_1 = SimpleNamespace(
            id="LINE-1",
            inbound_shipment_id="SHIP-1",
            product_id="SKU-1",
            owner_id="OWNER-1",
            inbound_order_line_id=None,
            expected_quantity=5,
            expected_attributes={},
            status="OPEN",
        )
        line_2 = SimpleNamespace(**{**line_1.__dict__, "id": "LINE-2", "product_id": "SKU-2"})
        shipment = SimpleNamespace(id="SHIP-1", status="OPEN", lines=[line_1, line_2])
        queries = self._query_side_effect([line_1, line_2], shipment)
        receipt = SimpleNamespace(received_attributes={}, id="R1")

        with patch.object(receiving_service.db.session, "query", side_effect=queries), patch.object(
            receiving_service, "_get_total_received_for_shipment_line", return_value=0
        ), patch.object(
            receiving_service, "receive", side_effect=[receipt, ValueError("PO capacity exceeded")]
        ), patch.object(
            receiving_service.db.session, "rollback"
        ) as rollback, patch.object(
            receiving_service.db.session, "commit"
        ) as commit:
            with self.assertRaisesRegex(ValueError, "PO capacity exceeded"):
                receiving_service.receive_asn_container(container="ASN-LPN", location="INB")

        rollback.assert_called_once()
        commit.assert_not_called()

    def test_closes_shipment_after_every_line_closes(self):
        line = SimpleNamespace(
            id="LINE-1",
            inbound_shipment_id="SHIP-1",
            product_id="SKU-1",
            owner_id="OWNER-1",
            inbound_order_line_id=None,
            expected_quantity=5,
            expected_attributes={},
            status="OPEN",
        )
        shipment = SimpleNamespace(id="SHIP-1", status="OPEN", lines=[line])
        queries = self._query_side_effect([line], shipment)
        receipt = SimpleNamespace(received_attributes={}, id="R1")

        def close_line(**kwargs):
            line.status = "CLOSED"
            return receipt

        with patch.object(receiving_service.db.session, "query", side_effect=queries), patch.object(
            receiving_service, "_get_total_received_for_shipment_line", return_value=0
        ), patch.object(
            receiving_service, "receive", side_effect=close_line
        ), patch.object(
            receiving_service.db.session, "commit"
        ) as commit:
            result = receiving_service.receive_asn_container(container="ASN-LPN", location="INB")

        self.assertEqual(result, [receipt])
        self.assertEqual(shipment.status, "CLOSED")
        commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
