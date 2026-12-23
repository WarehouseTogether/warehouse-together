from types import SimpleNamespace

import pytest
from flask import Flask

from Web.admin import operations, security


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(operations.operations_bp)
    monkeypatch.setattr(security, "current_user", SimpleNamespace(is_authenticated=True, has_role=lambda role: False))
    return app.test_client()


@pytest.mark.parametrize("page", ["handset", "overview", "integrity", "integrations", "trace"])
def test_operations_rejects_non_admin(client, page):
    assert client.get("/gui/admin/operations/" + page).status_code == 403
    assert client.post("/gui/admin/operations/prints/1", json={}).status_code == 403


def test_bad_reference_cannot_trigger_unfiltered_trace(client, monkeypatch):
    monkeypatch.setattr(security.current_user, "has_role", lambda role: role == "admin")
    for args in ("", "kind=inventory&value=XYZ", "kind=transaction&value=9223372036854775808", "kind=raw&value=1"):
        assert client.get("/gui/admin/operations/trace?" + args).status_code == 400


def test_worker_poll_is_shared_and_optional(tmp_path, monkeypatch):
    from Web.printing.notifications import worker_poll_age

    monkeypatch.setenv("WT_MAINTENANCE_FILE", str(tmp_path / "runtime" / "maintenance"))
    assert worker_poll_age() is None
    assert worker_poll_age(record=True) == 0
    assert worker_poll_age() is not None
    monkeypatch.setenv("WT_MAINTENANCE_FILE", str(tmp_path / "runtime" / "print-worker.poll" / "maintenance"))
    assert worker_poll_age(record=True) is None


def test_integration_failures_log_route_templates_without_secrets(client, caplog, monkeypatch):
    import logging

    # Production logging disables propagation when another suite initializes the web app.
    monkeypatch.setattr(logging.getLogger("web.integration"), "propagate", True)
    monkeypatch.setattr(logging.getLogger("web"), "propagate", True)
    @client.application.post("/api/commands/<record_id>")
    def reject(record_id):
        return "private response", 409

    url = "/api/commands/customer-ref?secret=hidden"
    client.post(url)
    assert not caplog.records
    client.post(url, headers={"X-API-Key": "test-secret"}, json={"token": "private"})
    entry = caplog.records[-1]
    assert entry.route_template == "/api/commands/<record_id>"
    assert entry.http_status == 409
    assert all(value not in str(entry.__dict__) for value in ("test-secret", "customer-ref", "hidden", "private"))
