import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from Web.engine.receiving import service


class DeliveryReceiptGuardsTest(unittest.TestCase):
    def setUp(self):
        conditions = patch("Web.engine.inventory.conditions.validate_condition", side_effect=lambda _session, value: value)
        conditions.start()
        self.addCleanup(conditions.stop)

    def test_receipt_rejects_terminal_delivery_headers_even_with_open_lines(self):
        for status in ("CANCELLED", "CLOSED", "RECEIVED", " cancelled "):
            with self.subTest(status=status):
                line = SimpleNamespace(id="SL", product_id="SKU", inbound_shipment_id="SHIP", status="OPEN")
                header = SimpleNamespace(id="SHIP", status=status)
                queries = []
                for result in (line, header):
                    query = MagicMock()
                    query.filter.return_value = query
                    query.with_for_update.return_value = query
                    query.populate_existing.return_value = query
                    query.first.return_value = result
                    queries.append(query)
                with patch.object(service.db.session, "query", side_effect=queries):
                    with self.assertRaisesRegex(ValueError, "Inbound shipment is .* and cannot be received"):
                        service._get_inbound_shipment_line("SL", product_id="SKU")
                queries[1].with_for_update.assert_called_once()
                queries[1].populate_existing.assert_called_once()

    def test_shipment_only_input_cannot_exceed_inferred_purchase_order_capacity(self):
        product = SimpleNamespace(id="SKU", client_id="CLIENT")
        client = SimpleNamespace(id="CLIENT")
        owner = SimpleNamespace(id="OWNER", client_id="CLIENT")
        shipment_line = SimpleNamespace(
            id="SL", owner_id="OWNER", inbound_order_line_id="POL",
            inbound_shipment=SimpleNamespace(client_id="CLIENT"),
        )
        order_line = SimpleNamespace(id="POL", expected_quantity=10)
        with patch.object(service, "set_inventory_audit_action"), patch.object(
            service, "_get_product", return_value=product
        ), patch.object(service, "_get_location", return_value=SimpleNamespace(id="RECV")), patch.object(
            service, "assert_location_allows_in"
        ), patch.object(service, "_get_inbound_shipment_line", return_value=shipment_line), patch.object(
            service, "_validate_shipment_line_capacity", return_value=0
        ), patch.object(service, "resolve_client", return_value=client), patch.object(
            service, "resolve_owner", return_value=owner
        ), patch.object(service, "ensure_product_owner_alignment"), patch.object(
            service, "_get_purchase_order_line", return_value=order_line
        ), patch.object(service, "_get_total_received_for_inbound_order_line", return_value=4), patch.object(
            service.db.session, "add"
        ) as add:
            with self.assertRaisesRegex(ValueError, "exceed inbound order quantity"):
                service.receive("SKU", 7, "RECV", shipment_line_id="SL", receipt_type="SHIPMENT")
        add.assert_not_called()
