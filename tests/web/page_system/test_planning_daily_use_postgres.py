"""Rota, dispatch, staffing and time recording rules, against a migrated database.

Run with PLANNING_POSTGRES_TESTS=1. Each test rolls back.
"""

import json
import os
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.web.page_system.test_planning_postgres import planning, refused  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.getenv("PLANNING_POSTGRES_TESTS") != "1", reason="requires migrated planning test database"
)


@pytest.fixture
def site(planning):  # noqa: F811
    """A warehouse with nothing else on: one client, one product and helpers."""
    q, uid = planning
    ref = uuid4().hex
    q("SET LOCAL TIME ZONE 'Europe/London'")
    q("UPDATE wms.orders SET cancelled_at=now() WHERE cancelled_at IS NULL AND status NOT IN ('SHIPPED','CANCELLED')")
    q("DELETE FROM wms.labour_shift_blocks")
    q("DELETE FROM wms.labour_shifts")
    q("DELETE FROM wms.order_forecast")
    q("UPDATE wms.labour_activities SET seconds_per_unit=60,required_skill_code=NULL WHERE code IN ('PICK','PACK')")
    q("INSERT INTO wms.clients(id,name,active) VALUES(:r,:r,true)", r=ref)
    q("INSERT INTO wms.owners(id,client_id,name,active) VALUES(:r,:r,:r,true)", r=ref)
    q("INSERT INTO wms.uoms(code,name,active) VALUES('EA','Each',true) ON CONFLICT (code) DO NOTHING")
    q(
        """INSERT INTO wms.products(id,client_id,receipt_tracked,default_uom,default_pick_uom,default_inbound_uom)
           VALUES(:r,:r,false,'EA','EA','EA')""",
        r=ref,
    )
    q("INSERT INTO wms.labour_teams(id,name) VALUES(:r,:r)", r=ref)
    q('UPDATE public."user" SET team_id=:r,username=:n WHERE id=:u', r=ref, n="Amy " + ref[:6], u=uid)

    class Site:
        pass

    s = Site()
    s.q, s.uid, s.ref, s.name = q, uid, ref, "Amy " + ref[:6]

    def order_type(cutoff=None, dispatch=None, weekends=True, pick=1, pack=1):
        code = uuid4().hex
        q(
            "INSERT INTO wms.order_types(code,name,order_cutoff,dispatch_time,weekend_dispatch) VALUES(:c,:c,:k,:d,:w)",
            c=code, k=cutoff, d=dispatch, w=weekends,
        )
        for activity, units in (("PICK", pick), ("PACK", pack)):
            q("INSERT INTO wms.labour_workload_factors VALUES(:c,:a,'2020-01-01',:n)", c=code, a=activity, n=units)
        return code

    def orders(number, typ, created="now()", ship_by="NULL", status="NEW"):
        """`created` and `ship_by` are SQL."""
        base = uuid4().hex
        q(
            f"""INSERT INTO wms.orders(id,client_id,order_type,status,creation_date,ship_by_date)
                SELECT :b||'-'||n,:r,:t,:s,{created},{ship_by} FROM generate_series(1,:n) n""",
            b=base, r=ref, t=typ, s=status, n=number,
        )
        q(
            """INSERT INTO wms.orderlines(id,order_id,product_id,owner_id,ordered_quantity,fulfilment_quantity)
               SELECT id,id,:r,:r,4,4 FROM wms.orders WHERE id LIKE :b||'-%'""",
            r=ref, b=base,
        )
        return base

    def shift(start, end, activity=None, user=None):
        sid = q(
            "INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,:a,:b,'CONFIRMED') RETURNING id",
            u=user or uid, a=start, b=end,
        ).scalar_one()
        if activity:
            assign(start, end, "ACTIVITY", activity, user)
        return sid

    def assign(start, end, kind="ACTIVITY", activity=None, user=None):
        q("SELECT wms.planning_assign(:u,CAST(:a AS timestamptz),CAST(:b AS timestamptz),:k,:c)", u=user or uid, a=start, b=end, k=kind, c=activity)

    def blocks(sid):
        return [
            tuple(row)
            for row in q(
                """SELECT to_char(starts_at,'HH24:MI'),to_char(ends_at,'HH24:MI'),coalesce(activity_code,kind)
                   FROM wms.labour_shift_blocks WHERE shift_id=:s ORDER BY starts_at""",
                s=sid,
            )
        ]

    def person(name):
        return q(
            'INSERT INTO public."user"(username,password,fs_uniquifier,active,team_id) VALUES(:n,:t,:t,true,:r) RETURNING id',
            n=f"{name} {ref[:6]}", t=uuid4().hex, r=ref,
        ).scalar_one()

    s.order_type, s.orders, s.shift, s.assign, s.blocks, s.person = order_type, orders, shift, assign, blocks, person
    s.now = q("SELECT now()").scalar_one()
    return s


# Rota ----------------------------------------------------------------------


def test_assigning_part_of_a_shift_replaces_only_that_time_and_keeps_breaks(site):
    sid = site.shift("2027-02-01 08:00", "2027-02-01 16:00", "PACK")
    site.assign("2027-02-01 12:00", "2027-02-01 12:30", "UNPAID_BREAK")
    site.assign("2027-02-01 10:00", "2027-02-01 13:00", "ACTIVITY", "PICK")
    assert site.blocks(sid) == [
        ("08:00", "10:00", "PACK"), ("10:00", "12:00", "PICK"), ("12:00", "12:30", "UNPAID_BREAK"),
        ("12:30", "13:00", "PICK"), ("13:00", "16:00", "PACK"),
    ]
    site.assign("2027-02-01 09:00", "2027-02-01 12:30", "CLEAR")
    assert site.blocks(sid) == [("08:00", "09:00", "PACK"), ("12:30", "13:00", "PICK"), ("13:00", "16:00", "PACK")]
    refused(
        site.q, "has no shift covering", "SELECT wms.planning_assign(:u,'2027-02-01 15:00','2027-02-01 17:00','ACTIVITY','PICK')", u=site.uid
    )


def test_assignments_follow_a_moved_or_shortened_shift(site):
    sid = site.shift("2027-02-01 08:00", "2027-02-01 16:00", "PICK")
    site.assign("2027-02-01 12:00", "2027-02-01 12:30", "UNPAID_BREAK")
    move = "UPDATE wms.labour_shifts SET starts_at=:a,ends_at=:b WHERE id=:s"
    site.q(move, a="2027-02-01 14:00", b="2027-02-01 22:00", s=sid)
    assert site.blocks(sid) == [("14:00", "18:00", "PICK"), ("18:00", "18:30", "UNPAID_BREAK"), ("18:30", "22:00", "PICK")]
    # A late start trims the morning; an early finish trims the end.
    site.q(move, a="2027-02-01 15:00", b="2027-02-01 22:00", s=sid)
    site.q(move, a="2027-02-01 15:00", b="2027-02-01 18:15", s=sid)
    assert site.blocks(sid) == [("15:00", "18:00", "PICK"), ("18:00", "18:15", "UNPAID_BREAK")]


def test_work_grows_with_a_longer_shift(site):
    sid = site.shift("2027-02-01 07:00", "2027-02-01 13:00", "PICK")
    site.assign("2027-02-01 10:00", "2027-02-01 10:30", "UNPAID_BREAK")
    site.q("UPDATE wms.labour_shifts SET starts_at='2027-02-01 05:00',ends_at='2027-02-01 15:00' WHERE id=:s", s=sid)
    assert site.blocks(sid) == [("05:00", "10:00", "PICK"), ("10:00", "10:30", "UNPAID_BREAK"), ("10:30", "15:00", "PICK")]


def test_an_old_screen_cannot_undo_someone_elses_change(site):
    sid = site.shift("2027-02-01 06:00", "2027-02-01 14:00", "PICK")
    seen = site.q("SELECT xmin::text FROM wms.labour_shifts WHERE id=:s", s=sid).scalar_one()
    change = "SELECT wms.planning_change_shift(:s,:v,:u,CAST(:a AS timestamptz),CAST(:b AS timestamptz))"
    refused(site.q, "Someone else has changed this shift", change, s=sid, v="1", u=site.uid, a="2027-02-01 07:00", b="2027-02-01 15:00")
    site.q(change, s=sid, v=seen, u=site.uid, a="2027-02-01 07:00", b="2027-02-01 15:00")
    assert site.blocks(sid) == [("07:00", "15:00", "PICK")]


def test_someone_off_sick_cannot_be_given_work_or_confirmed(site):
    q = site.q
    sid = site.shift("2027-02-01 08:00", "2027-02-01 16:00")
    q("INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-01','2027-02-02','HOLIDAY','APPROVED')", u=site.uid)
    refused(q, "is off from", "SELECT wms.planning_assign(:u,'2027-02-01 08:00','2027-02-01 10:00','ACTIVITY','PICK')", u=site.uid)
    q("UPDATE wms.labour_shifts SET status='PLANNED' WHERE id=:s", s=sid)
    refused(q, "is off from", "UPDATE wms.labour_shifts SET status='CONFIRMED' WHERE id=:s", s=sid)
    q("UPDATE wms.labour_shifts SET status='CANCELLED' WHERE id=:s", s=sid)


def test_leave_and_missing_qualifications_are_refused_by_name(site):
    q = site.q
    q("INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-01','2027-02-03','HOLIDAY','APPROVED')", u=site.uid)
    refused(q, f"{site.name} is off from 01 Feb 00:00 to 03 Feb 00:00", "INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,'2027-02-02 08:00','2027-02-02 16:00','PLANNED')", u=site.uid)
    q("INSERT INTO wms.labour_skills(code,name) VALUES(:r,'Reach truck')", r=site.ref)
    q("UPDATE wms.labour_activities SET required_skill_code=:r WHERE code='PICK'", r=site.ref)
    site.shift("2027-02-04 08:00", "2027-02-04 16:00")
    attempt = "SELECT wms.planning_assign(:u,'2027-02-04 08:00','2027-02-04 16:00','ACTIVITY','PICK')"
    refused(q, f"{site.name} is not qualified for Picking on 04 Feb 2027", attempt, u=site.uid)
    q("INSERT INTO wms.user_labour_skills VALUES(:u,:r,3,'2027-02-03')", u=site.uid, r=site.ref)
    refused(q, "is not qualified", attempt, u=site.uid)
    q("UPDATE wms.user_labour_skills SET valid_until='2027-02-04' WHERE user_id=:u", u=site.uid)
    q(attempt, u=site.uid)


def test_build_rota_from_a_pattern_for_a_team(site):
    q = site.q
    dan = site.person("Dan")
    q("INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-03','2027-02-04','SICKNESS','APPROVED')", u=dan)
    q(
        """INSERT INTO wms.labour_shift_patterns VALUES(:r,'Nights','22:00','06:00','PICK','02:00',30,'04:00',15,true)""",
        r=site.ref,
    )
    build = "SELECT * FROM wms.planning_build_rota(:p,NULL,:t,'2027-02-01','2027-02-14',ARRAY[1,2,3,4,5])"
    # Dan's Tuesday night runs into his Wednesday sickness, and Wednesday itself is lost.
    assert q(build, p=site.ref, t=site.ref).one() == (18, 2, f"Dan {site.ref[:6]} (off)")
    assert q(build, p=site.ref, t=site.ref).one()[:2] == (0, 20)
    sid = q("SELECT id FROM wms.labour_shifts WHERE user_id=:u AND starts_at='2027-02-01 22:00'", u=dan).scalar_one()
    assert site.blocks(sid) == [
        ("22:00", "02:00", "PICK"), ("02:00", "02:30", "UNPAID_BREAK"), ("02:30", "04:00", "PICK"),
        ("04:00", "04:15", "PAID_BREAK"), ("04:15", "06:00", "PICK"),
    ]
    refused(q, "Breaks must fall inside the shift", "UPDATE wms.labour_shift_patterns SET unpaid_break_start='07:00' WHERE code=:r", r=site.ref)


def test_copy_week_keeps_clock_times_over_a_clock_change(site):
    q = site.q
    # The clocks go forward on Sunday 28 March 2027.
    site.shift("2027-03-22 08:00", "2027-03-22 16:00", "PICK")
    site.shift("2027-03-27 22:00", "2027-03-28 06:00", "PACK")
    site.assign("2027-03-28 03:00", "2027-03-28 03:30", "UNPAID_BREAK")
    assert q("SELECT * FROM wms.planning_copy_week('2027-03-25','2027-03-31',2,'')").one() == (4, 0, "")
    rows = q(
        """SELECT to_char(starts_at,'DD HH24:MI'),to_char(ends_at,'DD HH24:MI'),status FROM wms.labour_shifts
           WHERE user_id=:u AND starts_at>='2027-03-29' ORDER BY starts_at""",
        u=site.uid,
    ).all()
    assert rows == [
        ("29 08:00", "29 16:00", "PLANNED"), ("03 22:00", "04 06:00", "PLANNED"),
        ("05 08:00", "05 16:00", "PLANNED"), ("10 22:00", "11 06:00", "PLANNED"),
    ]
    night = q("SELECT id FROM wms.labour_shifts WHERE user_id=:u AND starts_at='2027-04-03 22:00'", u=site.uid).scalar_one()
    assert site.blocks(night) == [("22:00", "03:00", "PACK"), ("03:00", "03:30", "UNPAID_BREAK"), ("03:30", "06:00", "PACK")]
    assert q("SELECT * FROM wms.planning_copy_week('2027-03-25','2027-03-31',1,'')").one() == (0, 2, f"{site.name} (already rostered)")
    refused(q, "cannot include the week being copied", "SELECT * FROM wms.planning_copy_week('2027-03-29','2027-03-22',2,'')")


def test_rota_checks_name_each_problem_once(site):
    q = site.q
    q("INSERT INTO wms.labour_skills(code,name) VALUES(:r,'Reach')", r=site.ref)
    q("INSERT INTO wms.user_labour_skills VALUES(:u,:r,3,NULL)", u=site.uid, r=site.ref)
    q("UPDATE wms.labour_activities SET required_skill_code=:r WHERE code='PICK'", r=site.ref)
    site.shift("2027-02-01 14:00", "2027-02-01 22:00", "PICK")
    site.assign("2027-02-01 18:00", "2027-02-01 18:30", "UNPAID_BREAK")
    site.shift("2027-02-02 06:00", "2027-02-02 14:00", "PICK")
    site.shift("2027-02-03 08:00", "2027-02-03 12:00")
    q("UPDATE wms.user_labour_skills SET valid_until='2027-02-01' WHERE user_id=:u", u=site.uid)
    q("INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-03 08:00','2027-02-03 17:00','SICKNESS','APPROVED'),(:u,'2027-02-10','2027-02-12','HOLIDAY','REQUESTED')", u=site.uid)
    q('UPDATE public."user" SET contracted_weekly_hours=16 WHERE id=:u', u=site.uid)
    found = q("SELECT to_char(day,'DD'),issue FROM wms.planning_rota_checks('2027-02-01','2027-02-14') WHERE user_id=:u ORDER BY 1,2", u=site.uid).all()
    assert found == [
        ("01", "Over contracted hours"), ("02", "Less than 11 hours rest"), ("02", "No break in a shift over six hours"),
        ("02", "Not qualified"), ("03", "Nothing assigned"), ("03", "Rostered while off"), ("10", "Leave to approve"),
    ]


def test_cover_lists_the_most_available_qualified_people_first(site):
    q = site.q
    q("INSERT INTO wms.labour_skills(code,name) VALUES(:r,'Pick')", r=site.ref)
    q("UPDATE wms.labour_activities SET required_skill_code=:r WHERE code='PICK'", r=site.ref)
    people = {name: site.person(name) for name in ("Free", "Packing", "Picking", "Late", "Home", "Holiday", "Expired")}
    for name, uid in people.items():
        q("INSERT INTO wms.user_labour_skills VALUES(:u,:r,3,:v)", u=uid, r=site.ref, v="2027-01-31" if name == "Expired" else None)
    site.shift("2027-02-01 08:00", "2027-02-01 16:00", None, people["Free"])
    site.shift("2027-02-01 08:00", "2027-02-01 16:00", "PACK", people["Packing"])
    site.shift("2027-02-01 08:00", "2027-02-01 16:00", "PICK", people["Picking"])
    # A break in the period does not make someone look available.
    site.assign("2027-02-01 11:00", "2027-02-01 11:30", "PAID_BREAK", None, people["Picking"])
    site.shift("2027-02-01 11:00", "2027-02-01 16:00", None, people["Late"])
    q("INSERT INTO wms.labour_absences(user_id,starts_at,ends_at,reason_code,status) VALUES(:u,'2027-02-01','2027-02-02','HOLIDAY','APPROVED')", u=people["Holiday"])
    rows = q("SELECT split_part(employee,' ',1),availability FROM wms.planning_cover('PICK','2027-02-01 10:00','2027-02-01 12:00') WHERE employee LIKE '%'||:r ORDER BY priority", r=site.ref[:6]).all()
    assert rows == [
        ("Free", "On shift, nothing assigned"), ("Packing", "On shift: Packing"), ("Late", "On shift for part of this time"),
        ("Home", "Not rostered"), ("Picking", "Already assigned"), ("Holiday", "Off"),
    ]


# Forecast ------------------------------------------------------------------


def test_forecast_does_not_shrink_with_distance_or_short_history(site):
    q = site.q
    typ = site.order_type()
    # Fourteen steady days of 10 orders at 09:00 and 11:00, plus cancelled ones that must not count.
    site.orders(140, typ, created="(current_date-1-(n-1)%14)+time '09:15'+(n%2)*interval '2 hours'")
    cancelled = site.orders(30, typ, created="(current_date-3)+time '09:15'")
    q("UPDATE wms.orders SET cancelled_at=now() WHERE id LIKE :b||'-%'", b=cancelled)
    q("SELECT wms.planning_save_forecast(:t,current_date+2,NULL,17)", t=typ)
    generate = "SELECT created,kept FROM wms.planning_generate(current_date+1,56,:u,:o)"
    q("UPDATE wms.order_types SET active=false WHERE code<>:t", t=typ)
    assert q(generate, u=0, o=False).one() == (55, 1)
    daily = "SELECT planning_date-current_date,sum(expected_orders) FROM wms.order_forecast WHERE order_type_code=:t GROUP BY 1 ORDER BY 1"
    assert [n for _, n in q(daily, t=typ)] == [10, 17] + [10] * 54
    assert q(generate, u=20, o=True).one() == (56, 0)
    assert {n for _, n in q(daily, t=typ)} == {12}
    hours = q("SELECT extract(hour FROM hour_start_at),sum(expected_orders) FROM wms.order_forecast WHERE order_type_code=:t AND expected_orders>0 GROUP BY 1 ORDER BY 1", t=typ).all()
    assert [int(hour) for hour, _ in hours] == [9, 11]


def test_order_types_with_no_recent_orders_are_reported_not_forecast_as_zero(site):
    q = site.q
    typ = site.order_type()
    site.orders(5, typ, created="current_date-100")
    q("UPDATE wms.order_types SET active=false WHERE code<>:t", t=typ)
    assert q("SELECT * FROM wms.planning_generate(current_date+1,7,0,false)").one() == (0, 0, typ)


@pytest.mark.parametrize(
    "arrival, cutoff, weekends, expected",
    [
        ("2027-02-05 15:59", "16:00", True, "2027-02-05 18:00"),
        ("2027-02-05 16:00", "16:00", True, "2027-02-06 18:00"),
        ("2027-02-05 16:00", "16:00", False, "2027-02-08 18:00"),
        ("2027-02-06 09:00", "16:00", False, "2027-02-08 18:00"),
        ("2027-02-05 17:30", None, True, "2027-02-05 18:00"),
        ("2027-02-05 18:00", None, True, "2027-02-06 18:00"),
    ],
)
def test_normal_collection_for_an_arrival(planning, arrival, cutoff, weekends, expected):  # noqa: F811
    q, _ = planning
    assert q(
        "SELECT to_char(wms.planning_dispatch(CAST(:a AS timestamptz),:c,'18:00',:w),'YYYY-MM-DD HH24:MI')", a=arrival, c=cutoff, w=weekends
    ).scalar_one() == expected


# Dispatch and staffing -----------------------------------------------------


def at(site, hours):
    """A whole hour this many hours after the current one starts."""
    return (site.now + timedelta(hours=hours)).replace(minute=0, second=0, microsecond=0)


def collections(site, days=3):
    rows = site.q("SELECT * FROM wms.planning_deadlines(current_date+:d)", d=days).all()
    return {row.dispatch_by or row.timing: row for row in rows}


def test_expected_orders_count_towards_their_collection(site):
    q = site.q
    # Everyone dispatches a day from now, so arrivals in the next hours all catch it.
    due = at(site, 24)
    typ = site.order_type(dispatch=due.astimezone().time())
    site.orders(10, typ, ship_by=f"timestamptz '{due.isoformat()}'")
    first = at(site, 1)
    q("INSERT INTO wms.order_forecast SELECT :t,CAST(:h AS timestamptz)::date,:h,30", t=typ, h=first)
    row = collections(site)[due]
    assert (row.orders, row.expected_orders, row.pick_minutes, row.pack_minutes) == (10, 30, 40, 40)
    assert (row.pick_minutes_late, row.pack_minutes_late, row.extra_pickers, row.extra_packers) == (40, 40, 1, 1)
    # An hour of picking before the forecast has arrived covers only the 10 known orders.
    site.shift(first, first + timedelta(hours=1), "PICK")
    assert collections(site)[due].pick_minutes_late == 30
    site.shift(first + timedelta(hours=1), first + timedelta(hours=2), "PICK")
    row = collections(site)[due]
    assert (row.pick_minutes_late, row.pack_minutes_late) == (0, 40)
    other = site.person("Packer")
    site.shift(first + timedelta(hours=2), first + timedelta(hours=3), "PACK", other)
    assert (collections(site)[due].pack_minutes_late, collections(site)[due].extra_packers) == (0, 0)
    # A person who has left gives no cover.
    q('UPDATE public."user" SET active=false WHERE id=:u', u=other)
    assert collections(site)[due].pack_minutes_late == 40


def test_old_orders_do_not_take_todays_people_but_recent_overdue_work_does(site):
    typ = site.order_type()
    due = at(site, 5)
    site.orders(30, typ, ship_by=f"timestamptz '{due.isoformat()}'")
    site.orders(50, typ, ship_by="now()-interval '30 days'")
    site.orders(3, typ)
    site.shift(at(site, 1), at(site, 2), "PICK")
    site.shift(at(site, 1), at(site, 2), "PACK", site.person("Packer"))
    rows = collections(site)
    # Packing starts as picking finishes, so both finish inside the hour.
    assert rows[due].pick_minutes_late == 0
    assert (rows["OLD"].orders, rows["OLD"].pick_minutes_late, rows["NO_DATE"].orders) == (50, None, 3)
    site.orders(45, typ, ship_by="now()-interval '1 day'")
    rows = collections(site)
    assert (rows["OVERDUE"].orders, rows["OVERDUE"].pick_minutes_late) == (45, 45)
    assert rows[due].pick_minutes_late == 15


def test_lines_waiting_for_stock_are_shown_and_not_planned(site):
    typ = site.order_type()
    due = at(site, 5)
    base = site.orders(4, typ, ship_by=f"timestamptz '{due.isoformat()}'")
    site.q(
        """INSERT INTO wms.allocation_queue(orderline_id,status,product_id,requested_quantity,owner_id)
           SELECT id,'FAILED',product_id,4,owner_id FROM wms.orderlines WHERE id=:b||'-1'""",
        b=base,
    )
    row = collections(site)[due]
    assert (row.orders, row.waiting_orders, row.pick_minutes, row.pack_minutes) == (4, 1, 3, 3)


def test_date_only_promises_use_the_normal_collection_time(site):
    typ = site.order_type(dispatch="18:00")
    site.orders(2, typ, ship_by="(current_date+2)::timestamptz")
    rows = site.q("SELECT to_char(dispatch_by,'HH24:MI'),dispatch_by::date-current_date,orders FROM wms.planning_deadlines(current_date+3)").all()
    assert rows == [("18:00", 2, 2)]


def test_staffing_adds_open_and_expected_work_and_turns_it_into_people(site):
    q = site.q
    typ = site.order_type(cutoff="16:00", dispatch="18:00", pick=3)
    site.orders(100, typ, ship_by="(current_date+2)+time '18:00'")
    q("INSERT INTO wms.order_forecast SELECT :t,current_date+2,(current_date+2)+time '09:00',300", t=typ)
    q("INSERT INTO wms.order_forecast SELECT :t,current_date+2,(current_date+2)+time '17:00',60", t=typ)
    start = q("SELECT (current_date+2)+time '08:00'").scalar_one()
    site.shift(start, start + timedelta(hours=8), "PICK")
    q("INSERT INTO wms.labour_skill_levels VALUES(99,'Half speed',0.5)")
    rows = {(r.day, r.activity_code): r for r in q("SELECT s.*,s.day-current_date AS d FROM wms.planning_staffing(current_date+2,2,7) s").all()}
    today = q("SELECT current_date+2").scalar_one()
    pick = rows[today, "PICK"]
    # Known: 100 orders of one line each. Expected: 300 orders of three lines.
    assert (pick.open_hours, pick.forecast_hours, pick.needed_hours) == (Decimal("1.7"), 15, Decimal("16.7"))
    assert (pick.assigned_hours, pick.assigned_people, pick.short_hours) == (8, 1, Decimal("8.7"))
    assert (pick.people_needed, pick.people_short) == (3, 2)
    # Orders after the cut-off belong to the next day's collection.
    assert rows[today + timedelta(days=1), "PICK"].forecast_hours == 3


# Time and productivity -----------------------------------------------------


def clock(site, action, activity=None, at="NULL", user=None):
    return site.q(f"SELECT wms.planning_clock(:u,:a,:x,{at})", u=user or site.uid, a=activity, x=action).scalar_one()


def worked(site):
    return {
        row.activity_code: row
        for row in site.q("SELECT * FROM wms.planning_productivity(current_date-1,current_date) WHERE user_id=:u", u=site.uid)
    }


def test_switching_activity_late_entries_and_removal(site):
    q = site.q
    assert clock(site, "START", "PICK", "now()-interval '5 hours'") == f"{site.name} started Picking"
    clock(site, "START", "PACK", "now()-interval '3 hours'")
    refused(q, "already on Packing", "SELECT wms.planning_clock(:u,'PACK','START')", u=site.uid)
    refused(q, "already has time recorded up to", "SELECT wms.planning_clock(:u,'PICK','START',now()-interval '4 hours')", u=site.uid)
    refused(q, "cannot be in the future", "SELECT wms.planning_clock(:u,NULL,'STOP',now()+interval '1 hour')", u=site.uid)
    clock(site, "STOP", None, "now()-interval '2 hours'")
    refused(q, "has no activity to stop", "SELECT wms.planning_clock(:u,NULL,'STOP')", u=site.uid)
    rows = worked(site)
    assert (rows["PICK"].worked_minutes, rows["PACK"].worked_minutes) == (120, 60)
    ref = q("SELECT session_ref FROM wms.planning_sessions WHERE user_id=:u AND activity_code='PACK'", u=site.uid).scalar_one()
    q("SELECT wms.planning_void_session(:r)", r=ref)
    assert "PACK" not in worked(site)
    refused(q, "already been removed", "SELECT wms.planning_void_session(:r)", r=ref)
    clock(site, "START", "PACK", "now()-interval '2 hours 30 minutes'")


def test_a_missed_period_can_be_added_around_existing_time(site):
    q = site.q
    add = "SELECT wms.planning_add_time(:u,:a,now()-CAST(:lo AS interval),now()-CAST(:hi AS interval),:u)"
    clock(site, "START", "PACK", "now()-interval '3 hours'")
    assert q(add, u=site.uid, a="PICK", lo="6 hours", hi="4 hours").scalar_one() == f"Picking added for {site.name}"
    refused(q, "already has Packing recorded from", add, u=site.uid, a="PICK", lo="4 hours", hi="2 hours")
    refused(q, "end must be after", add, u=site.uid, a="PICK", lo="6 hours", hi="7 hours")
    assert (worked(site)["PICK"].worked_minutes, worked(site)["PACK"].worked_minutes) == (120, 180)
    # The running activity still earns the credit.
    assert q("SELECT wms.planning_performed_activity(:u,'PACK')", u=site.uid).scalar_one() == "PACK"
    clock(site, "STOP")


def test_a_shift_with_the_wrong_end_date_is_refused(site):
    refused(site.q, "labour_shifts_length", "INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,'2027-02-01 08:00','2027-02-02 16:00','PLANNED')", u=site.uid)


def test_breaks_and_forgotten_stops_do_not_count_as_work(site):
    q = site.q
    start = site.now - timedelta(hours=9)
    site.shift(start, start + timedelta(hours=8))
    site.assign(start + timedelta(hours=4), start + timedelta(hours=4, minutes=30), "UNPAID_BREAK")
    clock(site, "START", "PICK", "now()-interval '9 hours'")
    # Never stopped: counted to the end of the shift, less the break.
    assert q("SELECT round(sum(worked_minutes)) FROM wms.planning_productivity(current_date-1,current_date) WHERE user_id=:u", u=site.uid).scalar_one() == 450


def test_starting_work_the_next_day_does_not_count_the_night(site):
    start = site.now - timedelta(hours=32)
    site.shift(start, start + timedelta(hours=8))
    clock(site, "START", "PICK", "now()-interval '32 hours'")
    clock(site, "START", "PACK")
    counted = "SELECT extract(epoch FROM counted_to-started_at)/3600 FROM wms.planning_sessions WHERE user_id=:u AND activity_code=:a"
    assert site.q(counted, u=site.uid, a="PICK").scalar_one() == 8


def test_overtime_with_a_real_stop_counts_in_full(site):
    start = site.now - timedelta(hours=11)
    site.shift(start, start + timedelta(hours=8))
    clock(site, "START", "PICK", "now()-interval '11 hours'")
    clock(site, "STOP")
    assert site.q("SELECT extract(epoch FROM counted_to-started_at)/3600 FROM wms.planning_sessions WHERE user_id=:u", u=site.uid).scalar_one() == 11


def test_a_forgotten_stop_does_not_block_the_next_day(site):
    # Same activity two days running: yesterday closes at its shift end and today starts.
    start = site.now - timedelta(hours=26)
    site.shift(start, start + timedelta(hours=8))
    clock(site, "START", "PACK", "now()-interval '26 hours'")
    assert site.q("SELECT running FROM wms.planning_sessions WHERE user_id=:u", u=site.uid).scalar_one() is False
    assert site.q("SELECT wms.planning_performed_activity(:u,'PICK')", u=site.uid).scalar_one() == "PICK"
    clock(site, "START", "PACK")
    rows = site.q("SELECT extract(epoch FROM counted_to-started_at)/3600 hours,running FROM wms.planning_sessions WHERE user_id=:u ORDER BY started_at", u=site.uid).all()
    assert [(float(r.hours), r.running) for r in rows] == [(8, False), (0, True)]
    refused(site.q, "is already on Packing", "SELECT wms.planning_clock(:u,'PACK','START')", u=site.uid)


def test_a_late_stop_closes_forgotten_time_at_the_shift_end(site):
    start = site.now - timedelta(hours=13)
    site.shift(start, start + timedelta(hours=8))
    clock(site, "START", "PICK", "now()-interval '13 hours'")
    assert " at " in clock(site, "STOP")
    assert site.q("SELECT extract(epoch FROM counted_to-started_at)/3600 FROM wms.planning_sessions WHERE user_id=:u", u=site.uid).scalar_one() == 8


def test_a_stop_fits_round_time_added_after_it(site):
    start = site.now - timedelta(hours=11)
    site.shift(start, start + timedelta(hours=8))
    clock(site, "START", "PICK", "now()-interval '11 hours'")
    site.q("SELECT wms.planning_add_time(:u,'PACK',now()-interval '3 hours',now()-interval '1 hour')", u=site.uid)
    refused(site.q, "has other time recorded from", "SELECT wms.planning_clock(:u,NULL,'STOP',now()-interval '2 hours')", u=site.uid)
    clock(site, "STOP", None, "now()-interval '3 hours'")
    assert {k: float(v.worked_minutes) for k, v in worked(site).items()} == {"PICK": 480, "PACK": 120}


def test_changing_a_finished_shift_leaves_a_trace(site):
    start = site.now - timedelta(hours=30)
    site.shift(start, start + timedelta(hours=8))
    log = "SELECT source_id FROM wms.user_activity_log WHERE user_id=:u AND event_type='ROTA_CHANGED'"
    before = site.q(log, u=site.uid).all()
    site.q("UPDATE wms.labour_shifts SET status='CANCELLED' WHERE user_id=:u", u=site.uid)
    assert [r.source_id.endswith("cancelled") for r in site.q(log, u=site.uid).all()[len(before):]] == [True]
    future = site.now + timedelta(days=5)
    site.shift(future, future + timedelta(hours=8))
    site.q("UPDATE wms.labour_shifts SET ends_at=ends_at-interval '1 hour' WHERE user_id=:u AND starts_at>now()", u=site.uid)
    assert len(site.q(log, u=site.uid).all()) == len(before) + 1


@pytest.mark.parametrize("task_type", ["PICK", "MULTI_PICK"])
def test_a_shared_pick_credits_each_picker_for_their_share(site, task_type):
    q = site.q
    base = site.orders(1, site.order_type())
    other = site.person("Ben")
    header = q("INSERT INTO wms.task_header(task_type,status) VALUES(:t,'PLANNED') RETURNING id", t=task_type).scalar_one()
    detail = q("INSERT INTO wms.task_detail(task_header_id,orderline_id,planned_quantity) VALUES(:h,:l,4) RETURNING id", h=header, l=base + "-1").scalar_one()
    for user, quantity in ((site.uid, 1), (site.uid, 1), (other, 4)):
        q("SELECT set_config('wms.audit_actor',:a,true)", a=json.dumps({"user_id": user}))
        q("UPDATE wms.task_detail SET actual_quantity=:n WHERE id=:d", n=quantity, d=detail)
    assert dict(q("SELECT user_id,sum(quantity_delta) FROM wms.user_activity_log WHERE event_type='LINE_PICKED' AND source_id LIKE :l||'%' GROUP BY 1", l=base).all()) == {
        site.uid: Decimal("0.25"), other: Decimal("0.75"),
    }


def test_orders_skip_a_day_the_site_is_closed(site):
    q = site.q
    leaves = "SELECT to_char(wms.planning_dispatch(CAST(:at AS timestamptz),CAST(:cut AS time),'18:00',true),'DD Mon HH24:MI')"
    typ = site.order_type()
    assert q(leaves, at="2027-02-01 17:00", cut="16:00").scalar_one() == "02 Feb 18:00"
    q("DELETE FROM wms.order_forecast WHERE planning_date='2027-02-02'")
    q("INSERT INTO wms.order_forecast VALUES(:t,'2027-02-02',NULL,0)", t=typ)
    assert q(leaves, at="2027-02-01 17:00", cut="16:00").scalar_one() == "03 Feb 18:00"
    # An evening cut-off for a collection earlier in the day means the next day's.
    assert q(leaves, at="2027-02-03 17:00", cut="22:00").scalar_one() == "04 Feb 18:00"


def test_overlapping_breaks_in_a_pattern_are_refused(site):
    refused(
        site.q, "breaks overlap",
        "INSERT INTO wms.labour_shift_patterns VALUES(:c,'Night','22:00','06:00','PICK','02:00',30,'02:15',15,true)", c=site.ref,
    )


def test_cancel_shifts_undoes_a_build_for_the_people_and_days_chosen(site):
    q = site.q
    a, b = site.person("Cancel A"), site.person("Cancel B")
    for who in (a, b):
        for day in ("2027-02-01", "2027-02-02"):
            q("INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(:u,CAST(:d AS date)+time '06:00',CAST(:d AS date)+time '14:00','PLANNED')", u=who, d=day)
    left = "SELECT count(*) FROM wms.labour_shifts WHERE user_id=ANY(:ids) AND status<>'CANCELLED'"
    assert q("SELECT wms.planning_cancel_shifts(:u,NULL,'2027-02-01','2027-02-01')", u=a).scalar_one() == 1
    assert q(left, ids=[a, b]).scalar_one() == 3
    refused(q, "on or after the first day", "SELECT wms.planning_cancel_shifts(:u,NULL,'2027-02-02','2027-02-01')", u=a)


def test_typed_times_are_read_or_refused(site):
    q = site.q
    for typed, read in (("08:30", "08:30"), ("0930", "09:30"), ("", "16:00")):
        assert q("SELECT to_char(wms.planning_time_of(:t,'16:00'),'HH24:MI')", t=typed).scalar_one() == read
    refused(q, "is not a time", "SELECT wms.planning_time_of('soon','16:00')")


def test_recurring_pattern_joins_mid_cycle_and_preserves_absence_and_manual_edits(site):
    from tests.web.page_system.test_planning_postgres import PAGES

    q, uid, code = site.q, site.uid, site.ref
    q("""INSERT INTO wms.labour_shift_patterns(code,name,start_time,end_time,activity_code,
          unpaid_break_start,unpaid_break_minutes,cycle_days,anchor_date,working_days)
          VALUES(:code,'Mids Team A','14:00','22:00','PICK','17:00',30,8,'2027-02-01',ARRAY[1,2,3,4])""", code=code)
    assign = """INSERT INTO wms.user_shift_patterns(user_id,pattern_code,effective_from,effective_until)
                VALUES(:u,:code,'2027-02-03','2027-02-10')"""
    q(assign, u=uid, code=code)
    refused(q, "planning_one_rotation_per_employee", assign, u=uid, code=code)
    absence = q("""INSERT INTO wms.labour_absences(user_id,reason_code,status,starts_at,ends_at)
                   VALUES(:u,'HOLIDAY','APPROVED','2027-02-03','2027-02-05') RETURNING id""", u=uid).scalar_one()
    report = json.loads((PAGES / "planning_absences.json").read_text())["elements"]["table"]["sql"]

    def hours():
        return q(f"SELECT scheduled_hours,projected_hours FROM ({report}) report WHERE id=:absence",
                 day='2027-02-01', team='', absence=absence).one()

    assert hours() == (0, 16)
    q("""INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status)
         VALUES(:u,'2027-02-09 12:00','2027-02-09 16:00','CONFIRMED')""", u=uid)
    generate = "SELECT wms.planning_generate_shifts('2027-02-01','2027-02-12',:u,NULL)"
    assert "Added: 3. Previously generated: 0. Conflicts: 1." in q(generate, u=uid).scalar_one()
    assert hours() == (16, 0)
    assert q("SELECT count(*) FROM wms.planning_available('2027-02-03') WHERE user_id=:u", u=uid).scalar_one() == 0
    q("UPDATE wms.labour_absences SET status='CANCELLED' WHERE id=:id", id=absence)
    assert q("""SELECT sum(available_minutes) FROM wms.planning_available('2027-02-03')
                WHERE user_id=:u AND activity_code='PICK'""", u=uid).scalar_one() == 450
    q("UPDATE wms.labour_shifts SET status='CANCELLED' WHERE user_id=:u AND pattern_work_date='2027-02-03'", u=uid)
    q("""UPDATE wms.labour_shifts SET starts_at=starts_at+interval '1 day',ends_at=ends_at+interval '1 day'
         WHERE user_id=:u AND pattern_work_date='2027-02-10'""", u=uid)
    assert "Added: 0. Previously generated: 3. Conflicts: 1." in q(generate, u=uid).scalar_one()


def test_rotation_uses_local_overnight_times_across_clock_change(site):
    q, uid, code = site.q, site.uid, site.ref
    q("""INSERT INTO wms.labour_shift_patterns(code,name,start_time,end_time,cycle_days,anchor_date,working_days)
         VALUES(:c,'Nights','22:00','06:00',8,'2027-03-27',ARRAY[1,2,3,4])""", c=code)
    q("INSERT INTO wms.user_shift_patterns(user_id,pattern_code,effective_from) VALUES(:u,:c,'2027-03-01')", u=uid,c=code)
    q("SELECT wms.planning_generate_shifts('2027-03-27','2027-03-27',:u,NULL)", u=uid)
    assert q("""SELECT starts_at::time::text,ends_at::time::text,extract(epoch FROM ends_at-starts_at)/3600
                FROM wms.labour_shifts WHERE user_id=:u""", u=uid).one() == ('22:00:00','06:00:00',7)


def page(name):
    from tests.web.page_system.test_planning_postgres import PAGES

    return json.loads((PAGES / f"{name}.json").read_text())


def button(name, key="save"):
    return next(f["action"]["sql"] for f in page(name)["form_structure"] if f["type"] == "button" and f["name"] == key)


def test_removed_shifts_can_be_generated_again_but_one_cancelled_alone_stays_off(site):
    q, uid, code = site.q, site.uid, site.ref
    q("""INSERT INTO wms.labour_shift_patterns(code,name,start_time,end_time,cycle_days,anchor_date,working_days)
         VALUES(:c,'Days','06:00','14:00',7,'2027-02-01',ARRAY[1,2,3,4,5])""", c=code)
    q("INSERT INTO wms.user_shift_patterns(user_id,pattern_code,effective_from) VALUES(:u,:c,'2027-02-01')", u=uid, c=code)
    generate = "SELECT wms.planning_generate_shifts('2027-02-01','2027-02-07',:u,NULL)"
    assert "Added: 5." in q(generate, u=uid).scalar_one()
    q("UPDATE wms.labour_shifts SET status='CANCELLED' WHERE user_id=:u AND pattern_work_date='2027-02-02'", u=uid)
    assert q("SELECT wms.planning_cancel_shifts(:u,NULL,'2027-02-01','2027-02-07')", u=uid).scalar_one() == 4
    assert "Added: 4. Previously generated: 1." in q(generate, u=uid).scalar_one()


def test_a_shift_form_opened_before_the_work_changed_is_refused(site):
    q = site.q
    sid = site.shift("2027-02-01 06:00", "2027-02-01 14:00", "PICK")
    load, save = page("planning_shifts_edit")["load_sql"], button("planning_shifts_edit")

    def submit(form, activity):
        for statement in save.split(";\n"):
            q(statement, **{**form, "p_id": sid, "activity_code": activity})

    form = dict(q(load, p_id=sid).mappings().one())
    site.assign("2027-02-01 06:00", "2027-02-01 10:00", "ACTIVITY", "PACK")
    refused(q, "changed the work on this shift", save.split(";\n")[0], **{**form, "p_id": sid})
    submit(dict(q(load, p_id=sid).mappings().one()), "PICK")
    assert site.blocks(sid) == [("06:00", "14:00", "PICK")]


def test_working_hours_count_in_the_week_the_shift_starts(site):
    q = site.q
    sid = site.shift("2027-02-07 22:00", "2027-02-08 06:00", "PICK")
    site.assign("2027-02-08 02:00", "2027-02-08 02:30", "UNPAID_BREAK")
    sql = page("planning_week")["elements"]["table"]["sql"]

    def hours(day):
        row = q(f"SELECT rostered_hours,paid_scheduled_hours,productive_hours FROM ({sql}) w WHERE id=:u", day=day, team="", u=site.uid)
        return tuple(float(value) for value in row.one())

    assert sid and hours("2027-02-01") == (8, 7.5, 7.5)
    assert hours("2027-02-08") == (0, 0, 0)
    q("""INSERT INTO wms.labour_absences(user_id,reason_code,status,starts_at,ends_at)
         VALUES(:u,'HOLIDAY','APPROVED','2027-02-08 02:00','2027-02-08 08:00')""", u=site.uid)
    assert hours("2027-02-01") == (8, 7.5, 4)


def test_rota_checks_open_the_shift_with_the_problem(site):
    q = site.q
    site.shift("2027-02-01 06:00", "2027-02-01 10:00", "PICK")
    late = site.shift("2027-02-01 15:00", "2027-02-01 19:00", "PICK")
    q("""INSERT INTO wms.labour_absences(user_id,reason_code,status,starts_at,ends_at)
         VALUES(:u,'HOLIDAY','APPROVED','2027-02-01 14:00','2027-02-01 20:00')""", u=site.uid)
    sql = page("planning_rota_checks")["elements"]["table"]["sql"]
    found = q(sql, day="2027-02-01", days="1").mappings().all()
    fixes = {row["issue"]: row["fix_id"] for row in found if row["employee"] == site.name}
    assert fixes["Rostered while off"] == late
    assert fixes["Less than 11 hours rest"] == late


def test_assigning_work_starts_from_the_day_shown(site):
    q = site.q
    site.shift("2027-02-01 06:00", "2027-02-01 14:00")
    load = page("planning_blocks_new")["load_sql"]
    blank = {"employee": "", "start": "", "end": "", "activity": "", "day": "2027-02-01"}
    assert tuple(q(load, **blank).one())[1:3] == ("2027-02-01T06:00", "2027-02-01T14:00")
    assert tuple(q(load, **{**blank, "day": "2027-02-02"}).one())[1:3] == (None, None)
    chosen = q(load, **{**blank, "employee": str(site.uid), "start": "2027-02-01T08:00", "end": "2027-02-01T09:00"}).one()
    assert tuple(chosen)[1:3] == ("2027-02-01T08:00", "2027-02-01T09:00")


def test_extra_people_say_when_they_cover_earlier_late_work(site):
    typ = site.order_type(pick=600, pack=0)
    site.orders(1, typ, ship_by="now()+interval '10 hours'")
    site.orders(1, typ, ship_by="now()+interval '12 hours'")
    table = page("planning_deadlines")["elements"]["table"]["sql"]
    late = [row["extra_people"] for row in site.q(table, day=(site.now + timedelta(days=1)).date()).mappings() if row["status"] == "LATE"]
    assert len(late) == 2 and "earlier late work" not in late[0]
    assert late[1].endswith("including earlier late work") or late[1].startswith("Too late")


def test_a_pattern_can_be_given_to_several_people_at_once(site):
    q, code = site.q, site.ref
    people = [site.uid, site.person("Bea")]
    q("""INSERT INTO wms.labour_shift_patterns(code,name,start_time,end_time,cycle_days,anchor_date,working_days)
         VALUES(:c,'Days','06:00','14:00',7,'2027-02-01',ARRAY[1,2,3,4,5])""", c=code)
    form = dict(employees=people, pattern_code=code, effective_from="2027-02-01", effective_until="")
    assert q(button("planning_rotation_new"), **form).scalar_one().startswith("Saved for 2 people")
    refused(q, "planning_one_rotation_per_employee", button("planning_rotation_new"), **form)
