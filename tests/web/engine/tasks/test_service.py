import importlib
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.tasks import service as task_service
from Web.models import (
    AllocationQueue,
    AreaZones,
    Allocations,
    Locations,
    Orderlines,
    QueueStatus,
    TaskDetail,
    TaskHeader,
)


allocation_module = importlib.import_module("Web.engine.allocation.allocate_orders")


class _FakeQuery:
    def __init__(self, result):
        self._result = result
        self.for_update_calls = 0

    def join(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return self._result

    def populate_existing(self):
        return self

    def with_for_update(self, *args, **kwargs):
        self.for_update_calls += 1
        return self

    def scalar(self):
        if isinstance(self._result, list):
            return 0
        return self._result

    def all(self):
        return self._result if isinstance(self._result, list) else []

    def update(self, *args, **kwargs):
        return 0


class _FakeSession:
    def get(self, model, identity):
        return SimpleNamespace(id=identity, status="ALLOCATED")

    def __init__(self, existing_header=None):
        self._existing_header = existing_header
        self.added = []
        self._next_id = 9000

    def query(self, model):
        if model is TaskHeader:
            return _FakeQuery(self._existing_header)
        raise AssertionError(f"Unexpected query model: {model}")

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                self._next_id += 1
                obj.id = self._next_id

    def commit(self):
        pass

    def rollback(self):
        pass


class _BatchSession:
    def get(self, model, identity):
        return SimpleNamespace(id=identity, status="ALLOCATED")

    def __init__(self, details):
        self.details = details
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    def query(self, model):
        if model is TaskDetail:
            return _FakeQuery(self.details)
        return _FakeQuery(0)

    def add(self, obj):
        pass

    def flush(self):
        self.flushes += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class _ShortReallocationSession:
    def __init__(
        self,
        orderline,
        candidate_locations=None,
        *,
        header=None,
        max_sequence=0,
        area_zone_ids=None,
    ):
        self.orderline = orderline
        self.candidate_locations = list(candidate_locations or [])
        self.header = header or SimpleNamespace(
            id=101,
            priority=45,
            equipment_id="TROLLEY-1",
            task_subtype="CONTAINER_PICK",
            status="IN_PROGRESS",
            container_id="TOTE-1",
            user_id=7,
            notes=None,
        )
        self.max_sequence = max_sequence
        self.area_zone_ids = list(area_zone_ids or [])
        self.added = []
        self._next_id = 9100
        self.header_query = _FakeQuery(self.header)

    def query(self, model):
        if model is Locations:
            return _FakeQuery(self.candidate_locations.pop(0) if self.candidate_locations else None)
        if model is Orderlines:
            return _FakeQuery(self.orderline)
        if model is TaskHeader:
            return self.header_query
        if model is AreaZones.zone_id:
            return _FakeQuery([(zone_id,) for zone_id in self.area_zone_ids])
        if "max(" in str(model).lower():
            return _FakeQuery(self.max_sequence)
        raise AssertionError(f"Unexpected query model: {model}")

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                self._next_id += 1
                obj.id = self._next_id


class _FinalizeQuery:
    def __init__(self, *, scalar_value=0, rows=None):
        self.scalar_value = scalar_value
        self.rows = list(rows or [])

    def filter(self, *args, **kwargs):
        return self

    def scalar(self):
        return self.scalar_value

    def all(self):
        return list(self.rows)

    def first(self):
        return self.rows[0] if self.rows else None


class _FinalizeSession:
    def __init__(self, header, details, open_count=0):
        self.header = header
        self.details = details
        self.open_count = open_count
        self.query_count = 0

    def query(self, model):
        self.query_count += 1
        if model is TaskHeader:
            return _FinalizeQuery()
        if self.query_count == 2:
            return _FinalizeQuery(scalar_value=self.open_count)
        return _FinalizeQuery(rows=self.details)


def _source(location="A-01-01", container="LPN-1", lot_id=10, lot_code="LOT-1"):
    return SimpleNamespace(
        id=800 + lot_id,
        location_id=location,
        container_id=container,
        owner_id="OWNER-1",
        lot_id=lot_id,
        expiry_date=None,
        lot=SimpleNamespace(lot_code=lot_code, attributes={"grade": "A"}),
    )


def _batch_detail(detail_id, header, sequence, qty, allocation_id):
    detail = TaskDetail(
        id=detail_id,
        task_header_id=header.id,
        sequence=sequence,
        status="IN_PROGRESS",
        product_id="SKU-1",
        planned_quantity=qty,
        actual_quantity=0,
        allocation_id=allocation_id,
        to_container_id="BULK-1",
        orderline_id=f"OL-{detail_id}",
    )
    detail.header = header
    return detail


def _per_candidate_locks(session, inventory_ids, product_id, owner_id):
    """Feed the shared planner from the per-candidate lock these tests mock."""
    lookup = allocation_module._get_locked_inventory_available_quantity
    locked = {}
    for inventory_id in inventory_ids:
        row, free = lookup(inventory_id, product_id, owner_id, skip_locked=True, session=session)
        if row is not None:
            locked[int(inventory_id)] = (row, free, None)
    return locked


class ShortPickCountTaskHelpersTest(unittest.TestCase):
    def setUp(self):
        # These unit fixtures represent standalone tasks; wave joins are covered
        # against PostgreSQL in test_task_execution_postgres.py.
        guard = patch.object(task_service, "assert_task_wave_released")
        guard.start()
        self.addCleanup(guard.stop)
        planner_locks = patch("Web.engine.allocation.planning.lock_candidates", side_effect=_per_candidate_locks)
        planner_locks.start()
        self.addCleanup(planner_locks.stop)
        lock = patch.object(task_service, "lock_pick_commitments")
        lock.start()
        self.addCleanup(lock.stop)

    def test_short_pick_cannot_be_accepted_and_reallocated(self):
        with self.assertRaisesRegex(ValueError, "both accepted and reallocated"):
            task_service.short_pick_step(
                detail_id=1,
                user_id=7,
                actual_qty=1,
                reallocate_short=True,
                accept_short_as_fulfilment=True,
            )

    def test_short_reallocation_reuses_template_without_unrestricted_fallback(self):
        queue_entry = SimpleNamespace(
            allocation_template=SimpleNamespace(is_active=True, sequences=[]),
        )
        source_allocation = SimpleNamespace(allocation_queue=queue_entry)

        with patch.object(allocation_module, "_get_stock_by_lt_flag") as fallback:
            candidate_steps = task_service._short_reallocation_candidate_steps(
                object(),
                source_allocation=source_allocation,
                product_id="SKU-1",
                owner_id="OWNER-1",
            )

        self.assertEqual(candidate_steps, [])
        fallback.assert_not_called()

    def test_manual_short_reallocation_caps_the_fallback_stock_search(self):
        source_allocation = SimpleNamespace(allocation_queue=None)
        stock_row = SimpleNamespace(inventory_id=501)
        candidate_session = object()

        with patch.object(
            allocation_module,
            "_get_stock_by_lt_flag",
            return_value=[stock_row],
        ) as fallback:
            candidate_steps = task_service._short_reallocation_candidate_steps(
                candidate_session,
                source_allocation=source_allocation,
                product_id="SKU-1",
                owner_id="OWNER-1",
            )

        self.assertEqual(candidate_steps, [([501], "CONTINUE_IF_REMAINING", False)])
        fallback.assert_called_once_with(
            "SKU-1",
            "OWNER-1",
            "pick_from",
            timeout_cap_ms=task_service.INLINE_SHORT_REALLOCATION_TIMEOUT_MS,
            session=candidate_session,
        )

    def test_short_reallocation_caps_allocation_rule_execution_time(self):
        rule = SimpleNamespace(is_active=True)
        queue_entry = SimpleNamespace(
            allocation_template=SimpleNamespace(
                is_active=True,
                sequences=[
                    SimpleNamespace(
                        sequence=1,
                        allocation_search_rule=rule,
                        progression_mode="CONTINUE_IF_REMAINING",
                        must_fully_allocate=False,
                    )
                ],
            ),
        )
        source_allocation = SimpleNamespace(allocation_queue=queue_entry)
        candidate_session = object()

        with patch.object(
            allocation_module,
            "_execute_allocation_search_rule",
            return_value=[501],
        ) as execute_rule:
            candidate_steps = task_service._short_reallocation_candidate_steps(
                candidate_session,
                source_allocation=source_allocation,
                product_id="SKU-1",
                owner_id="OWNER-1",
            )

        self.assertEqual(candidate_steps, [([501], "CONTINUE_IF_REMAINING", False)])
        execute_rule.assert_called_once_with(
            queue_entry,
            rule,
            timeout_cap_ms=task_service.INLINE_SHORT_REALLOCATION_TIMEOUT_MS,
            session=candidate_session,
        )

    def test_inline_reallocation_timeout_and_lock_contention_are_retryable(self):
        for sqlstate in ("57014", "55P03"):
            error = SimpleNamespace(orig=SimpleNamespace(sqlstate=sqlstate))
            self.assertTrue(task_service._is_retryable_inline_reallocation_error(error))

        other_error = SimpleNamespace(orig=SimpleNamespace(sqlstate="23505"))
        self.assertFalse(task_service._is_retryable_inline_reallocation_error(other_error))

    def test_short_reallocation_creates_ordinary_picker_owned_pick_work(self):
        replacement_location = SimpleNamespace(
            id="A-02",
            zone_id="ZONE-A",
            location_type=SimpleNamespace(pick_from=True),
        )
        orderline = SimpleNamespace(id="OL-1", owner_id="OWNER-1")
        header = SimpleNamespace(
            id=101,
            priority=45,
            equipment_id="TROLLEY-1",
            task_subtype="CONTAINER_PICK",
            status="IN_PROGRESS",
            container_id="TOTE-1",
            user_id=7,
            notes=None,
        )
        session = _ShortReallocationSession(
            orderline,
            candidate_locations=[replacement_location],
            header=header,
            max_sequence=7,
        )
        detail = SimpleNamespace(
            id=102,
            product_id="SKU-1",
            orderline_id="OL-1", wave_assignment_id=None,
        )
        source_allocation = SimpleNamespace(
            allocation_type="PICK",
            move_type="PICK",
            allocation_queue_id=77,
        )
        source_inventory = SimpleNamespace(location_id="A-01")
        replacement_inventory = SimpleNamespace(
            id=501,
            location_id="A-02",
            container_id="LPN-2",
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            return_value=(replacement_inventory, 8),
        ) as available_quantity:
            result = task_service._try_reallocate_short(
                session,
                detail=detail,
                header=header,
                source_allocation=source_allocation,
                source_inventory=source_inventory,
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
            )

        self.assertTrue(result["short_reallocated"])
        self.assertIsNone(result["short_reallocation_area_id"])
        self.assertEqual(result["short_reallocation_task_header_id"], 101)
        self.assertEqual(result["short_reallocation_source_locations"], ["A-02"])

        self.assertFalse(any(isinstance(obj, TaskHeader) for obj in session.added))
        replacement_allocation = next(obj for obj in session.added if isinstance(obj, Allocations))
        replacement_detail = next(obj for obj in session.added if isinstance(obj, TaskDetail))
        self.assertEqual(replacement_allocation.inventory_id, 501)
        self.assertEqual(replacement_allocation.quantity, 5)
        self.assertEqual(replacement_allocation.orderline_id, "OL-1")
        self.assertEqual(replacement_detail.task_header_id, 101)
        self.assertEqual(replacement_detail.sequence, 8)
        self.assertEqual(replacement_detail.to_location_id, "TROLLEY-LOC")
        self.assertEqual(replacement_detail.to_container_id, "TOTE-1")
        self.assertEqual(replacement_detail.reallocated_from_task_detail_id, 102)
        self.assertEqual(session.header_query.for_update_calls, 1)
        # The shorted location is excluded by the shared planner, after locking.
        available_quantity.assert_called_once_with(
            501,
            "SKU-1",
            "OWNER-1",
            skip_locked=True,
            session=session,
        )

    def test_short_reallocation_rejects_a_different_tote(self):
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
        ) as candidate_steps:
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="OTHER-TOTE",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(session.added, [])
        candidate_steps.assert_not_called()

    def test_short_reallocation_does_not_reuse_the_shorted_location(self):
        orderline = SimpleNamespace(id="OL-1", owner_id="OWNER-1")
        session = _ShortReallocationSession(orderline)
        source_inventory = SimpleNamespace(location_id="A-01")
        same_location_inventory = SimpleNamespace(
            id=501,
            location_id="A-01",
            container_id="LPN-OTHER",
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            return_value=(same_location_inventory, 20),
        ):
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=source_inventory,
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(session.added, [])

    def test_short_reallocation_area_excludes_locations_outside_mapped_zones(self):
        replacement_location = SimpleNamespace(
            id="B-02",
            zone_id="ZONE-B",
            location_type=SimpleNamespace(pick_from=True),
        )
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            candidate_locations=[replacement_location],
            header=SimpleNamespace(
                id=101,
                priority=45,
                equipment_id="TROLLEY-1",
                task_subtype=None,
                status="IN_PROGRESS",
                container_id="TOTE-1",
                user_id=7,
                notes=None,
            ),
            area_zone_ids=["ZONE-A", "ZONE-C"],
        )
        replacement_inventory = SimpleNamespace(
            id=501,
            location_id="B-02",
            container_id="LPN-2",
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            return_value=(replacement_inventory, 8),
        ):
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
                requested_area_id="PICK-FACE",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(result["short_reallocation_area_id"], "PICK-FACE")
        self.assertEqual(session.added, [])

    def test_short_reallocation_area_does_not_skip_preferred_outside_stock(self):
        outside_location = SimpleNamespace(
            id="B-02",
            zone_id="ZONE-B",
            location_type=SimpleNamespace(pick_from=True),
        )
        inside_location = SimpleNamespace(
            id="A-02",
            zone_id="ZONE-A",
            location_type=SimpleNamespace(pick_from=True),
        )
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            candidate_locations=[outside_location, inside_location],
            area_zone_ids=["ZONE-A"],
        )
        outside_inventory = SimpleNamespace(
            id=501,
            location_id="B-02",
            container_id="LPN-OUTSIDE",
        )
        inside_inventory = SimpleNamespace(
            id=502,
            location_id="A-02",
            container_id="LPN-INSIDE",
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501, 502], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            side_effect=[(outside_inventory, 5), (inside_inventory, 5)],
        ) as available_quantity:
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
                requested_area_id="PICK-FACE",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertIn("outside area PICK-FACE", result["short_reallocation_message"])
        # Both candidates are locked in one batch; only the preferred one is planned.
        self.assertEqual(available_quantity.call_count, 2)
        self.assertEqual(session.added, [])

    def test_short_reallocation_area_can_span_multiple_zones(self):
        header = SimpleNamespace(
            id=101,
            priority=45,
            equipment_id="TROLLEY-1",
            task_subtype="CONTAINER_PICK",
            status="IN_PROGRESS",
            container_id="TOTE-1",
            user_id=7,
            notes=None,
        )
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            candidate_locations=[
                SimpleNamespace(
                    id="A-02",
                    zone_id="ZONE-A",
                    location_type=SimpleNamespace(pick_from=True),
                ),
                SimpleNamespace(
                    id="B-02",
                    zone_id="ZONE-B",
                    location_type=SimpleNamespace(pick_from=True),
                ),
            ],
            header=header,
            max_sequence=11,
            area_zone_ids=["ZONE-A", "ZONE-B"],
        )
        first_inventory = SimpleNamespace(id=501, location_id="A-02", container_id="LPN-2")
        second_inventory = SimpleNamespace(id=502, location_id="B-02", container_id="LPN-3")

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501, 502], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            side_effect=[(first_inventory, 2), (second_inventory, 3)],
        ):
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
                requested_area_id="PICK-FACE",
            )

        self.assertTrue(result["short_reallocated"])
        self.assertEqual(result["short_reallocation_area_id"], "PICK-FACE")
        self.assertEqual(result["short_reallocation_source_locations"], ["A-02", "B-02"])
        self.assertFalse(any(isinstance(obj, TaskHeader) for obj in session.added))
        details = [obj for obj in session.added if isinstance(obj, TaskDetail)]
        self.assertEqual([current.task_header_id for current in details], [101, 101])
        self.assertEqual([current.sequence for current in details], [12, 13])

    def test_short_reallocation_requires_full_quantity_before_creating_rows(self):
        replacement_inventory = SimpleNamespace(
            id=501,
            location_id="A-02",
            container_id="LPN-2",
        )
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            candidate_locations=[
                SimpleNamespace(
                    id="A-02",
                    zone_id="ZONE-A",
                    location_type=SimpleNamespace(pick_from=True),
                )
            ],
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501], "CONTINUE_IF_REMAINING", False)],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            return_value=(replacement_inventory, 4),
        ):
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(session.added, [])

    def test_short_reallocation_decline_says_when_candidate_stock_was_busy(self):
        session = _ShortReallocationSession(SimpleNamespace(id="OL-1", owner_id="OWNER-1"))
        busy_plan = SimpleNamespace(lines=[], locations={}, remaining=5, stopped_at=None, skipped_in_use=2)

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[([501, 502], "CONTINUE_IF_REMAINING", False)],
        ), patch("Web.engine.allocation.planning.plan_candidates", return_value=busy_plan):
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(allocation_type="PICK", move_type="PICK", allocation_queue_id=77),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(result["short_reallocation_skipped_in_use"], 2)
        self.assertIn("in use by another operation", result["short_reallocation_message"])

    def test_unknown_area_does_not_fall_back_to_unrestricted_reallocation(self):
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            area_zone_ids=[],
        )

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
        ) as candidate_steps, patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
        ) as available_quantity:
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
                requested_area_id="MISSING-AREA",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(result["short_reallocation_area_id"], "MISSING-AREA")
        self.assertEqual(session.added, [])
        candidate_steps.assert_not_called()
        available_quantity.assert_not_called()

    def test_failed_full_reallocation_requeues_the_entire_shortage(self):
        header = SimpleNamespace(
            id=101,
            task_type="PICK",
            status="IN_PROGRESS",
            user_id=7,
            priority=45,
            equipment_id="TROLLEY-1",
            container_id="TOTE-1",
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=102,
            header=header,
            task_header_id=101,
            allocation_id=501,
            planned_quantity=5,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-1",
            from_location_id="A-01",
            from_container_id="LPN-1",
            to_location_id="TROLLEY-LOC",
            to_container_id="TOTE-1",
            orderline_id="OL-1", wave_assignment_id=None,
        )
        source_allocation = SimpleNamespace(
            id=501,
            status="ALLOCATED",
            last_updated=None,
            allocation_queue_id=77,
            allocation_queue=SimpleNamespace(allocation_template_id=88),
        )
        source_inventory = SimpleNamespace(location_id="A-01", container_id="LPN-1")

        class ShortSession(_FakeSession):
            def __init__(self):
                super().__init__()
                self.nested_calls = 0

            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                raise AssertionError(f"Unexpected query model: {model}")

            def begin_nested(self):
                self.nested_calls += 1
                return nullcontext()

        session = ShortSession()
        failed_result = {
            "short_reallocated": False,
            "short_reallocation_task_header_id": None,
            "short_reallocation_task_detail_ids": [],
            "short_reallocation_area_id": "PICK-FACE",
            "short_reallocation_source_locations": [],
            "short_reallocation_message": "No full replacement was available.",
        }

        with patch.object(task_service.db, "session", session), patch.object(
            task_service,
            "_get_allocation_source",
            return_value=(source_allocation, source_inventory),
        ), patch.object(
            task_service,
            "_try_reallocate_short",
            return_value=failed_result,
        ), patch.object(
            task_service,
            "_requeue_short_pick_quantity",
        ) as requeue, patch.object(
            task_service,
            "finalize_task_header",
            return_value=False,
        ), patch.object(
            task_service,
            "recompute_for_tasks",
        ), patch.object(
            task_service,
            "_release_active_allocations",
        ) as release:
            result = task_service.short_pick_step(
                detail_id=102,
                user_id=7,
                actual_qty=0,
                to_location_id="TROLLEY-LOC",
                to_container_id="TOTE-1",
                reallocate_short=True,
                reallocate_short_area_id="PICK-FACE",
            )

        self.assertEqual(detail.status, "SHORT")
        self.assertEqual(header.status, "IN_PROGRESS")
        self.assertFalse(result["short_reallocated"])
        self.assertEqual(session.nested_calls, 1)
        release.assert_called_once_with(session, [source_allocation.id])
        requeue.assert_called_once_with(
            session,
            detail=detail,
            header=header,
            short_qty=5,
            allocation_template_id=88,
        )

    def test_shortage_requeue_locks_orderline_and_existing_queue(self):
        orderline = SimpleNamespace(id="OL-1")
        existing_queue = SimpleNamespace(
            requested_quantity=3,
            allocation_template_id=None,
            status=QueueStatus.UNPROCESSED,
        )

        class RequeueSession:
            def __init__(self):
                self.orderline_query = _FakeQuery(orderline)
                self.queue_query = _FakeQuery(existing_queue)

            def flush(self):
                pass

            def execute(self, statement):
                return SimpleNamespace(mappings=lambda: SimpleNamespace(one=lambda: {"unallocated_quantity": 5}))

            def query(self, model):
                if model is Orderlines:
                    return self.orderline_query
                if model is AllocationQueue:
                    return self.queue_query
                raise AssertionError(f"Unexpected query model: {model}")

            def add(self, obj):
                raise AssertionError(f"Existing queue should be reused, got {obj}")

        session = RequeueSession()
        task_service._requeue_short_pick_quantity(
            session,
            detail=SimpleNamespace(
                orderline_id="OL-1", wave_assignment_id=None,
                product_id="SKU-1",
            ),
            header=SimpleNamespace(priority=45),
            short_qty=5,
            allocation_template_id=88,
        )

        self.assertEqual(existing_queue.requested_quantity, 5)
        self.assertEqual(existing_queue.allocation_template_id, 88)
        self.assertEqual(session.orderline_query.for_update_calls, 1)
        self.assertEqual(session.queue_query.for_update_calls, 1)

    def test_short_reallocation_honours_template_stop_on_match_progression(self):
        first_location = SimpleNamespace(
            id="A-02",
            zone_id="ZONE-A",
            location_type=SimpleNamespace(pick_from=True),
        )
        session = _ShortReallocationSession(
            SimpleNamespace(id="OL-1", owner_id="OWNER-1"),
            candidate_locations=[first_location],
        )
        first_inventory = SimpleNamespace(id=501, location_id="A-02", container_id="LPN-2")
        second_inventory = SimpleNamespace(id=502, location_id="A-03", container_id="LPN-3")

        with patch.object(
            task_service,
            "_short_reallocation_candidate_steps",
            return_value=[
                ([501], "STOP_ON_MATCH", False),
                ([502], "CONTINUE_IF_REMAINING", False),
            ],
        ), patch.object(
            allocation_module,
            "_get_locked_inventory_available_quantity",
            side_effect=[(first_inventory, 2), (second_inventory, 5)],
        ) as available_quantity:
            result = task_service._try_reallocate_short(
                session,
                detail=SimpleNamespace(id=102, product_id="SKU-1", orderline_id="OL-1", wave_assignment_id=None),
                header=session.header,
                source_allocation=SimpleNamespace(
                    allocation_type="PICK",
                    move_type="PICK",
                    allocation_queue_id=77,
                ),
                source_inventory=SimpleNamespace(location_id="A-01"),
                short_qty=5,
                user_id=7,
                destination_location_id="TROLLEY-LOC",
                destination_container_id="TOTE-1",
            )

        self.assertFalse(result["short_reallocated"])
        self.assertEqual(available_quantity.call_count, 1)
        self.assertEqual(session.added, [])

    def test_finalize_task_header_requires_actual_quantity_for_completed_detail(self):
        header = TaskHeader(id=101, status="IN_PROGRESS")
        detail = TaskDetail(id=102, task_header_id=101, status="COMPLETE", actual_quantity=None)

        with self.assertRaisesRegex(ValueError, "actual_quantity"):
            task_service.finalize_task_header(_FinalizeSession(header, [detail]), header)

        self.assertEqual(header.status, "IN_PROGRESS")
        self.assertIsNone(header.completed_at)

    def test_short_detail_with_appended_replacement_keeps_header_in_progress(self):
        header = TaskHeader(id=102, status="IN_PROGRESS")
        original = TaskDetail(
            id=103,
            task_header_id=102,
            sequence=1,
            status="SHORT",
            actual_quantity=2,
        )
        replacement = TaskDetail(
            id=104,
            task_header_id=102,
            sequence=2,
            status="IN_PROGRESS",
            actual_quantity=0,
        )

        finalized = task_service.finalize_task_header(
            _FinalizeSession(header, [original, replacement], open_count=1),
            header,
        )

        self.assertFalse(finalized)
        self.assertEqual(original.status, "SHORT")
        self.assertEqual(header.status, "IN_PROGRESS")
        self.assertIsNone(header.completed_at)

    def test_finalize_task_header_is_idempotent_and_uses_aware_timestamp(self):
        header = TaskHeader(id=103, status="IN_PROGRESS")
        detail = TaskDetail(id=104, task_header_id=103, status="COMPLETE", actual_quantity=3)
        session = _FinalizeSession(header, [detail])

        self.assertTrue(task_service.finalize_task_header(session, header))
        first_completed_at = header.completed_at
        self.assertEqual(header.status, "COMPLETE")
        self.assertIsNotNone(first_completed_at.tzinfo)

        self.assertTrue(task_service.finalize_task_header(session, header))
        self.assertEqual(header.completed_at, first_completed_at)

    def test_short_retry_is_idempotent_and_does_not_move_inventory(self):
        header = SimpleNamespace(
            id=105,
            task_type="PICK",
            status="COMPLETE",
            user_id=7,
            container_id=None,
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=106,
            header=header,
            task_header_id=105,
            allocation_id=1006,
            planned_quantity=10,
            actual_quantity=4,
            status="SHORT",
            product_id="SKU-1",
            from_location_id="BULK-1",
            from_container_id="LPN-1",
            to_location_id="PICK-1",
            to_container_id=None,
            orderline=None,
            orderline_id=None,
        )

        class RetrySession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        fake_session = RetrySession()
        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service, "engine_move_allocated"
        ) as move_allocated:
            result = task_service.short_pick_step(
                detail_id=106,
                user_id=7,
                actual_qty=4,
                to_location_id="PICK-1",
            )

        self.assertEqual(result["status"], "already_completed")
        move_allocated.assert_not_called()

    def test_successful_short_reallocation_retry_replays_durable_metadata(self):
        header = SimpleNamespace(
            id=205,
            task_type="PICK",
            status="IN_PROGRESS",
            user_id=7,
            container_id="TOTE-1",
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=206,
            header=header,
            task_header_id=205,
            allocation_id=1206,
            planned_quantity=10,
            actual_quantity=4,
            status="SHORT",
            product_id="SKU-1",
            from_location_id="A-01",
            from_container_id="LPN-1",
            to_location_id="TROLLEY-1",
            to_container_id="TOTE-1",
            orderline_id="OL-1", wave_assignment_id=None,
        )
        replacement = SimpleNamespace(
            id=207,
            task_header_id=205,
            sequence=9,
            from_location_id="A-02",
            reallocated_from_task_detail_id=206,
        )

        class RetrySession(_FakeSession):
            def __init__(self):
                super().__init__()
                self.task_detail_queries = 0

            def query(self, model):
                if model is TaskDetail:
                    self.task_detail_queries += 1
                    return _FakeQuery(
                        detail if self.task_detail_queries == 1 else [replacement]
                    )
                return _FakeQuery(0)

        fake_session = RetrySession()
        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service, "engine_move_allocated"
        ) as move_allocated:
            result = task_service.short_pick_step(
                detail_id=206,
                user_id=7,
                actual_qty=4,
                to_location_id="TROLLEY-1",
                to_container_id="TOTE-1",
                reallocate_short=True,
                reallocate_short_area_id="PICK-FACE",
            )

        self.assertEqual(result["status"], "already_completed")
        self.assertTrue(result["short_reallocated"])
        self.assertEqual(result["short_reallocation_task_header_id"], 205)
        self.assertEqual(result["short_reallocation_task_detail_ids"], [207])
        self.assertEqual(result["short_reallocation_area_id"], "PICK-FACE")
        self.assertEqual(result["short_reallocation_source_locations"], ["A-02"])
        self.assertEqual(
            result["short_reallocation_message"],
            "Short quantity reallocated in area PICK-FACE from A-02.",
        )
        move_allocated.assert_not_called()

    def test_batch_retry_of_terminal_details_is_idempotent(self):
        header = TaskHeader(id=107, task_type="PICK", status="COMPLETE", user_id=7)
        detail = _batch_detail(108, header, 1, 5, 1008)
        detail.status = "COMPLETE"
        detail.actual_quantity = 5
        fake_session = _BatchSession([detail])

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service, "engine_move_allocated"
        ) as move_allocated:
            result = task_service.complete_pick_steps_batch(
                task_detail_ids=[108],
                user_id=7,
                actual_qty=5,
                to_location_id="PICK-1",
            )

        self.assertEqual(result["status"], "already_completed")
        move_allocated.assert_not_called()

    def test_completion_rejects_cancelled_header(self):
        header = SimpleNamespace(
            id=109,
            task_type="PICK",
            status="CANCELLED",
            user_id=7,
            container_id=None,
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=110,
            header=header,
            task_header_id=109,
            allocation_id=None,
            planned_quantity=2,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-1",
            from_location_id="BULK-1",
            from_container_id=None,
            to_location_id="PICK-1",
            to_container_id=None,
            orderline=None,
        )

        class CancelledSession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        with patch.object(task_service.db, "session", CancelledSession()):
            with self.assertRaisesRegex(ValueError, "pick was cancelled"):
                task_service.complete_pick_step(
                    detail_id=110,
                    user_id=7,
                    scanned_qty=1,
                    to_location_id="PICK-1",
                )

    def test_completion_rejects_open_detail_under_complete_header(self):
        header = SimpleNamespace(
            id=111,
            task_type="PICK",
            status="COMPLETE",
            user_id=7,
            container_id=None,
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=112,
            header=header,
            task_header_id=111,
            allocation_id=None,
            planned_quantity=2,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-1",
            from_location_id="BULK-1",
            from_container_id=None,
            to_location_id="PICK-1",
            to_container_id=None,
            orderline=None,
        )

        class CompleteHeaderSession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        with patch.object(task_service.db, "session", CompleteHeaderSession()):
            with self.assertRaisesRegex(ValueError, "terminal task header"):
                task_service.complete_pick_step(
                    detail_id=112,
                    user_id=7,
                    scanned_qty=1,
                    to_location_id="PICK-1",
                )

    def test_single_step_quantities_must_be_whole_numbers(self):
        with self.assertRaisesRegex(ValueError, "scanned_qty must be a whole number"):
            task_service._whole_number_quantity("1.5", "scanned_qty")

        self.assertEqual(task_service._whole_number_quantity("2", "scanned_qty"), 2)

    def test_ensure_location_count_task_reuses_existing_open_count(self):
        existing_header = TaskHeader(
            id=77,
            task_type="COUNT",
            task_subtype="COUNT",
            status="RELEASED",
            priority=40,
            notes="Existing note",
        )
        session = _FakeSession(existing_header=existing_header)

        result = task_service._ensure_location_count_task(
            session,
            location_id="A-01-01",
            source_header=TaskHeader(id=12, priority=30),
            source_detail=TaskDetail(id=34),
        )

        self.assertEqual(result["count_task_header_id"], 77)
        self.assertFalse(result["count_task_created"])
        self.assertEqual(session.added, [])
        self.assertIn("Existing note", existing_header.notes)
        self.assertIn("task_header=12", existing_header.notes)
        self.assertIn("task_detail=34", existing_header.notes)

    def test_ensure_location_count_task_creates_released_committing_count_task(self):
        session = _FakeSession(existing_header=None)
        source_header = TaskHeader(id=12, priority=35)
        source_detail = TaskDetail(id=34)

        result = task_service._ensure_location_count_task(
            session,
            location_id="A-01-01",
            source_header=source_header,
            source_detail=source_detail,
        )

        self.assertTrue(result["count_task_created"])
        self.assertIsNotNone(result["count_task_header_id"])
        self.assertEqual(len(session.added), 2)

        count_header = session.added[0]
        count_detail = session.added[1]

        self.assertEqual(count_header.task_type, "COUNT")
        self.assertEqual(count_header.task_subtype, "COUNT")
        self.assertEqual(count_header.status, "RELEASED")
        self.assertEqual(count_header.priority, 35)
        self.assertEqual(count_header.reference, "SHORT PICK COUNT A-01-01")
        self.assertIn("task_header=12", count_header.notes)
        self.assertEqual(count_detail.task_header_id, count_header.id)
        self.assertEqual(count_detail.sequence, 1)
        self.assertEqual(count_detail.status, "RELEASED")
        self.assertEqual(count_detail.from_location_id, "A-01-01")

    def test_count_check_subtype_is_not_committing(self):
        self.assertFalse(task_service.is_committing_count_subtype("COUNT_CHECK"))
        self.assertTrue(task_service.is_committing_count_subtype("COUNT"))
        self.assertTrue(task_service.is_committing_count_subtype("LOCATION_SCAN"))
        self.assertTrue(task_service.is_committing_count_subtype(None))

    def test_resolve_short_pick_count_location_uses_live_allocation_source(self):
        detail = TaskDetail(id=44, allocation_id=555, from_location_id=None, from_container_id=None)

        original_get_allocation_source = task_service._get_allocation_source
        try:
            task_service._get_allocation_source = lambda session, current_detail: (
                None,
                SimpleNamespace(location_id="B-02-03", container_id="LPN-100"),
            )
            resolved_location = task_service._resolve_short_pick_count_location(object(), detail)
        finally:
            task_service._get_allocation_source = original_get_allocation_source

        self.assertEqual(resolved_location, "B-02-03")
        self.assertEqual(detail.from_location_id, "B-02-03")
        self.assertEqual(detail.from_container_id, "LPN-100")

    def test_incremental_pick_uses_remaining_allocation_for_each_scan(self):
        header = SimpleNamespace(id=900, task_type="PICK", status="IN_PROGRESS", user_id=7, container_id=None)
        detail = SimpleNamespace(
            id=901, header=header, allocation_id=1001, planned_quantity=10,
            actual_quantity=0, status="IN_PROGRESS", product_id="SKU-1",
            from_location_id="BULK-1", from_container_id="LPN-1",
            to_location_id="PACK_IN", to_container_id=None,
        )
        allocations = {1001: {"quantity": 10, "location_id": "BULK-1", "container_id": "LPN-1"}}

        class CompleteSession(_FakeSession):
            def query(self, model):
                return _FakeQuery(detail if model is TaskDetail else 0)

        def source(_session, current_detail):
            allocation = allocations[current_detail.allocation_id]
            return None, SimpleNamespace(**allocation)

        def move(*, allocation_id, quantity_to_move, to_location_id, to_container, **_kwargs):
            allocation = allocations[allocation_id]
            self.assertEqual(allocation["location_id"], "BULK-1")
            self.assertLessEqual(quantity_to_move, allocation["quantity"])
            remaining_id = None
            if quantity_to_move < allocation["quantity"]:
                remaining_id = max(allocations) + 1
                allocations[remaining_id] = dict(allocation, quantity=allocation["quantity"] - quantity_to_move)
            allocation.update(quantity=quantity_to_move, location_id=to_location_id, container_id=to_container)
            return {"allocation_id": allocation_id, "remaining_allocation_id": remaining_id}

        def finalize(_session, current_header):
            current_header.status = "COMPLETE" if detail.status == "COMPLETE" else "IN_PROGRESS"

        with patch.object(task_service.db, "session", CompleteSession()), patch.object(
            task_service, "_get_allocation_source", side_effect=source
        ), patch.object(task_service, "engine_move_allocated", side_effect=move) as movement, patch.object(
            task_service, "finalize_task_header", side_effect=finalize
        ), patch.object(task_service, "recompute_for_tasks"), patch.object(
            task_service, "_release_active_allocations"
        ), patch.object(task_service, "engine_merge_inventory_records"):
            for quantity in (2, 3, 5):
                result = task_service.complete_pick_step(901, 7, quantity, "PACK_IN", "TOTE-1")
                if detail.actual_quantity < 10:
                    self.assertEqual(detail.status, "PARTIAL")
                    remaining = allocations[detail.allocation_id]
                    self.assertEqual(remaining["quantity"], 10 - detail.actual_quantity)
                    self.assertEqual(remaining["location_id"], "BULK-1")

        self.assertEqual(result["detail_status"], "COMPLETE")
        self.assertEqual(detail.actual_quantity, 10)
        self.assertEqual([call.kwargs["allocation_id"] for call in movement.call_args_list], [1001, 1002, 1003])
        self.assertEqual(sum(row["quantity"] for row in allocations.values()), 10)
        self.assertTrue(all(row["container_id"] == "TOTE-1" for row in allocations.values()))

    def test_partial_replenishment_releases_arrived_stock_and_retains_remainder(self):
        header = SimpleNamespace(id=900, task_type="REPLENISHMENT", status="IN_PROGRESS", user_id=7, container_id=None)
        detail = SimpleNamespace(
            id=901, header=header, allocation_id=1001, planned_quantity=10,
            actual_quantity=0, status="IN_PROGRESS", product_id="SKU-1",
            from_location_id="BULK-1", from_container_id="LPN-1",
            to_location_id="PICK-1", to_container_id=None,
        )

        class CompleteSession(_FakeSession):
            def query(self, model):
                return _FakeQuery(detail if model is TaskDetail else 0)

        session = CompleteSession()
        with patch.object(task_service.db, "session", session), patch.object(
            task_service, "_get_allocation_source", return_value=(None, SimpleNamespace(location_id="BULK-1", container_id="LPN-1"))
        ), patch.object(task_service, "engine_move_allocated", return_value={
            "allocation_id": 1001, "remaining_allocation_id": 1002,
        }), patch.object(task_service, "finalize_task_header"), patch.object(
            task_service, "recompute_for_tasks"
        ), patch.object(task_service, "_release_active_allocations") as release, patch.object(
            task_service, "engine_merge_inventory_records"
        ):
            task_service.complete_pick_step(901, 7, 2, "PICK-1")

        self.assertEqual(detail.status, "PARTIAL")
        self.assertEqual(detail.allocation_id, 1002)
        release.assert_called_once_with(session, [1001])

    def test_complete_move_step_with_reason_closes_short_and_releases_remaining_allocation(self):
        header = SimpleNamespace(
            id=900,
            task_type="MOVE",
            status="IN_PROGRESS",
            user_id=7,
            container_id=None,
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=901,
            header=header,
            task_header_id=900,
            allocation_id=1001,
            planned_quantity=10,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-1",
            from_location_id="BULK-1",
            from_container_id="LPN-1",
            to_location_id="PICK-1",
            to_container_id=None,
            orderline=None,
        )

        class CompleteSession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        fake_session = CompleteSession()

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            return_value=(SimpleNamespace(id=1001), SimpleNamespace(location_id="BULK-1", container_id="LPN-1")),
        ), patch.object(
            task_service,
            "engine_move_allocated",
            return_value={"moved_quantity": 4, "allocation_id": 1001, "remaining_allocation_id": 1002},
        ) as move_allocated, patch.object(
            task_service,
            "_release_active_allocations",
        ) as release_allocations, patch.object(
            task_service,
            "engine_merge_inventory_records",
        ):
            result = task_service.complete_pick_step(
                detail_id=901,
                user_id=7,
                scanned_qty=4,
                to_location_id="PICK-1",
                exception_reason_code="UNDER_REPLEN",
            )

        self.assertEqual(detail.status, "SHORT")
        self.assertEqual(detail.actual_quantity, 4)
        self.assertEqual(header.status, "COMPLETE")
        self.assertEqual(result["detail_status"], "SHORT")
        move_allocated.assert_called_once()
        self.assertFalse(move_allocated.call_args.kwargs["auto_commit"])
        release_allocations.assert_called_once_with(fake_session, [1002])

    def test_complete_replenishment_short_releases_moved_and_remaining_allocations(self):
        header = SimpleNamespace(
            id=910,
            task_type="REPLENISHMENT",
            status="IN_PROGRESS",
            user_id=7,
            container_id=None,
            priority=50,
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=911,
            header=header,
            task_header_id=910,
            allocation_id=2001,
            planned_quantity=10,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-2",
            from_location_id="BULK-2",
            from_container_id="LPN-2",
            to_location_id="PICK-2",
            to_container_id=None,
            orderline=None,
        )
        sibling_header = SimpleNamespace(
            id=912,
            task_type="REPLENISHMENT",
            status="RELEASED",
            user_id=None,
            reference="REPLEN-DEMAND-1",
        )

        class CompleteSession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        fake_session = CompleteSession()

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            return_value=(SimpleNamespace(id=2001), SimpleNamespace(location_id="BULK-2", container_id="LPN-2")),
        ), patch.object(
            task_service,
            "engine_move_allocated",
            return_value={"moved_quantity": 4, "allocation_id": 2001, "remaining_allocation_id": 2002},
        ), patch.object(
            task_service,
            "_release_active_allocations",
        ) as release_allocations, patch.object(
            task_service,
            "engine_merge_inventory_records",
        ):
            task_service.complete_pick_step(
                detail_id=911,
                user_id=7,
                scanned_qty=4,
                to_location_id="PICK-2",
                exception_reason_code="UNDER_REPLEN",
            )

        self.assertEqual(detail.status, "SHORT")
        self.assertEqual(header.status, "COMPLETE")
        self.assertEqual(sibling_header.status, "RELEASED")
        self.assertIsNone(sibling_header.user_id)
        release_allocations.assert_called_once_with(fake_session, [2001, 2002])

    def test_completing_one_replenishment_header_does_not_alter_its_sibling(self):
        header = SimpleNamespace(
            id=920,
            task_type="REPLENISHMENT",
            status="IN_PROGRESS",
            user_id=7,
            container_id=None,
            priority=50,
            reference="REPLEN-DEMAND-2",
            completed_at=None,
        )
        sibling_header = SimpleNamespace(
            id=922,
            task_type="REPLENISHMENT",
            status="IN_PROGRESS",
            user_id=8,
            reference="REPLEN-DEMAND-2",
            completed_at=None,
        )
        detail = SimpleNamespace(
            id=921,
            header=header,
            task_header_id=920,
            allocation_id=3001,
            planned_quantity=5,
            actual_quantity=0,
            status="IN_PROGRESS",
            product_id="SKU-3",
            from_location_id="BULK-3",
            from_container_id="LPN-3",
            to_location_id="PICK-3",
            to_container_id=None,
            orderline=None,
        )

        class CompleteSession(_FakeSession):
            def query(self, model):
                if model is TaskDetail:
                    return _FakeQuery(detail)
                return _FakeQuery(0)

        fake_session = CompleteSession()

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            return_value=(SimpleNamespace(id=3001), SimpleNamespace(location_id="BULK-3", container_id="LPN-3")),
        ), patch.object(
            task_service,
            "engine_move_allocated",
            return_value={"moved_quantity": 5, "allocation_id": 3001, "remaining_allocation_id": None},
        ), patch.object(
            task_service,
            "_release_active_allocations",
        ), patch.object(
            task_service,
            "engine_merge_inventory_records",
        ):
            task_service.complete_pick_step(
                detail_id=921,
                user_id=7,
                scanned_qty=5,
                to_location_id="PICK-3",
            )

        self.assertEqual(header.status, "COMPLETE")
        self.assertEqual(detail.status, "COMPLETE")
        self.assertEqual(sibling_header.status, "IN_PROGRESS")
        self.assertEqual(sibling_header.user_id, 8)
        self.assertIsNone(sibling_header.completed_at)

    def test_batch_complete_full_pick_updates_details_in_one_commit(self):
        header = TaskHeader(id=300, task_type="PICK", status="IN_PROGRESS", user_id=7, priority=50)
        details = [
            _batch_detail(301, header, 1, 5, 1001),
            _batch_detail(302, header, 2, 3, 1002),
        ]
        fake_session = _BatchSession(details)

        def fake_source(session, detail):
            return SimpleNamespace(id=detail.allocation_id), _source()

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            side_effect=fake_source,
        ), patch.object(
            task_service,
            "engine_move_allocated",
            return_value={"moved_quantity": 1, "allocation_id": 1001},
        ) as move_allocated, patch.object(
            task_service,
            "engine_merge_inventory_records",
        ):
            result = task_service.complete_pick_steps_batch(
                task_detail_ids=[301, 302],
                user_id=7,
                actual_qty=8,
                from_location_id="A-01-01",
                scanned_product_id="SKU-1",
                to_location_id="TROLLEY-LOC",
                to_container_id="BULK-1",
            )

        self.assertEqual(result["completed_detail_ids"], [301, 302])
        self.assertEqual(result["short_detail_ids"], [])
        self.assertEqual(details[0].status, "COMPLETE")
        self.assertEqual(details[1].status, "COMPLETE")
        self.assertEqual(header.status, "COMPLETE")
        self.assertEqual(fake_session.commits, 1)
        self.assertEqual(move_allocated.call_count, 2)
        self.assertTrue(all(call.kwargs["auto_commit"] is False for call in move_allocated.call_args_list))

    def test_batch_complete_rejects_mismatched_traceability(self):
        header = TaskHeader(id=310, task_type="PICK", status="IN_PROGRESS", user_id=7, priority=50)
        details = [
            _batch_detail(311, header, 1, 5, 1101),
            _batch_detail(312, header, 2, 3, 1102),
        ]
        fake_session = _BatchSession(details)

        def fake_source(session, detail):
            source = _source(lot_id=10, lot_code="LOT-1") if detail.id == 311 else _source(lot_id=11, lot_code="LOT-2")
            return SimpleNamespace(id=detail.allocation_id), source

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            side_effect=fake_source,
        ), patch.object(
            task_service,
            "engine_move_allocated",
        ) as move_allocated:
            with self.assertRaisesRegex(ValueError, "compatible"):
                task_service.complete_pick_steps_batch(
                    task_detail_ids=[311, 312],
                    user_id=7,
                    actual_qty=8,
                    from_location_id="A-01-01",
                    scanned_product_id="SKU-1",
                    to_location_id="TROLLEY-LOC",
                    to_container_id="BULK-1",
                )

        move_allocated.assert_not_called()
        self.assertEqual(fake_session.rollbacks, 1)

    def test_batch_short_pick_fills_by_priority_sequence(self):
        header = TaskHeader(id=320, task_type="PICK", status="IN_PROGRESS", user_id=7, priority=50)
        details = [
            _batch_detail(321, header, 1, 5, 1201),
            _batch_detail(322, header, 2, 5, 1202),
        ]
        fake_session = _BatchSession(details)
        moved_quantities = []

        def fake_move(**kwargs):
            moved_quantities.append(kwargs["quantity_to_move"])
            return {
                "moved_quantity": kwargs["quantity_to_move"],
                "allocation_id": kwargs["allocation_id"],
                "remaining_allocation_id": kwargs["allocation_id"] + 100,
            }

        def fake_source(session, detail):
            return SimpleNamespace(id=detail.allocation_id), _source()

        with patch.object(task_service.db, "session", fake_session), patch.object(
            task_service,
            "_get_allocation_source",
            side_effect=fake_source,
        ), patch.object(
            task_service,
            "engine_move_allocated",
            side_effect=fake_move,
        ), patch.object(
            task_service,
            "_release_active_allocations",
        ), patch.object(
            task_service,
            "_requeue_short_pick_quantity",
        ), patch.object(
            task_service,
            "engine_merge_inventory_records",
        ):
            result = task_service.complete_pick_steps_batch(
                task_detail_ids=[321, 322],
                user_id=7,
                actual_qty=7,
                from_location_id="A-01-01",
                scanned_product_id="SKU-1",
                to_location_id="TROLLEY-LOC",
                to_container_id="BULK-1",
                reason_code="SHORT: Not Enough",
            )

        self.assertEqual(moved_quantities, [5, 2])
        self.assertEqual(details[0].status, "COMPLETE")
        self.assertEqual(details[0].actual_quantity, 5)
        self.assertEqual(details[1].status, "SHORT")
        self.assertEqual(details[1].actual_quantity, 2)
        self.assertEqual(result["completed_detail_ids"], [321])
        self.assertEqual(result["short_detail_ids"], [322])


if __name__ == "__main__":
    unittest.main()
