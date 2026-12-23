import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from Web.engine.shipping import service
from Web.models import Allocations, Inventory, OutboundShipmentLines, OutboundShipments, TaskDetail


class DispatchIdentityTest(unittest.TestCase):
    def _dispatch(self, *, actual_container="CARTON-1", descendants=(), quantity=3):
        shipment = SimpleNamespace(id="SHIP-1", journey_id=None, tracking_reference=None, status="OPEN")
        line = SimpleNamespace(
            id="LINE-1", allocation_id=10, quantity=2, status="OPEN", orderline_id="OL-1",
            wave_assignment_id=None, source_container_id_snapshot="CARTON-1", root_container_id_snapshot="PALLET-1", order_id_snapshot="ORDER-1",
        )
        allocation = SimpleNamespace(id=10, inventory_id=20, quantity=2, status="ALLOCATED", orderline_id="OL-1", wave_assignment_id=None)
        row = SimpleNamespace(id=20, container_id=actual_container, quantity=quantity, location_id="SHIP01", condition_code="GOOD")
        session = MagicMock()
        rows_by_model = {OutboundShipmentLines: [line], Allocations: [allocation], Inventory: [row], TaskDetail: []}

        def query(model):
            result = MagicMock()
            if model is Allocations.id:
                result.filter.return_value.first.return_value = None
                return result
            result.with_for_update.return_value = result
            result.populate_existing.return_value = result
            result.filter.return_value = result
            result.filter_by.return_value = result
            result.join.return_value = result
            result.distinct.return_value = result
            result.order_by.return_value = result
            if model is OutboundShipments:
                result.first.return_value = shipment
            elif model is TaskDetail.id:
                result.first.return_value = None
            elif model is Allocations.id:
                result.first.return_value = None  # Consumed row has no retained historical allocation.
            else:
                result.all.return_value = [("SHIP01",)] if model is Inventory.location_id else rows_by_model[model]
            return result

        session.query.side_effect = query
        self.shipment, self.row, self.line, self.session = shipment, row, line, session
        with patch.object(service.db, "session", session), patch.object(
            service, "_require_open_shipment", return_value=shipment
        ), patch.object(service, "_lock_shippable_orders", return_value={"ORDER-1"}), patch.object(service, "_collect_descendant_container_ids", return_value=list(descendants)), patch.object(
            service, "_validate_ship_from_location"
        ), patch.object(service, "_lock_move_locations"), patch.object(service, "assert_location_allows_out"), patch.object(service, "set_inventory_audit_action"), patch.object(
            service, "_sum_active_allocations", return_value=0
        ), patch.object(service, "_set_orderline_shipped_flags"), patch.object(service, "recompute_for_orderlines"):
            return service.ship_outbound_shipment("SHIP-1")

    def test_relocated_allocation_is_rejected_before_stock_is_consumed(self):
        with self.assertRaisesRegex(ValueError, "container has changed"):
            self._dispatch(actual_container="DIFFERENT-CARTON", descendants=["CARTON-1"])
        self.assertEqual(self.row.quantity, 3)
        self.assertEqual(self.line.status, "OPEN")
        self.assertEqual(self.shipment.status, "OPEN")
        self.session.commit.assert_not_called()

    def test_detached_carton_is_rejected_even_when_allocation_container_is_unchanged(self):
        with self.assertRaisesRegex(ValueError, "registered root container"):
            self._dispatch(descendants=[])
        self.assertEqual(self.row.quantity, 3)
        self.session.commit.assert_not_called()

    def test_unchanged_nested_carton_dispatches(self):
        result = self._dispatch(descendants=["CARTON-1"], quantity=2)
        self.assertEqual(result["shipped_quantity"], 2)
        self.assertEqual(self.row.quantity, 0)
        self.assertEqual(self.line.status, "SHIPPED")
        self.assertEqual(self.shipment.status, "SHIPPED")
        self.session.delete.assert_any_call(self.row)
        self.session.commit.assert_called_once()

    def test_stock_depleted_after_registration_blocks_dispatch(self):
        with self.assertRaisesRegex(ValueError, "does not have enough stock"):
            self._dispatch(descendants=["CARTON-1"], quantity=0)
        self.assertEqual(self.row.quantity, 0)
        self.assertEqual(self.line.status, "OPEN")
        self.assertEqual(self.shipment.status, "OPEN")
        self.session.commit.assert_not_called()

    def test_unregistered_remainder_in_carton_blocks_dispatch(self):
        with self.assertRaisesRegex(ValueError, "not registered on this shipment"):
            self._dispatch(descendants=["CARTON-1"])
        self.assertEqual(self.row.quantity, 3)
        self.assertEqual(self.line.status, "OPEN")
        self.session.commit.assert_not_called()
