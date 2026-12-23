"""Admin API keys as catalog pages."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask

from Web.integrations import api_keys as backend
from Web.page_system.admin_operations import api_keys as ops
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import render_message_template

ROOT = Path(__file__).resolve().parents[4]
PAGES = {"admin_api_keys": "Table", "admin_api_key_create": "Form"}


def config(name):
    return json.loads((ROOT / "Web/page_system/catalog/pages/admin" / f"{name}.json").read_text())


def field(name):
    return next(f for f in config("admin_api_key_create")["form_structure"] if f.get("name") == name)


def table_buttons():
    return config("admin_api_keys")["elements"]["table"]["buttons"]


ADMIN = SimpleNamespace(is_authenticated=True, has_role=lambda role: role == "admin", id=1)
NOT_ADMIN = SimpleNamespace(is_authenticated=True, has_role=lambda role: False, id=2)


@pytest.fixture
def app():
    return Flask(__name__)


# ------------------------------------------------------------------ page configs


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    cfg = config(name)
    assert cfg["type"] == page_type
    assert ConfigValidator.validate_config(cfg, page_type) == (True, [])


def test_table_never_selects_secrets():
    sql = config("admin_api_keys")["elements"]["table"]["sql"].lower()
    assert "key_hash" not in sql
    assert "k.*" not in sql
    columns = config("admin_api_keys")["elements"]["table"]["columns"]
    assert not any("hash" in name or "secret" in name or "raw" in name for name in columns)


def test_scope_options_match_backend_allowed_set():
    scopes = field("scopes")
    assert scopes["type"] == "select" and scopes["multiple"] is True
    values = [option["value"] for option in scopes["options"]]
    assert len(values) == len(set(values))
    assert set(values) == backend.allowed_scopes()


def test_create_shows_raw_key_once_in_dialog():
    button = next(f for f in config("admin_api_key_create")["form_structure"] if f.get("type") == "button")
    action = button["action"]
    assert action["type"] == "operation" and action["operation"] == "api_keys.create"
    on_success = action["on_success"]
    assert on_success["message_mode"] == "dialog"
    assert on_success["copy"] == "{result.raw_key}"
    assert "{result.raw_key}" in on_success["message"]
    assert "navigate" not in on_success  # the key must not travel in a URL
    filled = render_message_template(on_success["message"], {"result": {"name": "K", "raw_key": "SECRET"}})
    assert "SECRET" in filled and '"K"' in filled


def test_row_actions_call_existing_endpoints():
    buttons = table_buttons()
    for key, url in (("btn_deactivate_key", "/api-keys/{key_id}/toggle"),
                     ("btn_activate_key", "/api-keys/{key_id}/toggle"),
                     ("btn_delete_key", "/api-keys/{key_id}/delete")):
        action = buttons[key]["action"]
        assert action["type"] == "request"
        assert action["request"]["url"] == url
        assert action["request"]["path_mapping"]["key_id"]["value"] == "id"
    assert buttons["btn_delete_key"]["action"]["confirm"]
    assert buttons["btn_deactivate_key"]["visible_when"]["value"] is True
    assert buttons["btn_activate_key"]["visible_when"]["value"] is False
    assert buttons["btn_new_key"]["link"]["link_page"] == "admin_api_key_create"


# ------------------------------------------------------------------ operation


def test_operation_is_registered():
    from Web.page_system.admin_operations import admin_operations

    assert admin_operations()["api_keys.create"] is ops.create_key


def run_create(app, params, query="", user=ADMIN):
    calls = []

    def fake_create(payload):
        calls.append(payload)
        return SimpleNamespace(id=7, name=payload["name"]), "RAW"

    with app.test_request_context("/" + query), patch("flask_security.current_user", user), \
            patch.object(backend, "create_api_key", fake_create):
        result = ops.create_key(params, "page.test")
    return result, calls


def test_create_passes_payload_to_shared_backend(app):
    result, calls = run_create(app, {
        "name": "  Integration ", "description": " ", "scopes": ["orders:read"],
        "client_ids": "C1, C2", "owner_ids": "", "expires_at": "2099-06-01T09:30",
    }, "?timezone=Europe/London")
    assert result == {"id": 7, "name": "Integration", "raw_key": "RAW"}
    assert calls == [{
        "name": "Integration", "description": None, "scopes": ["orders:read"],
        "client_ids": "C1, C2", "owner_ids": None, "expires_at": "2099-06-01T09:30:00+01:00",
    }]


@pytest.mark.parametrize("scopes", [None, [], "", ["", " "]])
def test_no_capabilities_ticked_means_full_access(app, scopes):
    _, calls = run_create(app, {"name": "Key", "scopes": scopes})
    assert calls[0]["scopes"] is None


def test_expiry_without_timezone_param_uses_utc(app):
    _, calls = run_create(app, {"name": "Key", "expires_at": "2099-01-01T00:00"})
    assert calls[0]["expires_at"] == "2099-01-01T00:00:00+00:00"


def test_bad_expiry_is_a_clear_error(app):
    with pytest.raises(ValueError, match="Expiry must be a date and time"):
        run_create(app, {"name": "Key", "expires_at": "soon"})


def test_create_requires_admin(app):
    with pytest.raises(ValueError, match="Only administrators"):
        run_create(app, {"name": "Key"}, user=NOT_ADMIN)


@pytest.mark.parametrize("error,expected", [
    (backend.APIKeyCreateError("Invalid payload", {"name": "Key name is required."}), "Key name is required."),
    (backend.APIKeyCreateError('A key with the name "K" already exists.', {"name": "x"}), 'already exists'),
    (backend.APIKeyCreateError("Unknown capability", {"policy": "Unknown capability"}, 422), "Unknown capability"),
])
def test_backend_errors_become_messages(app, error, expected):
    def boom(payload):
        raise error

    with app.test_request_context("/"), patch("flask_security.current_user", ADMIN), \
            patch.object(backend, "create_api_key", boom):
        with pytest.raises(ValueError, match=expected):
            ops.create_key({"name": "Key"}, "page.test")


# ------------------------------------------------------------------ shared back end


def test_backend_create_validates_before_touching_db(app):
    with app.app_context():
        with pytest.raises(backend.APIKeyCreateError) as exc:
            backend.create_api_key({"name": "Key", "scopes": ["bogus:read"]})
        assert exc.value.status_code == 422 and "policy" in exc.value.errors
        with pytest.raises(backend.APIKeyCreateError) as exc:
            backend.create_api_key({"name": "ab"})
        assert exc.value.errors == {"name": "Key name must be between 3 and 100 characters."}


def test_backend_create_stores_only_a_hash(app):
    added = []
    session = SimpleNamespace(add=added.append, commit=lambda: None, rollback=lambda: None)
    class FakeKey(SimpleNamespace):
        query = SimpleNamespace(filter_by=lambda **kw: SimpleNamespace(first=lambda: None))

    with app.app_context(), patch.object(backend.db, "session", session), \
            patch.object(backend, "APIKey", FakeKey):
        key, raw = backend.create_api_key({"name": "Key", "scopes": None})
    assert added == [key]
    assert key.key_hash != raw and backend.pbkdf2_sha256.verify(raw, key.key_hash)
    assert key.scopes is None and key.is_active is True


def test_every_capability_can_be_ticked():

    page = json.loads((Path(__file__).resolve().parents[4] / "Web/page_system/catalog/pages/admin/admin_api_key_create.json").read_text())
    field = next(f for f in page["form_structure"] if f.get("name") == "scopes")
    assert {option["value"] for option in field["options"]} == backend.allowed_scopes()
    button = next(f for f in page["form_structure"] if f["type"] == "button")
    assert button["action"]["on_success"]["acknowledge"]
