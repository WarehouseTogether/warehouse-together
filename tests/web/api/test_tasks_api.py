import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.tasks as tasks_module


class _FakeTaskDetailQuery:
    def __init__(self, detail):
        self._detail = detail

    def filter_by(self, **kwargs):
        return self

    def with_for_update(self):
        return self

    def populate_existing(self):
        return self

    def options(self, *args, **kwargs):
        return self

    def first(self):
        return self._detail


class _FakeTaskHeaderClaimQuery:
    def __init__(self, tasks):
        self.tasks = tasks

    def filter(self, *_args, **_kwargs):
        return self

    def with_for_update(self):
        return self

    def all(self):
        return list(self.tasks)


class _FakeDispatchQuery:
    def __init__(self, *, all_result=None, first_result=None):
        self.all_result = all_result or []
        self.first_result = first_result
        self.filters = []
        self.orderings = []

    def options(self, *_args, **_kwargs):
        return self

    def join(self, *_args, **_kwargs):
        return self

    def outerjoin(self, *_args, **_kwargs):
        return self

    def filter(self, *args, **_kwargs):
        self.filters.extend(args)
        return self

    def order_by(self, *args, **_kwargs):
        self.orderings.extend(args)
        return self

    def all(self):
        return list(self.all_result)

    def first(self):
        return self.first_result


class TasksApiTest(unittest.TestCase):
    def setUp(self):
        guard = patch.object(tasks_module, "assert_task_wave_released")
        guard.start()
        self.addCleanup(guard.stop)
        lock = patch.object(tasks_module, "lock_pick_commitments")
        lock.start()
        self.addCleanup(lock.stop)

    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Tasks API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        @app.before_request
        def integration_auth_context():
            # The authentication decorator is mocked in these routing tests.
            g.api_key_name = "test-integration"
            g.audit_actor = {}

        api = Api(app)
        api.register_blueprint(tasks_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_two_replenishment_headers_can_be_claimed_by_different_users(self):
        first_header = SimpleNamespace(
            id=7001,
            task_type="REPLENISHMENT",
            status="RELEASED",
            user_id=None,
            equipment_id=None,
            container_id=None,
            assigned_at=None,
        )
        second_header = SimpleNamespace(
            id=7002,
            task_type="REPLENISHMENT",
            status="RELEASED",
            user_id=None,
            equipment_id=None,
            container_id=None,
            assigned_at=None,
        )
        fake_query = _FakeTaskHeaderClaimQuery([first_header])

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.TaskHeader,
            "query",
            fake_query,
        ), patch.object(
            tasks_module.db.session,
            "commit",
            return_value=None,
        ), patch.object(
            tasks_module.db.session,
            "rollback",
            return_value=None,
        ):
            first_response = self.client.post(
                "/api/tasks/claim",
                json={"task_ids": [7001], "user_id": 11, "set_status": "IN_PROGRESS"},
            )
            fake_query.tasks = [second_header]
            second_response = self.client.post(
                "/api/tasks/claim",
                json={"task_ids": [7002], "user_id": 22, "set_status": "IN_PROGRESS"},
            )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual((first_header.status, first_header.user_id), ("IN_PROGRESS", 11))
        self.assertEqual((second_header.status, second_header.user_id), ("IN_PROGRESS", 22))

    def test_claim_rejects_terminal_status_override(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True):
            response = self.client.post(
                "/api/tasks/claim",
                json={"task_ids": [7001], "user_id": 11, "set_status": "COMPLETE"},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("ASSIGNED", response.get_json().get("message", ""))

    def test_release_rejects_terminal_status_override(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True):
            response = self.client.post(
                "/api/tasks/release",
                json={"task_ids": [7001], "status": "COMPLETE"},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("RELEASED", response.get_json().get("message", ""))

    def test_create_rejects_terminal_header_and_detail_statuses(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True):
            response = self.client.post(
                "/api/tasks",
                json={
                    "task_type": "PICK",
                    "status": "COMPLETE",
                    "details": [{"status": "COMPLETE"}],
                },
            )

        self.assertEqual(response.status_code, 422)
        errors = response.get_json().get("errors", {})
        self.assertIn("status", errors)
        self.assertIn("details.0.status", errors)

    def test_completion_rejects_open_detail_under_terminal_header(self):
        header = SimpleNamespace(
            id=7010,
            task_type="PICK",
            status="COMPLETE",
            user_id=7,
            details=[],
            notes=None,
            container_id=None,
        )
        detail = SimpleNamespace(
            id=8010,
            status="IN_PROGRESS",
            actual_quantity=0,
            planned_quantity=1,
            product_id="SKU-1",
            allocation_id=None,
            from_location_id="A-01-01",
            to_location_id="PACK-01",
            from_container_id=None,
            to_container_id=None,
            header=header,
        )
        header.details = [detail]

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.TaskDetail,
            "query",
            _FakeTaskDetailQuery(detail),
        ):
            response = self.client.post(
                "/api/task-details/8010/complete",
                json={
                    "user_id": 7,
                    "actual_qty": "1",
                    "to_location_id": "PACK-01",
                },
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("terminal task header", response.get_json().get("message", ""))

    def test_short_completion_retry_under_complete_header_is_idempotent(self):
        header = SimpleNamespace(
            id=7011,
            task_type="PICK",
            status="COMPLETE",
            user_id=7,
            details=[],
            notes=None,
            container_id=None,
        )
        detail = SimpleNamespace(
            id=8011,
            status="SHORT",
            actual_quantity=2,
            planned_quantity=3,
            product_id="SKU-1",
            allocation_id=123,
            from_location_id="A-01-01",
            to_location_id="PACK-01",
            from_container_id=None,
            to_container_id=None,
            header=header,
        )
        header.details = [detail]

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.TaskDetail,
            "query",
            _FakeTaskDetailQuery(detail),
        ):
            response = self.client.post(
                "/api/task-details/8011/complete",
                json={
                    "user_id": 7,
                    "actual_qty": "2",
                    "to_location_id": "PACK-01",
                    "reason_code": "SHORT_PICK",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"]["task_detail"]["id"], 8011)

    def test_detail_dispatch_returns_each_outstanding_replenishment_source_move(self):
        def task(header_id, detail_id, source_location, allocation_id):
            header = SimpleNamespace(
                id=header_id,
                task_type="REPLENISHMENT",
                task_subtype="MIN_MAX_REPLENISHMENT",
                reference="REPLEN-DEMAND-3",
                status="RELEASED",
                priority=50,
                creation_date=None,
                notes=None,
                container_id=None,
                user_id=None,
                equipment_id=None,
                assigned_at=None,
                completed_at=None,
                details=[],
            )
            detail = SimpleNamespace(
                id=detail_id,
                task_header_id=header_id,
                sequence=1,
                status="RELEASED",
                product_id="SKU-1",
                planned_quantity=5,
                actual_quantity=0,
                allocation_id=allocation_id,
                allocation=None,
                from_location_id=source_location,
                to_location_id="PICK-1",
                from_container_id=f"LPN-{detail_id}",
                to_container_id=None,
                orderline_id=None,
                header=header,
            )
            header.details = [detail]
            return detail

        first_detail = task(7101, 8101, "BULK-1", 9101)
        second_detail = task(7102, 8102, "BULK-2", 9102)
        header_query = _FakeDispatchQuery(all_result=[(7101,), (7102,)])
        detail_query = _FakeDispatchQuery(first_result=first_detail)

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.db.session,
            "query",
            return_value=header_query,
        ), patch.object(
            tasks_module.TaskDetail,
            "query",
            detail_query,
        ), patch.object(
            tasks_module,
            "_apply_task_detail_source_joins",
            side_effect=lambda query: (
                query,
                tasks_module.TaskDetail.from_location_id,
                tasks_module.Locations.sort_sequence,
            ),
        ):
            first_response = self.client.get(
                "/api/tasks/next?unit=detail&filter[task_type]=REPLENISHMENT&user_id=11"
            )
            detail_query.first_result = second_detail
            second_response = self.client.get(
                "/api/tasks/next?unit=detail&filter[task_type]=REPLENISHMENT&user_id=22"
            )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        first_data = first_response.get_json()["data"]
        second_data = second_response.get_json()["data"]
        self.assertEqual(first_data["task_header"]["id"], 7101)
        self.assertEqual(first_data["task_detail"]["from_location_id"], "BULK-1")
        self.assertEqual(second_data["task_header"]["id"], 7102)
        self.assertEqual(second_data["task_detail"]["from_location_id"], "BULK-2")

    def test_detail_dispatch_treats_short_as_terminal_and_orders_by_location_walk(self):
        header = SimpleNamespace(
            id=7201,
            task_type="PICK",
            task_subtype="CONTAINER_PICK",
            reference="ORDER-1",
            status="IN_PROGRESS",
            priority=50,
            creation_date=None,
            notes=None,
            container_id="TOTE-1",
            user_id=7,
            equipment_id="TROLLEY-1",
            assigned_at=None,
            completed_at=None,
            details=[],
        )
        detail = SimpleNamespace(
            id=8201,
            task_header_id=7201,
            sequence=99,
            status="IN_PROGRESS",
            product_id="SKU-1",
            planned_quantity=3,
            actual_quantity=0,
            allocation_id=9201,
            allocation=None,
            from_location_id="A-02",
            to_location_id="TROLLEY-LOC",
            from_container_id="LPN-2",
            to_container_id="TOTE-1",
            orderline_id="OL-1",
            header=header,
        )
        header.details = [detail]
        header_query = _FakeDispatchQuery(all_result=[(7201,)])
        detail_query = _FakeDispatchQuery(first_result=detail)

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.db.session,
            "query",
            return_value=header_query,
        ), patch.object(
            tasks_module.TaskDetail,
            "query",
            detail_query,
        ), patch.object(
            tasks_module,
            "_apply_task_detail_source_joins",
            side_effect=lambda query: (
                query,
                tasks_module.TaskDetail.from_location_id,
                tasks_module.Locations.sort_sequence,
            ),
        ):
            response = self.client.get(
                "/api/tasks/next?unit=detail&filter[task_type]=PICK&user_id=7"
            )

        self.assertEqual(response.status_code, 200)
        status_values = [
            set(getattr(getattr(predicate, "right", None), "value", []) or [])
            for predicate in detail_query.filters
        ]
        self.assertIn({"COMPLETE", "CANCELLED", "SHORT"}, status_values)
        ordering_text = [str(ordering) for ordering in detail_query.orderings]
        walk_index = next(
            index for index, value in enumerate(ordering_text) if "sort_sequence" in value
        )
        sequence_index = next(
            index
            for index, value in enumerate(ordering_text)
            if "task_detail.sequence" in value
        )
        self.assertLess(walk_index, sequence_index)

    def test_short_pick_completion_passes_reallocation_settings_and_returns_results(self):
        header = SimpleNamespace(
            id=5001,
            task_type="PICK",
            task_subtype=None,
            reference="ORD-123",
            status="IN_PROGRESS",
            priority=10,
            creation_date=None,
            notes=None,
            container_id="TOTE-1",
            user_id=7,
            equipment_id="TROLLEY-01",
            assigned_at=None,
            completed_at=None,
            details=[],
        )
        detail = SimpleNamespace(
            id=1001,
            task_header_id=5001,
            sequence=1,
            status="IN_PROGRESS",
            product_id="PROD-001",
            planned_quantity=Decimal("5"),
            actual_quantity=Decimal("0"),
            allocation_id=None,
            from_location_id="A-01-01",
            to_location_id="PACK-01",
            from_container_id=None,
            to_container_id="TOTE-1",
            orderline_id="OL-1",
            allocation=None,
            header=header,
        )
        header.details = [detail]

        payload = {
            "user_id": 7,
            "actual_qty": "2",
            "to_location_id": "PACK-01",
            "to_container_id": "TOTE-1",
            "reason_code": "SHORT: Not Enough",
            "generate_cycle_count_on_shortage": True,
            "reallocate_short": True,
            "reallocate_short_area_id": "PICK-FACE",
        }

        fake_query = _FakeTaskDetailQuery(detail)

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.TaskDetail,
            "query",
            fake_query,
        ), patch.object(
            tasks_module.db.session,
            "commit",
            return_value=None,
        ), patch.object(
            tasks_module.db.session,
            "rollback",
            return_value=None,
        ), patch.object(
            tasks_module,
            "short_pick_step",
            return_value={
                "status": "short_recorded",
                "detail_status": "SHORT",
                "header_status": "COMPLETE",
                "move_result": None,
                "count_task_header_id": 9001,
                "count_task_created": True,
                "short_reallocated": True,
                "short_reallocation_task_header_id": 5001,
                "short_reallocation_task_detail_ids": [9003],
                "short_reallocation_area_id": "PICK-FACE",
                "short_reallocation_source_locations": ["A-02-01"],
                "short_reallocation_message": "Short quantity reallocated in area PICK-FACE from A-02-01.",
                "fulfilment_adjustment": {
                    "orderline_id": "OL-1",
                    "previous_fulfilment_quantity": 10,
                    "fulfilment_quantity": 4,
                    "released_allocation_quantity": 6,
                    "retained_queue_quantity": 0,
                },
            },
        ) as short_pick_mock:
            response = self.client.post("/api/task-details/1001/complete", json=payload)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()["data"]
        self.assertEqual(body["task_detail"]["id"], 1001)
        self.assertEqual(body["short_pick_count_task_id"], 9001)
        self.assertTrue(body["short_pick_count_task_created"])
        self.assertTrue(body["short_reallocated"])
        self.assertEqual(body["fulfilment_adjustment"]["fulfilment_quantity"], 4)
        self.assertEqual(body["short_reallocation_task_header_id"], 5001)
        self.assertEqual(body["short_reallocation_task_detail_ids"], [9003])
        self.assertEqual(body["short_reallocation_area_id"], "PICK-FACE")
        self.assertEqual(body["short_reallocation_source_locations"], ["A-02-01"])
        short_pick_mock.assert_called_once_with(
            detail_id=1001,
            user_id=7,
            actual_qty=Decimal("2"),
            to_location_id="PACK-01",
            to_container_id="TOTE-1",
            generate_cycle_count_on_shortage=True,
            reallocate_short=True,
            reallocate_short_area_id="PICK-FACE",
            accept_short_as_fulfilment=False,
            shortage_reason="SHORT: Not Enough",
        )

    def test_move_completion_passes_reason_as_generic_exception_reason(self):
        header = SimpleNamespace(
            id=5002,
            task_type="REPLENISHMENT",
            task_subtype=None,
            reference="REPLEN-SKU",
            status="IN_PROGRESS",
            priority=10,
            creation_date=None,
            notes=None,
            container_id=None,
            user_id=7,
            equipment_id=None,
            assigned_at=None,
            completed_at=None,
            details=[],
        )
        detail = SimpleNamespace(
            id=1002,
            task_header_id=5002,
            sequence=1,
            status="IN_PROGRESS",
            product_id="PROD-002",
            planned_quantity=Decimal("10"),
            actual_quantity=Decimal("0"),
            allocation_id=777,
            from_location_id="BULK-01",
            to_location_id="PICK-01",
            from_container_id="LPN-1",
            to_container_id=None,
            orderline_id=None,
            allocation=None,
            header=header,
        )
        header.details = [detail]

        payload = {
            "user_id": 7,
            "actual_qty": "4",
            "to_location_id": "PICK-01",
            "reason_code": "UNDER_REPLEN",
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            tasks_module.TaskDetail,
            "query",
            _FakeTaskDetailQuery(detail),
        ), patch.object(
            tasks_module.db.session,
            "commit",
            return_value=None,
        ), patch.object(
            tasks_module.db.session,
            "rollback",
            return_value=None,
        ), patch.object(
            tasks_module,
            "complete_pick_step",
        ) as complete_mock:
            response = self.client.post("/api/task-details/1002/complete", json=payload)

        self.assertEqual(response.status_code, 200)
        complete_mock.assert_called_once_with(
            detail_id=1002,
            user_id=7,
            scanned_qty=Decimal("4"),
            to_location_id="PICK-01",
            to_container_id=None,
            exception_reason_code="UNDER_REPLEN",
        )


if __name__ == "__main__":
    unittest.main()
