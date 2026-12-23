"""Password and image fields, help text, link targets from values, table refresh,
confirm placeholders and the current-user SQL binds."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask

from Web.page_system.config_validator import ConfigValidator, is_app_route
from Web.page_system.rendering.helpers import param_utils
from Web.page_system.rendering.helpers.button_actions import (
    normalize_navigate_config,
    render_message_template,
    resolve_navigation_config,
)
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor
from Web.page_system.rendering.helpers.form_data_loader import DataLoader
from Web.page_system.rendering.helpers.form_validator import FormValidator

QUIET = SimpleNamespace(debug=lambda *a: None, info=lambda *a: None, warning=lambda *a: None)
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "page_system"


def form(*fields, **extra):
    return {"type": "Form", "form_layout": {"mode": "grid"}, "form_structure": list(fields), "parameters": {}, **extra}


def table(**table_extra):
    return {"type": "Table", "elements": {"table": {"sql": "SELECT 1", "columns": {"page_name": {}}, "buttons": {}, **table_extra}}}


def errors_for(config):
    return ConfigValidator.validate_config(config)[1]


def has_error(config, text):
    return any(text in error for error in errors_for(config))


def save_button(**action):
    return {"type": "button", "id": "save", "button_label": "Save", "action": {"type": "sql", "sql": "SELECT 1", **action}}


class _Result:
    def __init__(self, columns, row):
        self._columns, self._row = columns, row

    def fetchone(self):
        return self._row

    def keys(self):
        return self._columns

    def close(self):
        pass


# --- Password field -----------------------------------------------------------


def test_password_field_is_valid_and_validated_like_text():
    assert errors_for(form({"type": "password", "name": "password", "required": True, "minlength": 8})) == []
    validator = FormValidator([{"type": "password", "name": "password", "label": "Password", "minlength": 8}])
    assert validator.validate({"password": "short"})[1] == {"password": "Password must be at least 8 characters long."}


@pytest.mark.parametrize("key", ["autoPopulateColumn", "defaultValue"])
def test_password_field_is_never_filled(key):
    assert has_error(form({"type": "password", "name": "password", key: "x"}), f"password fields cannot use {key}")


def test_load_sql_never_returns_a_password():
    structure = [
        {"type": "password", "name": "password", "autoPopulateColumn": "password"},
        {"type": "text", "name": "email", "autoPopulateColumn": "email"},
    ]
    loader = DataLoader("SELECT ...", structure, logger=QUIET)
    connection = SimpleNamespace(execute=lambda *_: _Result(["password", "email"], ("hash", "a@b.c")))
    assert loader.load({}, connection=connection)[0] == {"email": "a@b.c"}


@pytest.mark.parametrize(
    "action,text",
    [
        ({"request": {"url": "/api/users", "method": "GET", "query_mapping": {"p": {"type": "form_field", "value": "password"}}}}, "request.query_mapping"),
        ({"on_success": {"navigate": {"page": "users", "params": {"p": {"type": "form_field", "value": "password"}}}}}, "navigate.params"),
        ({"on_success": {"message": "Set to {form.password}"}}, "cannot be shown in a message"),
        ({"confirm": "Use {form.password}?"}, "cannot be shown in a message"),
    ],
)
def test_password_values_cannot_reach_a_url_or_message(action, text):
    config = form({"type": "password", "name": "password"}, save_button(**action))
    assert has_error(config, text)


def test_password_can_go_in_a_request_body():
    config = form(
        {"type": "password", "name": "password"},
        save_button(request={"url": "/api/users", "json_mapping": {"password": {"type": "form_field", "value": "password"}}}),
    )
    assert errors_for(config) == []


def test_password_values_are_masked_in_the_action_debug_log():
    logged = []
    logger = SimpleNamespace(debug=lambda *a: logged.append(a), info=lambda *a: None)
    executor = ActionExecutor({"id": "save", "action_sql": "SELECT 1"}, [{"type": "password", "name": "password"}], logger=logger)
    assert executor._loggable({"password": "s3cret", "email": "a@b.c"}) == {"password": "***", "email": "a@b.c"}


# --- Help text and image preview ---------------------------------------------


def test_help_text_must_be_text():
    assert errors_for(form({"type": "text", "name": "code", "help": "Unique code, upper case."})) == []
    assert has_error(form({"type": "text", "name": "code", "help": ""}), "help must be non-empty text")
    assert has_error(form({"type": "text", "name": "code", "help": 3}), "help must be non-empty text")


def test_image_field_reads_another_field_and_is_not_an_input():
    config = form(
        {"type": "text", "name": "logo_url"},
        {"type": "image", "label": "Logo", "source_field": "logo_url", "help": "Preview"},
    )
    assert errors_for(config) == []
    assert has_error(form({"type": "image", "source_field": "nope"}), "source_field must name a form field")
    assert has_error(form({"type": "text", "name": "a", "source_field": "a"}), "source_field applies to image and label_preview fields")
    validator = FormValidator(config["form_structure"])
    assert validator.validate({"logo_url": "https://x/logo.png"}) == (True, {})


# --- Link targets from values and app routes ---------------------------------


@pytest.mark.parametrize(
    "value,ok",
    [
        ("#/admin/pages?type=label", True),
        ("#/admin/settings/clients", True),
        ("#/pages/users?view=none", True),
        ("javascript:alert(1)", False),
        ("#javascript:alert(1)", False),
        ("#//evil.example", False),
        ("#/a/../../x", False),
        ("https://evil.example", False),
        ("#/a b", False),
    ],
)
def test_app_routes_stay_inside_the_app(value, ok):
    assert is_app_route(value) is ok


def test_link_page_accepts_names_routes_and_value_sources():
    for link_page in ("users", "#/admin/pages?type=label", {"type": "table_column", "value": "page_name"}):
        config = table(columns={"page_name": {"link": {"link_page": link_page, "parameters": {}}}})
        assert errors_for(config) == [], link_page
    bad = table(columns={"page_name": {"link": {"link_page": "#javascript:x"}}})
    assert has_error(bad, "app routes must start with #/")
    bad_source = table(columns={"page_name": {"link": {"link_page": {"type": "sql", "value": "x"}}}})
    assert has_error(bad_source, "type table_column, form_field, url_param, action_result")
    bad_button = table(buttons={"open": {"title": "Open", "link": {"link_page": {"type": "table_column"}}}})
    assert has_error(bad_button, "Table button 'open': link.link_page")


def test_navigate_page_accepts_a_value_source():
    navigate = {"page": {"type": "action_result", "value": "page_name"}, "params": {}}
    assert errors_for(form(save_button(on_success={"navigate": navigate}))) == []
    assert has_error(form(save_button(on_success={"navigate": {"page": "#bad"}})), "app routes must start with #/")
    assert normalize_navigate_config(navigate)["page"] == {"type": "action_result", "value": "page_name"}


class _Pages:
    """Stands in for db_session.query(Pages).filter_by(name=...).first()."""

    def __init__(self, names):
        self.names = names

    def query(self, _model):
        return self

    def filter_by(self, name):
        self.wanted = name
        return self

    def first(self):
        return SimpleNamespace(name=self.wanted) if self.wanted in self.names else None


def _navigate(page, **sources):
    values = {"url_params": {}, "form_data": {}, "selected_row": {}, "selected_rows": [], "action_result": {}}
    values.update(sources)
    return resolve_navigation_config({"page": page, "params": {}}, db_session=_Pages({"edit_label"}), pages_model=None, **values)


def test_navigation_resolves_the_target_page_from_a_value():
    assert _navigate({"type": "table_column", "value": "page_name"}, selected_row={"page_name": "edit_label"})["page"] == "edit_label"
    assert _navigate({"type": "action_result", "value": "next"}, action_result={"next": "edit_label"})["page"] == "edit_label"
    assert _navigate({"type": "form_field", "value": "target"}, form_data={"target": "#/admin/pages?type=label"})["page"] == "#/admin/pages?type=label"
    with pytest.raises(ValueError, match="not found"):
        _navigate({"type": "table_column", "value": "page_name"}, selected_row={"page_name": "missing"})
    with pytest.raises(ValueError, match="app route"):
        _navigate({"type": "form_field", "value": "target"}, form_data={"target": "#javascript:alert(1)"})
    assert _navigate("#/admin/printing")["page"] == "#/admin/printing"


# --- Table auto-refresh -------------------------------------------------------


@pytest.mark.parametrize("refresh,ok", [(0, True), (5, True), (60, True), (86400, True), (4, False), (-1, False), ("5", False), (5.5, False), (True, False)])
def test_table_refresh_seconds(refresh, ok):
    assert (errors_for(table(refresh=refresh)) == []) is ok


# --- Confirm placeholders -----------------------------------------------------


def test_confirm_placeholders_are_checked_like_messages():
    assert errors_for(form({"type": "text", "name": "code"}, save_button(confirm="Delete {form.code}?"))) == []
    assert has_error(form(save_button(confirm="Delete {results.code}?")), "confirm: unknown placeholder")
    assert has_error(form(save_button(confirm={"message": "Delete {rows.code}?"})), "confirm: unknown placeholder")


def test_message_template_fixtures_shared_with_the_browser():
    # tests/frontend/lib/actionMessage.test.ts runs the same cases.
    for case in json.loads((FIXTURES / "message_templates.json").read_text()):
        assert render_message_template(case["template"], case["values"]) == case["expected"], case


# --- Current user binds -------------------------------------------------------


def test_current_user_binds_are_none_outside_a_request():
    assert param_utils.current_user_binds() == {"current_user_id": None, "current_user_email": None}


def test_current_user_binds_come_from_the_signed_in_user():
    user = SimpleNamespace(is_authenticated=True, id=7, email="ops@example.com")
    with patch("flask_login.current_user", user):
        assert param_utils.current_user_binds() == {"current_user_id": 7, "current_user_email": "ops@example.com"}
    with patch("flask_login.current_user", SimpleNamespace(is_authenticated=False, id=None)):
        assert param_utils.current_user_binds()["current_user_id"] is None


def test_current_user_names_are_reserved():
    config = form({"type": "text", "name": "a"})
    config["parameters"] = {"current_user_id": {"type": "number"}}
    assert has_error(config, "is set by the server")


def test_action_sql_binds_the_current_user_over_any_submitted_value():
    executed = {}
    session = SimpleNamespace(
        execute=lambda sql, params: executed.update(params) or SimpleNamespace(returns_rows=False),
        commit=lambda: None,
    )
    user = SimpleNamespace(is_authenticated=True, id=7, email="ops@example.com")
    executor = ActionExecutor({"id": "save", "action_sql": "UPDATE t SET by = :current_user_id"}, [], logger=QUIET)
    app = Flask(__name__)
    with app.app_context(), patch("Web.page_system.rendering.helpers.form_action_executor.db", SimpleNamespace(session=session)), patch("flask_login.current_user", user):
        executor.execute({"current_user_id": 999, "code": "A"})
    assert executed == {"current_user_id": 7, "current_user_email": "ops@example.com", "code": "A"}


def test_table_sql_binds_the_current_user_over_url_values():
    from Web.page_system.routes.tables.renderer import TableRenderer

    captured = []

    class _Rows:
        def scalar(self):
            return 0

        def fetchall(self):
            return []

        def keys(self):
            return []

    session = SimpleNamespace(execute=lambda sql, params: captured.append(dict(params)) or _Rows())
    renderer = TableRenderer(table(), page_object=SimpleNamespace(name="t"), pageversion=None)
    renderer.parameters = {"current_user_id": {"type": "string"}}
    user = SimpleNamespace(is_authenticated=True, id=7, email="ops@example.com")
    app = Flask(__name__)
    with app.test_request_context("/?current_user_id=1"), patch("Web.page_system.routes.tables.renderer.db", SimpleNamespace(session=session)), patch("flask_login.current_user", user):
        renderer.handle_json(__import__("flask").request)
    assert captured and all(p["current_user_id"] == 7 and p["current_user_email"] == "ops@example.com" for p in captured)


# --- Search box across chosen columns ----------------------------------------


def test_search_columns_must_name_table_columns():
    assert errors_for(table(search_columns=["page_name"])) == []
    assert has_error(table(search_columns=["nope"]), "search_columns must be a list")
    assert has_error(table(search_columns="page_name"), "search_columns must be a list")


def test_sql_search_matches_any_chosen_column_with_escaped_wildcards():
    from Web.page_system.routes.tables.renderer import TableRenderer

    cfg = table(search_columns=["code", "page_name", "ghost"], columns={"code": {}, "page_name": {}})
    renderer = TableRenderer(cfg, page_object=SimpleNamespace(name="t"), pageversion=None)
    sql, params = renderer.apply_search("SELECT * FROM x", " 50%_off ")
    assert sql == (
        'SELECT * FROM (SELECT * FROM x) AS search_query WHERE '
        "(CAST(\"code\" AS TEXT) ILIKE :_search ESCAPE '\\' OR CAST(\"page_name\" AS TEXT) ILIKE :_search ESCAPE '\\')"
    )
    assert params == {"_search": "%50\\%\\_off%"}
    assert renderer.apply_search("SELECT 1", "  ") == ("SELECT 1", {})
    plain = TableRenderer(table(), page_object=None, pageversion=None)
    assert plain.apply_search("SELECT 1", "abc") == ("SELECT 1", {})


def test_operation_rows_search_like_the_sql_path():
    from Web.page_system.table_rows import search_rows

    rows = [{"code": "ABC", "name": "Blue lamp"}, {"code": "XYZ", "name": None}, {"code": 12, "name": "Red"}]
    assert search_rows(rows, ["code", "name"], "lamp") == [rows[0]]
    assert search_rows(rows, ["code", "name"], "xy") == [rows[1]]
    assert search_rows(rows, ["code"], "12") == [rows[2]]
    assert search_rows(rows, ["code"], "") == rows


def test_operation_table_endpoint_applies_the_search():
    from Web.page_system.routes.tables.renderer import TableRenderer

    cfg = {"type": "Table", "elements": {"table": {
        "source": {"type": "operation", "operation": "demo.rows"}, "search_columns": ["code"],
        "columns": {"code": {"type": "text"}}, "buttons": {},
    }}}
    renderer = TableRenderer(cfg, page_object=SimpleNamespace(name="t"), pageversion=None)
    app = Flask(__name__)
    rows = [{"code": "ABC"}, {"code": "XYZ"}]
    with app.test_request_context("/?search=xy&length=10"), patch(
        "Web.page_system.rendering.helpers.page_operations.execute_page_operation", return_value=rows
    ):
        result = renderer.handle_json(__import__("flask").request)
    assert result["data"] == [{"code": "XYZ"}] and result["recordsTotal"] == 1


# --- Operation row source errors ----------------------------------------------


def test_operation_source_value_errors_reach_the_user_as_400():
    from Web.page_system.routes.tables import routes as table_routes

    cfg = {"type": "Table", "elements": {"table": {
        "source": {"type": "operation", "operation": "demo.rows"}, "columns": {"code": {}}, "buttons": {},
    }}}
    page = SimpleNamespace(id=1, name="t", active=True, type="Table")
    version = SimpleNamespace(data=cfg)

    class _Query:
        def __init__(self, result):
            self.result = result

        def filter_by(self, **_):
            return self

        def first(self):
            return self.result

    session = SimpleNamespace(query=lambda model: _Query(page if model is table_routes.Pages else version))
    view = table_routes.datatables_json.__wrapped__
    app = Flask(__name__)
    with app.test_request_context("/"), patch.object(table_routes, "db", SimpleNamespace(session=session)), patch.object(
        table_routes, "user_has_access_to_page", return_value=True
    ):
        with patch(
            "Web.page_system.rendering.helpers.page_operations.execute_page_operation",
            side_effect=ValueError("Choose a service first"),
        ):
            response, status = view(page="t")
        assert status == 400 and response.get_json() == {"error": "Choose a service first"}
        with patch(
            "Web.page_system.rendering.helpers.page_operations.execute_page_operation",
            side_effect=RuntimeError("boom"),
        ):
            response, status = view(page="t")
        assert status == 500 and response.get_json()["error"] == "Error processing datatables request"


# --- Form values from a page operation ---------------------------------------


def test_load_source_validation():
    source = {"type": "operation", "operation": "lifecycle.config"}
    assert errors_for(form({"type": "code", "name": "config_json", "autoPopulateColumn": "config_json"}, load_source=source)) == []
    assert has_error(form(load_source=source, load_sql="SELECT 1"), "load_sql or load_source, not both")
    assert has_error(form(load_source={"type": "operation"}), "load_source must be")
    assert has_error(form(load_source={"type": "sql", "operation": "x"}), "load_source must be")
    warnings = ConfigValidator._get_warnings(form({"type": "text", "name": "a", "autoPopulateColumn": "a"}, load_source=source))
    assert not any("autoPopulateColumn" in w for w in warnings)


def _form_load(cfg, operation_patch=None):
    from Web.page_system.routes.forms import routes as form_routes

    page = SimpleNamespace(id=1, name="lifecycle_config", active=True, type="Form")
    app = Flask(__name__)
    view = form_routes.gui_form_load.__wrapped__
    patches = [
        patch.object(form_routes, "get_page_by_name", return_value=page),
        patch.object(form_routes, "user_has_access_to_page", return_value=True),
        patch.object(form_routes, "get_live_version", return_value=SimpleNamespace()),
        patch.object(form_routes, "parse_page_config", return_value=cfg),
    ]
    if operation_patch:
        patches.append(operation_patch)
    with app.test_request_context("/"):
        for p in patches:
            p.start()
        try:
            result = view("lifecycle_config")
        finally:
            for p in patches:
                p.stop()
    response, status = result if isinstance(result, tuple) else (result, 200)
    return status, response.get_json()


def test_form_values_load_from_the_lifecycle_config_operation():
    import json as _json

    from Web.engine.lifecycle.config import DEFAULT_LIFECYCLE_CONFIG

    cfg = form(
        {"type": "code", "name": "config_json", "language": "json", "autoPopulateColumn": "config_json"},
        {"type": "checkbox", "name": "is_default", "autoPopulateColumn": "is_default"},
        {"type": "password", "name": "secret", "autoPopulateColumn": "config_json"},
        load_source={"type": "operation", "operation": "lifecycle.config"},
    )
    with patch("Web.engine.lifecycle.config._read_setting_row", return_value=None):
        status, body = _form_load(cfg)
    assert status == 200
    assert set(body["values"]) == {"config_json", "is_default"}  # the password is never filled
    assert body["values"]["is_default"] is True
    assert _json.loads(body["values"]["config_json"]) == DEFAULT_LIFECYCLE_CONFIG


def test_form_load_operation_value_errors_reach_the_user():
    cfg = form({"type": "text", "name": "a"}, load_source={"type": "operation", "operation": "lifecycle.config"})
    failing = patch(
        "Web.page_system.rendering.helpers.page_operations.execute_page_operation",
        side_effect=ValueError("No lifecycle config for this site"),
    )
    with patch("Web.page_system.routes.forms.routes.db", SimpleNamespace(session=SimpleNamespace(rollback=lambda: None))):
        status, body = _form_load(cfg, failing)
    assert status == 400 and body == {"error": "No lifecycle config for this site"}
