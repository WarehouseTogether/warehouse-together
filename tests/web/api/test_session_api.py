import sys
import unittest
from pathlib import Path

from marshmallow import ValidationError


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.api.session import ChangePasswordSchema, DefaultPageSchema


class ChangePasswordSchemaTest(unittest.TestCase):
    def test_accepts_current_and_valid_new_password(self):
        data = ChangePasswordSchema().load(
            {
                "current_password": "old-password",
                "new_password": "new-password",
            }
        )

        self.assertEqual(data["new_password"], "new-password")

    def test_rejects_short_new_password(self):
        with self.assertRaises(ValidationError) as raised:
            ChangePasswordSchema().load(
                {
                    "current_password": "old-password",
                    "new_password": "short",
                }
            )

        self.assertIn("new_password", raised.exception.messages)


class DefaultPageSchemaTest(unittest.TestCase):
    def test_accepts_in_app_pages_and_clearing(self):
        for value in ("/ui#/pages/stock_enquiry", "/ui#/pages/orders?status=open", "/ui#/admin/scheduler", None):
            self.assertEqual(DefaultPageSchema().load({"default_page": value})["default_page"], value)

    def test_rejects_external_and_non_spa_urls(self):
        for value in ("https://evil.example", "//evil.example", "/logout", "#/pages/x", "/ui#/pages/", ""):
            with self.assertRaises(ValidationError, msg=value):
                DefaultPageSchema().load({"default_page": value})


if __name__ == "__main__":
    unittest.main()


def test_password_change_blocks_work_but_allows_recovery(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from flask import Flask
    from werkzeug.exceptions import Forbidden
    from Web import security
    from Web.api import auth_utils, session

    user = SimpleNamespace(is_authenticated=True, active=True, force_password_change=True,
                           id=7, roles=[], handset_token="old")
    app = Flask(__name__)
    from flask_smorest import Api
    app.config.update(API_TITLE="Test", API_VERSION="1", OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(session.blp)
    monkeypatch.setattr(security, "current_user", user)
    monkeypatch.setattr(session, "current_user", user)
    monkeypatch.setattr(auth_utils, "_get_session_authenticated_user", lambda: user)
    app.before_request(security.require_password_change)
    with app.test_request_context("/api/orders"):
        assert security.require_password_change()[1] == 403
        with pytest.raises(Forbidden):
            auth_utils.validate_session_or_api_key()
    for path, method in [("whoami", "GET"), ("change-password", "POST")]:
        with app.test_request_context("/api/session/" + path, method=method):
            assert security.require_password_change() is None
            assert auth_utils.validate_session_or_api_key()
    assert app.test_client().get("/api/session/whoami").json["user"]["handset_token"] is None
    monkeypatch.setattr(auth_utils, "_get_session_authenticated_user", lambda: None)
    monkeypatch.setattr(auth_utils, "User", SimpleNamespace(query=SimpleNamespace(
        filter_by=lambda **kw: SimpleNamespace(first=lambda: user))))
    with app.test_request_context("/api/orders", headers={"X-Handset-Token": "old"}):
        with pytest.raises(Forbidden):
            auth_utils.validate_session_or_api_key()
