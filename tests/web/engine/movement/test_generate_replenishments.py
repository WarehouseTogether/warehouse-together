import sys
import unittest
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from sqlalchemy import literal_column, true


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

repl_module = importlib.import_module("Web.engine.movement.generate_replenishments")
from Web.engine.movement.generate_replenishments import (
    DYNAMIC_REPLENISHMENT_TASK_SUBTYPE,
    MIN_MAX_REPLENISHMENT_TASK_SUBTYPE,
    ReplenishmentRequest,
    calculate_replenishments_by_product_and_location,
    create_replenishment_task,
)
from Web.models import QueueStatus


class _FakeQuery:
    def __init__(self, *, all_result=None, scalar_result=None, first_result=None):
        self._all_result = all_result if all_result is not None else []
        self._scalar_result = scalar_result
        self._first_result = first_result
        self.filters = []

    def filter(self, *args, **_kwargs):
        self.filters.extend(args)
        return self

    def join(self, *_args, **_kwargs):
        return self

    def select_from(self, *_args, **_kwargs):
        return self

    def outerjoin(self, *_args, **_kwargs):
        return self

    def group_by(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def with_for_update(self):
        return self

    def all(self):
        return self._all_result

    def scalar(self):
        return self._scalar_result

    def first(self):
        return self._first_result

    def subquery(self):
        return SimpleNamespace(
            c=SimpleNamespace(
                orderline_id=literal_column("orderline_id"),
                allocated_qty=literal_column("allocated_qty"),
                shipped_qty=literal_column("shipped_qty"),
            )
        )

    def exists(self):
        return true()


class _RecordingSession:
    def __init__(self, *, first_result=None):
        self.added = []
        self._next_header_id = 100
        self._first_result = first_result

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        for obj in self.added:
            if isinstance(obj, repl_module.TaskHeader) and obj.id is None:
                self._next_header_id += 1
                obj.id = self._next_header_id

    def query(self, *_args, **_kwargs):
        return _FakeQuery(first_result=self._first_result)


def _allocation(allocation_id, quantity, location_id, container_id):
    return SimpleNamespace(
        id=allocation_id,
        quantity=quantity,
        inventory=SimpleNamespace(
            id=allocation_id + 1000,
            product_id="SKU-1",
            location_id=location_id,
            container_id=container_id,
        ),
    )


class CreateReplenishmentTaskTest(unittest.TestCase):
    def test_one_source_creates_one_header_with_one_detail(self):
        fake_session = _RecordingSession()

        with patch.object(repl_module.db, "session", fake_session):
            headers = repl_module._create_replenishment_task_from_allocations(
                [_allocation(501, 6, "BULK-1", "LPN-1")],
                product_id="SKU-1",
                owner_id="OWNER-1",
                to_location_id="PICK-1",
                task_header_status="RELEASED",
                task_detail_status="RELEASED",
                task_subtype=MIN_MAX_REPLENISHMENT_TASK_SUBTYPE,
                reference="DEMAND-1",
            )

        task_headers = [row for row in fake_session.added if isinstance(row, repl_module.TaskHeader)]
        task_details = [row for row in fake_session.added if isinstance(row, repl_module.TaskDetail)]
        self.assertEqual(headers, task_headers)
        self.assertEqual(len(task_headers), 1)
        self.assertEqual(len(task_details), 1)
        self.assertEqual(task_details[0].task_header_id, task_headers[0].id)
        self.assertEqual(task_details[0].sequence, 1)
        self.assertEqual(task_details[0].from_location_id, "BULK-1")
        self.assertEqual(task_details[0].from_container_id, "LPN-1")
        self.assertEqual(task_details[0].to_location_id, "PICK-1")
        self.assertEqual(task_details[0].planned_quantity, 6)
        self.assertEqual(task_details[0].allocation_id, 501)

    def test_two_sources_create_two_one_detail_headers_with_common_reference(self):
        fake_session = _RecordingSession()

        with patch.object(repl_module.db, "session", fake_session):
            headers = repl_module._create_replenishment_task_from_allocations(
                [
                    _allocation(501, 6, "BULK-1", "LPN-1"),
                    _allocation(502, 4, "BULK-2", "LPN-2"),
                ],
                product_id="SKU-1",
                owner_id="OWNER-1",
                to_location_id="PICK-1",
                task_header_status="RELEASED",
                task_detail_status="RELEASED",
                task_subtype=DYNAMIC_REPLENISHMENT_TASK_SUBTYPE,
                reference="DEMAND-2",
            )

        task_details = [row for row in fake_session.added if isinstance(row, repl_module.TaskDetail)]
        self.assertEqual(len(headers), 2)
        self.assertEqual(len(task_details), 2)
        self.assertEqual({header.reference for header in headers}, {"DEMAND-2"})
        self.assertEqual([detail.task_header_id for detail in task_details], [header.id for header in headers])
        self.assertEqual([detail.sequence for detail in task_details], [1, 1])
        self.assertEqual([detail.from_location_id for detail in task_details], ["BULK-1", "BULK-2"])
        self.assertEqual([detail.from_container_id for detail in task_details], ["LPN-1", "LPN-2"])
        self.assertEqual([detail.planned_quantity for detail in task_details], [6, 4])
        self.assertEqual([detail.allocation_id for detail in task_details], [501, 502])

    def test_same_source_location_and_container_group_allocations_under_one_header(self):
        fake_session = _RecordingSession()

        with patch.object(repl_module.db, "session", fake_session):
            headers = repl_module._create_replenishment_task_from_allocations(
                [
                    _allocation(601, 3, "BULK-1", "LPN-1"),
                    _allocation(602, 2, "BULK-1", "LPN-1"),
                ],
                product_id="SKU-1",
                owner_id="OWNER-1",
                to_location_id="PICK-1",
                task_header_status="RELEASED",
                task_detail_status="RELEASED",
                reference="DEMAND-3",
            )

        task_details = [row for row in fake_session.added if isinstance(row, repl_module.TaskDetail)]
        self.assertEqual(len(headers), 1)
        self.assertEqual(len(task_details), 2)
        self.assertEqual([detail.task_header_id for detail in task_details], [headers[0].id, headers[0].id])
        self.assertEqual([detail.sequence for detail in task_details], [1, 2])
        self.assertEqual([detail.allocation_id for detail in task_details], [601, 602])

    def test_same_source_location_with_different_containers_creates_separate_headers(self):
        fake_session = _RecordingSession()

        with patch.object(repl_module.db, "session", fake_session):
            headers = repl_module._create_replenishment_task_from_allocations(
                [
                    _allocation(701, 3, "BULK-1", "LPN-1"),
                    _allocation(702, 2, "BULK-1", "LPN-2"),
                ],
                product_id="SKU-1",
                owner_id="OWNER-1",
                to_location_id="PICK-1",
                task_header_status="RELEASED",
                task_detail_status="RELEASED",
                reference="DEMAND-4",
            )

        task_details = [row for row in fake_session.added if isinstance(row, repl_module.TaskDetail)]
        self.assertEqual(len(headers), 2)
        self.assertEqual([detail.task_header_id for detail in task_details], [header.id for header in headers])
        self.assertEqual([detail.from_container_id for detail in task_details], ["LPN-1", "LPN-2"])

    def test_creates_replenishment_task_with_subtype_and_reference(self):
        inventory_row = SimpleNamespace(
            id=12,
            product_id="SKU-1",
            location_id="BULK-1",
            container_id="LPN-1",
        )
        allocation = SimpleNamespace(quantity=4, inventory=inventory_row)
        queue_entry = SimpleNamespace(
            id=90,
            product_id="SKU-1",
            owner_id="OWNER-1",
            to_location_id="PICK-1",
            allocation_template_id=None,
            attempt_count=1,
            log=None,
            status=None,
        )
        header = SimpleNamespace(id=123)

        with patch.object(repl_module, "_get_allocation_template", return_value=None), patch.object(
            repl_module,
            "_lock_replenishment_scope",
        ), patch.object(
            repl_module,
            "_sum_incomplete_replenishment_quantity",
            return_value=0,
        ), patch.object(
            repl_module,
            "_get_or_create_replenishment_queue_context",
            return_value=(queue_entry, True, None),
        ), patch.object(
            repl_module,
            "_allocate_replenishment_via_fallback",
            return_value=([allocation], 1),
        ), patch.object(
            repl_module,
            "_create_replenishment_task_from_allocations",
            return_value=[header],
        ) as create_task_mock, patch.object(
            repl_module.db.session,
            "commit",
        ):
            result = create_replenishment_task(
                ReplenishmentRequest(
                    product_id="SKU-1",
                    owner_id="OWNER-1",
                    to_location_id="PICK-1",
                    requested_quantity=5,
                    task_subtype=MIN_MAX_REPLENISHMENT_TASK_SUBTYPE,
                    reference="REPLEN_MIN_MAX_SKU-1_PICK-1",
                )
            )

        self.assertEqual(result["status"], "created")
        self.assertEqual(result["task_header_id"], 123)
        self.assertEqual(result["task_header_ids"], [123])
        self.assertEqual(result["task_header_count"], 1)
        self.assertEqual(result["allocated_quantity"], 4)
        self.assertEqual(result["remaining_quantity"], 1)
        self.assertEqual(queue_entry.status, QueueStatus.COMPLETED)
        create_task_mock.assert_called_once()
        _, kwargs = create_task_mock.call_args
        self.assertEqual(kwargs["task_subtype"], MIN_MAX_REPLENISHMENT_TASK_SUBTYPE)
        self.assertEqual(kwargs["reference"], "REPLEN_MIN_MAX_SKU-1_PICK-1")

    def test_skips_when_no_source_allocations_available(self):
        queue_entry = SimpleNamespace(
            id=91,
            product_id="SKU-1",
            owner_id="OWNER-1",
            to_location_id="PICK-1",
            allocation_template_id=None,
            attempt_count=1,
            log=None,
            status=None,
        )

        with patch.object(repl_module, "_get_allocation_template", return_value=None), patch.object(
            repl_module,
            "_lock_replenishment_scope",
        ), patch.object(
            repl_module,
            "_sum_incomplete_replenishment_quantity",
            return_value=0,
        ), patch.object(
            repl_module,
            "_get_or_create_replenishment_queue_context",
            return_value=(queue_entry, True, None),
        ), patch.object(
            repl_module,
            "_allocate_replenishment_via_fallback",
            return_value=([], 5),
        ), patch.object(
            repl_module.db.session,
            "commit",
        ):
            result = create_replenishment_task(
                ReplenishmentRequest(
                    product_id="SKU-1",
                    owner_id="OWNER-1",
                    to_location_id="PICK-1",
                    requested_quantity=5,
                    task_subtype=DYNAMIC_REPLENISHMENT_TASK_SUBTYPE,
                )
            )

        self.assertEqual(result["status"], "skipped")
        self.assertEqual(queue_entry.status, QueueStatus.FAILED)
        self.assertIn("No available source locations", queue_entry.log)

    def test_regeneration_skips_total_quantity_across_open_related_headers(self):
        with patch.object(repl_module, "_get_allocation_template", return_value=None), patch.object(
            repl_module,
            "_lock_replenishment_scope",
        ), patch.object(
            repl_module,
            "_sum_incomplete_replenishment_quantity",
            return_value=7,
        ), patch.object(
            repl_module,
            "_get_or_create_replenishment_queue_context",
        ) as create_queue_mock, patch.object(
            repl_module.db.session,
            "commit",
        ):
            result = create_replenishment_task(
                ReplenishmentRequest(
                    product_id="SKU-1",
                    owner_id="OWNER-1",
                    to_location_id="PICK-1",
                    requested_quantity=5,
                    task_subtype=DYNAMIC_REPLENISHMENT_TASK_SUBTYPE,
                )
            )

        self.assertEqual(result["status"], "skipped")
        self.assertIn("Open replenishment already exists", result["message"])
        self.assertEqual(result["incomplete_quantity"], 7)
        create_queue_mock.assert_not_called()

    def test_reuses_failed_queue_row_with_current_request(self):
        original_attempt_at = object()
        queue_entry = SimpleNamespace(
            id=92,
            requested_quantity=8,
            allocation_template_id=11,
            attempt_count=3,
            last_attempt_at=original_attempt_at,
            status=QueueStatus.FAILED,
        )
        fake_session = _RecordingSession(first_result=queue_entry)

        original_template = SimpleNamespace(id=11)
        with patch.object(repl_module.db, "session", fake_session), patch.object(
            repl_module,
            "_get_allocation_template",
            return_value=original_template,
        ) as get_template_mock:
            result, created, template = repl_module._get_or_create_replenishment_queue_context(
                "SKU-1",
                "OWNER-1",
                "PICK-1",
                5,
                allocation_template_id=22,
            )

        self.assertIs(result, queue_entry)
        self.assertFalse(created)
        self.assertIs(template, original_template)
        get_template_mock.assert_called_once_with(11)
        self.assertEqual(fake_session.added, [])
        self.assertEqual(queue_entry.status, QueueStatus.FAILED)
        # The reused row asks for today's shortfall, not the stale one.
        self.assertEqual(queue_entry.requested_quantity, 5)
        self.assertEqual(queue_entry.allocation_template_id, 11)
        # A FAILED row waits for a stock change: the generator records no attempt.
        self.assertEqual(queue_entry.attempt_count, 3)
        self.assertIs(queue_entry.last_attempt_at, original_attempt_at)

    def test_new_queue_row_records_original_request_and_first_attempt(self):
        fake_session = _RecordingSession()

        requested_template = SimpleNamespace(id=22)
        with patch.object(repl_module.db, "session", fake_session), patch.object(
            repl_module,
            "_get_allocation_template",
            return_value=requested_template,
        ) as get_template_mock:
            queue_entry, created, template = repl_module._get_or_create_replenishment_queue_context(
                "SKU-1",
                "OWNER-1",
                "PICK-1",
                5,
                allocation_template_id=22,
            )

        self.assertTrue(created)
        self.assertIs(template, requested_template)
        get_template_mock.assert_called_once_with(22)
        self.assertEqual(fake_session.added, [queue_entry])
        self.assertEqual(queue_entry.requested_quantity, 5)
        self.assertEqual(queue_entry.allocation_template_id, 22)
        self.assertEqual(queue_entry.status, QueueStatus.PROCESSING)
        self.assertEqual(queue_entry.attempt_count, 1)
        self.assertIsNotNone(queue_entry.last_attempt_at)

    def test_repeated_failed_retries_do_not_add_queue_rows(self):
        queue_entry = SimpleNamespace(
            id=93,
            requested_quantity=5,
            allocation_template_id=None,
            attempt_count=1,
            last_attempt_at=None,
            status=QueueStatus.FAILED,
        )
        fake_session = _RecordingSession(first_result=queue_entry)

        with patch.object(repl_module.db, "session", fake_session), patch.object(
            repl_module,
            "_get_allocation_template",
            return_value=None,
        ):
            for _ in range(1000):
                result, created, _template = repl_module._get_or_create_replenishment_queue_context(
                    "SKU-1",
                    "OWNER-1",
                    "PICK-1",
                    5,
                )
                self.assertIs(result, queue_entry)
                self.assertFalse(created)

        self.assertEqual(fake_session.added, [])
        # Generation runs never count attempts on a waiting (FAILED) row.
        self.assertEqual(queue_entry.attempt_count, 1)
        self.assertEqual(queue_entry.status, QueueStatus.FAILED)


class MinMaxOwnerScopeTest(unittest.TestCase):
    def test_two_owners_can_have_separate_triggers_for_same_location_and_product(self):
        unique_columns = None
        for constraint in repl_module.ReplenishmentTriggerLevels.__table__.constraints:
            if constraint.name == "_location_item_owner_uc":
                unique_columns = [column.name for column in constraint.columns]
                break

        self.assertEqual(unique_columns, ["location_id", "item_id", "owner_id"])

    def test_min_max_uses_the_trigger_owner(self):
        trigger = SimpleNamespace(
            id=10,
            location_id="PICK-1",
            item_id="SKU-1",
            owner_id="OWNER-A",
            min=5,
            max=12,
        )

        with patch.object(repl_module.db.session, "query", return_value=_FakeQuery(all_result=[trigger])), patch.object(
            repl_module, "_lock_replenishment_scope",
        ) as lock_mock, patch.object(
            repl_module,
            "_sum_current_quantity",
            return_value=2,
        ) as current_mock, patch.object(
            repl_module,
            "_sum_incomplete_replenishment_quantity",
            return_value=1,
        ) as incomplete_mock, patch.object(
            repl_module,
            "create_replenishment_task",
            return_value={"status": "created"},
        ) as create_mock:
            result = calculate_replenishments_by_product_and_location(
                "PICK-1",
                "SKU-1",
                owner_id="OWNER-A",
            )

        self.assertEqual(result["status"], "created")
        current_mock.assert_called_once_with("PICK-1", "SKU-1", "OWNER-A")
        incomplete_mock.assert_called_once_with("PICK-1", "SKU-1", "OWNER-A")
        lock_mock.assert_called_once_with("PICK-1", "SKU-1", "OWNER-A")
        request = create_mock.call_args.args[0]
        self.assertEqual(request.owner_id, "OWNER-A")
        self.assertEqual(request.requested_quantity, 9)
        # The shortfall already deducts open work, so it is tasked on top of it.
        self.assertTrue(create_mock.call_args.kwargs["allow_additional_work"])

    def test_legacy_null_owner_has_clear_validation_message_when_ambiguous(self):
        trigger = SimpleNamespace(
            id=10,
            location_id="PICK-1",
            item_id="SKU-1",
            owner_id=None,
            min=5,
            max=12,
        )

        with patch.object(repl_module.db.session, "query", return_value=_FakeQuery(all_result=[trigger])), patch.object(
            repl_module,
            "_resolve_replenishment_owner_id",
            side_effect=ValueError("Multiple owners hold product SKU-1 at location PICK-1"),
        ), patch.object(
            repl_module.db.session,
            "rollback",
        ):
            result = calculate_replenishments_by_product_and_location("PICK-1", "SKU-1")

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_type"], "validation")
        self.assertIn("does not have owner_id", result["message"])


class DynamicDemandOwnerScopeTest(unittest.TestCase):
    def test_dynamic_demand_excludes_static_triggers_by_product_and_owner(self):
        queries = []

        def fake_query(*args, **_kwargs):
            query = _FakeQuery()
            query.args = args
            queries.append(query)
            return query

        with patch.object(repl_module.db.session, "query", side_effect=fake_query):
            repl_module._build_dynamic_demand_query(
                order_statuses_to_consider="",
                only_consider_orders_in_waves=False,
                wave_statuses_to_consider="",
            )

        trigger_queries = [
            query for query in queries
            if any("replenishment_trigger_levels.item_id" in str(expr) for expr in query.filters)
        ]
        self.assertTrue(trigger_queries)
        filter_text = "\n".join(str(expr) for expr in trigger_queries[0].filters)
        self.assertIn("replenishment_trigger_levels.item_id", filter_text)
        self.assertIn("orderlines.product_id", filter_text)
        self.assertIn("replenishment_trigger_levels.owner_id", filter_text)
        self.assertIn("orderlines.owner_id", filter_text)


class DynamicDestinationStrategyTest(unittest.TestCase):
    def test_top_up_strategy_prefers_existing_same_sku(self):
        snapshots = [
            {"location_id": "EMPTY-1", "sort_sequence": 1, "product_ids": set()},
            {"location_id": "SAME-1", "sort_sequence": 10, "product_ids": {"SKU-1"}},
            {"location_id": "MIXED-1", "sort_sequence": 2, "product_ids": {"SKU-2"}},
        ]

        sorted_locations = repl_module._sort_dynamic_location_snapshots(
            snapshots,
            "SKU-1",
            "TOP_UP_FIRST",
        )

        self.assertEqual([row["location_id"] for row in sorted_locations], ["SAME-1", "EMPTY-1", "MIXED-1"])

    def test_choose_destination_respects_max_sku_count(self):
        snapshots = [
            {"location_id": "FULL-MIXED", "sort_sequence": 1, "product_ids": {"SKU-2"}},
            {"location_id": "EMPTY-1", "sort_sequence": 2, "product_ids": set()},
        ]

        with patch.object(repl_module, "_get_dynamic_location_snapshots", side_effect=[snapshots, [snapshots[1]]]), patch.object(
            repl_module,
            "_lock_dynamic_destination_scope",
        ) as lock_mock:
            location_id = repl_module._choose_dynamic_destination(
                "SKU-1",
                "OWNER-1",
                area_id=None,
                max_skus_per_location=1,
                destination_strategy="TOP_UP_FIRST",
            )

        self.assertEqual(location_id, "EMPTY-1")
        lock_mock.assert_called_once_with("EMPTY-1")


class ReplenishmentQueueVisibilityTest(unittest.TestCase):
    def test_queue_pages_render_one_row_per_outstanding_source_move(self):
        config_paths = [
            WEB_ROOT / "page_system/catalog/pages/replenishment/replenishment-queue.json",
            WEB_ROOT / "page_system/catalog/pages/move-tasks/view_open_replens.json",
        ]

        for config_path in config_paths:
            with self.subTest(config_path=config_path.name):
                config = json.loads(config_path.read_text())
                table_sql = config["elements"]["table"]["sql"]
                self.assertIn("task_detail td", table_sql)
                self.assertIn("td.task_header_id", table_sql)
                self.assertIn("td.from_location_id", table_sql)
                self.assertIn("td.to_location_id", table_sql)
                self.assertNotIn("GROUP BY", table_sql.upper())


if __name__ == "__main__":
    unittest.main()
