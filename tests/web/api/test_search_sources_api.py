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

import Web.api.search_sources as search_sources_module


class FakeResult:
    def __init__(self, columns, rows):
        self._columns = columns
        self._rows = [SimpleNamespace(_mapping=dict(zip(columns, row))) for row in rows]
        self.closed = False

    def fetchall(self):
        return list(self._rows)

    def close(self):
        self.closed = True


class RuntimeGlobalSearchApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Search Sources API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(search_sources_module.global_search_blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def _source(self, **overrides):
        data = {
            "code": "products",
            "description": "Products",
            "result_type": "Item",
            "sql_query": "SELECT id AS product_id, description AS title FROM products WHERE id ILIKE :term_prefix",
            "target_page": "edit_item",
            "param_mapping": {"item_id": "product_id"},
            "is_active": True,
            "min_term_length": 2,
            "max_results": 1,
            "timeout_ms": 1500,
        }
        data.update(overrides)
        return SimpleNamespace(**data)

    def test_search_maps_result_to_target_page_params(self):
        result = FakeResult(
            ["product_id", "title", "subtitle"],
            [("OUT-JACKET-2025", "Outdoor Jacket 2025", "OUT-JACKET-2025")],
        )

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            search_sources_module, "_active_search_sources", return_value=[self._source()]
        ), patch.object(
            search_sources_module.db.session, "execute", side_effect=[None, result]
        ), patch.object(
            search_sources_module.db.session, "rollback"
        ):
            response = self.client.get("/api/search?term=OUT")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            "data": [{
                "source_code": "products",
                "result_type": "Item",
                "title": "Outdoor Jacket 2025",
                "subtitle": "OUT-JACKET-2025",
                "badge": None,
                "target_page": "edit_item",
                "params": {"item_id": "OUT-JACKET-2025"},
            }]
        })

    def test_search_respects_source_minimum_characters(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            search_sources_module, "_active_search_sources", return_value=[self._source(min_term_length=4)]
        ), patch.object(
            search_sources_module.db.session, "execute"
        ) as execute_mock:
            response = self.client.get("/api/search?term=OUT")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"data": []})
        execute_mock.assert_not_called()

    def test_search_skips_misconfigured_source_without_failing_whole_search(self):
        bad_source = self._source(sql_query="UPDATE products SET description = description")

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            search_sources_module, "_active_search_sources", return_value=[bad_source]
        ):
            response = self.client.get("/api/search?term=OUT")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"data": []})


if __name__ == "__main__":
    unittest.main()
