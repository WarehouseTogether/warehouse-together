import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.locations as locations_module
from Web.api.schemas import LocationSchema



def authenticated_integration():
    """Route behavior tests use an authorized integration; role denials are separate."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class LocationsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Locations API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(locations_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_lock_endpoint_applies_shared_lock(self):
        payload = {
            "location_ids": ["A-01-01", "A-01-02"],
            "in_lock": False,
            "out_lock": True,
            "reason_code": "DAMAGE",
            "comment": "Recall quarantine",
            "reference": "LOCK-2026-001",
        }
        service_response = {
            "location_lock": {
                "id": 101,
                "reason_code": "DAMAGE",
                "comment": "Recall quarantine",
                "reference": "LOCK-2026-001",
                "in_lock": False,
                "out_lock": True,
                "status": "ACTIVE",
                "created_at": None,
                "created_by_user_id": None,
                "created_by_username": "api_key:test",
                "released_at": None,
                "released_by_user_id": None,
                "released_by_username": None,
            },
            "location_ids": ["A-01-01", "A-01-02"],
            "in_lock": False,
            "out_lock": True,
            "released_allocation_ids": [5001, 5002],
            "released_allocation_count": 2,
            "requeued_orderline_ids": ["OL-1", "OL-2"],
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            locations_module,
            "apply_location_lock",
            return_value=service_response,
        ) as apply_mock, patch.object(locations_module, "reallocate_orderlines") as reallocate_mock:
            response = self.client.post("/api/location-locks", json=payload)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()["data"]
        self.assertEqual(body["location_lock"]["id"], 101)
        self.assertFalse(body["in_lock"])
        self.assertTrue(body["out_lock"])
        self.assertEqual(body["released_allocation_count"], 2)
        apply_mock.assert_called_once_with(
            location_ids=["A-01-01", "A-01-02"],
            in_lock=False,
            out_lock=True,
            reason_code="DAMAGE",
            comment="Recall quarantine",
            reference="LOCK-2026-001",
        )
        reallocate_mock.assert_called_once_with(["OL-1", "OL-2"])

    def test_unlock_endpoint_unlocks_by_location_lock_id(self):
        payload = {"location_lock_id": 101}
        service_response = {
            "location_ids": ["A-01-01", "A-01-02"],
            "released_location_lock_ids": [101],
            "unlocked_count": 2,
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            locations_module,
            "unlock_locations",
            return_value=service_response,
        ) as unlock_mock:
            response = self.client.post("/api/location-locks/release", json=payload)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()["data"]
        self.assertEqual(body["released_location_lock_ids"], [101])
        self.assertEqual(body["unlocked_count"], 2)
        unlock_mock.assert_called_once_with(location_ids=None, location_lock_id=101)

    def test_unlock_endpoint_requires_exactly_one_target(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            response = self.client.post(
                "/api/location-locks/release",
                json={"location_ids": ["A-01-01"], "location_lock_id": 10},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Exactly one of location_ids or location_lock_id must be provided", str(response.get_json()))

    def test_patch_rejects_lock_fields(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            response = self.client.patch("/api/locations/A-01-01", json={"location_lock_id": 101})

        self.assertIn(response.status_code, {400, 422})
        self.assertIn("location_lock_id", str(response.get_json()))

    def test_location_schema_omits_lock_without_include(self):
        location = SimpleNamespace(
            id="A-01-01",
            zone_id="ZONE-1",
            location_type_id="BIN",
            sort_sequence=100,
            location_lock_id=101,
            location_lock=SimpleNamespace(
                id=101,
                reason_code="DAMAGE",
                comment="Recall quarantine",
                reference="LOCK-2026-001",
                in_lock=False,
                out_lock=True,
                status="ACTIVE",
                created_at=None,
                created_by_user_id=None,
                created_by_username="api_key:test",
                released_at=None,
                released_by_user_id=None,
                released_by_username=None,
            ),
        )

        with self.app_context.app.test_request_context("/api/locations/A-01-01"):
            body = LocationSchema().dump(location)

        self.assertEqual(body["location_lock_id"], 101)
        self.assertNotIn("location_lock", body)

    def test_location_schema_includes_lock_when_requested(self):
        location = SimpleNamespace(
            id="A-01-01",
            zone_id="ZONE-1",
            location_type_id="BIN",
            sort_sequence=100,
            location_lock_id=101,
            location_lock=SimpleNamespace(
                id=101,
                reason_code="DAMAGE",
                comment="Recall quarantine",
                reference="LOCK-2026-001",
                in_lock=False,
                out_lock=True,
                status="ACTIVE",
                created_at=None,
                created_by_user_id=None,
                created_by_username="api_key:test",
                released_at=None,
                released_by_user_id=None,
                released_by_username=None,
            ),
        )

        with self.app_context.app.test_request_context("/api/locations/A-01-01?include=location_lock"):
            body = LocationSchema().dump(location)

        self.assertEqual(body["location_lock"]["id"], 101)
        self.assertEqual(body["location_lock"]["reason_code"], "DAMAGE")
        self.assertFalse(body["location_lock"]["in_lock"])
        self.assertTrue(body["location_lock"]["out_lock"])


if __name__ == "__main__":
    unittest.main()
