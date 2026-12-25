"""The signed-in employee's own activity time.

The database tests need a migrated test database and PLANNING_POSTGRES_TESTS=1; they roll back.
"""
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker

from Web.api import auth_utils, labour
from Web.database import db
from Web.models import Role, User
from Web.routes.errors import register_error_handlers

needs_database = pytest.mark.skipif(
    os.getenv("PLANNING_POSTGRES_TESTS") != "1", reason="requires migrated planning test database"
)
URL = "/api/labour/activity"


@pytest.fixture
def app(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="labour-test-only", API_TITLE="Labour", API_VERSION="v1",
                      OPENAPI_VERSION="3.0.2")
    register_error_handlers(app)
    Api(app).register_blueprint(labour.blp)
    monkeypatch.setattr(auth_utils, "current_user", SimpleNamespace(is_authenticated=False))
    return app


@pytest.fixture
def staff(app, monkeypatch):
    """An operative, a colleague and two activities: one open to all, one needing a skill."""
    from Web.config import SQLALCHEMY_DATABASE_URI

    engine = create_engine(SQLALCHEMY_DATABASE_URI)
    with engine.connect() as connection:
        transaction = connection.begin()
        session = scoped_session(sessionmaker(bind=connection, join_transaction_mode="create_savepoint"))
        monkeypatch.setattr(db, "session", session)
        tag = uuid4().hex[:8]
        role = session.query(Role).filter_by(name="operative").one()
        users = [User(username=f"{name}-{tag}", password="unused", active=True, fs_uniquifier=uuid4().hex,
                      handset_token=uuid4().hex, roles=roles)
                 for name, roles in (("worker", [role]), ("colleague", [role]), ("visitor", []))]
        session.add_all(users)
        session.flush()

        def query(sql, **params):
            return session.execute(text(sql), {"tag": tag, "worker": users[0].id, **params})

        # A site can ask for a skill to pick; these tests start Picking without one.
        query("UPDATE wms.labour_activities SET required_skill_code=NULL WHERE code='PICK'")
        query("INSERT INTO wms.labour_skills(code,name) VALUES(:tag,'Reach truck ' || :tag)")
        query("""INSERT INTO wms.labour_activities(code,name,work_unit,seconds_per_unit,required_skill_code) VALUES
                 ('open-' || :tag,'Open ' || :tag,'LINES',60,NULL),('skilled-' || :tag,'Skilled ' || :tag,'LINES',60,:tag)""")
        session.commit()
        with app.app_context():
            client = app.test_client()

            def call(body=None, user=0):
                headers = {"X-Handset-Token": users[user].handset_token}
                response = (client.get(URL, headers=headers) if body is None
                            else client.post(URL, json=body, headers=headers))
                return response.status_code, response.get_json()

            yield SimpleNamespace(call=call, query=query, tag=tag, users=users, session=session,
                                  open=f"open-{tag}", skilled=f"skilled-{tag}")
            session.remove()
        transaction.rollback()
    engine.dispose()


def codes(body):
    return {row["activity_code"] for row in body["data"]["activities"]}


def entries(staff):
    return staff.query("SELECT event_type,activity_code,user_id,recorded_by FROM wms.user_activity_log "
                       "WHERE user_id=:worker ORDER BY id").all()


def test_sign_in_is_required_and_an_integration_key_has_no_time_of_its_own(app, monkeypatch):
    client = app.test_client()
    assert client.get(URL).status_code == 401
    assert client.post(URL, json={"action": "STOP"}).status_code == 401
    monkeypatch.setattr(auth_utils, "authenticate_api_key", lambda _key: True)
    for response in (client.get(URL, headers={"X-API-Key": "key"}),
                     client.post(URL, json={"action": "STOP"}, headers={"X-API-Key": "key"})):
        assert response.status_code == 403


@needs_database
def test_start_switch_and_stop(staff):
    worker = staff.users[0].id
    assert staff.call()[1]["data"]["current"] is None
    status, body = staff.call({"action": "START", "activity_code": "PICK"})
    assert status == 200 and body["data"]["message"].endswith("started Picking")
    assert body["data"]["current"]["activity_code"] == "PICK" and body["data"]["current"]["since"]
    status, body = staff.call({"action": "START", "activity_code": staff.open})
    assert status == 200 and body["data"]["current"]["name"] == f"Open {staff.tag}"
    status, body = staff.call({"action": "STOP"})
    assert status == 200 and body["data"]["current"] is None
    assert entries(staff) == [("START", "PICK", worker, worker), ("STOP", "PICK", worker, worker),
                              ("START", staff.open, worker, worker), ("STOP", staff.open, worker, worker)]


@needs_database
def test_refusals_carry_the_database_message_and_record_nothing(staff):
    status, body = staff.call({"action": "STOP"})
    assert status == 422 and body["message"].endswith("has no activity to stop")
    staff.query("UPDATE wms.labour_activities SET active=false WHERE code=:code", code=staff.open)
    staff.session.commit()
    assert staff.open not in codes(staff.call()[1])
    for code in (staff.open, "unknown", None):
        status, body = staff.call({"action": "START", "activity_code": code})
        assert (status, body["message"]) == (422, "Choose an active activity")
    assert entries(staff) == []
    assert staff.call({"action": "START", "activity_code": "PICK"})[0] == 200
    status, body = staff.call({"action": "START", "activity_code": "PICK"})
    assert status == 422 and body["message"].endswith("is already on Picking")
    assert len(entries(staff)) == 1


@needs_database
def test_a_required_skill_must_be_held_and_in_date(staff):
    start = {"action": "START", "activity_code": staff.skilled}

    def refused():
        status, body = staff.call(start)
        return status == 422 and "Reach truck" in body["message"] and staff.skilled not in codes(staff.call()[1])

    assert refused()
    staff.query("INSERT INTO wms.user_labour_skills VALUES(:worker,:tag,2,current_date-1)")
    staff.session.commit()
    assert refused()
    staff.query("UPDATE wms.user_labour_skills SET valid_until=current_date WHERE user_id=:worker")
    staff.session.commit()
    assert staff.skilled in codes(staff.call()[1])
    assert staff.call(start)[0] == 200


@needs_database
def test_only_the_signed_in_employee_can_be_recorded(staff):
    status, _ = staff.call({"action": "START", "activity_code": "PICK", "user_id": staff.users[1].id})
    assert status == 422
    assert staff.call({"action": "START", "activity_code": "PICK"}, user=1)[0] == 200
    assert staff.call()[1]["data"]["current"] is None and entries(staff) == []
    assert staff.call(user=2)[0] == 403  # no warehouse role
    staff.users[0].active = False
    staff.session.commit()
    assert staff.call({"action": "START", "activity_code": "PICK"})[0] == 401


@needs_database
def test_rota_shows_the_assignment_break_or_coming_shift(staff):
    def shift(start, end):
        staff.query("DELETE FROM wms.labour_shift_blocks WHERE shift_id IN (SELECT id FROM wms.labour_shifts WHERE user_id=:worker)")
        staff.query("DELETE FROM wms.labour_shifts WHERE user_id=:worker")
        return staff.query(
            """INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:worker,
               now()+CAST(:start AS interval),now()+CAST(:end AS interval),'CONFIRMED') RETURNING id""",
            start=start, end=end).scalar_one()

    def block(shift_id, start, end, kind, code=None):
        staff.query(
            """INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code) VALUES(:shift,
               now()+CAST(:start AS interval),now()+CAST(:end AS interval),:kind,:code)""",
            shift=shift_id, start=start, end=end, kind=kind, code=code)
        staff.session.commit()

    def rota():
        return staff.call()[1]["data"]["rota"]

    assert rota() is None
    block(shift("-1 hour", "1 hour"), "-1 hour", "1 hour", "ACTIVITY", staff.open)
    assert (rota()["kind"], rota()["activity_code"]) == ("ACTIVITY", staff.open) and rota()["shift_ends_at"]
    block(shift("-1 hour", "1 hour"), "-5 minutes", "5 minutes", "UNPAID_BREAK")
    assert (rota()["kind"], rota()["activity_code"]) == ("UNPAID_BREAK", None)
    block(shift("30 minutes", "8 hours"), "30 minutes", "8 hours", "ACTIVITY", staff.open)
    assert rota()["activity_code"] == staff.open
    block(shift("2 hours", "8 hours"), "2 hours", "8 hours", "ACTIVITY", staff.open)
    assert rota() is None


@needs_database
def test_time_left_running_from_an_earlier_day_is_reported(staff):
    assert staff.call()[1]["data"]["forgotten"] is None
    staff.query("INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,session_ref) "
                "VALUES(now()-interval '2 days',:worker,'PICK','START','session',:tag,'START:' || :tag,:tag)")
    staff.session.commit()
    body = staff.call()[1]["data"]
    assert body["current"] is None
    assert body["forgotten"]["activity_code"] == "PICK" and body["forgotten"]["counted_to"]
