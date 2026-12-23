"""Allocator batches, retries and lock order against real PostgreSQL."""
import os
from datetime import timedelta

import pytest
from sqlalchemy import func, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as OrmSession

from Web import models as m
import importlib
allocator_module = importlib.import_module("Web.engine.allocation.allocate_orders")
from Web.engine.allocation.allocate_orders import allocate_orders
from Web.engine.allocation.requests import execute_queue, requeue_orderline_shortage
from tests.web.engine.tasks.test_task_execution_postgres import task_db  # noqa: F401


pytestmark = pytest.mark.skipif(
    os.environ.get("TASK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schema"
)


@pytest.fixture
def queue_db(task_db, monkeypatch):  # noqa: F811
    from Web.engine import lifecycle

    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", lambda *_: None)
    task_db.get(m.LocationTypes, "BIN").pick_from = True
    task_db.add(m.Products(id="NOSTOCK", client_id="CLIENT"))
    task_db.commit()
    return task_db


def add_line(session, line_id, *, order_id="ORDER", product_id="SKU", quantity=3):
    if session.get(m.Orders, order_id) is None:
        session.add(m.Orders(id=order_id, client_id="CLIENT", status="OPEN"))
        session.flush()
    session.add(m.Orderlines(id=line_id, order_id=order_id, product_id=product_id, owner_id="OWNER",
                             ordered_quantity=quantity, fulfilment_quantity=quantity))
    session.flush()


def queue(session, line_id, *, product_id="SKU", quantity=3, status=m.QueueStatus.UNPROCESSED, attempts=0, last_attempt=None):
    row = m.AllocationQueue(orderline_id=line_id, product_id=product_id, owner_id="OWNER", requested_quantity=quantity,
                            allocation_type="PICK", status=status, attempt_count=attempts, last_attempt_at=last_attempt)
    session.add(row)
    session.flush()
    return row


def reserved(session, line_id):
    return session.query(func.coalesce(func.sum(m.Allocations.quantity), 0)).filter(
        m.Allocations.orderline_id == line_id, m.Allocations.status.in_(["ALLOCATED", "COMMITTED"]),
    ).scalar()


# Ticket 1 ------------------------------------------------------------------

def test_failed_status_refresh_keeps_the_allocations(queue_db, monkeypatch):
    from Web.engine import lifecycle

    def broken_refresh(_ids):
        queue_db.execute(text("SELECT 1 / 0"))  # a database error, as a broken refresh would raise

    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", broken_refresh)
    add_line(queue_db, "L1")
    row = queue(queue_db, "L1")
    queue_db.commit()
    report = allocate_orders()
    assert (report["succeeded_count"], report["errors_encountered"]) == (1, 0)
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.COMPLETED
    assert reserved(queue_db, "L1") == 3


def test_a_failed_commit_counts_nothing_as_succeeded(queue_db, monkeypatch):
    add_line(queue_db, "L1")
    row = queue(queue_db, "L1")
    queue_db.commit()

    def failing_commit():
        raise OperationalError("COMMIT", {}, Exception("connection lost"))

    monkeypatch.setattr(queue_db, "commit", failing_commit)
    report = allocate_orders()
    monkeypatch.undo()
    assert (report["succeeded_count"], report["errors_encountered"]) == (0, 1)
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.UNPROCESSED
    assert reserved(queue_db, "L1") == 0


# Ticket 2 ------------------------------------------------------------------

def test_requeue_does_not_wait_for_a_row_the_allocator_holds(queue_db):
    add_line(queue_db, "L1", quantity=10)
    row = queue(queue_db, "L1", quantity=1)
    allocation = m.Allocations(inventory_id=100, orderline_id="L1", quantity=7, status="ALLOCATED", allocation_type="PICK",
                               allocation_queue_id=row.id)
    queue_db.add(allocation)
    queue_db.commit()
    with OrmSession(queue_db.get_bind()) as worker:
        # The allocator locks its batch of queue rows before any order line.
        worker.query(m.AllocationQueue).filter_by(id=row.id).with_for_update().one()
        queue_db.execute(text("SET LOCAL lock_timeout = '2s'"))  # waiting would fail, not hang
        requeue_orderline_shortage(queue_db, orderline_id="L1", product_id="SKU")
        queue_db.commit()
        worker.rollback()
    # The held row was left alone; the allocator works out the full shortage.
    assert queue_db.query(m.AllocationQueue).count() == 1
    allocate_orders(orderline_ids=["L1"])
    queue_db.expire_all()
    assert reserved(queue_db, "L1") == 10


# Tickets 3 and 4 -----------------------------------------------------------

def test_new_demand_is_allocated_ahead_of_a_failed_backlog(queue_db):
    long_ago = m.utc_now() - timedelta(days=1)
    for index in range(3):
        add_line(queue_db, f"F{index}", product_id="NOSTOCK")
        queue(queue_db, f"F{index}", product_id="NOSTOCK", status=m.QueueStatus.FAILED, attempts=1, last_attempt=long_ago)
    add_line(queue_db, "NEW")
    queue(queue_db, "NEW")
    queue_db.commit()
    # One run has room for one row: it goes to the new line, not the backlog.
    execute_queue(batch_size=1, max_batches=1, retry_failed=True)
    queue_db.expire_all()
    assert reserved(queue_db, "NEW") == 3


def test_a_failed_row_is_never_retried_on_a_timer(queue_db):
    add_line(queue_db, "F1", product_id="NOSTOCK")
    row = queue(queue_db, "F1", product_id="NOSTOCK", status=m.QueueStatus.FAILED, attempts=1,
                last_attempt=m.utc_now() - timedelta(days=1))
    queue_db.commit()
    # Even long after its attempt, and with the old retry flag, the processor
    # leaves it: FAILED rows wait for a change that could let them succeed.
    result = execute_queue(retry_failed=True)
    queue_db.expire_all()
    current = queue_db.get(m.AllocationQueue, row.id)
    assert (current.status, current.attempt_count) == (m.QueueStatus.FAILED, 1)
    assert result["summary_report"]["retried_count"] == 0


def test_every_attempt_is_recorded(queue_db):
    add_line(queue_db, "F1", product_id="NOSTOCK")
    row = queue(queue_db, "F1", product_id="NOSTOCK")
    queue_db.commit()
    allocate_orders()
    queue_db.expire_all()
    current = queue_db.get(m.AllocationQueue, row.id)
    assert (current.status, current.attempt_count, current.last_attempt_at is not None) == (m.QueueStatus.FAILED, 1, True)


def test_a_search_timeout_marks_the_row_error_until_someone_retries_it(queue_db, monkeypatch):
    from Web.engine.allocation.requests import reopen_queue_row

    add_line(queue_db, "L1")
    row = queue(queue_db, "L1")
    queue_db.commit()
    real = allocator_module._allocate_to_orderline

    def timing_out(_row, _line):
        queue_db.execute(text("SET LOCAL statement_timeout = '10ms'"))
        queue_db.execute(text("SELECT pg_sleep(1)"))

    monkeypatch.setattr(allocator_module, "_allocate_to_orderline", timing_out)
    report = allocate_orders()
    # A slow rule is a row problem, not a fault that stops the run.
    assert (report["errors_encountered"], report["error_rows"]) == (0, 1)
    queue_db.expire_all()
    current = queue_db.get(m.AllocationQueue, row.id)
    assert current.status == m.QueueStatus.ERROR
    assert "timed out" in current.log
    # Nothing retries it on its own; a retry (e.g. from the error page) does.
    monkeypatch.setattr(allocator_module, "_allocate_to_orderline", real)
    execute_queue()
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.ERROR
    reopen_queue_row(queue_db.get(m.AllocationQueue, row.id), "Retried after the rule was fixed")
    queue_db.commit()
    execute_queue()
    queue_db.expire_all()
    current = queue_db.get(m.AllocationQueue, row.id)
    # Lifetime count: the timed-out attempt and the successful retry.
    assert (current.status, current.attempt_count) == (m.QueueStatus.COMPLETED, 2)
    assert reserved(queue_db, "L1") == 3


def test_lock_contention_skips_the_row_for_this_run_and_the_next_run_retries_it(queue_db, monkeypatch):
    from sqlalchemy.exc import OperationalError

    add_line(queue_db, "L1")
    row = queue(queue_db, "L1")
    queue_db.commit()
    real = allocator_module._allocate_to_orderline

    class LockNotAvailable(Exception):
        pgcode = "55P03"

    calls = []

    def contended(_row, _line):
        calls.append(_row.id)
        raise OperationalError("SELECT ... FOR UPDATE", {}, LockNotAvailable("lock timeout"))

    monkeypatch.setattr(allocator_module, "_allocate_to_orderline", contended)
    report = allocate_orders(batch_size=50, chunk_size=1)
    # Tried once, then skipped for the rest of the run: no loop, no ERROR.
    assert calls == [row.id]
    assert (report["errors_encountered"], report["error_rows"]) == (0, 0)
    queue_db.expire_all()
    current = queue_db.get(m.AllocationQueue, row.id)
    assert current.status == m.QueueStatus.UNPROCESSED
    assert "skipped until the next allocator run" in current.log
    # The next run (the scheduled processor) picks it up.
    monkeypatch.setattr(allocator_module, "_allocate_to_orderline", real)
    allocate_orders()
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.COMPLETED


def test_rule_and_template_problems_go_to_error_not_failed(queue_db):
    add_line(queue_db, "L1")
    row = queue(queue_db, "L1")
    row.allocation_type = "NOT-A-TYPE"
    queue_db.commit()
    report = allocate_orders()
    assert report["error_rows"] == 1
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.ERROR


def test_a_cancelled_order_closes_its_request(queue_db):
    add_line(queue_db, "L1", order_id="GONE")
    row = queue(queue_db, "L1")
    queue_db.get(m.Orders, "GONE").cancelled_at = m.utc_now()
    queue_db.commit()
    allocate_orders()
    queue_db.expire_all()
    assert queue_db.get(m.AllocationQueue, row.id).status == m.QueueStatus.COMPLETED
    assert reserved(queue_db, "L1") == 0


# Ticket 7 ------------------------------------------------------------------

def test_an_early_order_is_free_while_later_rows_still_run(queue_db, monkeypatch):
    add_line(queue_db, "EARLY", order_id="ORDER-A", quantity=1)
    add_line(queue_db, "LATE", order_id="ORDER-B", quantity=1)
    queue(queue_db, "EARLY", quantity=1)
    queue_db.commit()
    queue(queue_db, "LATE", quantity=1)  # created later, so processed after EARLY
    queue_db.commit()
    real = allocator_module._allocate_to_orderline
    observed = {}

    def watching(row, line):
        if row.orderline_id == "LATE":
            # A picker on ORDER-A would lock its order: it must not have to wait.
            with OrmSession(queue_db.get_bind()) as picker:
                try:
                    picker.query(m.Orders).filter_by(id="ORDER-A").with_for_update(nowait=True).one()
                    observed["early_order_free"] = True
                except OperationalError:
                    observed["early_order_free"] = False
                picker.rollback()
        return real(row, line)

    monkeypatch.setattr(allocator_module, "_allocate_to_orderline", watching)
    report = allocate_orders(chunk_size=1)
    assert report["succeeded_count"] == 2
    assert observed == {"early_order_free": True}


# Ticket 10: the shared planner ---------------------------------------------

def planner_stock(session):
    session.add(m.Inventory(id=101, product_id="SKU", owner_id="OWNER", quantity=5, location_id="DEST"))
    session.commit()


def plan(session, steps, quantity=8, **options):
    from Web.engine.allocation.planning import plan_candidates

    return plan_candidates(session, product_id="SKU", owner_id="OWNER", quantity=quantity, steps=steps, **options)


def step(ids, **options):
    from Web.engine.allocation.planning import PlanStep

    return PlanStep(candidates=lambda: [(i, None) for i in ids], **options)


def summary(result):
    return [(int(row.id), quantity) for row, quantity in result.lines], result.remaining, result.stopped_at


def test_a_short_must_fully_allocate_step_stops_the_plan(queue_db):
    planner_stock(queue_db)
    result = plan(queue_db, [step([101], must_fully_allocate=True, label="DEST only"), step([100])])
    assert summary(result) == ([], 8, "DEST only")


def test_stop_on_match_keeps_what_the_step_found(queue_db):
    planner_stock(queue_db)
    result = plan(queue_db, [step([101], progression_mode="STOP_ON_MATCH"), step([100])])
    assert summary(result) == ([(101, 5)], 3, None)


def test_steps_continue_until_the_demand_is_covered(queue_db):
    planner_stock(queue_db)
    result = plan(queue_db, [step([101]), step([100])])
    assert summary(result) == ([(101, 5), (100, 3)], 0, None)


def test_rows_another_worker_holds_and_excluded_locations_are_skipped(queue_db):
    planner_stock(queue_db)
    with OrmSession(queue_db.get_bind()) as worker:
        worker.query(m.Inventory).filter_by(id=101).with_for_update().one()
        held = plan(queue_db, [step([101, 100])])
        worker.rollback()
    queue_db.rollback()
    assert summary(held) == ([(100, 8)], 0, None)
    excluded = plan(queue_db, [step([101, 100])], excluded_location_id="SOURCE")
    assert summary(excluded) == ([(101, 5)], 3, None)


def test_recovery_skips_live_recent_and_held_requests(queue_db):
    from Web.engine.allocation.requests import recover_abandoned_requests

    now = m.utc_now()
    cutoff = now - timedelta(minutes=30)
    rows = []
    for name, status, age in (("locked", m.QueueStatus.PROCESSING, 60), ("recent", m.QueueStatus.PROCESSING, 1),
                              ("held", m.QueueStatus.HELD, 60), ("abandoned", m.QueueStatus.PROCESSING, 60)):
        add_line(queue_db, name)
        rows.append(queue(queue_db, name, status=status, last_attempt=now - timedelta(minutes=age)))
    queue_db.commit()
    with OrmSession(queue_db.get_bind()) as worker:
        worker.query(m.AllocationQueue).filter_by(id=rows[0].id).with_for_update().one()
        queue_db.execute(text("SET LOCAL lock_timeout = '2s'"))
        assert recover_abandoned_requests(queue_db, cutoff) == 1
        queue_db.commit()
        assert [row.status.name for row in rows] == ["PROCESSING", "PROCESSING", "HELD", "UNPROCESSED"]
        assert recover_abandoned_requests(queue_db, cutoff) == 0
    assert recover_abandoned_requests(queue_db, cutoff) == 1
