import sys
import unittest
import importlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

allocate_orders_module = importlib.import_module("Web.engine.allocation.allocate_orders")


class _FakeQuery:
    def __init__(self, *, first_result=None, scalar_result=None):
        self._first_result = first_result
        self._scalar_result = scalar_result
        self.filter_calls = []

    def filter(self, *_args, **_kwargs):
        self.filter_calls.append(_args)
        return self

    def filter_by(self, **_kwargs):
        return self

    def one(self):
        return self._first_result

    def order_by(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def with_for_update(self, *_args, **_kwargs):
        return self

    def populate_existing(self):
        return self

    def all(self):
        return []

    def first(self):
        return self._first_result

    def scalar(self):
        return self._scalar_result


class AllocationLockGuardTest(unittest.TestCase):
    def test_split_records_the_same_timezone_aware_timestamp_for_both_parts(self):
        split_module = importlib.import_module("Web.engine.allocation.split_allocation")
        from Web.models import utc_now
        allocation = allocate_orders_module.Allocations(id=1, inventory_id=42, quantity=10, status="COMMITTED",
                                                        wave_assignment_id=17)
        with (
            patch.object(split_module.db.session, "query", return_value=_FakeQuery(first_result=allocation)),
            patch.object(split_module.db.session, "add"),
            patch.object(split_module.db.session, "flush"),
        ):
            first, remaining = split_module.split_allocation(1, 2)
        self.assertEqual((first.quantity, remaining.quantity), (2, 8))
        self.assertIsNotNone(first.last_updated.utcoffset())
        self.assertEqual(first.last_updated, remaining.last_updated)
        self.assertEqual(remaining.wave_assignment_id, 17)
        self.assertEqual(remaining.status, first.status)

    def test_cancelled_parent_rejects_allocation_before_searching_stock(self):
        for status, cancelled_at in [("CANCELLED", None), ("NEW", "2026-09-15")]:
            with self.subTest(status=status, cancelled_at=cancelled_at):
                order = SimpleNamespace(status=status, cancelled_at=cancelled_at)
                line = SimpleNamespace(id="LINE", order_id="ORDER")
                with (
                    patch.object(allocate_orders_module.db.session, "query", return_value=_FakeQuery(first_result=order)),
                    patch.object(allocate_orders_module, "_get_stock_by_lt_flag") as search,
                    patch.object(allocate_orders_module.db.session, "add") as add,
                ):
                    success, message = allocate_orders_module._allocate_to_orderline(SimpleNamespace(), line)
                self.assertFalse(success)
                self.assertIn("Cancelled", message)
                search.assert_not_called()
                add.assert_not_called()

    def test_remaining_demand_reads_shared_quantity(self):
        with patch.object(allocate_orders_module.db.session, "query", return_value=_FakeQuery(scalar_result=4)):
            remaining = allocate_orders_module.remaining_orderline_quantity(SimpleNamespace(id="LINE", fulfilment_quantity=10))
        self.assertEqual(remaining, 4)

    def test_fallback_rechecks_candidates_instead_of_using_stale_availability(self):
        line = SimpleNamespace(id="LINE", order_id="ORDER", owner_id="OWNER", product_id="SKU", fulfilment_quantity=10)
        row = SimpleNamespace(id=1, owner_id="OWNER", allocation_type="PICK", allocation_template_id=None)
        order = SimpleNamespace(status="NEW", cancelled_at=None, held_at=None)
        candidate = SimpleNamespace(
            id=42, owner_id="OWNER", product_id="SKU", location_id="BIN", quantity=10, condition_code="GOOD",
        )
        with (
            patch.object(allocate_orders_module.db.session, "query", side_effect=[
                _FakeQuery(first_result=order), _FakeQuery(first_result=line),
                _FakeQuery(first_result=SimpleNamespace(location_lock=None)),  # the candidate's location
            ]),
            patch.object(allocate_orders_module.db.session, "refresh"),
            patch("Web.engine.waves.demand.validate_line_commitments"),
            patch.object(allocate_orders_module, "remaining_orderline_quantity", return_value=10),
            patch.object(allocate_orders_module, "_append_log"),
            patch.object(allocate_orders_module, "_get_stock_by_lt_flag", return_value=[SimpleNamespace(inventory_id=42, available_quantity=10)]),
            # Seven of the ten units were allocated since the search ran: 3 are free when locked.
            patch("Web.engine.allocation.planning.lock_candidates", return_value={42: (candidate, 3, None)}) as lock,
            patch.object(allocate_orders_module.db.session, "add") as add,
        ):
            success, _ = allocate_orders_module._allocate_to_orderline(row, line)
        self.assertFalse(success)
        self.assertEqual(add.call_args.args[0].quantity, 3)
        lock.assert_called_once_with(allocate_orders_module.db.session, [42], "SKU", "OWNER")

    def test_pending_rows_only_fetches_orderline_based_queue_rows(self):
        fake_query = _FakeQuery()

        with patch.object(allocate_orders_module.db.session, "query", return_value=fake_query):
            rows = allocate_orders_module._fetch_pending_rows(batch_size=10)

        self.assertEqual(rows, [])
        self.assertTrue(fake_query.filter_calls)
        combined_filter = " ".join(str(expr) for expr in fake_query.filter_calls[0])
        self.assertIn("allocation_queue.orderline_id IS NOT NULL", combined_filter)

    def test_locked_out_location_is_not_allocatable(self):
        inventory_row = SimpleNamespace(
            id=101,
            product_id="PROD-001",
            owner_id="OWNER-1",
            location_id="BIN-01",
            quantity=10,
            location=SimpleNamespace(
                id="BIN-01",
                location_lock_id=55,
                location_lock=SimpleNamespace(status="ACTIVE", in_lock=False, out_lock=True),
            ),
        )

        queries = [
            _FakeQuery(first_result=inventory_row),
        ]

        def fake_query(*_args, **_kwargs):
            if not queries:
                raise AssertionError("Unexpected extra query")
            return queries.pop(0)

        with patch.object(allocate_orders_module.db.session, "query", side_effect=fake_query):
            locked_row, available_quantity = allocate_orders_module._get_locked_inventory_available_quantity(
                101,
                "PROD-001",
                "OWNER-1",
            )

        self.assertEqual(locked_row, inventory_row)
        self.assertEqual(available_quantity, 0)


if __name__ == "__main__":
    unittest.main()
