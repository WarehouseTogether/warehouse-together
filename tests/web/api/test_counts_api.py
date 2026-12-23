import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.counts as counts_module



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class CountsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Counts API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(counts_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_location_submit_returns_count_results(self):
        payload = {
            "stock_revision": "a" * 64,
            "task_header_id": 123,
            "location_id": "A-01-01",
            "post_adjustments": True,
            "reason_code": "CYCLE_COUNT",
            "reconciliation_mode": "SUSPEND",
            "lines": [
                {
                    "product_id": "PROD-001",
                    "owner_id": "OWNER-1",
                    "counted_quantity": 3,
                }
            ],
        }

        response_payload = {
            "submission_id": "sub-1",
            "task_header_id": 123,
            "location_id": "A-01-01",
            "posted": True,
            "results": [
                {
                    "id": 1,
                    "submission_id": "sub-1",
                    "task_header_id": 123,
                    "location_id": "A-01-01",
                    "product_id": "PROD-001",
                    "owner_id": "OWNER-1",
                    "container_id": None,
                    "receipt_id": None,
                    "lot_code": None,
                    "expiry_date": None,
                    "counted_quantity": 3,
                    "expected_quantity": 1,
                    "variance_quantity": 2,
                    "counted_by_user_id": 7,
                    "counted_at": datetime(2026, 4, 11, tzinfo=timezone.utc),
                }
            ],
            "summary": {
                "total_lines": 1,
                "matched_lines": 0,
                "variance_lines": 1,
                "posted_lines": 1,
                "total_counted_quantity": 3,
                "total_expected_quantity": 1,
            },
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            counts_module,
            "_counting_user_id",
            return_value=7,
        ), patch.object(
            counts_module,
            "submit_location_count",
            return_value={**response_payload, "requeued_orderline_ids": ["OL-1"]},
        ) as submit_mock, patch.object(counts_module, "reallocate_orderlines") as reallocate_mock:
            response = self.client.post("/api/counts/location/submit", json=payload)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()["data"]
        self.assertEqual(body["submission_id"], "sub-1")
        self.assertEqual(body["results"][0]["variance_quantity"], 2)
        submit_mock.assert_called_once_with(
            stock_revision="a" * 64, confirm_empty=False,
            task_header_id=123,
            location_id="A-01-01",
            lines=[{"product_id": "PROD-001", "owner_id": "OWNER-1", "counted_quantity": 3}],
            counted_by_user_id=7,
            post_adjustments=True,
            count_mode=None,
            reason_code="CYCLE_COUNT",
            reconciliation_mode="SUSPEND",
            change_source="api.counts.location.submit",
        )
        reallocate_mock.assert_called_once_with(["OL-1"])

    def test_posting_requires_lines_revision_and_explicit_empty_confirmation(self):
        base = dict(location_id="A", count_mode="COUNT", reason_code="COUNT")
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            for extra in ({}, {"lines": [], "stock_revision": "a" * 64}, {"lines": [], "confirm_empty": True}):
                response = self.client.post("/api/counts/location/submit", json={**base, **extra})
                self.assertEqual(response.status_code, 422)

    def test_location_submit_requires_reason_code_for_posting(self):
        payload = {
            "location_id": "A-01-01",
            "post_adjustments": True,
            "lines": [],
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration):
            response = self.client.post("/api/counts/location/submit", json=payload)

        self.assertEqual(response.status_code, 422)
        body = response.get_json()
        self.assertIn("reason_code", str(body))


if __name__ == "__main__":
    unittest.main()
