import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.replenishments as replenishments_module



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class ReplenishmentsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Replenishments API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(replenishments_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    @patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration)
    def test_generate_min_max_replenishments_calls_engine(self, _auth):
        report = {"summary": "done", "errors": 0}
        with patch.object(
            replenishments_module,
            "generate_min_max_replenishments",
            return_value=report,
        ) as generate_mock:
            response = self.client.post(
                "/api/replenishments/generate-min-max",
                json={
                    "task_header_status": "PLANNED",
                    "task_detail_status": "RELEASED",
                    "allocation_template_id": 7,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["report"], report)
        generate_mock.assert_called_once_with(
            task_header_status="PLANNED",
            task_detail_status="RELEASED",
            allocation_template_id=7,
        )

    @patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration)
    def test_generate_dynamic_replenishments_calls_engine(self, _auth):
        report = {"summary": "dynamic done", "errors": 0}
        with patch.object(
            replenishments_module,
            "generate_dynamic_replenishments",
            return_value=report,
        ) as generate_mock:
            response = self.client.post(
                "/api/replenishments/generate-dynamic",
                json={
                    "order_statuses_to_consider": "RELEASED",
                    "only_consider_orders_in_waves": True,
                    "wave_statuses_to_consider": "READY",
                    "area_id": "GROUND",
                    "max_skus_per_location": 3,
                    "destination_strategy": "EMPTY_FIRST",
                    "task_header_status": "RELEASED",
                    "task_detail_status": "PLANNED",
                    "allocation_template_id": 8,
                    "batch_size": 25,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["report"], report)
        generate_mock.assert_called_once_with(
            order_statuses_to_consider="RELEASED",
            only_consider_orders_in_waves=True,
            wave_statuses_to_consider="READY",
            area_id="GROUND",
            max_skus_per_location=3,
            destination_strategy="EMPTY_FIRST",
            task_header_status="RELEASED",
            task_detail_status="PLANNED",
            allocation_template_id=8,
            batch_size=25,
            max_units_per_location=0,
        )


if __name__ == "__main__":
    unittest.main()
