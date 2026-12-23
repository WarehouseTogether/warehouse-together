import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from Web.engine.inventory import service
from Web.models import Allocations, Inventory


class MovementTimestampTest(unittest.TestCase):
    def test_split_movement_keeps_actual_instant_in_london_summer_time(self):
        source = Inventory(condition_code="GOOD", id=1, product_id="SKU", quantity=10, location_id="RECV", container_id="SOURCE")
        received = datetime(2026, 9, 15, 0, 6, 5, tzinfo=ZoneInfo("Europe/London"))
        now = datetime(2026, 9, 14, 23, 6, 6, tzinfo=timezone.utc)
        session = MagicMock()
        session.get_bind.return_value = None
        with patch.object(service, "utc_now", return_value=now):
            moved = service._create_split_from_row(session, source, 2, "SHIP01", "CARTON")
        self.assertEqual((moved.last_moved - received).total_seconds(), 1)
        self.assertEqual(moved.last_moved.astimezone(ZoneInfo("Europe/London")).day, 15)

    def test_whole_allocation_move_writes_aware_timestamps(self):
        allocation = Allocations(id=1, inventory_id=2, quantity=10, status="ALLOCATED")
        source = Inventory(condition_code="GOOD", id=2, product_id="SKU", quantity=10, location_id="RECV", container_id="SOURCE")
        session = MagicMock()

        def query(model):
            result = MagicMock()
            result.with_for_update.return_value = result
            result.populate_existing.return_value = result
            result.filter.return_value = result
            result.first.return_value = allocation if model is Allocations else source
            return result

        session.query.side_effect = query
        with patch.object(service, "_lock_move_locations", return_value={"SHIP01": SimpleNamespace(id="SHIP01")}), patch.object(service.db, "session", session), patch.object(
            service, "_get_location", return_value=SimpleNamespace(id="SHIP01")
        ), patch.object(service, "assert_location_allows_out"), patch.object(
            service, "assert_location_allows_in"
        ), patch.object(service, "_validate_destination_owner_scope"), patch.object(
            service, "_sum_active_allocations", return_value=10
        ), patch.object(service, "_lock_container_contents", return_value={}), patch.object(service, "_explode_if_required"), patch.object(service, "set_inventory_audit_action"):
            service.move_allocated(1, 10, "SHIP01", auto_commit=False)
        self.assertEqual(source.last_moved.utcoffset().total_seconds(), 0)
        self.assertEqual(allocation.last_updated.utcoffset().total_seconds(), 0)
        self.assertEqual(source.location_id, "SHIP01")
