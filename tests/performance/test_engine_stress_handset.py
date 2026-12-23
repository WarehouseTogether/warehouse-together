import random
import threading
from types import SimpleNamespace

from tests.performance.engine_stress_handset import (
    SELECT_MENU,
    ContainerPickingSession,
    HandsetOperator,
    HandsetStats,
    TotePool,
    product_from_description,
)
from tests.performance.engine_stress_shorts import ShortLedger
from tests.performance.engine_stress_test import PhysicalModel


def make_session(*, available=2, mis_scan_rate=0.0, physical=None):
    run = SimpleNamespace(
        prefix="EST-1", rng=random.Random(1), model=PhysicalModel(), _state_lock=threading.Lock(),
        shorted={}, staging_locations=set(), shorts=ShortLedger(),
        args=SimpleNamespace(totes_per_trolley=4, mis_scan_rate=mis_scan_rate, false_short_rate=0.0, damaged_share=0.0),
    )
    run.shorted = __import__("collections").Counter()
    counter = iter(range(1, 100))
    run.next_id = lambda kind: f"EST-1-{kind}{next(counter):05d}"
    pool = TotePool()
    pool.reset(available)
    operator = HandsetOperator(1, "hs1@example.test", 9, "token", "EST-1-TRL01", "EST-1-TRL01")
    session = ContainerPickingSession(run, operator, pool, HandsetStats(), [])
    session._physical_quantity = lambda location, product, lp, planned: planned if physical is None else physical
    return session, pool


def ask(session, title, kind="input", options=None):
    return session.answer({"title": title, "type": kind, "options": options or ["back"], "request_id": "r"})


def test_a_whole_trolley_session_is_answered_from_the_prompts():
    session, pool = make_session(available=2)
    assert ask(session, "Scan a trolley to start") == ("EST-1-TRL01", False)
    assert ask(session, "Scan Totes For Trolley EST-1-TRL01\n0 Tasks Assigned So Far") == ("EST-1-TOTE00001", False)
    assert ask(session, "Scan Totes For Trolley EST-1-TRL01\n1 Tasks Assigned So Far") == ("EST-1-TOTE00002", False)
    # The pool is empty: never scan a tote that would claim somebody else's work.
    assert ask(session, "Scan Totes For Trolley EST-1-TRL01\n2 Tasks Assigned So Far")[0] == "Complete (No More Totes)"
    assert pool.available == 0
    assert ask(session, "Scan Trolley Success - Starting Picking", kind="alert") == ("OK", True)
    assert ask(session, "Scan Location - EST-1-PP001") == ("EST-1-PP001", False)
    assert ask(session, "Scan LP picked\nAllocated LP EST-1-LP00012") == ("EST-1-LP00012", False)
    assert ask(session, "Scan Item Barcode\nDescription: Stress product EST-1-SKU0003") == ("EST-1-SKU0003", False)
    assert ask(session, "Pick 4 units of\nStress product EST-1-SKU0003\ninto EST-1-TOTE00001\n\nConfirm quantity:") == (
        "4", False)
    assert ask(session, "Place in tote EST-1-TOTE00001 and scan.") == ("EST-1-TOTE00001", False)
    assert ask(session, "Drop EST-1-TOTE00001 at staging\nScan EST-1-STAGE") == ("EST-1-STAGE", False)
    assert session.traces[0].licence_plate == "EST-1-LP00012" and session.traces[0].picked == 4
    assert session.run.staging_locations == {"EST-1-STAGE"}
    assert ask(session, SELECT_MENU, kind="buttons") is None


def test_missing_stock_becomes_a_handset_short_pick():
    session, _ = make_session(physical=1)
    ask(session, "Scan Location - EST-1-P0001")
    ask(session, "Scan Item Barcode\nDescription: Stress product EST-1-SKU0001")
    assert ask(session, "Pick 3 units of\nStress product EST-1-SKU0001\ninto EST-1-TOTE00001\n\nConfirm quantity:")[0] == "1"
    assert ask(session, "Please select reason for short pick", kind="buttons") == ("Not Enough", True)
    assert ask(session, "Short quantity reallocated in the eligible pick locations from EST-1-P0009.",
               kind="alert") == ("OK", True)
    assert session.run.shorts.handset == {"not_enough": 1, "reallocated_alerts": 1}
    ask(session, "Place in tote EST-1-TOTE00001 and scan.")
    ask(session, "Scan Location - EST-1-P0002")  # the next pick settles the short one
    assert session.stats.short_units == 2
    assert session.run.shorted["EST-1-SKU0001"] == 2


def test_wrong_scans_must_be_rejected_by_the_process():
    session, _ = make_session(mis_scan_rate=1.0)
    assert ask(session, "Scan Location - EST-1-P0001")[0] == "EST-1-NOWHERE"
    assert ask(session, "Wrong Location Scanned!", kind="alert") == ("OK", True)
    assert session.stats.mis_scans == session.stats.mis_scans_rejected == 1


def test_products_are_read_from_the_run_description():
    assert product_from_description(SimpleNamespace(prefix="EST-1"), "Stress product EST-1-SKU0009") == "EST-1-SKU0009"
    assert product_from_description(SimpleNamespace(prefix="EST-1"), "Blue widget") is None


def test_tote_pool_never_over_grants():
    pool = TotePool()
    pool.reset(3)
    assert [pool.take(2), pool.take(2), pool.take(1)] == [2, 1, 0]
