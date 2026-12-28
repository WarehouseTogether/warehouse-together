"""What a person meets the first time they sign in."""

import pytest
from flask import Flask
from flask_login import login_user
from flask_security import Security, SQLAlchemySessionUserDatastore, hash_password
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event, text

from Web.api import login_rate_limit, session
from Web.api.app_setup import configure_api
from Web.database import db
from Web.models import GlobalSettings, Role, RolesUsers, User
from Web.security import init_security
from Web.setup import setup_bp


@pytest.fixture
def app(tmp_path):
    from pathlib import Path

    app = Flask("Web.app", root_path=str(Path(session.__file__).parents[1]))
    app.config.update(
        TESTING=True, SECRET_KEY="key", SECURITY_PASSWORD_SALT="salt", WTF_CSRF_ENABLED=False,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/main.db", SQLALCHEMY_TRACK_MODIFICATIONS=False,
        RATELIMIT_STORAGE_URI="memory://", SECURITY_EMAIL_VALIDATOR_ARGS={"check_deliverability": False},
    )
    db.init_app(app)
    app.security = Security(app, SQLAlchemySessionUserDatastore(db.session, User, Role))
    init_security(app)
    login_rate_limit.init_app(app)
    configure_api(app, CSRFProtect(app))
    app.register_blueprint(setup_bp)

    @app.get("/test/login/<name>")
    def sign_in(name):
        login_user(User.query.filter_by(email=f"{name}@example.com").one())
        return "ok"

    with app.app_context():
        for schema in ("engine", "wms"):
            event.listen(
                db.engine, "connect", lambda c, _, s=schema: c.execute(f"ATTACH '{tmp_path}/{s}.db' AS {s}")
            )
        event.listen(db.engine, "connect", lambda c, _: c.create_function("set_config", 3, lambda *a: ""))
        tables = [Role.__table__, User.__table__, RolesUsers.__table__, GlobalSettings.__table__]
        db.metadata.create_all(db.engine, tables=tables)
        for table in ("location_types", "locations", "clients", "products"):
            db.session.execute(text(f"CREATE TABLE wms.{table} (id int)"))
        db.session.commit()
        yield app
        db.session.remove()


def add_user(name, role=None, **values):
    user = User(
        email=f"{name}@example.com", password=hash_password("temporary-1"), active=True, fs_uniquifier=name,
        roles=[role] if role else [], **values,
    )
    db.session.add(user)
    db.session.commit()
    return user


def signed_in(app, name):
    client = app.test_client()
    assert client.get(f"/test/login/{name}").status_code == 200
    return client


def post(client, path, payload):
    """Send a change the way the screens do, with the security token."""
    from flask_wtf.csrf import generate_csrf

    with client.session_transaction() as stored:
        existing = dict(stored)
    with client.application.test_request_context():
        from flask import session as current

        current.update(existing)
        token = generate_csrf()
        raw = current["csrf_token"]
    with client.session_transaction() as stored:
        stored["csrf_token"] = raw
    return client.post(path, json=payload, headers={"X-CSRFToken": token})


def steps(client):
    return {step["key"]: step["done"] for step in client.get("/api/session/getting-started").get_json()["steps"]}


def test_administrator_sees_what_is_left_to_set_up(app):
    add_user("admin", Role(name="admin"))
    client = signed_in(app, "admin")
    everything = ["location_types", "locations", "clients", "items", "email", "users"]
    assert steps(client) == dict.fromkeys(everything, False)

    db.session.execute(text("INSERT INTO wms.locations VALUES (1)"))
    add_user("picker")
    assert [key for key, done in steps(client).items() if done] == ["locations", "users"]

    assert post(client, "/api/session/getting-started/hide", {}).status_code == 200
    assert post(client, "/api/session/getting-started/hide", {}).status_code == 200
    assert steps(client) == {}


def test_other_people_neither_see_nor_hide_the_setup_list(app):
    assert app.test_client().get("/api/session/getting-started").status_code == 401
    add_user("admin", Role(name="admin"))
    add_user("picker", Role(name="operative"))
    client = signed_in(app, "picker")
    assert steps(client) == {}
    assert post(client, "/api/session/getting-started/hide", {}).status_code == 403
    assert len(steps(signed_in(app, "admin"))) == 6


def test_temporary_password_must_be_replaced_with_a_different_one(app):
    add_user("new", force_password_change=True)
    client = app.test_client()
    # Phones often add a capital letter or a space.
    reply = client.post("/api/session/login", json={"email": " New@Example.com ", "password": "temporary-1"})
    assert reply.status_code == 200 and reply.get_json()["user"]["force_password_change"] is True
    assert client.get("/api/session/getting-started").status_code == 403

    def change(new_password):
        return post(
            client, "/api/session/change-password", {"current_password": "temporary-1", "new_password": new_password}
        )

    refused = change("temporary-1")
    assert refused.status_code == 400 and "different" in refused.get_json()["message"]
    assert change("my-own-password").status_code == 200
    assert client.get("/api/session/whoami").get_json()["user"]["force_password_change"] is False


def test_first_account_page(app, monkeypatch):
    monkeypatch.setattr("Web.setup.ensure_builtin_roles", lambda datastore: {"admin": Role(name="admin")})
    client = app.test_client()
    form = {"email": "Owner@Example.com", "password": "short", "password_confirm": "other"}
    page = client.post("/setup", data=form).get_data(as_text=True)
    assert "Use at least 12 characters." in page and "The two passwords are not the same." in page
    assert User.query.count() == 0

    form.update(password="long-enough-1", password_confirm="long-enough-1")
    assert client.post("/setup", data=form).status_code == 302
    assert User.query.one().email == "owner@example.com"
    client.post("/setup", data={**form, "email": "second@example.com"})
    assert User.query.count() == 1


def test_sign_in_works_when_the_browser_holds_an_ended_session(app):
    add_user("picker")
    client = app.test_client()
    # The account was removed or its password changed, or the cookie came from another installation.
    with client.session_transaction() as stored:
        stored["_user_id"] = "no-longer-known"
        stored["_fresh"] = True
    assert client.get("/api/csrf-token").status_code != 200
    reply = client.post("/api/session/login", json={"email": "picker@example.com", "password": "temporary-1"})
    assert reply.status_code == 200
    assert client.get("/api/session/whoami").get_json()["user"]["email"] == "picker@example.com"
    # Once signed in, changes need the token again.
    assert client.post("/api/session/getting-started/hide", json={}).status_code == 400


def test_a_session_the_api_accepts_always_needs_the_token(app):
    user = add_user("admin", Role(name="admin"))
    client = app.test_client()
    with client.session_transaction() as stored:
        stored["_user_id"] = str(user.id)
    assert client.get("/api/session/getting-started").status_code == 200
    assert client.post("/api/session/getting-started/hide", json={}).status_code == 400
