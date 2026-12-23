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

import Web.api.lookup_sources as lookup_sources_module
from Web.api.sql_rule_common import normalize_rule_sql


class FakeResult:
    def __init__(self, columns, rows):
        self._columns = columns
        self._rows = [SimpleNamespace(_mapping=dict(zip(columns, row))) for row in rows]
        self.closed = False

    def keys(self):
        return list(self._columns)

    def fetchall(self):
        return list(self._rows)

    def close(self):
        self.closed = True


class RuntimeLookupApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Lookup Sources API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(lookup_sources_module.lookups_blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def _source(self, **overrides):
        data = {
            "code": "products",
            "sql_query": "SELECT id AS value, name AS label FROM products WHERE name ILIKE :term_prefix",
            "is_active": True,
            "min_term_length": 0,
            "default_limit": 20,
            "max_limit": 100,
            "timeout_ms": 1500,
        }
        data.update(overrides)
        return SimpleNamespace(**data)

    def test_search_returns_named_value_and_label_columns(self):
        result = FakeResult(["value", "label"], [("P1", "Product One")])

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source()
        ), patch.object(
            lookup_sources_module.db.session, "execute", side_effect=[None, result]
        ), patch.object(
            lookup_sources_module.db.session, "rollback"
        ):
            response = self.client.get("/api/lookups/products?term=Pro&limit=5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], [{"id": "P1", "name": "Product One"}])

    def test_search_uses_single_column_for_value_and_label(self):
        result = FakeResult(["reason_code"], [("DAMAGED",)])

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source(
                sql_query="SELECT code FROM reason_codes"
            )
        ), patch.object(
            lookup_sources_module.db.session, "execute", side_effect=[None, result]
        ), patch.object(
            lookup_sources_module.db.session, "rollback"
        ):
            response = self.client.get("/api/lookups/reason-codes?term=Dam")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], [{"id": "DAMAGED", "name": "DAMAGED"}])

    def test_canonical_lookup_keeps_one_shape_for_search_options_and_resolution(self):
        for suffix, enforce, value in (("?term=Pro", True, None), ("", False, None), ("?value=P1", False, "P1")):
            with self.subTest(suffix=suffix), patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
                lookup_sources_module, "_lookup_source_or_404", return_value=self._source(min_term_length=3)
            ), patch.object(lookup_sources_module, "_execute_lookup", return_value=([{"id": "P1", "name": "Product One"}], 1)) as execute:
                response = self.client.get("/api/lookups/products" + suffix)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json, {"data": [{"id": "P1", "name": "Product One"}], "meta": {"count": 1}})
                self.assertEqual(execute.call_args.kwargs["enforce_min_term"], enforce)
                self.assertEqual(execute.call_args.kwargs["value"], value)

    def test_canonical_lookup_rejects_ambiguous_query(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source()
        ), patch.object(lookup_sources_module, "_execute_lookup") as execute:
            response = self.client.get("/api/lookups/products?term=Pro&value=P1")
        self.assertEqual(response.status_code, 422)
        execute.assert_not_called()

    def test_user_directory_lookup_is_admin_only_for_all_runtime_shapes(self):
        for is_authenticated, admin in ((True, False), (False, False), (True, True)):
            for suffix in ('', '?value=7', '?term=Test'):
                user = SimpleNamespace(is_authenticated=is_authenticated, has_role=lambda _role: admin)
                result = FakeResult(['value', 'label'], [(7, 'Test user')])
                with self.subTest(admin=admin, suffix=suffix), patch('Web.api.auth_utils.validate_session_or_api_key', return_value=True), patch.object(
                    lookup_sources_module, 'current_user', user
                ), patch.object(lookup_sources_module, '_lookup_source_or_404', return_value=self._source(code='users_active')), patch.object(
                    lookup_sources_module.db.session, 'execute', side_effect=[None, result]
                ) as execute, patch.object(lookup_sources_module.db.session, 'rollback'):
                    response = self.client.get('/api/lookups/users_active' + suffix)
                    self.assertEqual(response.status_code, 200 if admin else 403)
                    if not admin:
                        execute.assert_not_called()

    def test_search_respects_min_term_length_without_querying(self):
        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source(min_term_length=3)
        ), patch.object(
            lookup_sources_module.db.session, "execute"
        ) as execute_mock, patch.object(
            lookup_sources_module.db.session, "rollback"
        ):
            response = self.client.get("/api/lookups/products?term=Pr")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], [])
        execute_mock.assert_not_called()

    def test_search_passes_named_lookup_params_to_sql(self):
        result = FakeResult(["value", "label"], [("P1", "Product One")])

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source(
                sql_query=(
                    "SELECT id AS value, name AS label FROM products "
                    "WHERE owner_id = :owner_id AND name ILIKE :term_prefix"
                )
            )
        ), patch.object(
            lookup_sources_module.db.session, "execute", side_effect=[None, result]
        ) as execute_mock, patch.object(
            lookup_sources_module.db.session, "rollback"
        ):
            response = self.client.get(
                "/api/lookups/products?term=Pro&param[owner_id]=OWNER-1"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], [{"id": "P1", "name": "Product One"}])
        sql_params = execute_mock.call_args_list[1].args[1]
        self.assertEqual(sql_params["owner_id"], "OWNER-1")
        self.assertEqual(sql_params["term_prefix"], "Pro%")

    def test_search_binds_an_unsent_lookup_param_as_null(self):
        # A form asks before the field a parameter maps from has a value.
        result = FakeResult(["value", "label"], [])

        with patch("Web.api.auth_utils.validate_session_or_api_key", return_value=True), patch.object(
            lookup_sources_module, "_lookup_source_or_404", return_value=self._source(
                sql_query="SELECT id AS value, name AS label FROM suppliers WHERE owner_id = CAST(:owner_id AS text)"
            )
        ), patch.object(
            lookup_sources_module.db.session, "execute", side_effect=[None, result]
        ) as execute_mock, patch.object(
            lookup_sources_module.db.session, "rollback"
        ):
            response = self.client.get("/api/lookups/suppliers?limit=100")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(execute_mock.call_args_list[1].args[1]["owner_id"])

    def test_lookup_sql_allows_read_only_cte(self):
        sql = normalize_rule_sql(
            "WITH matches AS (SELECT id, name FROM products) SELECT id, name FROM matches"
        )

        self.assertTrue(sql.startswith("WITH matches"))

    def test_lookup_sql_rejects_data_changing_cte(self):
        with self.assertRaisesRegex(ValueError, "must not contain INSERT, UPDATE, DELETE or MERGE"):
            normalize_rule_sql(
                "WITH removed AS (DELETE FROM users RETURNING id) SELECT id FROM removed"
            )


if __name__ == "__main__":
    unittest.main()
