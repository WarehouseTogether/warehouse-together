import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.journeys as journeys_module
import Web.api.outbound_shipments as outbound_shipments_module


def _snapshot(**overrides):
    data = {
        "id": "J-1",
        "reference": "ROUTE-1",
        "status": "LOADING",
        "dock_assignment_status": "CONFIRMED",
        "version": 4,
        "shipment_count": 1,
        "planned_container_count": 2,
        "loaded_container_count": 1,
        "missing_container_count": 1,
        "shipments": [],
    }
    data.update(overrides)
    return data



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class JourneysApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Journeys API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(journeys_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_transition_forwards_left_off_and_version_controls(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            journeys_module,
            "transition_journey",
            return_value=_snapshot(status="LOADED", version=5),
        ) as transition:
            response = self.client.post(
                "/api/journeys/J-1/transitions",
                json={"action": "CLOSE_LOADING", "allow_left_offs": True, "expected_version": 4},
            )

        self.assertEqual(response.status_code, 200)
        transition.assert_called_once_with(
            "J-1",
            "CLOSE_LOADING",
            allow_left_offs=True,
            expected_version=4,
        )

    def test_load_uses_one_generic_container_movement_route(self):
        result = {"journey_id": "J-1", "container_id": "PALLET-1", "status": "LOADED"}
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            journeys_module,
            "load_journey_container",
            return_value=result,
        ) as load:
            response = self.client.post(
                "/api/journeys/J-1/container-movements",
                json={
                    "action": "LOAD",
                    "container_id": "PALLET-1",
                    "strict_selection": True,
                    "allow_sequence_override": False,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], result)
        load.assert_called_once_with(
            "J-1",
            "PALLET-1",
            allow_sequence_override=False,
            strict_selection=True,
            source="api.journeys.container_movements",
        )

    def test_unload_requires_destination(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            response = self.client.post(
                "/api/journeys/J-1/container-movements",
                json={"action": "UNLOAD", "container_id": "PALLET-1"},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("to_location_id", response.get_json().get("message", ""))

    def test_empty_patch_is_unprocessable(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            response = self.client.patch("/api/journeys/J-1", json={})

        self.assertEqual(response.status_code, 422)


class OutboundShipmentPlanningApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Outbound Shipment Planning API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(outbound_shipments_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_assignment_forwards_expected_shipment_version(self):
        result = {
            "shipment_id": "SHIP-1",
            "action": "ASSIGN",
            "order_ids": ["ORDER-1"],
            "container_ids": [],
            "version": 5,
        }
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            outbound_shipments_module,
            "assign_shipment_work",
            return_value=result,
        ) as assign:
            response = self.client.post(
                "/api/outbound-shipments/SHIP-1/assignments",
                json={"action": "ASSIGN", "order_ids": ["ORDER-1"], "expected_version": 4},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], result)
        assign.assert_called_once_with(
            "SHIP-1",
            action="ASSIGN",
            order_ids=["ORDER-1"],
            container_ids=[],
            source="api.outbound_shipments.assignments",
            allow_reassignment=False,
            expected_version=4,
        )

    def test_stale_assignment_is_a_conflict(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            outbound_shipments_module,
            "assign_shipment_work",
            side_effect=ValueError("Outbound shipment changed since it was loaded"),
        ):
            response = self.client.post(
                "/api/outbound-shipments/SHIP-1/assignments",
                json={"action": "ASSIGN", "order_ids": ["ORDER-1"], "expected_version": 3},
            )

        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
