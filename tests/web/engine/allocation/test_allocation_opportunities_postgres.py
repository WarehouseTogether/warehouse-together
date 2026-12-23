"""FAILED requests wait for a change that could help, then reopen promptly (real PostgreSQL)."""
import os
from datetime import timedelta

import pytest
from sqlalchemy import func

from Web import models as m
from Web.engine.allocation import opportunities
from Web.engine.allocation.allocate_orders import allocate_orders
from Web.engine.allocation.opportunities import (
    clear_pending_opportunities,
    drain_allocation_opportunities,
    pending_opportunities,
    register_allocation_opportunity,
    sweep_failed_requests,
)
from Web.engine.allocation.requests import execute_queue, queue_orders, requeue_orderline_shortage
from tests.web.engine.allocation.test_allocation_queue_resilience_postgres import add_line, queue, queue_db, reserved  # noqa: F401
from tests.web.engine.tasks.test_task_execution_postgres import task_db  # noqa: F401


pytestmark = pytest.mark.skipif(
    os.environ.get("TASK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schema"
)


@pytest.fixture
def opp_db(queue_db):  # noqa: F811
    from sqlalchemy.schema import CreateTable

    clear_pending_opportunities()
    with queue_db.get_bind().begin() as connection:
        for model in (m.AllocationTemplates, m.AllocationSearchRules, m.AllocationTemplateSequences):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    queue_db.add(m.LocationTypes(id="BULK", merge_inventory_entries=False, pick_from=False, replenish_from=True))
    queue_db.add(m.Locations(id="BULK-1", location_type_id="BULK"))
    queue_db.add(m.Locations(id="PICK-2", location_type_id="BIN"))
    queue_db.add(m.Products(id="SKU2", client_id="CLIENT"))
    queue_db.commit()
    yield queue_db
    clear_pending_opportunities()


def stock(session, inventory_id, location_id, quantity, product_id="SKU2"):
    session.add(m.Inventory(id=inventory_id, product_id=product_id, owner_id="OWNER", quantity=quantity,
                            location_id=location_id))
    session.flush()


def failed_line(session, line_id, quantity, *, priority=50, product_id="SKU2"):
    add_line(session, line_id, product_id=product_id, quantity=quantity)
    row = queue(session, line_id, product_id=product_id, quantity=quantity)
    row.priority = priority
    session.commit()
    allocate_orders(orderline_ids=[line_id])
    session.expire_all()
    row = session.get(m.AllocationQueue, row.id)
    assert row.status == m.QueueStatus.FAILED
    return row


def status(session, row_id):
    session.expire_all()
    return session.get(m.AllocationQueue, row_id).status


def test_registering_is_kept_only_when_the_transaction_commits(opp_db):
    register_allocation_opportunity(opp_db, "rolled back", product_id="SKU2", owner_id="OWNER")
    opp_db.rollback()
    assert not pending_opportunities()
    register_allocation_opportunity(opp_db, "Putaway into PICK-2", location_ids=["PICK-2"])
    opp_db.commit()
    assert pending_opportunities().locations == {"PICK-2": "Putaway into PICK-2"}


def test_a_failed_line_waits_then_allocates_as_soon_as_stock_arrives(opp_db):
    row = failed_line(opp_db, "L1", 3)
    # No timer: the processor leaves it however long it waits.
    row.last_attempt_at = m.utc_now() - timedelta(days=2)
    opp_db.commit()
    execute_queue(retry_failed=True)
    assert status(opp_db, row.id) == m.QueueStatus.FAILED

    # Stock lands in a bulk location the PICK strategy can't use: nothing changes.
    stock(opp_db, 501, "BULK-1", 10)
    register_allocation_opportunity(opp_db, "Putaway into BULK-1", location_ids=["BULK-1"])
    opp_db.commit()
    drain_allocation_opportunities()
    assert status(opp_db, row.id) == m.QueueStatus.FAILED

    # Stock arrives in its pick location: reopened and allocated right away.
    stock(opp_db, 502, "PICK-2", 3)
    register_allocation_opportunity(opp_db, "Stock moved into PICK-2", location_ids=["PICK-2"])
    opp_db.commit()
    report = drain_allocation_opportunities()
    assert report["allocated"] == 1
    current = opp_db.get(m.AllocationQueue, row.id)
    assert current.status == m.QueueStatus.COMPLETED
    assert "Reopened (was FAILED): Stock moved into PICK-2" in current.log
    assert reserved(opp_db, "L1") == 3


def test_one_stock_change_probes_in_priority_order_and_stops_at_the_first_short_line(opp_db):
    rows = [failed_line(opp_db, f"P{index}", 2, priority=10 + index) for index in range(6)]
    stock(opp_db, 503, "PICK-2", 5)  # enough for two lines and part of a third
    register_allocation_opportunity(opp_db, "Stock moved into PICK-2", location_ids=["PICK-2"])
    opp_db.commit()
    before = m.utc_now()
    report = drain_allocation_opportunities()
    statuses = [status(opp_db, row.id) for row in rows]
    assert statuses[:2] == [m.QueueStatus.COMPLETED, m.QueueStatus.COMPLETED]
    assert statuses[2] == m.QueueStatus.FAILED  # took the last unit, still short
    assert statuses[3:] == [m.QueueStatus.FAILED] * 3
    # Only rows the free stock could cover ran; the rest were stamped, not re-run.
    assert report["reopened"] == 3
    for row in rows[3:]:
        current = opp_db.get(m.AllocationQueue, row.id)
        assert current.attempt_count == 1
        assert current.last_attempt_at >= before


def test_freeing_stock_reopens_other_lines_for_that_product(opp_db):
    stock(opp_db, 504, "PICK-2", 2)
    add_line(opp_db, "HOLDER", product_id="SKU2", quantity=2)
    holder = queue(opp_db, "HOLDER", product_id="SKU2", quantity=2)
    opp_db.commit()
    allocate_orders(orderline_ids=["HOLDER"])
    waiting = failed_line(opp_db, "WAITER", 2)
    from Web.engine.inventory.service import release_allocations

    allocation = opp_db.query(m.Allocations).filter_by(orderline_id="HOLDER").one()
    release_allocations(opp_db, [(allocation, None)], status="CANCELLED", requeue=False)
    opp_db.commit()
    drain_allocation_opportunities()
    assert status(opp_db, waiting.id) == m.QueueStatus.COMPLETED
    assert status(opp_db, holder.id) == m.QueueStatus.COMPLETED
    assert reserved(opp_db, "WAITER") == 2


def test_a_release_reopens_the_queue_row_that_made_the_allocation(opp_db):
    template = m.AllocationTemplates(code="TPL", description="Template", is_active=True)
    opp_db.add(template)
    opp_db.commit()
    stock(opp_db, 505, "PICK-2", 4)
    add_line(opp_db, "R1", product_id="SKU2", quantity=4)
    row = queue(opp_db, "R1", product_id="SKU2", quantity=4)
    row.allocation_template_id = template.id
    row.priority = 7
    opp_db.commit()
    allocate_orders(orderline_ids=["R1"])
    assert status(opp_db, row.id) == m.QueueStatus.COMPLETED
    allocation = opp_db.query(m.Allocations).filter_by(orderline_id="R1").one()
    assert allocation.allocation_queue_id == row.id

    from Web.engine.inventory.service import release_allocations
    release_allocations(opp_db, [(allocation, 3)], reason="Stock count found 1")
    opp_db.commit()
    rows = opp_db.query(m.AllocationQueue).filter_by(orderline_id="R1").all()
    assert len(rows) == 1  # reopened, not a new row without the template
    reopened = rows[0]
    assert reopened.id == row.id
    # The attempt count is a lifetime total: the first attempt still counts.
    assert (reopened.status, reopened.requested_quantity, reopened.attempt_count) == (m.QueueStatus.UNPROCESSED, 3, 1)
    assert reopened.allocation_template_id == template.id and reopened.priority == 7
    assert "Stock count found 1" in reopened.log


def test_requeue_after_waving_copies_the_original_rules_to_the_assignment(opp_db):
    template = m.AllocationTemplates(code="TPL2", description="Template", is_active=True)
    opp_db.add(template)
    opp_db.commit()
    add_line(opp_db, "W1", product_id="SKU2", quantity=2)
    source = queue(opp_db, "W1", product_id="SKU2", quantity=2, status=m.QueueStatus.COMPLETED)
    source.allocation_template_id = template.id
    source.priority = 9
    opp_db.add(m.Waves(id=77, status="CREATED", wave_strategy_id="single_order_picking"))
    opp_db.flush()
    opp_db.add(m.WaveOrderlines(id=88, wave_id=77, orderline_id="W1", quantity=2))
    opp_db.commit()
    row = requeue_orderline_shortage(opp_db, orderline_id="W1", wave_assignment_id=88, source_queue_id=source.id,
                                     reason="Short pick of 2")
    opp_db.commit()
    assert row.id != source.id and row.wave_assignment_id == 88
    assert (row.allocation_template_id, row.priority) == (template.id, 9)
    assert f"rules copied from queue row {source.id}" in row.log


def test_an_error_row_holds_its_line_until_it_is_retried(opp_db):
    add_line(opp_db, "E1", product_id="SKU2", quantity=1)
    row = queue(opp_db, "E1", product_id="SKU2", quantity=1, status=m.QueueStatus.ERROR)
    opp_db.commit()
    result = queue_orders(orderline_ids=["E1"])
    opp_db.commit()
    assert (result["newly_queued"], result["already_queued"]) == (0, 1)
    assert opp_db.query(func.count(m.AllocationQueue.id)).filter_by(orderline_id="E1").scalar() == 1
    result = queue_orders(orderline_ids=["E1"], retry_failed=True)
    opp_db.commit()
    assert result["retried"] == 1
    assert status(opp_db, row.id) == m.QueueStatus.UNPROCESSED


def test_editing_a_template_reopens_its_error_rows(opp_db):
    template = m.AllocationTemplates(code="TPL3", description="Template", is_active=True)
    opp_db.add(template)
    opp_db.commit()
    stock(opp_db, 506, "PICK-2", 1)
    add_line(opp_db, "T1", product_id="SKU2", quantity=1)
    row = queue(opp_db, "T1", product_id="SKU2", quantity=1, status=m.QueueStatus.ERROR)
    row.allocation_template_id = template.id
    opp_db.commit()
    register_allocation_opportunity(opp_db, "Allocation template TPL3 edited", template_id=template.id)
    opp_db.commit()
    drain_allocation_opportunities()
    current = opp_db.get(m.AllocationQueue, row.id)
    assert current.status == m.QueueStatus.COMPLETED
    assert "Reopened (was ERROR): Allocation template TPL3 edited" in current.log


def test_the_sweep_retries_old_groups_and_leaves_recent_ones(opp_db):
    opp_db.add(m.Products(id="SKU3", client_id="CLIENT"))
    opp_db.commit()
    old = failed_line(opp_db, "S1", 1)
    recent = failed_line(opp_db, "S2", 1, product_id="SKU3")
    # Stock arrives for both with no hook (e.g. bulk SQL).
    stock(opp_db, 507, "PICK-2", 1)
    stock(opp_db, 509, "PICK-2", 1, product_id="SKU3")
    old.last_attempt_at = m.utc_now() - timedelta(hours=3)
    opp_db.commit()
    report = sweep_failed_requests(max_age_minutes=60)
    assert status(opp_db, old.id) == m.QueueStatus.COMPLETED
    assert "Not tried for 60 minutes" in opp_db.get(m.AllocationQueue, old.id).log
    # Tried a moment ago and nothing recorded a change: left for a later sweep.
    assert status(opp_db, recent.id) == m.QueueStatus.FAILED
    assert report["groups"] == 1


def test_a_real_move_into_a_pick_location_registers_the_opportunity(opp_db):
    from Web.engine.inventory.service import move_loose

    row = failed_line(opp_db, "M1", 2)
    stock(opp_db, 508, "BULK-1", 5)
    opp_db.commit()
    clear_pending_opportunities()
    move_loose("BULK-1", "SKU2", "PICK-2", 2, owner_id="OWNER", auto_commit=True)
    assert "PICK-2" in pending_opportunities().locations
    drain_allocation_opportunities()
    assert status(opp_db, row.id) == m.QueueStatus.COMPLETED
    assert reserved(opp_db, "M1") == 2


def test_queuing_a_line_allocates_it_straight_after_the_commit(opp_db):
    stock(opp_db, 510, "PICK-2", 4)
    add_line(opp_db, "Q1", order_id="QORDER", product_id="SKU2", quantity=4)
    opp_db.commit()
    result = queue_orders(orderline_ids=["Q1"])
    opp_db.commit()
    assert result["newly_queued"] == 1
    assert set(pending_opportunities().queue_ids) == set(result["queue_ids"])
    drain_allocation_opportunities()
    assert status(opp_db, result["queue_ids"][0]) == m.QueueStatus.COMPLETED
    assert reserved(opp_db, "Q1") == 4


def test_bulk_stock_neither_wakes_pick_lines_nor_inflates_their_probe(opp_db):
    rows = [failed_line(opp_db, f"B{index}", 2, priority=10 + index) for index in range(5)]
    stock(opp_db, 520, "BULK-1", 1000)
    register_allocation_opportunity(opp_db, "Stock received into BULK-1", location_ids=["BULK-1"])
    opp_db.commit()
    report = drain_allocation_opportunities()
    assert report["reopened"] == 0  # a bulk arrival can't help a PICK line
    stock(opp_db, 521, "PICK-2", 3)
    register_allocation_opportunity(opp_db, "Stock moved into PICK-2", location_ids=["PICK-2"])
    opp_db.commit()
    report = drain_allocation_opportunities()
    # Sized to the 3 free pick units, not the 1000 in bulk: two lines run.
    assert report["reopened"] == 2
    statuses = [status(opp_db, row.id) for row in rows]
    assert statuses[0] == m.QueueStatus.COMPLETED
    assert statuses[1] == m.QueueStatus.FAILED
    assert all(opp_db.get(m.AllocationQueue, row.id).attempt_count == 1 for row in rows[2:])
    # A partial allocation leaves the request asking for what is still missing.
    assert opp_db.get(m.AllocationQueue, rows[1].id).requested_quantity == 1


def test_stock_held_by_another_transaction_is_retried_shortly_not_left_failed(opp_db):
    from sqlalchemy.orm import Session as OrmSession

    stock(opp_db, 522, "PICK-2", 5)
    add_line(opp_db, "H1", product_id="SKU2", quantity=2)
    row = queue(opp_db, "H1", product_id="SKU2", quantity=2)
    opp_db.commit()
    other = OrmSession(bind=opp_db.get_bind())
    try:
        other.query(m.Inventory).filter(m.Inventory.id == 522).with_for_update().one()
        allocate_orders(orderline_ids=["H1"])
        current = status(opp_db, row.id)
        assert current == m.QueueStatus.UNPROCESSED
        assert "skipped until the next allocator run" in opp_db.get(m.AllocationQueue, row.id).log
    finally:
        other.rollback()
        other.close()
    allocate_orders(orderline_ids=["H1"])  # the next run
    assert status(opp_db, row.id) == m.QueueStatus.COMPLETED


def test_broken_rule_sql_marks_the_row_error_without_failing_the_run(opp_db):
    rule = m.AllocationSearchRules(code="BROKEN", sql_query="SELECT no_such_column AS inventory_id FROM wms.inventory",
                                   is_active=True, timeout_ms=1000)
    template = m.AllocationTemplates(code="TPL-BROKEN", description="Broken", is_active=True)
    opp_db.add_all([rule, template])
    opp_db.flush()
    opp_db.add(m.AllocationTemplateSequences(allocation_template_id=template.id, sequence=1,
                                             allocation_search_rule_id=rule.id))
    add_line(opp_db, "X1", product_id="SKU2", quantity=1)
    broken = queue(opp_db, "X1", product_id="SKU2", quantity=1)
    broken.allocation_template_id = template.id
    stock(opp_db, 523, "PICK-2", 1)
    add_line(opp_db, "X2", order_id="OTHER", product_id="SKU2", quantity=1)
    fine = queue(opp_db, "X2", product_id="SKU2", quantity=1)
    opp_db.commit()
    result = execute_queue(batch_size=10)
    summary = result["summary_report"]
    assert summary["total_errors_encountered"] == 0 and summary["total_error_rows"] == 1
    assert status(opp_db, broken.id) == m.QueueStatus.ERROR
    assert "Allocation search rule 'BROKEN' failed" in opp_db.get(m.AllocationQueue, broken.id).log
    assert status(opp_db, fine.id) == m.QueueStatus.COMPLETED


def _allocated_line(session, line_id, quantity, inventory_id):
    stock(session, inventory_id, "PICK-2", quantity)
    add_line(session, line_id, product_id="SKU2", quantity=quantity)
    row = queue(session, line_id, product_id="SKU2", quantity=quantity)
    session.commit()
    allocate_orders(orderline_ids=[line_id])
    assert status(session, row.id) == m.QueueStatus.COMPLETED
    return row, session.query(m.Allocations).filter_by(orderline_id=line_id).one()


def test_a_supervisor_release_holds_the_line_and_frees_the_stock_for_others(opp_db):
    from Web.engine.inventory.service import deallocate_allocation

    row, allocation = _allocated_line(opp_db, "D1", 3, 530)
    waiting = failed_line(opp_db, "D2", 3)
    clear_pending_opportunities()
    result = deallocate_allocation(allocation.id, "RELEASED", reason="Needed for a rush order")
    assert (result["held_orderline_ids"], result["requeued_orderline_ids"]) == (["D1"], [])
    held = opp_db.get(m.AllocationQueue, row.id)
    assert held.status == m.QueueStatus.HELD and held.requested_quantity == 3
    assert "Needed for a rush order" in held.log
    # The freed stock goes to the waiting line, not back to the held one.
    drain_allocation_opportunities()
    assert status(opp_db, waiting.id) == m.QueueStatus.COMPLETED
    assert reserved(opp_db, "D1") == 0
    # Nothing reopens or duplicates it: processor, sweep, queue requests.
    execute_queue()
    sweep_failed_requests(max_age_minutes=1)
    assert queue_orders(orderline_ids=["D1"])["newly_queued"] == 0
    opp_db.commit()
    assert status(opp_db, row.id) == m.QueueStatus.HELD
    assert opp_db.query(func.count(m.AllocationQueue.id)).filter_by(orderline_id="D1").scalar() == 1
    # Releasing the hold allocates straight away when stock is there.
    stock(opp_db, 531, "PICK-2", 3)
    opp_db.commit()
    result = queue_orders(orderline_ids=["D1"], retry_failed=True)
    opp_db.commit()
    assert result["retried"] == 1
    assert "Released from hold" in opp_db.get(m.AllocationQueue, row.id).log
    drain_allocation_opportunities()
    assert status(opp_db, row.id) == m.QueueStatus.COMPLETED
    assert reserved(opp_db, "D1") == 3


def test_a_short_pick_on_a_held_line_keeps_it_held(opp_db):
    add_line(opp_db, "D3", product_id="SKU2", quantity=2)
    held = queue(opp_db, "D3", product_id="SKU2", quantity=2, status=m.QueueStatus.HELD)
    opp_db.commit()
    row = requeue_orderline_shortage(opp_db, orderline_id="D3", source_queue_id=held.id, reason="Short pick of 1")
    opp_db.commit()
    assert row.id == held.id and status(opp_db, held.id) == m.QueueStatus.HELD


def test_a_supervisor_cancel_accepts_the_shortage(opp_db):
    from Web.engine.inventory.service import deallocate_allocation

    row, allocation = _allocated_line(opp_db, "C1", 4, 532)
    result = deallocate_allocation(allocation.id, "CANCELLED", reason="Customer short-shipped")
    assert result["accepted_shortages"][0]["fulfilment_quantity"] == 0
    opp_db.expire_all()
    line = opp_db.get(m.Orderlines, "C1")
    assert (line.ordered_quantity, line.fulfilment_quantity) == (4, 0)
    assert reserved(opp_db, "C1") == 0
    # No demand left: nothing queues it again, and the stock is free.
    assert queue_orders(orderline_ids=["C1"])["newly_queued"] == 0
    opp_db.commit()
    assert opp_db.query(func.count(m.AllocationQueue.id)).filter(
        m.AllocationQueue.orderline_id == "C1", m.AllocationQueue.status.in_(list(m.ACTIVE_QUEUE_STATUSES))
    ).scalar() == 0


def test_attempts_are_counted_over_the_rows_life(opp_db):
    from Web.engine.allocation.requests import reopen_queue_row

    row = failed_line(opp_db, "A1", 1)
    for _ in range(6):  # many short-of-stock attempts over the row's life
        reopen_queue_row(opp_db.get(m.AllocationQueue, row.id), "Stock changed")
        opp_db.commit()
        allocate_orders(orderline_ids=["A1"])
    current = opp_db.get(m.AllocationQueue, row.id)
    opp_db.refresh(current)
    assert (current.status, current.attempt_count) == (m.QueueStatus.FAILED, 7)
