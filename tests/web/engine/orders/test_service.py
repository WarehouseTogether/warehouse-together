import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from Web.engine.orders.service import (
    _release_excess_allocations,
    _reconcile_queue_rows,
    _whole_nonnegative_quantity,
    adjust_fulfilment_quantity,
)
from Web.api.schemas import OrderlineSchema
from Web.models import Allocations, AllocationQueue, QueueStatus


class _AdjustmentQuery:
    def __init__(self, *, first=None, scalar=0, rows=None):
        self._first = first
        self._scalar = scalar
        self._rows = list(rows or [])

    def filter(self, *_args):
        return self

    def join(self, *_args):
        return self

    def order_by(self, *_args):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self._first

    def scalar(self):
        return self._scalar

    def all(self):
        return self._rows


class FulfilmentQuantityAdjustmentHelpersTest(unittest.TestCase):
    def test_orderline_schema_exposes_explicit_quantity_meanings(self):
        payload = OrderlineSchema().dump(
            SimpleNamespace(
                id="OL-1",
                order_id="ORD-1",
                product_id="SKU-1",
                owner_id="OWNER-1",
                product=None,
                ordered_quantity=5,
                fulfilment_quantity=4,
                is_shipped=False,
            )
        )

        self.assertEqual(payload["ordered_quantity"], 5)
        self.assertEqual(payload["fulfilment_quantity"], 4)
        self.assertNotIn("quantity", payload)

    def test_quantity_validation_requires_whole_nonnegative_values(self):
        self.assertEqual(_whole_nonnegative_quantity(0, "quantity"), 0)
        self.assertEqual(_whole_nonnegative_quantity("4", "quantity"), 4)
        with self.assertRaisesRegex(ValueError, "whole number"):
            _whole_nonnegative_quantity("4.5", "quantity")
        with self.assertRaisesRegex(ValueError, "negative"):
            _whole_nonnegative_quantity(-1, "quantity")

    def test_queue_reconciliation_caps_demand_and_closes_excess_rows(self):
        rows = [
            SimpleNamespace(
                requested_quantity=3,
                status=QueueStatus.UNPROCESSED,
                log=None,
            ),
            SimpleNamespace(
                requested_quantity=2,
                status=QueueStatus.FAILED,
                log="Allocation failed",
            ),
        ]

        retained = _reconcile_queue_rows(rows, 3, reason="Accepted short")

        self.assertEqual(retained, 3)
        self.assertEqual(rows[0].requested_quantity, 3)
        self.assertEqual(rows[0].status, QueueStatus.UNPROCESSED)
        self.assertEqual(rows[1].status, QueueStatus.COMPLETED)
        self.assertIn("Accepted short", rows[1].log)

    def test_excess_allocation_release_preserves_worked_allocations(self):
        protected = SimpleNamespace(
            id=10,
            quantity=3,
            status="ALLOCATED",
            last_updated=None,
        )
        releasable = SimpleNamespace(
            id=11,
            quantity=4,
            status="ALLOCATED",
            last_updated=None,
        )

        with patch("Web.engine.inventory.service.release_allocations") as release:
            released = _release_excess_allocations(
                "session",
                [releasable, protected],
                2,
                protected_ids={10},
            )

        self.assertEqual(released, 2)
        # Only the unprotected allocation is reduced, by the excess, with no requeue.
        release.assert_called_once_with("session", [(releasable, 2)], requeue=False)

    def test_full_short_can_reduce_fulfilment_to_zero(self):
        orderline = SimpleNamespace(id="OL-1", fulfilment_quantity=5)
        query_results = iter([
            _AdjustmentQuery(first=orderline),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(first=None),
            _AdjustmentQuery(first=None),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
        ])
        session = MagicMock()
        session.query.side_effect = lambda *_args: next(query_results)
        session.execute.return_value.mappings.return_value.all.return_value = []

        result = adjust_fulfilment_quantity(
            "OL-1",
            0,
            reason="Accepted full short",
            session=session,
            commit=False,
            recompute=False,
        )

        self.assertEqual(orderline.fulfilment_quantity, 0)
        self.assertEqual(result["fulfilment_quantity"], 0)
        session.flush.assert_called_once()

    def test_adjustment_locks_queue_before_active_allocations(self):
        orderline = SimpleNamespace(id="OL-1", fulfilment_quantity=5)
        query_results = iter([
            _AdjustmentQuery(first=orderline),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(first=None),
            _AdjustmentQuery(first=None),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(scalar=0),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
            _AdjustmentQuery(rows=[]),
        ])
        queried_entities = []
        session = MagicMock()

        def query(*entities):
            queried_entities.append(entities)
            return next(query_results)

        session.query.side_effect = query
        session.execute.return_value.mappings.return_value.all.return_value = []
        adjust_fulfilment_quantity(
            "OL-1",
            4,
            reason="Accepted short",
            session=session,
            commit=False,
            recompute=False,
        )

        queue_index = next(
            index
            for index, entities in enumerate(queried_entities)
            if len(entities) == 1 and entities[0] is AllocationQueue
        )
        allocation_index = next(
            index
            for index, entities in enumerate(queried_entities)
            if len(entities) == 1 and entities[0] is Allocations
        )
        self.assertLess(queue_index, allocation_index)


if __name__ == "__main__":
    unittest.main()


def test_document_ingestion_preserves_existing_short_pick_package_export():
    from Web.engine.orders import adjust_fulfilment_quantity as public_adjust
    from Web.engine.orders.documents import create_order
    assert public_adjust is adjust_fulfilment_quantity
    assert callable(create_order)
