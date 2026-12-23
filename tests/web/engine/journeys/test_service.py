import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.engine.journeys.service as service


class _Query:
    def __init__(self, *, first_result=None, all_result=None):
        self.first_result = first_result
        self.all_result = list(all_result or [])

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def with_for_update(self, *_args, **_kwargs):
        return self

    def join(self, *_args, **_kwargs):
        return self

    def first(self):
        return self.first_result

    def all(self):
        return list(self.all_result)


class _Session:
    def __init__(self, queries):
        self.queries = list(queries)
        self.commits = 0
        self.rollbacks = 0

    def query(self, *_args, **_kwargs):
        if not self.queries:
            raise AssertionError("Unexpected query")
        return self.queries.pop(0)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class JourneyServiceTest(unittest.TestCase):
    def test_unload_returns_to_released_only_after_last_loaded_container(self):
        for initial_status in ("LOADING", "LOADED"):
            for remaining in ([], [("PALLET-2", "PALLET-2")]):
                with self.subTest(initial_status=initial_status, remaining=remaining):
                    journey = SimpleNamespace(
                        id="J-1", status=initial_status, dock_location_id="DOCK-1",
                        loaded_at="previous", version=4, updated_at=None,
                    )
                    container = SimpleNamespace(
                        id="PALLET-1", version=2,
                        planned_outbound_shipment=SimpleNamespace(id="SHIP-1", journey_id="J-1"),
                    )
                    session = _Session([
                        _Query(first_result=container), _Query(all_result=remaining),
                    ])
                    with patch.object(service, "_require_journey", return_value=journey), patch.object(
                        service, "_root_container", return_value=container
                    ), patch.object(service, "_container_location", return_value="DOCK-1"), patch.object(
                        service, "remove_lines_from_container", return_value={}
                    ) as remove, patch.object(service, "move_container", return_value={}) as move, patch.object(
                        service, "get_journey_snapshot", side_effect=lambda _id: {"status": journey.status}
                    ), patch("Web.engine.journeys.service.db.session", session):
                        result = service.unload_journey_container(
                            "J-1", "PALLET-1", to_location_id="STAGE-1", reason_code="DOCK_CORRECTION",
                        )

                    expected_status = "LOADING" if remaining else "RELEASED"
                    self.assertEqual(journey.status, expected_status)
                    self.assertEqual(result["snapshot"]["status"], expected_status)
                    self.assertIsNone(journey.loaded_at)
                    self.assertEqual(journey.version, 5)
                    self.assertEqual(container.version, 3)
                    self.assertEqual(session.commits, 1)
                    self.assertEqual(session.rollbacks, 0)
                    remove.assert_called_once_with(
                        "SHIP-1", "PALLET-1", allow_journey_controlled=True, auto_commit=False,
                    )
                    self.assertFalse(move.call_args.kwargs["auto_commit"])

    def test_failed_unload_does_not_release_journey(self):
        journey = SimpleNamespace(id="J-1", status="LOADED", dock_location_id="DOCK-1")
        container = SimpleNamespace(
            id="PALLET-1",
            planned_outbound_shipment=SimpleNamespace(id="SHIP-1", journey_id="J-1"),
        )
        session = _Session([_Query(first_result=container)])
        with patch.object(service, "_require_journey", return_value=journey), patch.object(
            service, "_root_container", return_value=container
        ), patch.object(service, "_container_location", return_value="DOCK-1"), patch.object(
            service, "remove_lines_from_container", return_value={}
        ), patch.object(service, "move_container", side_effect=ValueError("Destination locked")), patch(
            "Web.engine.journeys.service.db.session", session
        ):
            with self.assertRaisesRegex(ValueError, "Destination locked"):
                service.unload_journey_container("J-1", "PALLET-1", to_location_id="STAGE-1")

        self.assertEqual(journey.status, "LOADED")
        self.assertEqual(session.commits, 0)
        self.assertEqual(session.rollbacks, 1)

    def test_assignment_rejects_a_stale_shipment_plan(self):
        shipment = SimpleNamespace(id="SHIP-1", version=3)

        with patch.object(service, "_require_open_shipment", return_value=shipment):
            with self.assertRaisesRegex(ValueError, "changed since it was loaded"):
                service.assign_shipment_work(
                    "SHIP-1",
                    action="ASSIGN",
                    order_ids=["ORDER-1"],
                    expected_version=2,
                )

    def test_new_journey_membership_advances_each_plan_version_once(self):
        shipment = SimpleNamespace(
            id="SHIP-1",
            status="OPEN",
            journey=None,
            journey_id=None,
            consignment_reference=None,
            delivery_sequence=None,
            consignee_name=None,
            delivery_address=None,
            delivery_window_start=None,
            delivery_window_end=None,
            version=1,
            planned_at=None,
            updated_at=None,
        )
        journey = SimpleNamespace(id="J-1", status="PLANNED", version=1, updated_at=None)
        session = _Session([_Query(first_result=None)])

        with patch.object(service, "_require_open_shipment", return_value=shipment), patch.object(
            service, "_require_journey", return_value=journey
        ), patch("Web.engine.journeys.service.db.session", session):
            result = service.update_shipment_plan(
                "SHIP-1",
                values={"journey_id": "J-1", "delivery_sequence": 2},
                expected_version=1,
            )

        self.assertIs(result, shipment)
        self.assertIs(shipment.journey, journey)
        self.assertEqual(shipment.version, 2)
        self.assertEqual(journey.version, 2)
        self.assertEqual(session.commits, 1)

    def test_next_group_is_highest_delivery_sequence_then_location_order(self):
        high = SimpleNamespace(delivery_sequence=4)
        low = SimpleNamespace(delivery_sequence=1)
        containers = [
            SimpleNamespace(id="PALLET-B", planned_outbound_shipment=high),
            SimpleNamespace(id="PALLET-A", planned_outbound_shipment=high),
            SimpleNamespace(id="PALLET-C", planned_outbound_shipment=low),
        ]
        locations = [
            SimpleNamespace(id="LANE-A", sort_sequence=10),
            SimpleNamespace(id="LANE-B", sort_sequence=20),
            SimpleNamespace(id="LANE-C", sort_sequence=1),
        ]
        session = _Session([_Query(all_result=locations)])
        location_by_container = {
            "PALLET-A": "LANE-A",
            "PALLET-B": "LANE-B",
            "PALLET-C": "LANE-C",
        }

        with patch.object(service, "_journey_line_root_ids", return_value=set()), patch.object(
            service, "_planned_root_containers", return_value=containers
        ), patch.object(
            service, "_container_location", side_effect=lambda container_id: location_by_container[container_id]
        ), patch("Web.engine.journeys.service.db.session", session):
            group = service._next_pending_group(SimpleNamespace(id="J-1"))

        self.assertEqual(group["delivery_sequence"], 4)
        self.assertEqual(group["container_ids"], ["PALLET-A", "PALLET-B"])

    def test_close_loading_requires_explicit_left_off_permission(self):
        journey = SimpleNamespace(id="J-1", status="LOADING", loaded_at=None, dock_location_id=None)
        planned = [SimpleNamespace(id="PALLET-1"), SimpleNamespace(id="PALLET-2")]

        with patch.object(service, "_journey_line_root_ids", return_value={"PALLET-1"}), patch.object(
            service, "_planned_root_containers", return_value=planned
        ), patch.object(service, "_container_location", return_value=None
        ):
            with self.assertRaisesRegex(ValueError, "unloaded planned container"):
                service._close_loading(journey, allow_left_offs=False)

        with patch.object(service, "_journey_line_root_ids", return_value={"PALLET-1"}), patch.object(
            service, "_planned_root_containers", return_value=planned
        ), patch.object(service, "_container_location", return_value=None
        ), patch.object(service, "_clear_left_offs", return_value=["PALLET-2"]) as clear, patch.object(
            service, "_shipments_without_loaded_containers", return_value=[]
        ):
            detached = service._close_loading(journey, allow_left_offs=True)

        self.assertEqual(detached, ["PALLET-2"])
        self.assertEqual(journey.status, "LOADED")
        clear.assert_called_once_with(journey)

    def test_close_loading_rejects_a_drop_without_loaded_containers(self):
        journey = SimpleNamespace(id="J-1", status="LOADING", loaded_at=None, dock_location_id="DOCK-1")
        planned = [SimpleNamespace(id="PALLET-1")]

        with patch.object(service, "_journey_line_root_ids", return_value={"PALLET-1"}), patch.object(
            service, "_planned_root_containers", return_value=planned
        ), patch.object(service, "_container_location", return_value="DOCK-1"), patch.object(
            service, "_shipments_without_loaded_containers", return_value=["DROP-2"]
        ):
            with self.assertRaisesRegex(ValueError, "DROP-2"):
                service._close_loading(journey, allow_left_offs=False)


if __name__ == "__main__":
    unittest.main()
