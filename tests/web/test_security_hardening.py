import importlib
import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, jsonify
from flask import Blueprint
from werkzeug.exceptions import HTTPException


WEB_ROOT = Path(__file__).resolve().parents[2] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))
HANDSET_ROOT = WEB_ROOT.parent / "Handset_Server"

from Web.api.app_setup import _register_session_api_csrf_gate
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor
from Web.api.login_rate_limit import init_app as init_rate_limit, login_rate_limited
from Web.setup import setup_is_complete
from Web.engine.waves import service as wave_service


class SecurityHardeningTest(unittest.TestCase):
    def _load_web_config(self, env, *, unset=()):
        with patch.dict(os.environ, env, clear=False):
            for key in unset:
                os.environ.pop(key, None)
            sys.modules.pop("Web.config", None)
            return importlib.import_module("Web.config")

    def _load_handset_runtime_config(self, env):
        if str(HANDSET_ROOT) not in sys.path:
            sys.path.insert(0, str(HANDSET_ROOT))

        with patch.dict(os.environ, env, clear=False):
            sys.modules.pop("runtime_config", None)
            return importlib.import_module("runtime_config")

    def test_session_api_write_requires_csrf_token(self):
        app = Flask(__name__)
        app.config.update(SECRET_KEY="test-secret", WTF_CSRF_ENABLED=True)
        _register_session_api_csrf_gate(app)

        @app.post("/api/example")
        def example():
            return jsonify({"ok": True})

        client = app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = "1"

        response = client.post("/api/example", json={"value": 1})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["code"], 400)
        self.assertEqual(response.get_json()["message"], "CSRF token missing or invalid")
        self.assertEqual(
            response.get_json()["errors"]["csrf_token"],
            "CSRF token missing or invalid",
        )

    def test_api_key_style_write_without_session_does_not_require_csrf(self):
        app = Flask(__name__)
        app.config.update(SECRET_KEY="test-secret", WTF_CSRF_ENABLED=True)
        _register_session_api_csrf_gate(app)

        @app.post("/api/example")
        def example():
            return jsonify({"ok": True})

        response = app.test_client().post("/api/example", json={"value": 1})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"ok": True})

    def test_handset_socket_origins_default_to_local_addresses(self):
        config = self._load_handset_runtime_config(
            {
                "WEB_APP_PORT": "5002",
                "HANDSET_SERVER_PORT": "8081",
                "HANDSET_ALLOWED_ORIGINS": "",
            }
        )

        self.assertNotEqual(config.HANDSET_ALLOWED_ORIGINS, "*")
        self.assertIn("http://localhost:5002", config.HANDSET_ALLOWED_ORIGINS)
        self.assertIn("http://127.0.0.1:5002", config.HANDSET_ALLOWED_ORIGINS)

    def test_handset_socket_origins_can_be_configured_for_deployment(self):
        config = self._load_handset_runtime_config(
            {
                "HANDSET_ALLOWED_ORIGINS": "https://wms.example.com, https://wms.example.com/ui/",
            }
        )

        self.assertEqual(config.HANDSET_ALLOWED_ORIGINS, ["https://wms.example.com"])

    def test_handset_socket_token_is_read_from_auth_payload_not_query_fields(self):
        if str(HANDSET_ROOT) not in sys.path:
            sys.path.insert(0, str(HANDSET_ROOT))
        import handset_server

        self.assertEqual(
            handset_server._get_handset_token({"handsetToken": " token-123 "}),
            "token-123",
        )
        self.assertIsNone(handset_server._get_handset_token({"sessionId": "leaked-token"}))
        self.assertIsNone(handset_server._get_handset_token(None))

    def test_cookie_security_tracks_public_https_without_breaking_local_http(self):
        local = self._load_web_config(
            {"WEB_BASE_URL": "http://localhost:5002"},
            unset=("SESSION_COOKIE_SECURE",),
        )
        self.assertFalse(local.SESSION_COOKIE_SECURE)
        self.assertEqual(local.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertTrue(local.SESSION_COOKIE_HTTPONLY)

        https = self._load_web_config(
            {"WEB_BASE_URL": "https://wms.example.com"},
            unset=("SESSION_COOKIE_SECURE",),
        )
        self.assertTrue(https.SESSION_COOKIE_SECURE)
        self.assertTrue(https.REMEMBER_COOKIE_SECURE)
        self.assertEqual(https.REMEMBER_COOKIE_SAMESITE, "Lax")

    def test_cookie_secure_flag_can_be_overridden_for_proxy_compatibility(self):
        config = self._load_web_config(
            {
                "WEB_BASE_URL": "https://wms.example.com",
                "SESSION_COOKIE_SECURE": "false",
            }
        )
        self.assertFalse(config.SESSION_COOKIE_SECURE)
        self.assertFalse(config.REMEMBER_COOKIE_SECURE)

    def test_login_limits_are_shared_across_json_and_html_login_routes(self):
        app = Flask(__name__)
        app.config.update(
            SECRET_KEY="test-secret",
            LOGIN_RATE_LIMIT_ACCOUNT="2 per minute",
            LOGIN_RATE_LIMIT_GLOBAL="100 per minute",
            RATELIMIT_STORAGE_URI="memory://",
            TESTING=True,
        )

        security = Blueprint("security", __name__)

        @security.post("/login")
        def login():
            return "ok"

        app.register_blueprint(security)

        @app.post("/api/session/login")
        @login_rate_limited
        def api_login():
            return jsonify({"status": "ok"})

        init_rate_limit(app)
        client = app.test_client()

        self.assertEqual(client.post("/login", data={"email": "USER@example.com"}).status_code, 200)
        self.assertEqual(
            client.post("/api/session/login", json={"email": "user@example.com"}).status_code,
            200,
        )
        self.assertEqual(client.post("/login", data={"email": "user@example.com"}).status_code, 429)

    def test_wave_selection_accepts_single_read_query(self):
        error = wave_service.validate_wave_filter_sql(
            "SELECT orderline_id FROM wave_candidates WHERE customer ILIKE 'Acme%'"
        )

        self.assertIsNone(error)

    def test_wave_filter_allows_complex_profile_sql(self):
        subquery_error = wave_service.validate_wave_filter_sql(
            "SELECT orderline_id FROM wave_candidates WHERE order_id IN (SELECT order_id FROM wave_candidates)"
        )
        function_error = wave_service.validate_wave_filter_sql(
            "SELECT orderline_id FROM wave_candidates WHERE coalesce(customer, '') = ''"
        )

        self.assertIsNone(subquery_error)
        self.assertIsNone(function_error)

    def test_action_rest_rejects_external_urls(self):
        app = Flask(__name__)
        executor = ActionExecutor(
            {"id": "send", "action_rest": {"method": "POST", "url": "https://example.com/hook"}},
            [],
            logger=app.logger,
        )

        with app.test_request_context("/gui/page/test/actions/send/execute"):
            with self.assertRaisesRegex(ValueError, "External action_rest URLs are not allowed"):
                executor._execute_rest({}, None)

    def test_action_rest_interpolates_safe_internal_path_and_forwards_csrf(self):
        app = Flask(__name__)
        app.config.update(
            INTERNAL_APPLICATION_URL="http://127.0.0.1:5002",
            SESSION_COOKIE_NAME="session",
        )
        executor = ActionExecutor(
            {
                "id": "send",
                "action_rest": {
                    "method": "POST",
                    "url": "/api/outbound-shipments/{shipment_id}/ship",
                    "path_mapping": {
                        "shipment_id": {"type": "url_param", "value": "shipment_id"},
                    },
                    "json_mapping": {
                        "indicative_quantity": {
                            "type": "form_field",
                            "value": "indicative_quantity",
                        },
                        "tracking_reference": {
                            "type": "form_field",
                            "value": "tracking_reference",
                        },
                    },
                },
            },
            [],
            logger=app.logger,
        )

        class FakeResponse:
            status_code = 200
            text = '{"ok": true}'

            def json(self):
                return {"ok": True}

        class FakeSession:
            request_kwargs = None
            cookie_jar = {}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            @property
            def cookies(self):
                return FakeSession.cookie_jar

            def request(self, *args, **kwargs):
                FakeSession.request_kwargs = {"args": args, "kwargs": kwargs}
                return FakeResponse()

        with app.test_request_context(
            "/gui/page/test/actions/send/execute",
            headers={
                "Host": "attacker.example",
                "Cookie": "session=session-123; analytics=tracking-456",
                "X-CSRFToken": "csrf-123",
            },
        ):
            with patch("requests.Session", FakeSession):
                result = executor._execute_rest(
                    {
                        "shipment_id": "SHIP 1/2",
                        "indicative_quantity": Decimal("7"),
                        "tracking_reference": "TRACK-1",
                    },
                    None,
                )

        self.assertEqual(result, {"ok": True})
        args = FakeSession.request_kwargs["args"]
        kwargs = FakeSession.request_kwargs["kwargs"]
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "http://127.0.0.1:5002/api/outbound-shipments/SHIP%201%2F2/ship",
        )
        self.assertEqual(
            kwargs["json"],
            {"indicative_quantity": 7, "tracking_reference": "TRACK-1"},
        )
        self.assertEqual(kwargs["headers"]["X-CSRFToken"], "csrf-123")
        self.assertEqual(FakeSession.cookie_jar, {"session": "session-123"})

    def test_handset_configuration_writes_require_admin_session(self):
        from Web.api import handset

        app = Flask(__name__)
        non_admin = SimpleNamespace(is_authenticated=True, has_role=lambda _role: False)

        with app.test_request_context("/handset/processes", method="POST"):
            with patch.object(handset, "validate_session_or_api_key", return_value=True), patch.object(
                handset,
                "current_user",
                non_admin,
            ):
                with self.assertRaises(HTTPException) as raised:
                    handset._require_handset_api_auth()

        self.assertEqual(getattr(raised.exception, "code", None), 403)

    def test_handset_configuration_writes_allow_admin_session(self):
        from Web.api import handset

        app = Flask(__name__)
        admin = SimpleNamespace(is_authenticated=True, has_role=lambda role: role == "admin")

        with app.test_request_context("/handset/processes", method="POST"):
            with patch.object(handset, "validate_session_or_api_key", return_value=True), patch.object(
                handset,
                "current_user",
                admin,
            ):
                self.assertIsNone(handset._require_handset_api_auth())

    def test_setup_is_complete_when_any_user_exists(self):
        with patch("setup.db.session.query") as query:
            query.return_value.first.return_value = object()

            self.assertTrue(setup_is_complete())

    def test_setup_is_not_complete_without_users(self):
        with patch("setup.db.session.query") as query:
            query.return_value.first.return_value = None

            self.assertFalse(setup_is_complete())


if __name__ == "__main__":
    unittest.main()
