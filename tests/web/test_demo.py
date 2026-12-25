"""The public demo lets strangers in, so its limits matter."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask_security import Security, SQLAlchemySessionUserDatastore
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event

from Web import demo
from Web.api.login_rate_limit import limiter
from Web.api.session import blp as session_bp
from Web.database import db
from Web.models import Role, RolesUsers, User


def make_app(demo_mode):
    app = Flask("Web.app", root_path=str(Path(demo.__file__).parent))
    app.config.update(
        TESTING=True, SECRET_KEY="test-only", SECURITY_PASSWORD_SALT="test-only", WTF_CSRF_ENABLED=False,
        SQLALCHEMY_DATABASE_URI="sqlite://", SQLALCHEMY_TRACK_MODIFICATIONS=False, DEMO_MODE=demo_mode,
        RATELIMIT_STORAGE_URI="memory://",
    )  # fmt: skip
    db.init_app(app)
    CSRFProtect(app)
    Security(app, SQLAlchemySessionUserDatastore(db.session, User, Role))
    limiter.init_app(app)
    gui = Blueprint("gui_main", __name__)
    gui.add_url_rule("/ui", "ui_app", lambda: "the app")
    app.register_blueprint(gui)
    app.register_blueprint(session_bp)
    demo.init_demo(app)
    return app


@pytest.fixture
def app(monkeypatch):
    # The orders have their own tests, in test_demo_delivery_postgres.py.
    monkeypatch.setattr(demo, "refill_guide_order", lambda: None)
    monkeypatch.setattr(demo, "visitor_delivery", lambda visitor_id: f"PO-{visitor_id}")
    app = make_app(True)
    with app.app_context():
        event.listen(db.engine, "connect", lambda c, _: c.create_function("set_config", 3, lambda *a: ""))
        for table in (User.__table__, Role.__table__, RolesUsers.__table__):
            table.create(db.engine, checkfirst=True)
        db.session.add_all([Role(name="superuser"), Role(name="admin")])
        db.session.commit()
    limiter.reset()
    # Requests need their own app context: a shared one would share the signed-in visitor.
    return app


def test_demo_is_off_unless_asked_for():
    client = make_app(False).test_client()
    assert client.get("/demo").status_code == 404
    assert client.get("/ui").data == b"the app"


def test_visitor_gets_own_account_without_admin_access(app):
    client = app.test_client()
    assert client.get("/ui").headers["Location"] == "/demo"
    assert b"Open the demo" in client.get("/demo").data
    response = client.post("/demo")
    assert response.headers["Location"] == demo.START_PAGE
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert client.get("/ui").data == b"the app"
    app.test_client().post("/demo")
    with app.app_context():
        visitors = User.query.all()
        assert len(visitors) == 2
        assert all([role.name for role in visitor.roles] == ["superuser"] for visitor in visitors)


def test_welcome_page_points_to_the_guide_and_a_computer(app):
    page = app.test_client().get("/demo").text
    assert demo.GUIDE_URL in page
    assert "We recommend you use a desktop for this." in page
    assert "mailto:" not in page
    assert "https://cdn." not in page


def test_visitor_cannot_change_password(app):
    client = app.test_client()
    client.post("/demo")
    response = client.post("/api/session/change-password", json={"current_password": "x", "new_password": "y" * 12})
    assert response.status_code == 403
    assert response.json["message"] == "Passwords cannot be changed in the demo"


def test_only_visitors_get_a_delivery(app):
    client = app.test_client()
    assert client.post("/demo/delivery").status_code == 403
    client.post("/demo")
    with app.app_context():
        visitor = User.query.one().id
    assert client.post("/demo/delivery").json == {"purchase_order": f"PO-{visitor}"}


def test_old_visits_end_and_make_room(app, monkeypatch):
    monkeypatch.setattr(demo, "MAX_VISITORS", 1)
    first = app.test_client()
    first.post("/demo")
    full = app.test_client().post("/demo")
    assert full.status_code == 503 and b"The demo is full" in full.data
    with app.app_context():
        User.query.update({"confirmed_at": datetime.now(timezone.utc) - timedelta(hours=5)})
        db.session.commit()
    assert app.test_client().post("/demo").status_code == 302
    with app.app_context():
        assert User.query.filter_by(active=True).count() == 1
    assert first.get("/ui").headers["Location"] == "/demo"


def test_one_address_cannot_fill_the_demo(app):
    responses = [app.test_client().post("/demo") for _ in range(11)]
    assert [response.status_code for response in responses] == [302] * 10 + [429]
    assert demo.TOO_MANY_VISITS in responses[-1].text
