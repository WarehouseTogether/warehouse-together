"""Printing admin pages: printers, print queue, job detail, label and document page lists."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from Web.page_system.admin_operations import printing as printing_ops
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import resolve_button_action
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_printers": "Table",
    "admin_printer_add": "Form",
    "admin_printer_edit": "Form",
    "admin_print_jobs": "Table",
    "admin_print_job": "Form",
    "admin_label_pages": "Table",
    "admin_document_pages": "Table",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _field(config, name):
    return next(f for f in config["form_structure"] if f.get("name") == name)


def _table_button(config, key):
    return config["elements"]["table"]["buttons"][key]


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_form_link_targets_are_printing_pages():
    printers = _page("admin_printers")["elements"]["table"]["buttons"]
    assert printers["btn_add_printer"]["link"]["link_page"] == "admin_printer_add"
    assert printers["btn_edit_printer"]["link"]["link_page"] == "admin_printer_edit"
    jobs = _page("admin_print_jobs")["elements"]["table"]
    assert jobs["buttons"]["btn_view_job"]["link"]["link_page"] == "admin_print_job"
    assert jobs["columns"]["id"]["link"]["link_page"] == "admin_print_job"


def test_edit_form_loads_every_input_it_shows():
    config = _page("admin_printer_edit")
    for field in config["form_structure"]:
        if field["type"] not in ("button", "alert"):
            assert field["autoPopulateColumn"] == field["name"]
            assert f" AS {field['name']}" in config["load_sql"] or f"p.{field['name']}" in config["load_sql"]
    assert _field(config, "code")["readOnly"] is True


@pytest.mark.parametrize("name", ["admin_printer_add", "admin_printer_edit"])
def test_printer_form_connection_rules(name):
    config = _page(name)
    network = {"source": "form", "field": "connection_type", "op": "eq", "value": "network"}
    cups = {"source": "form", "field": "connection_type", "op": "eq", "value": "cups"}
    assert _field(config, "host")["required_when"] == network
    assert _field(config, "host")["visible_when"] == network
    assert _field(config, "port")["visible_when"] == network
    assert _field(config, "queue_name")["required_when"] == cups
    assert _field(config, "usb_note")["visible_when"]["value"] == "usb"
    for required in ("code", "name", "kind", "driver", "connection_type"):
        assert _field(config, required)["required"] is True
    assert [o["value"] for o in _field(config, "driver")["options"]] == ["zpl", "esc_pos", "cups_pdf", "raw"]
    assert [o["value"] for o in _field(config, "kind")["options"]] == ["label", "document"]


def _run_rest(action, form_structure, params, sql_result=None):
    app = Flask(__name__)
    app.config["INTERNAL_APPLICATION_URL"] = "http://127.0.0.1:5002"
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = 200
    session.request.return_value.json.return_value = {"success": True}
    executor = ActionExecutor({"id": "x", "action_rest": action["request"]}, form_structure, logger=app.logger)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("requests.Session", lambda: session)
        with app.test_request_context("/gui/page/x/actions/x/execute", headers={"X-CSRFToken": "token"}):
            executor._execute_rest(params, sql_result)
    return session.request.call_args


def test_add_printer_posts_to_printers_endpoint_with_active_flag():
    config = _page("admin_printer_add")
    action = _field(config, "btn_save")["action"]
    assert action["type"] == "request"
    form = {f["name"]: f.get("defaultValue") for f in config["form_structure"] if f.get("name")}
    form.update(code="P1", name="Printer", host="10.0.0.1", is_active=False)
    call = _run_rest(action, config["form_structure"], form)
    assert call.args == ("POST", "http://127.0.0.1:5002/api/printing/printers")
    body = call.kwargs["json"]
    assert body["code"] == "P1" and body["port"] == 9100 and body["dpi"] == 203
    assert body["is_active"] is False
    assert "settings" not in body


def test_edit_printer_puts_without_code_or_settings():
    config = _page("admin_printer_edit")
    action = _field(config, "btn_save")["action"]
    form = {"printer_id": 7, "code": "P1", "name": "Renamed", "kind": "label", "driver": "zpl",
            "connection_type": "usb", "is_active": True}
    call = _run_rest(action, config["form_structure"], form)
    assert call.args == ("PUT", "http://127.0.0.1:5002/api/printing/printers/7")
    assert "code" not in call.kwargs["json"] and "settings" not in call.kwargs["json"]
    assert call.kwargs["json"]["name"] == "Renamed"


def test_test_print_builds_label_then_posts_raw_job():
    config = _page("admin_printers")
    button = _table_button(config, "btn_test_print")
    action = button["action"]
    assert action["type"] == "sql" and "engine.printer" in action["sql"]
    # The printer's code and name are printed, with ZPL control characters removed.
    assert action["sql"].count("translate(") == 2
    call = _run_rest(action, [], {"id": 3}, {"printer_id": 3, "raw_content": "^XA^XZ"})
    assert call.args == ("POST", "http://127.0.0.1:5002/api/printing/jobs")
    assert call.kwargs["json"] == {"printer_id": 3, "raw_content": "^XA^XZ", "job_type": "raw",
                                   "content_type": "application/zpl", "copies": 1}
    assert {r["field"] for r in button["disabled_when"]["any"]} == {"driver", "is_active"}


def test_deactivate_printer_uses_delete_endpoint():
    action = _table_button(_page("admin_printers"), "btn_deactivate_printer")["action"]
    call = _run_rest(action, [], {"id": 9})
    assert call.args == ("DELETE", "http://127.0.0.1:5002/api/printing/printers/9")


def test_cancel_job_goes_through_cancel_endpoint_for_queued_jobs_only():
    button = _table_button(_page("admin_print_jobs"), "btn_cancel_job")
    assert button["disabled_when"] == {"source": "row", "field": "status", "op": "ne", "value": "queued"}
    assert button["action"]["confirm"]
    call = _run_rest(button["action"], [], {"id": 12})
    assert call.args == ("POST", "http://127.0.0.1:5002/api/printing/jobs/12/cancel")


def test_reprint_button_resolves_to_registered_operation():
    config = _page("admin_print_jobs")
    resolved = resolve_button_action(config, "Table", "btn_reprint_job")
    assert resolved.action["type"] == "operation"
    from Web.page_system.admin_operations import admin_operations

    assert admin_operations()[resolved.action["operation"]] is printing_ops.reprint_job


def _job(**overrides):
    values = dict(id=5, status="completed", raw_content=b"^XA^XZ", printer_id=2, content_type="application/zpl",
                  copies=2, priority=1, job_metadata={"page_name": "lbl", "parameters": {"a": 1}})
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def service(monkeypatch):
    from Web.engine.printing import service as printing_service

    fake_db = MagicMock()
    monkeypatch.setattr(printing_ops, "db", fake_db)
    printer = SimpleNamespace(id=2, code="P2")
    calls = SimpleNamespace(resolve=MagicMock(return_value=printer),
                            queue=MagicMock(return_value=SimpleNamespace(id=99, status="queued")))
    monkeypatch.setattr(printing_service, "resolve_printer", calls.resolve)
    monkeypatch.setattr(printing_service, "queue_raw_print_job", calls.queue)
    monkeypatch.setattr(printing_service, "resolve_request_identity", lambda: "admin@example.test")
    calls.db = fake_db
    calls.printer = printer
    return calls


def test_reprint_queues_stored_content_on_same_printer(service):
    service.db.session.get.return_value = _job()
    result = printing_ops.reprint_job({"id": "5"}, "page.admin_print_jobs.btn_reprint_job")
    assert result == {"id": 99, "reprint_of": 5, "status": "queued"}
    service.resolve.assert_called_once_with(printer_id=2, required_kind=None)
    args, kwargs = service.queue.call_args
    assert args == (service.printer, b"^XA^XZ")
    assert kwargs == {"content_type": "application/zpl", "copies": 2, "priority": 1,
                      "requested_by": "admin@example.test",
                      "metadata": {"page_name": "lbl", "parameters": {"a": 1}, "reprint_of": 5}}


@pytest.mark.parametrize("job,message", [
    (None, "Print job not found"),
    (_job(status="queued"), "still queued"),
    (_job(status="processing"), "still processing"),
    (_job(raw_content=None), "no stored print content"),
    (_job(printer_id=None), "has no printer"),
])
def test_reprint_rejects_jobs_it_cannot_copy(service, job, message):
    service.db.session.get.return_value = job
    with pytest.raises(ValueError, match=message):
        printing_ops.reprint_job({"id": 5}, "src")
    service.queue.assert_not_called()


def test_reprint_turns_printer_errors_into_messages(service):
    from Web.engine.printing.service import PrintingServiceError

    service.db.session.get.return_value = _job()
    service.resolve.side_effect = PrintingServiceError(422, "Printer 'P2' is inactive")
    with pytest.raises(ValueError, match="Printer 'P2' is inactive"):
        printing_ops.reprint_job({"id": 5}, "src")
    service.db.session.rollback.assert_called_once()


@pytest.mark.parametrize("value", [None, "", "abc", 0])
def test_reprint_requires_a_job(value):
    with pytest.raises(ValueError, match="A print job is required"):
        printing_ops.reprint_job({"id": value}, "src")


def _utf8_pattern():
    sql = _page("admin_print_job")["load_sql"]
    return re.search(r"encode\(j\.raw_content, 'hex'\) ~ '([^']+)'", sql).group(1)


@pytest.mark.parametrize("raw,is_text", [
    (b"^XA^FDHello^FS^XZ", True),
    ("caf\u00e9 \u20ac \U0001F600".encode(), True),
    (b"", True),
    (b"\xff\x41", False),
    (b"\x00A", False),           # Postgres text can't hold NUL
    (b"\xed\xa0\x80", False),    # UTF-16 surrogate
    (b"\xc3", False),            # truncated sequence
    (b"%PDF-1.4\n\xe2\xe3\xcf\xd3", False),
])
def test_job_detail_shows_text_only_for_valid_utf8(raw, is_text):
    assert bool(re.fullmatch(_utf8_pattern(), raw.hex())) is is_text


def test_job_detail_explains_base64_and_missing_content():
    config = _page("admin_print_job")
    assert _field(config, "base64_note")["visible_when"]["value"] == "base64"
    assert _field(config, "no_content_note")["visible_when"]["value"] == "none"
    for field in config["form_structure"]:
        if field["type"] not in ("alert", "hidden", "label_preview"):
            assert field["readOnly"] is True


@pytest.mark.parametrize("name,page_type", [("admin_label_pages", "label"), ("admin_document_pages", "report")])
def test_page_lists_filter_by_page_type(name, page_type):
    sql = _page(name)["elements"]["table"]["sql"]
    assert f"lower(p.type) = '{page_type}'" in sql


def test_create_printer_honours_active_flag(monkeypatch):
    from Web.printing import routes

    printer_cls = MagicMock()
    printer_cls.query.filter_by.return_value.first.return_value = None
    printer_cls.return_value = SimpleNamespace(id=1, code="P1")
    monkeypatch.setattr(routes, "Printer", printer_cls)
    monkeypatch.setattr(routes, "db", MagicMock())
    app = Flask(__name__)
    body = {"code": "P1", "name": "P", "kind": "label", "connection_type": "usb", "driver": "zpl"}
    for payload, expected in (({**body, "is_active": False}, False), (body, True)):
        with app.test_request_context("/api/printing/printers", method="POST", json=payload):
            response, status = routes.create_printer.__wrapped__()
        assert status == 201
        assert printer_cls.call_args.kwargs["is_active"] is expected


def test_job_page_draws_the_label_that_was_sent():
    config = _page("admin_print_job")
    preview = next(f for f in config["form_structure"] if f["type"] == "label_preview")
    assert preview["source_field"] == "print_content"
    assert _field(config, preview["media_field"])["type"] == "hidden"
    assert " AS label_media" in config["load_sql"]
