"""Sequences admin pages: list, create, edit, detail, set value, restart and test next values."""

import json
import os
import re
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import resolve_button_action
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_sequences": "Table",
    "admin_sequence_create": "Form",
    "admin_sequence_edit": "Form",
    "admin_sequence_detail": "Form",
    "admin_sequence_set_value": "Form",
    "admin_sequence_restart": "Form",
    "admin_sequence_take_next": "Form",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _button(name, button_id):
    config = _page(name)
    resolved = resolve_button_action(config, config["type"], button_id)
    assert resolved is not None, (name, button_id)
    return config, resolved


def _rest_call(monkeypatch, name, button_id, params, response=None, status=200):
    """Run a page's request action with a mocked HTTP session; return (method, url, json)."""
    config, resolved = _button(name, button_id)
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = status
    session.request.return_value.json.return_value = response or {"data": {}}
    monkeypatch.setattr("requests.Session", lambda: session)
    app = Flask(__name__)
    app.config["INTERNAL_APPLICATION_URL"] = "http://127.0.0.1:5002"
    executor = ActionExecutor({"id": button_id, "action_rest": resolved.action["request"]},
                              config.get("form_structure", []), logger=app.logger)
    with app.test_request_context("/gui/page/x/actions/y/execute"):
        result = executor._execute_rest(params, None)
    call = session.request.call_args
    return call.args[0], call.args[1], call.kwargs["json"], result


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_every_linked_page_is_a_sequence_page_in_the_fragment():
    targets = set()
    for name in PAGES:
        text = json.dumps(_page(name))
        targets |= set(re.findall(r'"(?:link_page|page)": "([a-z_]+)"', text))
    assert targets and targets <= set(PAGES)


def test_loaded_fields_name_a_column_of_their_load_sql():
    for name in PAGES:
        config = _page(name)
        sql = config.get("load_sql") or ""
        for field in config.get("form_structure", []):
            column = field.get("autoPopulateColumn")
            if column:
                assert re.search(rf"(\bAS {column}\b|\br\.{column}\b)", sql), (name, column)
        if sql:
            inputs = [f for f in config["form_structure"] if f.get("type") not in ("button", "header", "alert")]
            assert all(f.get("autoPopulateColumn") or f.get("defaultValue") is not None for f in inputs), name


def test_list_shows_the_original_columns_and_reads_state_without_consuming():
    table = _page("admin_sequences")["elements"]["table"]
    for column in ("code", "description", "format_preview", "is_active"):
        assert table["columns"][column]["visible"]
    assert table["columns"]["code"]["link"]["link_page"] == "admin_sequence_detail"
    assert "nextval" not in table["sql"].lower()
    assert "query_to_xml" in table["sql"]


def test_create_posts_every_setting_to_the_sequences_endpoint(monkeypatch):
    form = {"code": "PKG", "description": "Packages", "start_value": 5, "increment_by": 2, "min_value": 1,
            "max_value": None, "cycle": True, "prefix": "P-", "suffix": "", "pad_width": 6, "pad_char": "0"}
    method, url, body, _ = _rest_call(monkeypatch, "admin_sequence_create", "btn_create", form)
    assert (method, url) == ("POST", "http://127.0.0.1:5002/api/sequences")
    assert body == form


def test_edit_patches_settings_and_active_flag_not_code_or_start(monkeypatch):
    form = {"code": "PKG/1", "description": "x", "start_value": 5, "increment_by": 3, "min_value": None,
            "max_value": 99, "cycle": False, "prefix": "", "suffix": "-S", "pad_width": 0, "pad_char": "#",
            "is_active": True}
    method, url, body, _ = _rest_call(monkeypatch, "admin_sequence_edit", "btn_update", form)
    assert (method, url) == ("PATCH", "http://127.0.0.1:5002/api/sequences/PKG%2F1")
    assert "code" not in body and "start_value" not in body
    assert body == {k: v for k, v in form.items() if k not in ("code", "start_value")}
    fields = {f["name"]: f for f in _page("admin_sequence_edit")["form_structure"] if f.get("name")}
    assert fields["code"]["readOnly"] and fields["start_value"]["readOnly"]


def test_set_value_and_restart_go_through_their_endpoints(monkeypatch):
    method, url, body, _ = _rest_call(monkeypatch, "admin_sequence_set_value", "btn_set_value",
                                      {"code": "PKG", "value": 500, "is_called": False})
    assert (method, url, body) == ("POST", "http://127.0.0.1:5002/api/sequences/PKG/set",
                                   {"value": 500, "is_called": False})
    method, url, body, _ = _rest_call(monkeypatch, "admin_sequence_restart", "btn_restart",
                                      {"code": "PKG", "restart_value": 7})
    assert (method, url, body) == ("POST", "http://127.0.0.1:5002/api/sequences/PKG/restart", {"start_value": 7})
    for name in ("admin_sequence_set_value", "admin_sequence_restart", "admin_sequence_take_next"):
        alert = next(f for f in _page(name)["form_structure"] if f["type"] == "alert")
        assert alert["alertType"] == "warning"


def test_deactivate_deletes_by_selected_code_after_confirming(monkeypatch):
    config, resolved = _button("admin_sequences", "btn_deactivate_sequence")
    assert resolved.action["confirm"]
    assert resolved.button["disabled_when"] == {"source": "row", "field": "is_active", "op": "eq", "value": False}
    method, url, body, _ = _rest_call(monkeypatch, "admin_sequences", "btn_deactivate_sequence", {"code": "PKG"})
    assert (method, url) == ("DELETE", "http://127.0.0.1:5002/api/sequences/PKG")


def test_test_next_shows_the_values_taken_in_a_dialog(monkeypatch):
    response = {"data": {"code": "PKG", "count": 2, "values": [5, 6], "formatted": ["P-5", "P-6"]}}
    method, url, body, result = _rest_call(monkeypatch, "admin_sequence_take_next", "btn_get_next",
                                           {"code": "PKG", "count": 2}, response)
    assert (method, url, body) == ("POST", "http://127.0.0.1:5002/api/sequences/PKG/next",
                                   {"count": 2, "format": True})
    _, resolved = _button("admin_sequence_take_next", "btn_get_next")
    done = resolved.action["on_success"]
    assert done["message_mode"] == "dialog" and "navigate" not in done
    assert "{result.data.values}" in done["message"] and done["copy"] == "{result.data.formatted}"
    count = next(f for f in _page("admin_sequence_take_next")["form_structure"] if f.get("name") == "count")
    assert (count["min"], count["max"], count["required"]) == (1, 1000, True)


def test_detail_buttons_open_the_action_forms_for_the_same_code():
    config = _page("admin_sequence_detail")
    buttons = {f["id"]: f["action"] for f in config["form_structure"] if f["type"] == "button"}
    assert {b["on_success"]["navigate"]["page"] for b in buttons.values()} == {
        "admin_sequence_take_next", "admin_sequence_set_value", "admin_sequence_restart", "admin_sequence_edit"}
    for action in buttons.values():
        assert action["type"] == "navigate"
        assert action["on_success"]["navigate"]["params"] == {"code": {"type": "form_field", "value": "code"}}


# --- SQL against PostgreSQL (opt-in, like the other page SQL tests) -------------------------------

postgres = pytest.mark.skipif(os.environ.get("PAGE_POSTGRES_TESTS") != "1", reason="requires local PostgreSQL")


@pytest.fixture
def pg():
    from sqlalchemy import create_engine, text
    from Web.config import SQLALCHEMY_DATABASE_URI

    engine = create_engine(os.environ.get("PAGE_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    schema = "seq_test_" + uuid4().hex[:12]
    with engine.connect() as conn:
        transaction = conn.begin()
        conn.execute(text(f"""
            CREATE SCHEMA {schema};
            CREATE TABLE {schema}.sequence_registry (
                id bigserial, code text, db_schema text, db_sequence_name text, description text,
                is_active boolean, start_value bigint, increment_by bigint, min_value bigint, max_value bigint,
                cycle boolean, prefix text, suffix text, pad_width int, pad_char varchar(1),
                updated_at timestamptz DEFAULT now());
            CREATE SEQUENCE {schema}."seq_used" START WITH 1;
            CREATE SEQUENCE {schema}."seq_fresh" START WITH 40;
            SELECT nextval('{schema}."seq_used"'), nextval('{schema}."seq_used"');
            INSERT INTO {schema}.sequence_registry
              (code, db_schema, db_sequence_name, is_active, start_value, increment_by, cycle, prefix, suffix,
               pad_width, pad_char)
            VALUES ('USED', '{schema}', 'seq_used', true, 1, 1, false, 'LP', '', 8, '0'),
                   ('FRESH', '{schema}', 'seq_fresh', true, 40, 5, false, '', '-X', 1, '0'),
                   ('MISSING', '{schema}', 'seq_missing', false, 1, 1, false, '', '', 0, '0');
        """))
        try:
            yield conn, schema
        finally:
            transaction.rollback()
    engine.dispose()


@postgres
def test_list_reads_current_and_next_values_without_consuming(pg):
    from sqlalchemy import text
    from Web.api.sequences import format_sequence_value

    conn, schema = pg
    sql = _page("admin_sequences")["elements"]["table"]["sql"].replace("engine.sequence_registry",
                                                                     f"{schema}.sequence_registry")
    rows = {row.code: row for row in conn.execute(text(sql))}
    assert (rows["USED"].current_value, rows["USED"].next_value) == (2, format_sequence_value(3, "LP", "", 8, "0"))
    assert (rows["FRESH"].current_value, rows["FRESH"].next_value) == (40, "40-X")
    assert rows["MISSING"].current_value is None  # a registry row without its sequence still lists
    assert rows["USED"].format_preview == "LP00000000"
    assert conn.execute(text(f'SELECT last_value FROM {schema}."seq_used"')).scalar() == 2


@postgres
def test_detail_reports_called_state_like_the_state_endpoint(pg):
    from sqlalchemy import text

    conn, schema = pg
    sql = _page("admin_sequence_detail")["load_sql"].replace("engine.sequence_registry", f"{schema}.sequence_registry")
    used = conn.execute(text(sql), {"code": "USED"}).mappings().one()
    fresh = conn.execute(text(sql), {"code": "FRESH"}).mappings().one()
    assert (used["current_value"], used["is_called"], used["example_output"]) == ("2", "Yes", "LP00000002")
    assert (fresh["current_value"], fresh["is_called"], fresh["next_value"]) == ("40", "No", "40-X")
