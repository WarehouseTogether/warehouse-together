import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.reason_codes as reason_codes_module


class ReasonCodesApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Reason Codes API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(reason_codes_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_lists_reason_codes_for_type(self):
        rows = [
            SimpleNamespace(code="COUNT_GAIN", description="Count gain", active=True),
            SimpleNamespace(code="FOUND", description="Found stock", active=True),
        ]

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            reason_codes_module,
            "list_reason_codes",
            return_value=rows,
        ) as list_mock:
            response = self.client.get(
                "/api/reason-codes?filter[active]=true&filter[type_code]=ADJUSTMENT_POSITIVE"
            )

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual([row["code"] for row in body["data"]], ["COUNT_GAIN", "FOUND"])
        self.assertEqual(body["meta"]["page"]["total"], 2)
        list_mock.assert_called_once_with(
            reason_codes_module.db.session,
            active=True,
            type_code="ADJUSTMENT_POSITIVE",
        )

    def test_paginates_reason_codes(self):
        rows = [
            SimpleNamespace(code="A", description="A", active=True),
            SimpleNamespace(code="B", description="B", active=True),
            SimpleNamespace(code="C", description="C", active=True),
        ]

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            reason_codes_module,
            "list_reason_codes",
            return_value=rows,
        ):
            response = self.client.get("/api/reason-codes?page[number]=2&page[size]=2")

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual([row["code"] for row in body["data"]], ["C"])
        self.assertEqual(body["meta"]["page"]["number"], 2)
        self.assertEqual(body["meta"]["page"]["total_pages"], 2)


if __name__ == "__main__":
    unittest.main()
