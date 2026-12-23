"""Lookup source and search source admin pages, and their page operations."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from werkzeug.exceptions import HTTPException

from Web.page_system.admin_operations import admin_operations
from Web.page_system.admin_operations import sources as ops
from Web.page_system.config_validator import ConfigValidator

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_lookup_sources": "Table",
    "admin_lookup_source_create": "Form",
    "admin_lookup_source_edit": "Form",
    "admin_lookup_source_preview": "Table",
    "admin_search_sources": "Table",
    "admin_search_source_create": "Form",
    "admin_search_source_edit": "Form",
    "admin_search_source_preview": "Table",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _fields(config):
    return {f["name"]: f for f in config["form_structure"] if f.get("name")}


def _button(config, button_id):
    return next(f for f in config["form_structure"] if f.get("type") == "button" and f.get("id") == button_id)


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_operations_are_registered():
    registry = admin_operations()
    for name in ("sources.lookup_preview", "sources.search_create", "sources.search_update", "sources.search_preview"):
        assert registry[name] is ops.OPERATIONS[name]
    assert _page("admin_lookup_source_preview")["elements"]["table"]["source"]["operation"] == "sources.lookup_preview"
    assert _page("admin_search_source_preview")["elements"]["table"]["source"]["operation"] == "sources.search_preview"


@pytest.mark.parametrize("kind", ["lookup", "search"])
def test_edit_forms_load_every_saved_field(kind):
    config = _page(f"admin_{kind}_source_edit")
    for name, field in _fields(config).items():
        if field.get("type") in ("button", "header", "alert") or name.startswith("preview_"):
            assert "autoPopulateColumn" not in field
            continue
        assert field.get("autoPopulateColumn") == name, name
        assert name in config["load_sql"], name
    assert _fields(config)["code"]["readOnly"] is True


def test_lookup_saves_go_through_the_endpoints_with_every_field():
    saved = {"description", "sql_query", "is_active", "min_term_length", "default_limit", "max_limit", "timeout_ms"}
    create = _button(_page("admin_lookup_source_create"), "btn_create")["action"]
    assert create["request"]["method"] == "POST"
    assert create["request"]["url"] == "/api/engine/lookup-sources"
    assert set(create["request"]["json_mapping"]) == saved | {"code"}
    edit = _button(_page("admin_lookup_source_edit"), "btn_save")["action"]
    assert edit["request"]["method"] == "PATCH"
    assert edit["request"]["url"] == "/api/engine/lookup-sources/{code}"
    assert set(edit["request"]["json_mapping"]) == saved  # preview inputs are never saved


def test_limits_match_the_endpoint_ranges():
    lookup = _fields(_page("admin_lookup_source_create"))
    assert (lookup["default_limit"]["min"], lookup["default_limit"]["max"]) == (1, 1000)
    assert (lookup["max_limit"]["min"], lookup["max_limit"]["max"]) == (1, 1000)
    assert (lookup["timeout_ms"]["min"], lookup["timeout_ms"]["max"]) == (100, 10000)
    assert lookup["min_term_length"]["min"] == 0
    search = _fields(_page("admin_search_source_create"))
    assert (search["max_results"]["min"], search["max_results"]["max"]) == (1, 20)
    assert search["min_term_length"]["min"] == 1
    assert search["target_page"]["lookup_source"] == "pages"
    assert search["target_page"]["defaultValue"] == "edit_item"


@pytest.mark.parametrize("kind", ["lookup", "search"])
def test_preview_buttons_open_the_preview_table_with_the_saved_code(kind):
    action = _button(_page(f"admin_{kind}_source_edit"), "btn_preview")["action"]
    assert action["type"] == "navigate"
    nav = action["on_success"]["navigate"]
    assert nav["page"] == f"admin_{kind}_source_preview"
    assert nav["open_mode"] == "modal"
    assert nav["params"]["code"] == {"type": "form_field", "value": "code"}
    assert nav["params"]["term"] == {"type": "form_field", "value": "preview_term"}
    preview_params = _page(f"admin_{kind}_source_preview")["parameters"]
    assert set(nav["params"]) == set(preview_params)


@pytest.mark.parametrize("kind", ["lookup", "search"])
def test_deactivate_confirms_and_toggles_are_disabled_by_status(kind):
    buttons = _page(f"admin_{kind}_sources")["elements"]["table"]["buttons"]
    off = buttons[f"btn_deactivate_{kind}_source"]
    on = buttons[f"btn_activate_{kind}_source"]
    assert off["action"]["confirm"]
    assert "confirm" not in on["action"]
    assert off["action"]["request"]["json_mapping"]["is_active"]["value"] is False
    assert on["action"]["request"]["json_mapping"]["is_active"]["value"] is True
    assert off["disabled_when"]["value"] is False and on["disabled_when"]["value"] is True


# --------------------------------------------------------------------- operations


def test_parse_param_mapping_matches_the_old_editor():
    assert ops._parse_param_mapping('{"item_id": "product_id", "n": 1, "skip": null}') == {"item_id": "product_id", "n": "1"}
    assert ops._parse_param_mapping("") == {}
    assert ops._parse_param_mapping({"a": "b"}) == {"a": "b"}
    with pytest.raises(ValueError, match="valid JSON"):
        ops._parse_param_mapping("{oops")
    with pytest.raises(ValueError, match="JSON object"):
        ops._parse_param_mapping("[1]")


def _source_query(source):
    query = MagicMock()
    query.filter_by.return_value.first.return_value = source
    return query


def test_lookup_preview_sends_a_blank_value_as_null():
    source = SimpleNamespace(code="zones")
    with patch("Web.models.LookupSources") as model, patch("Web.api.lookup_sources._execute_lookup") as run:
        model.query = _source_query(source)
        run.return_value = ([{"id": "A", "name": "Zone A"}], 3)
        rows = ops.lookup_preview({"code": " zones ", "term": "a", "value": "  "}, "test")
    assert rows == [{"value": "A", "label": "Zone A"}]
    run.assert_called_once_with(source, term="a", value=None, limit=None, params={}, enforce_min_term=False)


def test_lookup_preview_reports_failures_as_messages():
    with patch("Web.models.LookupSources") as model:
        model.query = _source_query(None)
        with pytest.raises(HTTPException) as missing:
            ops.lookup_preview({"code": "nope"}, "test")
    assert missing.value.code == 422
    assert missing.value.data["message"] == "Lookup source 'nope' not found"
    with patch("Web.models.LookupSources") as model, patch("Web.api.lookup_sources._execute_lookup") as run:
        model.query = _source_query(SimpleNamespace(code="x"))
        run.side_effect = ValueError("Lookup source execution failed: boom")
        with pytest.raises(HTTPException) as failed:
            ops.lookup_preview({"code": "x"}, "test")
    assert failed.value.data["message"] == "Lookup source execution failed: boom"


def test_search_preview_needs_a_term_and_flattens_results():
    with pytest.raises(HTTPException) as blank:
        ops.search_preview({"code": "items", "term": " "}, "test")
    assert blank.value.data["message"] == "Enter a term to preview"
    source = SimpleNamespace(code="items")
    item = {"source_code": "items", "result_type": "Item", "title": "Widget", "subtitle": None, "badge": "B",
            "target_page": "edit_item", "params": {"item_id": "W1"}}
    with patch("Web.models.SearchSources") as model, patch("Web.api.search_sources._execute_search_source") as run:
        model.query = _source_query(source)
        run.return_value = ([item], 1)
        rows = ops.search_preview({"code": "items", "term": "wid"}, "test")
    run.assert_called_once_with(source, term="wid", limit=None, enforce_min_term=False)
    assert rows == [{"result_type": "Item", "title": "Widget", "subtitle": None, "badge": "B",
                     "target_page": "edit_item", "params": '{"item_id": "W1"}'}]


FORM = {"code": " items ", "description": "  ", "result_type": " Item ", "target_page": "edit_item",
        "param_mapping": '{"item_id": "product_id"}', "is_active": True, "min_term_length": "2",
        "max_results": 3, "timeout_ms": 1500, "sql_query": "SELECT 1 AS title"}


def test_search_create_uses_the_endpoint_schema_and_helpers():
    built = MagicMock()
    built.to_dict.return_value = {"code": "items"}
    with patch("Web.models.SearchSources") as model, \
            patch("Web.api.search_sources.build_search_source", return_value=built) as build, \
            patch("Web.api.search_sources._validate_source_limits") as limits, \
            patch("Web.database.db") as db:
        model.query = _source_query(None)
        assert ops.search_create(dict(FORM), "test") == {"code": "items"}
    code, data = build.call_args.args
    assert code == "items"
    assert data["description"] is None and data["result_type"] == "Item"
    assert data["param_mapping"] == {"item_id": "product_id"} and data["min_term_length"] == 2
    limits.assert_called_once_with(built)
    db.session.add.assert_called_once_with(built)
    db.session.commit.assert_called_once()


def test_search_create_rejects_duplicates_and_schema_errors():
    with patch("Web.models.SearchSources") as model:
        model.query = _source_query(SimpleNamespace(code="items"))
        with pytest.raises(ValueError, match="already exists"):
            ops.search_create(dict(FORM), "test")
        model.query = _source_query(None)
        with pytest.raises(ValueError, match="max_results"):
            ops.search_create({**FORM, "max_results": 50}, "test")


def test_search_update_applies_changes_with_the_endpoint_helper():
    source = MagicMock()
    source.to_dict.return_value = {"code": "items"}
    with patch("Web.models.SearchSources") as model, \
            patch("Web.api.search_sources.apply_search_source_changes") as apply, \
            patch("Web.api.search_sources._validate_source_limits"), \
            patch("Web.database.db") as db:
        model.query = _source_query(source)
        assert ops.search_update(dict(FORM), "test") == {"code": "items"}
        db.session.commit.assert_called_once()
        model.query = _source_query(None)
        with pytest.raises(ValueError, match="not found"):
            ops.search_update(dict(FORM), "test")
    changed_source, data = apply.call_args.args
    assert changed_source is source
    assert "code" not in data and data["param_mapping"] == {"item_id": "product_id"}
