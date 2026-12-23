"""Admin users, permission groups and global settings as catalog pages."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask

from Web.page_system.admin_operations import users as ops
from Web.page_system.config_validator import ConfigValidator
from Web.services import user_management

ROOT = Path(__file__).resolve().parents[4]
CATALOG = ROOT / "Web/page_system/catalog"
PAGES = {
    "admin_users": "Table",
    "admin_user_add": "Form",
    "admin_user_edit": "Form",
    "admin_user_password": "Form",
    "admin_user_roles": "Table",
    "admin_user_role_add": "Form",
    "admin_user_groups": "Table",
    "admin_user_group_add": "Form",
    "admin_user_group_edit": "Form",
    "admin_user_group_members": "Table",
    "admin_user_group_member_add": "Form",
    "admin_settings": "Table",
    "admin_setting_add": "Form",
    "admin_setting_edit": "Form",
    "admin_branding": "Form",
}


def config(name):
    return json.loads((CATALOG / "pages/admin" / f"{name}.json").read_text())


def actions(cfg):
    """Every button action on a form or table page, keyed by button id."""
    found = {}
    for field in cfg.get("form_structure") or []:
        if field.get("type") == "button":
            found[field["id"]] = field["action"]
    for key, button in ((cfg.get("elements") or {}).get("table", {}).get("buttons") or {}).items():
        if button.get("action"):
            found[key] = button["action"]
    return found


def links(value):
    if isinstance(value, dict):
        if "link_page" in value:
            yield value["link_page"]
        if isinstance(value.get("navigate"), dict):
            yield value["navigate"]["page"]
        for child in value.values():
            yield from links(child)
    elif isinstance(value, list):
        for child in value:
            yield from links(child)


# ------------------------------------------------------------------ page configs


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    cfg = config(name)
    assert cfg["type"] == page_type
    valid, errors = ConfigValidator.validate_config(cfg, page_type)
    assert valid, errors


def test_links_stay_inside_the_admin_user_and_settings_pages():
    for name in PAGES:
        for target in links(config(name)):
            assert target in PAGES, (name, target)


def test_every_operation_used_is_registered_and_no_user_write_uses_raw_sql():
    used = set()
    for name in PAGES:
        for button_id, action in actions(config(name)).items():
            assert action["type"] in ("operation", "request"), (name, button_id)
            if action["type"] == "operation":
                used.add(action["operation"])
    assert used <= set(ops.OPERATIONS)
    assert used == set(ops.OPERATIONS)


def test_fragment_registers_every_page_as_admin_only():
    fragment = Path("/private/tmp/claude-501/s/591579872994/scratchpad/admin-migration/fragments/users.json")
    if not fragment.exists():
        pytest.skip("fragment lives in the migration scratchpad")
    folder = json.loads(fragment.read_text())
    assert folder["name"] == "Admin"
    assert {page["name"]: page["type"] for page in folder["pages"]} == PAGES
    for page in folder["pages"]:
        assert page["roles"] == ["admin"]
        assert page["config"] == f"pages/admin/{page['name']}.json"


def test_settings_pages_save_through_the_existing_settings_endpoint():
    add = actions(config("admin_setting_add"))["btn_save_setting"]["request"]
    edit = actions(config("admin_setting_edit"))["btn_save_setting"]["request"]
    for request in (add, edit):
        assert (request["method"], request["url"]) == ("POST", "/gui/admin/settings")
        assert set(request["json_mapping"]) == {"key", "value", "description"}
    delete = actions(config("admin_settings"))["btn_delete_setting"]
    assert delete["confirm"]
    assert (delete["request"]["method"], delete["request"]["url"]) == ("DELETE", "/gui/admin/settings/{key}")


def test_branding_saves_the_key_the_header_logo_reads():
    request = actions(config("admin_branding"))["btn_save_branding"]["request"]
    assert request["url"] == "/gui/admin/settings"
    assert request["json_mapping"]["key"] == {"type": "literal", "value": "branding_logo_url"}
    assert "'branding_logo_url'" in config("admin_branding")["load_sql"]
    session_api = (ROOT / "Web/api/session.py").read_text()
    assert 'filter_by(key="branding_logo_url")' in session_api


def test_settings_list_masks_secret_values_but_edit_loads_the_real_value():
    sql = config("admin_settings")["elements"]["table"]["sql"]
    assert "api_key|secret|token|password" in sql and "right(s.value, 4)" in sql
    assert "SELECT key, value, description" in config("admin_setting_edit")["load_sql"]


def test_user_buttons_cover_the_old_user_manager_actions():
    buttons = config("admin_users")["elements"]["table"]["buttons"]
    assert buttons["btn_add_user"]["link"]["link_page"] == "admin_user_add"
    assert buttons["btn_edit_user"]["link"]["link_page"] == "admin_user_edit"
    assert buttons["btn_reset_password"]["link"]["link_page"] == "admin_user_password"
    assert buttons["btn_user_groups"]["link"]["link_page"] == "admin_user_roles"
    deactivate, activate = buttons["btn_deactivate_user"], buttons["btn_activate_user"]
    assert deactivate["action"]["input"]["active"] is False and deactivate["action"]["confirm"]
    assert activate["action"]["input"]["active"] is True
    assert deactivate["visible_when"]["value"] is True and activate["visible_when"]["value"] is False


def test_home_page_field_uses_the_same_rule_as_the_session_api():
    from Web.api.session import DEFAULT_PAGE_PATTERN

    field = next(f for f in config("admin_user_edit")["form_structure"] if f.get("name") == "default_page")
    assert field["pattern"] == DEFAULT_PAGE_PATTERN


# ------------------------------------------------------------------ operations


def admin(user_id=1, role="admin"):
    return SimpleNamespace(is_authenticated=True, id=user_id, has_role=lambda name: name == role)


@pytest.fixture
def as_admin():
    session = object()
    with patch.object(ops, "_current_user", return_value=admin()), patch.object(ops, "_session", return_value=session):
        yield session


def fake_user(user_id=7, role_ids=(3,), active=True):
    return SimpleNamespace(id=user_id, email="a@example.com", active=active,
                           roles=[SimpleNamespace(id=role_id) for role_id in role_ids], default_page=None)


def test_operations_are_registered_with_the_admin_package():
    from Web.page_system.admin_operations import admin_operations

    registry = admin_operations()
    for name, func in ops.OPERATIONS.items():
        assert name.startswith("users.")
        assert registry[name] is func


@pytest.mark.parametrize("name", sorted(ops.OPERATIONS))
def test_every_operation_requires_the_admin_group(name):
    with patch.object(ops, "_current_user", return_value=admin(role="superuser")):
        with pytest.raises(ValueError, match="Only administrators"):
            ops.OPERATIONS[name]({"user_id": 7, "role_id": 3}, "page.x.y")


def test_create_checks_confirmation_then_uses_the_user_service(as_admin):
    params = {"email": " New@Example.com ", "username": "", "password": "Secret123", "role_id": "3",
              "force_password_change": True}
    with pytest.raises(ValueError, match="Passwords do not match"):
        ops.create_user({**params, "confirm_password": "other"}, "src")
    with patch.object(user_management, "create_user", return_value=fake_user()) as create:
        assert ops.create_user({**params, "confirm_password": "Secret123"}, "src")["id"] == 7
    create.assert_called_once_with(as_admin, email="New@Example.com", username=None, password="Secret123",
                                   active=True, force_password_change=True, role_ids=[3])


def test_create_uses_the_api_schema_rules(as_admin):
    base = {"email": "a@example.com", "role_id": 3}
    with pytest.raises(ValueError, match="Email"):
        ops.create_user({**base, "email": "nope", "password": "Secret123", "confirm_password": "Secret123"}, "src")
    with pytest.raises(ValueError, match="Password"):
        ops.create_user({**base, "password": "short", "confirm_password": "short"}, "src")
    with pytest.raises(ValueError, match="Permission group is required"):
        ops.create_user({"email": "a@example.com", "password": "Secret123", "confirm_password": "Secret123"}, "src")


def test_create_accepts_a_role_list_for_a_future_multi_select(as_admin):
    with patch.object(user_management, "create_user", return_value=fake_user()) as create:
        ops.create_user({"email": "a@example.com", "password": "Secret123", "confirm_password": "Secret123",
                         "role_ids": ["3", 4]}, "src")
    assert create.call_args.kwargs["role_ids"] == [3, 4]


def test_update_saves_home_page_with_the_same_commit_and_actor(as_admin):
    user = fake_user()
    with patch.object(user_management, "get_user", return_value=user), \
            patch.object(user_management, "update_user", return_value=user) as update:
        ops.update_user({"user_id": "7", "email": "a@example.com", "username": " Ann ",
                         "default_page": "/ui#/pages/admin_users"}, "src")
    assert user.default_page == "/ui#/pages/admin_users"
    update.assert_called_once_with(as_admin, 7, actor_user_id=1, email="a@example.com", username="Ann")
    with pytest.raises(ValueError, match="Home page"):
        ops.update_user({"user_id": 7, "email": "a@example.com", "default_page": "https://elsewhere"}, "src")


def test_reset_password_checks_confirmation_and_passes_force_flag(as_admin):
    with pytest.raises(ValueError, match="Passwords do not match"):
        ops.reset_password({"user_id": 7, "password": "Secret123", "confirm_password": ""}, "src")
    with patch.object(user_management, "update_user", return_value=fake_user()) as update:
        ops.reset_password({"user_id": 7, "password": "Secret123", "confirm_password": "Secret123",
                            "force_password_change": "true"}, "src")
    update.assert_called_once_with(as_admin, 7, actor_user_id=1, password="Secret123", force_password_change=True)


def test_set_active_reads_literal_or_text_booleans(as_admin):
    with patch.object(user_management, "update_user", return_value=fake_user(active=False)) as update:
        ops.set_active({"user_id": 7, "active": False}, "src")
        ops.set_active({"user_id": 7, "active": "false"}, "src")
    assert [call.kwargs["active"] for call in update.call_args_list] == [False, False]
    with pytest.raises(ValueError, match="active is required"):
        ops.set_active({"user_id": 7}, "src")


def test_self_protection_errors_come_from_the_service(as_admin):
    error = user_management.UserManagementError("You cannot deactivate your own account")
    with patch.object(user_management, "update_user", side_effect=error):
        with pytest.raises(ValueError, match="own account"):
            ops.set_active({"user_id": 1, "active": False}, "src")


def test_add_and_remove_group_change_one_group_at_a_time(as_admin):
    user = fake_user(role_ids=(3,))
    with patch.object(user_management, "get_user", return_value=user), \
            patch.object(user_management, "update_user", return_value=user) as update:
        with pytest.raises(ValueError, match="already in that"):
            ops.add_role({"user_id": 7, "role_id": 3}, "src")
        ops.add_role({"user_id": 7, "role_id": "4"}, "src")
        assert update.call_args.kwargs == {"actor_user_id": 1, "role_ids": {3, 4}}
        with pytest.raises(ValueError, match="at least one permission group"):
            ops.remove_role({"user_id": 7, "role_id": 3}, "src")
        with pytest.raises(ValueError, match="not in that"):
            ops.remove_role({"user_id": 7, "role_id": 9}, "src")
    user = fake_user(role_ids=(3, 4))
    with patch.object(user_management, "get_user", return_value=user), \
            patch.object(user_management, "update_user", return_value=user) as update:
        ops.remove_role({"user_id": 7, "role_id": 4}, "src")
    assert update.call_args.kwargs == {"actor_user_id": 1, "role_ids": {3}}


def test_group_operations_use_the_role_service(as_admin):
    role = SimpleNamespace(id=5, name="night shift")
    with patch.object(user_management, "create_role", return_value=role) as create, \
            patch.object(user_management, "update_role", return_value=role) as update, \
            patch.object(user_management, "delete_role") as delete:
        ops.create_group({"name": " Night Shift ", "description": ""}, "src")
        ops.update_group({"role_id": 5, "name": "night shift", "description": "Nights"}, "src")
        ops.delete_group({"role_id": "5"}, "src")
    create.assert_called_once_with(as_admin, name="Night Shift", description=None)
    update.assert_called_once_with(as_admin, 5, name="night shift", description="Nights")
    delete.assert_called_once_with(as_admin, 5)


def test_operation_errors_reach_the_user_as_their_message():
    from Web.page_system.routes.forms.routes import _classify_submit_error

    for error in (ValueError(ops.PASSWORD_MISMATCH_MESSAGE), user_management.UserManagementConflictError(
            "User with this email already exists")):
        with Flask(__name__).app_context():
            status, payload, _level, _detail = _classify_submit_error(error, [])
        assert status == 400
        assert payload["error"] == str(error)


def test_passwords_are_typed_into_password_fields():
    for name in ("admin_user_add", "admin_user_password"):
        fields = {f.get("name"): f for f in config(name)["form_structure"]}
        assert {fields["password"]["type"], fields["confirm_password"]["type"]} == {"password"}
