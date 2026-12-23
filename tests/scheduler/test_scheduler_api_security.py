from flask import Flask

from Scheduler.api import create_api_blueprint
from Scheduler.simple_scheduler import SimpleScheduler


def make_client(monkeypatch, api_key="secret"):
    monkeypatch.setenv("SCHEDULER_API_KEY", api_key)
    app = Flask(__name__)
    app.register_blueprint(create_api_blueprint(SimpleScheduler()))
    return app.test_client()


def test_scheduler_api_requires_api_key(monkeypatch):
    client = make_client(monkeypatch)

    response = client.get("/scheduler/jobs")

    assert response.status_code == 401


def test_scheduler_health_is_public(monkeypatch):
    scheduler = SimpleScheduler()
    app = Flask(__name__)
    app.register_blueprint(create_api_blueprint(scheduler))
    client = app.test_client()
    assert client.get("/scheduler/health").status_code == 503
    scheduler.start()
    try:
        response = client.get("/scheduler/health")
    finally:
        scheduler.shutdown()
    assert client.get("/scheduler/health").status_code == 503

    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok",
        "jobs": 0,
        "active_jobs": 0,
    }


def test_scheduler_api_accepts_configured_api_key(monkeypatch):
    client = make_client(monkeypatch)

    response = client.get("/scheduler/jobs", headers={"X-API-Key": "secret"})

    assert response.status_code == 200
    assert response.get_json() == []
