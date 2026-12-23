import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.receiving import service as receiving_service


class ReceiveContainerValidationTest(unittest.TestCase):
    def setUp(self):
        self.conditions = patch("Web.engine.inventory.conditions.validate_condition", side_effect=lambda _session, value: value)
        self.conditions.start()
        self.addCleanup(self.conditions.stop)
        self.qc = patch("Web.engine.inspection.service.start", return_value={"inspection_required": False})
        self.qc.start()
        self.addCleanup(self.qc.stop)
        self.flush = patch.object(receiving_service.db.session, "flush")
        self.flush.start()
        self.addCleanup(self.flush.stop)
        self.locations = patch.object(
            receiving_service, "lock_locations",
            side_effect=lambda _session, ids: {value: SimpleNamespace(id=value) for value in ids},
        )
        self.locations.start()
        self.addCleanup(self.locations.stop)

    def test_inbound_order_receipt_locks_header_and_allows_open_status(self):
        order_line = SimpleNamespace(
            id="IOL-001",
            product_id="PROD-001",
            inbound_order_id="RMA-001",
        )
        inbound_order = SimpleNamespace(id="RMA-001", status="OPEN")
        line_lookup_query = MagicMock()
        line_lookup_query.filter.return_value.first.return_value = order_line
        order_query = MagicMock()
        order_query.filter.return_value.with_for_update.return_value.populate_existing.return_value.first.return_value = inbound_order
        line_lock_query = MagicMock()
        line_lock_query.filter.return_value.with_for_update.return_value.populate_existing.return_value.first.return_value = order_line

        with patch.object(
            receiving_service.db.session,
            "query",
            side_effect=[line_lookup_query, order_query, line_lock_query],
        ) as query:
            result = receiving_service._get_inbound_order_line(
                "IOL-001",
                product_id="PROD-001",
            )

        self.assertIs(result, order_line)
        self.assertEqual(
            query.call_args_list,
            [
                call(receiving_service.InboundOrderLines),
                call(receiving_service.InboundOrders),
                call(receiving_service.InboundOrderLines),
            ],
        )
        order_query.filter.return_value.with_for_update.assert_called_once_with()
        line_lock_query.filter.return_value.with_for_update.assert_called_once_with()

    def test_inbound_order_receipt_rejects_all_terminal_statuses(self):
        for status in ("CANCELLED", "CLOSED", "RECEIVED"):
            with self.subTest(status=status):
                order_line = SimpleNamespace(
                    id="IOL-001",
                    product_id="PROD-001",
                    inbound_order_id="RMA-001",
                )
                inbound_order = SimpleNamespace(id="RMA-001", status=status)
                line_query = MagicMock()
                line_query.filter.return_value.first.return_value = order_line
                order_query = MagicMock()
                order_query.filter.return_value.with_for_update.return_value.populate_existing.return_value.first.return_value = inbound_order

                with patch.object(
                    receiving_service.db.session,
                    "query",
                    side_effect=[line_query, order_query],
                ):
                    with self.assertRaisesRegex(
                        ValueError,
                        rf"Inbound order is {status.lower()} and cannot be received",
                    ):
                        receiving_service._get_inbound_order_line(
                            "IOL-001",
                            product_id="PROD-001",
                        )

    def test_allows_existing_container_in_same_location(self):
        container = SimpleNamespace(
            id="LP01",
            inventory_location_count=1,
            location_id="INB",
            is_empty=False,
        )

        receiving_service._validate_existing_container_for_receipt(container, location_id="INB")

    def test_allows_empty_container_without_location(self):
        container = SimpleNamespace(
            id="LP01",
            inventory_location_count=0,
            location_id=None,
            is_empty=True,
        )

        receiving_service._validate_existing_container_for_receipt(container, location_id="INB")

    def test_blocks_existing_container_in_other_location(self):
        container = SimpleNamespace(
            id="LP01",
            inventory_location_count=1,
            location_id="A01A01",
            is_empty=False,
        )

        with self.assertRaisesRegex(ValueError, "already contains stock in location A01A01"):
            receiving_service._validate_existing_container_for_receipt(container, location_id="INB")

    def test_blocks_non_empty_container_without_single_location(self):
        container = SimpleNamespace(
            id="LP01",
            inventory_location_count=0,
            location_id=None,
            is_empty=False,
        )

        with self.assertRaisesRegex(ValueError, "is not empty and does not have a single location"):
            receiving_service._validate_existing_container_for_receipt(container, location_id="INB")

    def test_blocks_container_split_across_locations(self):
        container = SimpleNamespace(
            id="LP01",
            inventory_location_count=2,
            location_id=None,
            is_empty=False,
        )

        with self.assertRaisesRegex(ValueError, "contains stock in multiple locations"):
            receiving_service._validate_existing_container_for_receipt(container, location_id="INB")

    def test_resolve_receipt_container_creates_missing_when_allowed(self):
        query = MagicMock()
        query.filter.return_value.first.return_value = None

        with patch.object(receiving_service.db.session, "query", return_value=query), patch.object(
            receiving_service, "_upsert_container"
        ) as upsert_container:
            resolved = receiving_service._resolve_receipt_container(
                "LP01",
                location_id="INB",
                allow_create_if_missing=True,
            )

        self.assertEqual(resolved, "LP01")
        upsert_container.assert_called_once_with("LP01")

    def test_receive_blocks_in_locked_location(self):
        with patch.object(receiving_service, "set_inventory_audit_action"), patch.object(
            receiving_service, "_get_product", return_value=SimpleNamespace(id="PROD-001")
        ), patch.object(
            receiving_service, "_validate_quantity"
        ), patch.object(
            receiving_service, "_get_location", return_value=SimpleNamespace(id="LOCK-01")
        ), patch.object(
            receiving_service, "resolve_product_scope", return_value=(SimpleNamespace(), SimpleNamespace())
        ), patch.object(
            receiving_service, "_resolve_receipt_container", return_value=None
        ), patch.object(
            receiving_service, "assert_location_allows_in", side_effect=ValueError("blocked")
        ) as inbound_guard:
            with self.assertRaisesRegex(ValueError, "blocked"):
                receiving_service.receive(product_id="PROD-001", quantity=5, location="LOCK-01")

        inbound_guard.assert_called_once_with(
            receiving_service.db.session,
            "LOCK-01",
            operation="receive stock into this location",
        )

    def test_receive_uses_purchase_order_header_owner(self):
        purchase_order = SimpleNamespace(
            id="PO-001",
            type="PURCHASE_ORDER",
            owner_id="OWNER-1",
            owner=SimpleNamespace(id="OWNER-1", client_id="CLIENT-1"),
        )
        purchase_order_line = SimpleNamespace(
            id="POL-001",
            product_id="PROD-001",
            expected_quantity=10,
            purchase_order=purchase_order,
        )
        product = SimpleNamespace(id="PROD-001", client_id="CLIENT-1")
        client = SimpleNamespace(id="CLIENT-1")
        owner = SimpleNamespace(id="OWNER-1", client_id="CLIENT-1")

        with patch.object(receiving_service, "set_inventory_audit_action"), patch.object(
            receiving_service, "_get_product", return_value=product
        ), patch.object(
            receiving_service, "_validate_quantity"
        ), patch.object(
            receiving_service, "_get_location", return_value=SimpleNamespace(id="INB")
        ), patch.object(
            receiving_service, "assert_location_allows_in"
        ), patch.object(
            receiving_service, "_get_purchase_order_line", return_value=purchase_order_line
        ), patch.object(
            receiving_service, "_validate_purchase_order_line_capacity"
        ), patch.object(
            receiving_service, "resolve_owner", return_value=owner
        ) as resolve_owner_mock, patch.object(
            receiving_service, "resolve_client", return_value=client
        ) as resolve_client_mock, patch.object(
            receiving_service, "ensure_product_belongs_to_client"
        ), patch.object(
            receiving_service, "ensure_owner_belongs_to_client"
        ), patch.object(
            receiving_service, "ensure_product_owner_alignment"
        ), patch.object(
            receiving_service, "_resolve_receipt_container", return_value=None
        ), patch.object(
            receiving_service, "ensure_single_owner_per_product_in_location"
        ), patch.object(
            receiving_service,
            "prepare_receipt_traceability",
            return_value={"lot": None, "expiry_date": None},
        ), patch.object(
            receiving_service.db.session, "add"
        ), patch.object(
            receiving_service.db.session, "commit"
        ):
            receipt = receiving_service.receive(
                product_id="PROD-001",
                quantity=5,
                location="INB",
                purchase_order_line_id="POL-001",
            )

        self.assertEqual(receipt.received_attributes["purchase_order_id"], "PO-001")
        self.assertEqual(receipt.received_attributes["purchase_order_line_id"], "POL-001")
        self.assertEqual(receipt.received_attributes["attributes"], {})
        resolve_owner_mock.assert_called_once_with(client_id="CLIENT-1", owner_id="OWNER-1")
        resolve_client_mock.assert_called_once_with(client_id="CLIENT-1")

    def test_shipment_receipt_validates_linked_po_and_keeps_snapshot(self):
        shipment = SimpleNamespace(id="SHIP-001", client_id="CLIENT-1")
        shipment_line = SimpleNamespace(
            id="SHIP-LINE-001",
            product_id="PROD-001",
            owner_id="OWNER-1",
            expected_quantity=10,
            inbound_order_line_id="IOL-001",
            inbound_shipment=shipment,
        )
        product = SimpleNamespace(id="PROD-001", client_id="CLIENT-1")
        client = SimpleNamespace(id="CLIENT-1")
        owner = SimpleNamespace(id="OWNER-1", client_id="CLIENT-1")

        with patch.object(receiving_service, "set_inventory_audit_action"), patch.object(
            receiving_service, "_get_product", return_value=product
        ), patch.object(
            receiving_service, "_validate_quantity"
        ), patch.object(
            receiving_service, "_get_location", return_value=SimpleNamespace(id="INB")
        ), patch.object(
            receiving_service, "assert_location_allows_in"
        ), patch.object(
            receiving_service, "_get_inbound_shipment_line", return_value=shipment_line
        ), patch.object(
            receiving_service, "_validate_shipment_line_capacity"
        ), patch.object(
            receiving_service, "_get_purchase_order_line", return_value=SimpleNamespace(
                id="IOL-001", expected_quantity=10,
                inbound_order=SimpleNamespace(id="PO-001", type="PURCHASE_ORDER", owner_id="OWNER-1", owner=owner)
            )
        ) as get_purchase_order_line, patch.object(
            receiving_service, "_validate_purchase_order_line_capacity"
        ) as validate_capacity, patch.object(
            receiving_service, "resolve_client", return_value=client
        ), patch.object(
            receiving_service, "resolve_owner", return_value=owner
        ), patch.object(
            receiving_service, "ensure_product_belongs_to_client"
        ), patch.object(
            receiving_service, "ensure_owner_belongs_to_client"
        ), patch.object(
            receiving_service, "ensure_product_owner_alignment"
        ), patch.object(
            receiving_service, "_resolve_receipt_container", return_value="LP01"
        ), patch.object(
            receiving_service, "ensure_single_owner_per_product_in_location"
        ), patch.object(
            receiving_service,
            "prepare_receipt_traceability",
            return_value={"lot": None, "expiry_date": None},
        ), patch.object(
            receiving_service.db.session, "add"
        ), patch.object(
            receiving_service.db.session, "commit"
        ):
            receipt = receiving_service.receive(
                product_id="PROD-001",
                quantity=5,
                location="INB",
                shipment_line_id="SHIP-LINE-001",
                container="LP01",
            )

        get_purchase_order_line.assert_called_once_with("IOL-001", product_id="PROD-001")
        validate_capacity.assert_called_once_with(get_purchase_order_line.return_value, 5)
        self.assertEqual(receipt.received_attributes["purchase_order_id"], "PO-001")
        self.assertEqual(receipt.received_attributes["purchase_order_line_id"], "IOL-001")


if __name__ == "__main__":
    unittest.main()
