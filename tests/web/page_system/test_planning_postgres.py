"""Run against a migrated test database with PLANNING_POSTGRES_TESTS=1."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.skipif(
    os.getenv("PLANNING_POSTGRES_TESTS") != "1", reason="requires migrated planning test database"
)
PAGES = Path(__file__).resolve().parents[3] / "Web/page_system/catalog/pages/planning"


@pytest.fixture
def planning():
    from Web.config import SQLALCHEMY_DATABASE_URI

    engine = create_engine(SQLALCHEMY_DATABASE_URI)
    with engine.connect() as conn:
        txn = conn.begin()

        def query(sql, **params):
            return conn.execute(text(sql), params)

        employee = query(
            'INSERT INTO public."user"(username,password,fs_uniquifier,active) VALUES(:name,:token,:token,true) RETURNING id',
            name="planner-" + uuid4().hex,
            token=uuid4().hex,
        ).scalar_one()
        yield query, employee
        txn.rollback()
    engine.dispose()


def refused(query, message, sql, **params):
    """The statement fails with this message and the test transaction carries on."""
    from sqlalchemy.exc import DBAPIError

    query("SAVEPOINT refused")
    with pytest.raises(DBAPIError, match=message):
        query(sql, **params)
    query("ROLLBACK TO SAVEPOINT refused")


def test_forecast_split_edit_and_dst(planning):
    query, _ = planning
    typ = uuid4().hex
    query("SET LOCAL TIME ZONE 'Europe/London'")
    query("INSERT INTO wms.order_types VALUES(:typ,'Test',true)", typ=typ)

    def save(bucket, volume):
        query(
            "SELECT wms.planning_save_forecast(:typ,'2027-10-31',:bucket,:volume)",
            typ=typ,
            bucket=bucket,
            volume=volume,
        )

    save(None, 100)
    assert query("SELECT count(*) FROM wms.planning_hours('2027-10-31')").scalar_one() == 25
    save('2027-10-31 01:00+01', 7)
    assert (
        query("SELECT sum(expected_orders) FROM wms.order_forecast WHERE order_type_code=:typ", typ=typ).scalar_one()
        == 103
    )
    save(None, 51)
    assert (
        query("SELECT sum(expected_orders) FROM wms.order_forecast WHERE order_type_code=:typ", typ=typ).scalar_one()
        == 51
    )


def test_coverage_subtracts_absence_once_and_weights_assignment(planning):
    q, uid = planning
    skill, activity = uuid4().hex, uuid4().hex
    q("INSERT INTO wms.labour_skills(code,name) VALUES(:s,'Test')", s=skill)
    q("SELECT wms.planning_set_skill(:u,:s,3)", u=uid, s=skill)
    q("INSERT INTO wms.labour_activities VALUES(:a,'Pick','LINES',72,:s,true)", a=activity, s=skill)
    shift = q(
        "INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,'2027-02-01 09:00','2027-02-01 11:00','CONFIRMED') RETURNING id",
        u=uid,
    ).scalar_one()
    q(
        "INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code) VALUES(:s,'2027-02-01 09:00','2027-02-01 10:00','ACTIVITY',:a)",
        s=shift,
        a=activity,
    )
    for reason in ('HOLIDAY', 'SICKNESS'):
        q(
            "INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-01 09:30','2027-02-01 10:00',:r,'APPROVED')",
            u=uid,
            r=reason,
        )
    rows = q(
        "SELECT available_minutes,standard_minutes FROM wms.planning_available('2027-02-01') WHERE user_id=:u ORDER BY hour_at",
        u=uid,
    ).all()
    assert rows == [(30, 27), (60, None)]
    with pytest.raises(IntegrityError):
        q(
            "INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,'2027-02-01 10:30','2027-02-01 12:00','PLANNED')",
            u=uid,
        )


def test_credit_replay_snapshots_and_correction(planning):
    q, uid = planning
    activity, source = uuid4().hex, uuid4().hex
    q(
        "INSERT INTO wms.labour_activities(code,name,work_unit,seconds_per_unit) VALUES(:a,'Pack','CARTONS',72)",
        a=activity,
    )
    for _ in range(2):
        q("SELECT wms.planning_credit(:u,:a,'TEST_COMPLETED','test',:s,90)", u=uid, a=activity, s=source)
    q("UPDATE wms.labour_activities SET seconds_per_unit=100 WHERE code=:a", a=activity)
    result = q(
        "SELECT earned_minutes,units,worked_minutes FROM wms.planning_productivity(current_date,current_date) WHERE activity_code=:a",
        a=activity,
    ).one()
    assert result == (108, 90, 0)
    reverse = "SELECT wms.planning_reverse_credit(id,:u) FROM wms.user_activity_log WHERE event_key=:k"
    q(reverse, u=uid, k="TEST_COMPLETED:" + source)
    assert q("SELECT recorded_by FROM wms.user_activity_log WHERE source_id=:s AND quantity_delta<0", s=source).scalar_one() == uid
    refused(q, "already been reversed", reverse, u=uid, k="TEST_COMPLETED:" + source)
    assert q("SELECT sum(quantity_delta) FROM wms.user_activity_log WHERE source_id=:s", s=source).scalar_one() == 0


def test_page_read_queries(planning):
    query, _ = planning
    for path in sorted(PAGES.glob("*.json")):
        config = json.loads(path.read_text())
        params = {key: "" if spec.get("default") is None else spec["default"] for key, spec in config["parameters"].items()}
        words = {"today": "2026-12-21", "tomorrow": "2026-12-22", "monday": "2026-12-21", "next_monday": "2026-12-28"}
        params = {key: words.get(value, value) for key, value in params.items()}
        params.update(range_start="2026-12-21T00:00Z", range_end="2026-12-22T00:00Z", current_user_id=None)
        for key in config["parameters"]:
            if key.startswith("p_"):
                params[key] = "2026-12-21" if key == "p_effective_from" else "1"
        section = config["type"].lower()
        if section == "table":
            query(config["elements"]["table"]["sql"], **params).all()
        elif section == "widget":
            query(config["widget"]["sql"], **params).all()
        elif section == "form" and config["load_sql"]:
            query(config["load_sql"], **params).all()
        elif section == "timeline":
            for field in ("lanes_sql", "items_sql"):
                query(config["timeline"][field], **params).all()
        elif section == "matrix":
            for grain in ("day", "hour"):
                query(config["matrix"]["sql"], **{**params, "grain": grain}).all()


def test_carton_completion_credits_the_performing_activity_once(planning):
    q, uid = planning
    style, carton = uuid4().hex, uuid4().hex
    q(
        """INSERT INTO wms.labour_activities(code,name,work_unit,seconds_per_unit,operation)
           VALUES(:style,'Test packing','CARTONS',60,'PACK')""",
        style=style,
    )
    q("SELECT set_config('wms.audit_actor', :actor, true)", actor=json.dumps({"user_id": uid}))
    q("SELECT wms.planning_clock(:u,:style,'START')", u=uid, style=style)
    q("INSERT INTO wms.containers(id) VALUES(:id)", id=carton)
    close = json.dumps({"request": {"moves": []}})
    for _ in range(2):
        q("UPDATE wms.containers SET packing_close=CAST(:payload AS jsonb) WHERE id=:id", payload=close, id=carton)
    assert q(
        """SELECT user_id,activity_code,quantity_delta,standard_seconds_per_unit
           FROM wms.user_activity_log WHERE source_id=:id AND event_type='CARTON_CLOSED'""",
        id=carton,
    ).one() == (uid, style, 1, 60)
    # Moving the packed goods on into another carton is not a second carton's work.
    again = uuid4().hex
    q("INSERT INTO wms.containers(id) VALUES(:id)", id=again)
    close = json.dumps({"request": {"moves": [], "source_container_id": carton}})
    q("UPDATE wms.containers SET packing_close=CAST(:payload AS jsonb) WHERE id=:id", payload=close, id=again)
    assert not q("SELECT 1 FROM wms.user_activity_log WHERE source_id=:id AND event_type='CARTON_CLOSED'", id=again).all()


def test_confirmed_work_uses_measured_time_and_snapshot_of_level(planning):
    q, uid = planning
    activity, ref = uuid4().hex, uuid4().hex
    q("INSERT INTO wms.labour_activities(code,name,work_unit) VALUES(:a,'Picking test','LINES')", a=activity)
    params = dict(u=uid, a=activity, r=ref)
    q(
        """INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,
           source_id,event_key,session_ref,quantity_delta,standard_seconds_per_unit,productivity_factor)
           VALUES ('2027-02-01 09:00',:u,:a,'START','session',:r,'START:'||:r,:r,NULL,72,0.9),
                  ('2027-02-01 11:00',:u,:a,'STOP','session',:r,'STOP:'||:r,:r,NULL,72,0.9),
                  ('2027-02-01 10:00',:u,:a,'COMPLETED','test',:r,'TEST:'||:r,NULL,90,72,0.9)""",
        **params,
    )
    assert q(
        """SELECT units,earned_minutes,worked_minutes,timed_units*60/worked_minutes,
                  timed_earned_minutes*100/worked_minutes,timed_earned_minutes*100/expected_minutes
           FROM wms.planning_productivity('2027-02-01','2027-02-01') WHERE activity_code=:a""",
        a=activity,
    ).one() == (90, 108, 120, 45, 90, 100)


def test_daily_and_hourly_forecasts_cannot_be_mixed_by_an_import(planning):
    q, _ = planning
    typ = uuid4().hex
    q("INSERT INTO wms.order_types VALUES(:t,'Wholesale',true)", t=typ)
    q("INSERT INTO wms.order_forecast VALUES(:t,'2027-04-01',NULL,100)", t=typ)
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError, match="daily forecast or hourly forecasts"):
        q("INSERT INTO wms.order_forecast VALUES(:t,'2027-04-01','2027-04-01 09:00',10)", t=typ)


def test_catalogue_delete_actions_respect_assignments_and_system_activities(planning):
    query, employee = planning
    code = uuid4().hex

    def remove(page, **params):
        return query(delete_sql(page), **params).scalar_one()

    def kept(page, message, **params):
        refused(query, message, delete_sql(page), **params)

    def delete_sql(page):
        config = json.loads((PAGES / f"planning_{page}.json").read_text())
        return config["elements"]["table"]["buttons"]["delete"]["action"]["sql"]

    query("INSERT INTO wms.labour_teams(id,name) VALUES(:code,:code)", code=code)
    query('UPDATE public."user" SET team_id=:code WHERE id=:id', code=code, id=employee)
    kept("teams", "Reassign", id=code)
    query('UPDATE public."user" SET team_id=NULL WHERE id=:id', id=employee)
    assert remove("teams", id=code) == "Team deleted."
    assert "already been deleted" in remove("teams", id=code)

    query("INSERT INTO wms.labour_skills(code,name) VALUES(:code,:code)", code=code)
    query("INSERT INTO wms.labour_activities(code,name,work_unit,required_skill_code) VALUES(:code,:code,'LINES',:code)", code=code)
    kept("skills", "used by", code=code)
    assert remove("activities", code=code) == "Activity deleted."
    query("SELECT wms.planning_set_skill(:employee,:code,1)", employee=employee, code=code)
    kept("skills", "used by", code=code)
    query("SELECT wms.planning_set_skill(:employee,:code,0)", employee=employee, code=code)
    assert remove("skills", code=code) == "Skill deleted."
    for builtin in ("PICK", "PACK"):
        kept("activities", "system activities", code=builtin)

    query("INSERT INTO wms.labour_activities(code,name,work_unit) VALUES(:code,:code,'LINES')", code=code)
    query("SELECT wms.planning_clock(:employee,:code,'START')", employee=employee, code=code)
    kept("activities", "activity record", code=code)
    assert query("SELECT count(*) FROM wms.labour_activities WHERE code=:code", code=code).scalar_one() == 1
