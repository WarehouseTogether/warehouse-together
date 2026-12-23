"""Code fields, multi-selects, table rows from operations and templated action messages."""

import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers import button_actions
from Web.page_system.rendering.helpers.button_actions import (
    build_action_response,
    render_message_template,
    resolve_button_action,
)
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor, _json_safe_value
from Web.page_system.rendering.helpers.form_data_loader import DataLoader, multi_select_value
from Web.page_system.rendering.helpers.form_validator import FormValidator
from Web.page_system.routes.tables.renderer import TableRenderer
from Web.page_system.table_rows import filter_rows, operation_rows, page_rows, sort_rows


def form(*fields):
    return {"type": "Form", "form_layout": {"mode": "grid"}, "form_structure": list(fields), "parameters": {}}


def errors_for(config, page_type=""):
    return ConfigValidator.validate_config(config, page_type)[1]


def button(on_success, action_type="sql"):
    action = {"type": action_type, "on_success": on_success}
    if action_type == "sql":
        action["sql"] = "SELECT 1"
    else:
        action["operation"] = "keys.create"
    return {"type": "button", "id": "save", "button_label": "Save", "action": action}


# --- 1. Code field ------------------------------------------------------------


def test_code_field_accepts_languages_and_rows():
    for language in ("sql", "json", "python", "text"):
        assert errors_for(form({"type": "code", "name": "body", "language": language, "rows": 12})) == []
    assert errors_for(form({"type": "code", "name": "body"})) == []


@pytest.mark.parametrize(
    "field,expected",
    [
        ({"type": "code", "name": "body", "language": "yaml"}, "language must be one of"),
        ({"type": "code", "name": "body", "rows": 1}, "rows must be a whole number from 2 to 60"),
        ({"type": "code", "name": "body", "rows": "10"}, "rows must be a whole number"),
        ({"type": "text", "name": "body", "language": "sql"}, "apply to code fields"),
    ],
)
def test_code_field_rejects_bad_keys(field, expected):
    assert any(expected in error for error in errors_for(form(field)))


def test_code_field_value_is_loaded_and_submitted_as_plain_text():
    structure = [{"type": "code", "name": "sql_query", "language": "sql", "autoPopulateColumn": "sql_query"}]
    sql = "SELECT id, name\nFROM printers\nWHERE active"
    loader = DataLoader("SELECT ...", structure, logger=SimpleNamespace(debug=lambda *a: None))
    connection = SimpleNamespace(execute=lambda *_: _Result(["sql_query"], (sql,)))
    values, _ = loader.load({}, connection=connection)
    assert values == {"sql_query": sql}
    executor = ActionExecutor({"id": "save"}, structure, logger=SimpleNamespace(debug=lambda *a: None))
    assert executor.build_sql_params({}, {"sql_query": sql}) == {"sql_query": sql}


# --- 2. Multi-select ----------------------------------------------------------


class _Result:
    def __init__(self, columns, row):
        self._columns, self._row = columns, row

    def fetchone(self):
        return self._row

    def keys(self):
        return self._columns

    def close(self):
        pass


def test_multiple_is_valid_only_on_select_fields():
    roles = {"type": "model_select", "name": "roles", "lookup_source": "roles", "multiple": True}
    assert errors_for(form(roles)) == []
    assert errors_for(form({"type": "select", "name": "s", "options": [{"value": "a", "label": "A"}], "multiple": True})) == []
    assert any("multiple must be boolean" in e for e in errors_for(form({**roles, "multiple": "yes"})))
    assert any("multiple applies to select" in e for e in errors_for(form({"type": "text", "name": "t", "multiple": True})))


@pytest.mark.parametrize(
    "loaded,expected",
    [
        (["admin", "picker"], ["admin", "picker"]),  # Postgres text[] or a json/jsonb array
        ([1, 2], [1, 2]),
        ('["admin", "picker"]', ["admin", "picker"]),  # JSON array as text
        ("{admin,picker}", ["admin", "picker"]),  # Postgres array as text
        ('{"a b",c}', ["a b", "c"]),
        ("{}", []),
        (None, []),
        ("", []),
        ("admin", ["admin"]),
    ],
)
def test_multi_select_loaded_values_become_lists(loaded, expected):
    assert multi_select_value(loaded) == expected


def test_load_sql_fills_a_multi_select_with_a_list():
    structure = [
        {"type": "model_select", "name": "roles", "lookup_source": "roles", "multiple": True, "autoPopulateColumn": "roles"},
        {"type": "text", "name": "email", "autoPopulateColumn": "email"},
    ]
    loader = DataLoader("SELECT ...", structure, logger=SimpleNamespace(debug=lambda *a: None))
    connection = SimpleNamespace(execute=lambda *_: _Result(["roles", "email"], ("{admin,picker}", "a@b.c")))
    values, _ = loader.load({}, connection=connection)
    assert values == {"roles": ["admin", "picker"], "email": "a@b.c"}


def test_multi_select_binds_as_a_list_for_sql_and_json_for_requests():
    structure = [{"type": "model_select", "name": "roles", "lookup_source": "roles", "multiple": True}]
    executor = ActionExecutor({"id": "save"}, structure, logger=SimpleNamespace(debug=lambda *a: None))
    params = executor.build_sql_params({"user_id": 4}, {"roles": ["admin", "picker"]})
    # psycopg2 adapts a Python list to ARRAY[...], so "role = ANY(:roles)" works.
    assert params == {"user_id": 4, "roles": ["admin", "picker"]}
    assert _json_safe_value({"roles": params["roles"]}) == {"roles": ["admin", "picker"]}


def test_server_validation_of_multi_select_values():
    field = {"type": "model_select", "name": "roles", "label": "Roles", "lookup_source": "roles", "multiple": True, "required": True}
    assert FormValidator([field]).validate({"roles": []})[1] == {"roles": "Roles is required."}
    assert FormValidator([field]).validate({"roles": ["admin"]})[1] == {}
    assert FormValidator([field]).validate({"roles": [{"x": 1}]})[1] == {"roles": "Roles must be a list of values."}


# --- 3. Table rows from an operation -----------------------------------------


def table(**table_cfg):
    return {"type": "Table", "elements": {"table": {"columns": {}, "buttons": {}, **table_cfg}}}


def test_table_source_validation():
    source = {"type": "operation", "operation": "lookups.preview"}
    assert errors_for(table(source=source), "Table") == []
    assert errors_for(table(sql="", source=source), "Table") == []
    assert errors_for(table(sql="SELECT 1"), "Table") == []
    assert any("not both" in e for e in errors_for(table(sql="SELECT 1", source=source), "Table"))
    assert any("must be {" in e for e in errors_for(table(source={"type": "request"}), "Table"))
    assert any("must be {" in e for e in errors_for(table(source="lookups.preview"), "Table"))
    assert any("must be {" in e for e in errors_for(table(source={**source, "sql": "x"}), "Table"))
    assert any("must name a page operation" in e for e in errors_for(table(source={"type": "operation", "operation": " "}), "Table"))


COLUMNS = {
    "id": {"type": "integer"},
    "status": {"type": "text"},
    "qty": {"type": "integer"},
    "created_at": {"type": "timestamp"},
}
ROWS = [
    {"id": 1, "status": "OPEN", "qty": 5, "created_at": "2026-03-01 12:00:00"},
    {"id": 2, "status": "HELD", "qty": 15, "created_at": "2026-03-02 12:00:00"},
    {"id": 3, "status": "CLOSED", "qty": 20, "created_at": "2026-03-03 12:00:00"},
    {"id": 4, "status": "OPEN", "qty": 25, "created_at": "2026-03-04 12:00:00"},
    {"id": 5, "status": None, "qty": 30, "created_at": "2026-03-05 12:00:00"},
]
NOW = datetime(2026, 3, 4, 9, 0, tzinfo=timezone.utc)

PARITY_FILTERS = [
    {"status": {"type": "is-exactly", "value": "OPEN"}},
    {"status": {"type": "not-equal-to", "value": "OPEN"}},
    {"status": {"type": "is-like", "value": "OSE"}},
    {"status": {"type": "is-like", "value": "ose"}},
    {"status": {"type": "is-not-like", "value": "OPEN"}},
    {"status": {"type": "is-like", "value": "O_EN"}},
    {"status": {"type": "is-blank", "value": ""}},
    {"status": {"type": "is-not-blank", "value": ""}},
    {"status": {"type": "is-exactly", "value": ""}},
    {"qty": {"type": "more-than", "value": 10}},
    {"qty": {"type": "less-than", "value": "20"}},
    {"qty": {"type": "equal-to", "value": 15}},
    {"qty": {"type": "not-equal-to", "value": 5}},
    {"qty": {"operator": "and", "conditions": [{"type": "more-than", "value": 10}, {"type": "less-than", "value": 25}]}},
    {"status": {"operator": "or", "conditions": [{"type": "is-exactly", "value": "OPEN"}, {"type": "is-exactly", "value": "HELD"}]},
     "qty": {"type": "more-than", "value": 10}},
    {"status": {"operator": "or", "conditions": [{"type": "is-blank", "value": ""}, {"type": "is-exactly", "value": "HELD"}]}},
    {"created_at": {"type": "on-date", "value": "2026-03-02"}},
    {"created_at": {"type": "not-on-date", "value": "2026-03-02"}},
    {"created_at": {"type": "on-or-after", "value": "2026-03-03"}},
    {"created_at": {"type": "on-or-before", "value": "2026-03-03"}},
    {"created_at": {"type": "between", "value": {"from": "2026-03-02", "to": "2026-03-03"}}},
    {"created_at": {"type": "on-datetime", "value": "2026-03-02T12:00:00"}},
    {"created_at": {"type": "on-or-after-time", "value": "2026-03-02T12:00:00"}},
    {"created_at": {"operator": "or", "conditions": [
        {"type": "between-dates", "value": {"from": "2026-03-01", "to": "2026-03-02"}},
        {"type": "on-date", "value": "2026-03-04"},
    ]}},
    {"created_at": {"type": "relative-date", "value": {"mode": "last", "amount": 2, "unit": "days"}}},
    {"created_at": {"type": "relative-date", "value": {"mode": "this", "amount": 1, "unit": "days"}}},
    {"created_at": {"type": "relative-date", "value": {"mode": "next", "amount": 1, "unit": "days", "include_today": True}}},
    {"created_at": {"type": "relative-time", "value": {"mode": "next", "amount": 4, "unit": "hours"}}},
    {"unknown": {"type": "is-exactly", "value": "OPEN"}},
]


def sql_ids(filters):
    """The ids the existing SQL filter path selects for the same rows."""
    renderer = TableRenderer({"elements": {"table": {"sql": "x", "columns": COLUMNS}}}, None, None)
    sql, params = renderer.apply_filters("SELECT * FROM sample", filters, timezone="UTC", now=NOW)
    with sqlite3.connect(":memory:") as connection:
        connection.create_function("BTRIM", 1, lambda value: value.strip() if value is not None else None)
        connection.execute("CREATE TABLE sample (id integer, status text, qty integer, created_at text)")
        connection.executemany("INSERT INTO sample VALUES (:id, :status, :qty, :created_at)", ROWS)
        params = {k: v.isoformat(sep=" ") if isinstance(v, datetime) else v for k, v in params.items()}
        return [row[0] for row in connection.execute(sql.replace("ILIKE", "LIKE") + " ORDER BY id", params)]


@pytest.mark.parametrize("filters", PARITY_FILTERS, ids=lambda f: str(f)[:70])
def test_operation_rows_filter_like_the_sql_path(filters):
    assert [row["id"] for row in filter_rows(ROWS, COLUMNS, filters, timezone="UTC", now=NOW)] == sql_ids(filters)


def test_operation_row_filters_accept_native_values_and_reject_bad_groups():
    rows = [
        {"id": 1, "created_at": datetime(2026, 3, 2, 23, 30, tzinfo=timezone.utc), "qty": Decimal("2.5"), "on": True},
        {"id": 2, "created_at": date(2026, 3, 3), "qty": 7, "on": False},
    ]
    columns = {"id": {}, "created_at": {"type": "timestamptz"}, "qty": {"type": "numeric"}, "on": {"type": "boolean"}}
    # 23:30 UTC is 08:30 the next day in Tokyo.
    assert [r["id"] for r in filter_rows(rows, columns, {"created_at": {"type": "on-date", "value": "2026-03-03"}}, timezone="Asia/Tokyo")] == [1, 2]
    assert [r["id"] for r in filter_rows(rows, columns, {"qty": {"type": "less-than", "value": 3}})] == [1]
    assert [r["id"] for r in filter_rows(rows, columns, {"on": {"type": "is-exactly", "value": "true"}})] == [1]
    assert filter_rows(rows, columns, "") == rows
    with pytest.raises(ValueError):
        filter_rows(rows, columns, {"qty": {"operator": "or", "conditions": [{"type": "equal-to", "value": 1}, {"type": "equal-to", "value": ""}]}})
    with pytest.raises(ValueError):
        filter_rows(rows, columns, {"qty": {"operator": "or 1=1", "conditions": [{"type": "equal-to", "value": 1}]}})
    with pytest.raises(ValueError):
        filter_rows(rows, columns, "{not json")


def test_operation_rows_sort_like_postgres_and_page():
    rows = [{"n": 3}, {"n": None}, {"n": 1}, {"n": 10}, {"n": 2}]
    assert [r["n"] for r in sort_rows(rows, "n", "asc")] == [1, 2, 3, 10, None]
    assert [r["n"] for r in sort_rows(rows, "n", "desc")] == [None, 10, 3, 2, 1]
    total, page = page_rows(rows, {"x": {}, "n": {}}, order_column_index=1, start=1, length=2)
    assert total == 5 and [r["n"] for r in page] == [2, 3]
    total, page = page_rows(rows, {"n": {}}, start=0, length=-1)
    assert total == 5 and len(page) == 5
    mixed = [{"v": "b"}, {"v": datetime(2026, 1, 1, tzinfo=timezone.utc)}, {"v": datetime(2025, 1, 1)}, {"v": 2}]
    assert [type(r["v"]).__name__ for r in sort_rows(mixed, "v")] == ["int", "datetime", "datetime", "str"]


def test_operation_result_shapes():
    assert operation_rows([{"a": 1}]) == [{"a": 1}]
    assert operation_rows({"rows": [{"a": 1}], "total": 1}) == [{"a": 1}]
    for bad in ({"a": 1}, [1, 2], None, "rows"):
        with pytest.raises(ValueError):
            operation_rows(bad)


def test_table_endpoint_returns_the_sql_response_shape_from_an_operation():
    app = Flask(__name__)
    config = {
        "type": "Table",
        "parameters": {"source_code": {"type": "string"}, "limit": {"type": "number"}},
        "elements": {"table": {
            "source": {"type": "operation", "operation": "lookups.preview"},
            "columns": {"id": {"type": "integer"}, "name": {"type": "text"}, "seen": {"type": "timestamp"}},
            "buttons": {},
        }},
    }
    rows = [
        {"id": i, "name": f"Item {i}", "seen": datetime(2026, 3, i, 8, 0), "price": Decimal("1.50")}
        for i in range(1, 8)
    ]
    renderer = TableRenderer(config, SimpleNamespace(name="lookup_preview"), None)
    with app.test_request_context(
        "/?source_code=SKU&limit=5&draw=3&start=2&length=2&order[0][column]=0&order[0][dir]=desc"
        '&filters={"name":{"type":"is-not-like","value":"Item 7"}}&timezone=UTC'
    ), patch(
        "Web.page_system.rendering.helpers.page_operations.execute_page_operation", return_value={"rows": rows}
    ) as execute:
        response = renderer.handle_json(__import__("flask").request)
    execute.assert_called_once_with(
        "lookups.preview", {"source_code": "SKU", "limit": Decimal("5")}, page_name="lookup_preview", button_id="source"
    )
    assert response == {
        "draw": 3,
        "recordsTotal": 6,
        "recordsFiltered": 6,
        "data": [
            {"id": 4, "name": "Item 4", "seen": "2026-03-04 08:00:00", "price": "1.5"},
            {"id": 3, "name": "Item 3", "seen": "2026-03-03 08:00:00", "price": "1.5"},
        ],
    }


def test_source_operations_come_from_the_shared_registry():
    from Web.page_system.rendering.helpers import page_operations

    with patch("Web.page_system.admin_operations.admin_operations", return_value={"logs.list": lambda p, s: [{"p": p, "s": s}]}):
        assert page_operations.execute_page_operation("logs.list", {"a": 1}, page_name="logs", button_id="source") == [
            {"p": {"a": 1}, "s": "page.logs.source"}
        ]


# --- 4. Templated messages and dialogs ----------------------------------------


def test_message_templates_fill_values_and_blank_missing_ones():
    values = {
        "result": {"raw_key": "wt_live_abc", "key": {"id": 7}, "scopes": ["read", "write"], "ok": True, "none": None},
        "form": {"name": "Robot"},
        "row": {"code": "R1"},
        "params": {"site": "LON"},
    }
    assert render_message_template("Key created: {result.raw_key}", values) == "Key created: wt_live_abc"
    assert render_message_template("{form.name}/{row.code}/{params.site}/{result.key.id}", values) == "Robot/R1/LON/7"
    assert render_message_template("Scopes: {result.scopes}; ok={result.ok}", values) == "Scopes: read, write; ok=true"
    assert render_message_template("[{result.missing}][{result.none}][{result.raw_key.deeper}]", values) == "[][][]"
    assert render_message_template("Missing namespace values: {result.x}", {}) == "Missing namespace values: "
    assert render_message_template("JSON {\"a\": 1} and {other.thing} stay", values) == "JSON {\"a\": 1} and {other.thing} stay"
    assert render_message_template("{result.raw_key}", {"result": ["not", "a", "dict"]}) == ""


def test_message_options_are_validated():
    def errs(on_success):
        return errors_for(form(button(on_success)))

    assert errs({"message": "Key: {result.raw_key}", "message_mode": "dialog", "copy": "{result.raw_key}"}) == []
    assert errs({"message": "Saved", "message_mode": "toast"}) == []
    assert any("unknown placeholder '{results.raw_key}'" in e for e in errs({"message": "{results.raw_key}"}))
    assert any("message_mode must be toast or dialog" in e for e in errs({"message": "x", "message_mode": "modal"}))
    assert any("copy needs message_mode 'dialog'" in e for e in errs({"message": "x", "copy": "{result.k}"}))
    assert any("'dialog' needs a message" in e for e in errs({"message_mode": "dialog"}))
    assert any("on_success.message must be text" in e for e in errs({"message": 5}))


def _response(on_success, result, form_data=None, selected_row=None):
    config = form(button(on_success, "operation"))
    resolved = resolve_button_action(config, "Form", "save")
    return build_action_response(
        resolved,
        action_result=result,
        url_params={"site": "LON"},
        form_data=form_data or {},
        selected_row=selected_row or {},
        selected_rows=[],
        db_session=None,
        pages_model=None,
    )


def test_action_response_fills_message_and_dialog_copy_text():
    response = _response(
        {"message": "Key for {form.name}: {result.raw_key}", "message_mode": "dialog", "copy": "{result.raw_key}"},
        {"raw_key": "wt_secret_123"},
        form_data={"name": "Robot"},
    )
    assert response["message"] == "Key for Robot: wt_secret_123"
    assert response["message_mode"] == "dialog"
    assert response["copy_text"] == "wt_secret_123"
    assert "navigate" not in response


def test_toast_messages_keep_working_and_never_crash_on_missing_values():
    response = _response({"message": "Saved {result.nothing}{form.nothing}"}, None)
    assert response["message"] == "Saved "
    assert "message_mode" not in response and "copy_text" not in response
    assert "message" not in _response({}, {"a": 1})


def test_table_actions_fill_row_placeholders():
    config = {"type": "Table", "elements": {"table": {"sql": "SELECT 1", "columns": {"code": {}}, "buttons": {
        "run": {"title": "Run", "action": {"type": "sql", "sql": "SELECT 1", "on_success": {"message": "Ran {row.code}"}}},
    }}}}
    resolved = resolve_button_action(config, "Table", "run")
    response = build_action_response(
        resolved, action_result={}, url_params={}, form_data={}, selected_row={}, selected_rows=[{"code": "R9"}],
        db_session=None, pages_model=None,
    )
    assert response["message"] == "Ran R9"


def test_message_values_are_not_logged():
    logger = SimpleNamespace(calls=[])
    for level in ("debug", "info", "warning", "error"):
        setattr(logger, level, lambda *args, **kwargs: logger.calls.append(args))
    config = form(button({"message": "{result.raw_key}", "message_mode": "dialog"}, "operation"))
    build_action_response(
        resolve_button_action(config, "Form", "save"), action_result={"raw_key": "wt_secret_456"}, url_params={},
        form_data={}, selected_row={}, selected_rows=[], db_session=None, pages_model=None, logger=logger,
    )
    assert logger.calls == []
    assert button_actions.normalize_success_config({"message": "m", "message_mode": "dialog", "copy": "{result.k}"}) == {
        "refresh": "none", "message": "m", "message_mode": "dialog", "copy": "{result.k}",
    }


def test_a_table_sorts_by_the_column_named_not_its_position():
    """The screen may hold the columns in another order than the page."""
    from flask import Flask
    from Web.page_system.routes.tables.renderer import TableRenderer

    app = Flask(__name__)
    config = {"parameters": {}, "elements": {"table": {
        "source": {"type": "operation", "operation": "lookups.preview"},
        "columns": {"zone": {"type": "text"}, "area": {"type": "text"}}, "buttons": {},
    }}}
    rows = [{"zone": "A", "area": "2"}, {"zone": "B", "area": "1"}]
    renderer = TableRenderer(config, SimpleNamespace(name="p"), None)
    url = "/?order[0][column]=0&order[0][dir]=asc&length=10"
    for query, first in (("", "A"), ("&order[0][name]=area", "B"), ("&order[0][name]=unknown", "A")):
        with app.test_request_context(url + query), patch(
            "Web.page_system.rendering.helpers.page_operations.execute_page_operation", return_value={"rows": rows}
        ):
            assert renderer.handle_json(__import__("flask").request)["data"][0]["zone"] == first
