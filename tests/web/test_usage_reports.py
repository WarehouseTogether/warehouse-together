"""Usage reports: when one may be sent, what it holds, and who can turn it off."""

import json
import os
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests
from flask import Flask
from flask_login import login_user
from flask_security import Security, SQLAlchemySessionUserDatastore
from sqlalchemy import event, text
from sqlalchemy.schema import CreateTable

from Web.admin.usage_reports import usage_reports_bp
from Web.database import db
from Web.models import (
    DataRun, DeploymentHistory, GlobalSettings, Inspections, Role, RolesUsers, User, Waves, WorkOrder, utc_now,
)
from Web.services import usage_reports as reports
from tests.web.engine.test_stock_controls_postgres import controls_db  # noqa: F401
from tests.web.engine.test_stock_regressions_postgres import stock_db  # noqa: F401

REPORT = {"version": "1.2.3"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY="key", SECURITY_PASSWORD_SALT="salt", WTF_CSRF_ENABLED=False,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/main.db", SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    Security(app, SQLAlchemySessionUserDatastore(db.session, User, Role))
    app.register_blueprint(usage_reports_bp)

    @app.get("/test/login/<name>")
    def sign_in(name):
        login_user(User.query.filter_by(email=f"{name}@example.com").one())
        return "ok"

    monkeypatch.setattr(reports, "PROJECT_KEY", "phc_test")
    monkeypatch.setattr(reports, "build_report", lambda: dict(REPORT))
    monkeypatch.delenv("WT_USAGE_REPORTS", raising=False)
    with app.app_context():
        event.listen(db.engine, "connect", lambda c, _: c.execute(f"ATTACH '{tmp_path}/engine.db' AS engine"))
        event.listen(db.engine, "connect", lambda c, _: c.create_function("set_config", 3, lambda *a: ""))
        tables = [Role.__table__, User.__table__, RolesUsers.__table__, GlobalSettings.__table__]
        db.metadata.create_all(db.engine, tables=tables)
        for name in ("admin", "superuser"):
            db.session.add(User(email=f"{name}@example.com", password="x", active=True, fs_uniquifier=name,
                                roles=[Role(name=name)]))
        db.session.commit()
        yield app
        db.session.remove()


@pytest.fixture
def posted(monkeypatch):
    calls = []

    def post(url, **options):
        calls.append(SimpleNamespace(url=url, **options))
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(reports.requests, "post", post)
    return calls


def later(monkeypatch, **time):
    now = reports.utc_now() + timedelta(**time)
    monkeypatch.setattr(reports, "utc_now", lambda: now)


def reason():
    result = reports.send_if_due()
    assert not result["sent"]
    return result["reason"]


def test_reports_wait_for_the_notice_and_then_go_weekly(app, posted, monkeypatch):
    assert reports.is_on(), "on by default"
    assert reason() == "notice_not_shown"
    reports.notice_shown()
    assert reason() == "notice_period"
    later(monkeypatch, hours=23)
    reports.notice_shown()  # showing it again does not restart the wait
    assert reason() == "notice_period"
    later(monkeypatch, hours=2)
    assert reports.send_if_due() == {"sent": True, "reason": None}
    assert reason() == "not_due"
    later(monkeypatch, days=6)
    assert reason() == "not_due"
    later(monkeypatch, days=1)
    assert reports.send_if_due()["sent"]

    first, second = posted
    assert first.url == "https://eu.i.posthog.com/i/v0/e/" and first.allow_redirects is False and first.timeout
    assert first.json["distinct_id"] == second.json["distinct_id"] == reports.status()["installation_id"]
    assert first.json["properties"] == {
        **REPORT, "$process_person_profile": False, "$geoip_disable": True, "$ip": "0.0.0.0"
    }
    assert reports.status()["sent"] == REPORT


def test_off_stops_reports_at_once_even_while_one_is_being_built(app, posted, monkeypatch):
    reports.notice_shown()
    later(monkeypatch, days=2)

    def build():
        reports.turn_off()
        return dict(REPORT)

    monkeypatch.setattr(reports, "build_report", build)
    assert reason() == "off"
    assert reason() == "off"
    assert not posted
    reports.turn_on()
    monkeypatch.setattr(reports, "build_report", lambda: dict(REPORT))
    assert reports.send_if_due()["sent"]


@pytest.mark.parametrize("why, prepare", [
    ("not_configured", lambda app, patch: patch.setattr(reports, "PROJECT_KEY", "")),
    ("demo", lambda app, patch: app.config.update(DEMO_MODE=True)),
    ("debug", lambda app, patch: app.config.update(DEBUG=True)),
    ("environment", lambda app, patch: patch.setenv("WT_USAGE_REPORTS", " OFF ")),
])
def test_some_installations_never_report_or_show_the_notice(app, posted, monkeypatch, why, prepare):
    reports.notice_shown()
    later(monkeypatch, days=30)
    prepare(app, monkeypatch)
    assert reason() == why
    status = reports.status()
    assert (status["blocked_by"], status["on"], status["show_notice"]) == (why, False, False)
    assert not posted


@pytest.mark.parametrize("answer", [requests.ConnectionError("no route"), SimpleNamespace(status_code=503)])
def test_a_failed_report_is_tried_again_the_next_day(app, monkeypatch, answer):
    def post(*args, **options):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(reports.requests, "post", post)
    reports.notice_shown()
    later(monkeypatch, days=2)
    assert reason() == "unreachable"
    assert reason() == "retry_later"
    later(monkeypatch, days=1)
    assert reason() == "unreachable"
    assert reports.status()["sent"] is None


def test_only_administrators_see_and_change_usage_reports(app, posted):
    path = "/gui/admin/usage-reports"
    assert app.test_client().get(path).status_code == 401
    other = app.test_client()
    other.get("/test/login/superuser")
    assert other.get(path).status_code == 403 and other.post(f"{path}/off").status_code == 403

    admin = app.test_client()
    admin.get("/test/login/admin")
    assert admin.get(path).json["show_notice"] is True
    assert admin.post(f"{path}/notice-shown").json == {"on": True}
    assert admin.post(f"{path}/dismiss-notice").json == {"on": True}
    assert admin.get(path).json["show_notice"] is False
    assert admin.post(f"{path}/off").json == {"on": False}
    assert admin.get(path).json["next_report"] == REPORT
    assert admin.post(f"{path}/on").json == {"on": True}
    assert admin.post(f"{path}/nonsense").status_code == 404


def test_ranges_hide_exact_numbers():
    band = lambda count: reports._band(count, (5, 20))  # noqa: E731
    assert [band(n) for n in (0, 1, 5, 6, 20, 21, 900)] == ["0", "1-5", "1-5", "6-20", "6-20", "over 20", "over 20"]


def test_only_built_in_jobs_are_named(tmp_path, monkeypatch):
    monkeypatch.setenv("WT_MAINTENANCE_FILE", str(tmp_path / "maintenance"))
    assert reports._failing_jobs() == []
    built_in = "Scheduler.tasks.reprioritize_move_tasks:reprioritize_move_tasks"
    (tmp_path / "scheduler-history.json").write_text(json.dumps({
        "Renamed for ACME": {"func": built_in, "failures": 2},
        "Fine": {"func": "Scheduler.tasks.generate_replenishments_task:generate_replenishments", "failures": 0},
        "ACME nightly": {"func": "Scheduler.tasks.acme_task:acme", "failures": 1},
    }))
    assert reports._failing_jobs() == ["reprioritize_move_tasks"]


@pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schemas")
def test_the_report_holds_only_the_documented_fields(controls_db, tmp_path, monkeypatch):  # noqa: F811
    # The user table has no schema of its own, so look for it in this test's schema, not the shared public one.
    schema = controls_db.connection().get_execution_options()["schema_translate_map"]["wms"]
    controls_db.execute(text(f"SET search_path TO {schema}"))
    for model in (User, Waves, WorkOrder, DataRun, DeploymentHistory, Inspections):
        controls_db.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    controls_db.commit()

    monkeypatch.setenv("WT_MAINTENANCE_FILE", str(tmp_path / "maintenance"))
    monkeypatch.setenv("WT_DATABASE_MODE", "postgres.acme.example")
    controls_db.add(Waves(name="ACME wave", wave_strategy_id="ACME", created_at=utc_now()))
    controls_db.add(DeploymentHistory(operation="upgrade", status="success", target_version="1.0.0"))
    controls_db.commit()
    report = reports.build_report()
    assert set(report) == {
        "version", "last_deployment", "last_deployment_succeeded", "database", "active_users",
        "orders_last_30_days", "used_last_7_days", "failing_jobs",
    }
    assert "waves" in report["used_last_7_days"] and "journeys" not in report["used_last_7_days"]
    assert (report["last_deployment"], report["last_deployment_succeeded"]) == ("upgrade", True)
    assert report["database"] == "unknown"
    assert "acme" not in json.dumps(report).lower()
