"""Independent quantity-assignment checks across real reservation and task commands."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy.schema import CreateTable

from Web.models import Allocations, Containers, ContainerTypes, Products, TaskDetail, TaskHeader, utc_now
from Web.engine.allocation.requests import queue_orders
from Web.engine.allocation.split_allocation import split_allocation
from tests.web.engine.allocation.test_allocation_postgres import allocation_db, add_order, add_assignments, queue_row
from tests.web.engine.allocation.test_allocation_commands_postgres import command_db, command_client


pytestmark = pytest.mark.skipif(
    os.environ.get("ALLOCATION_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schema"
)


def test_parallel_requests_for_same_line_keep_individual_assignment_identity(allocation_db):
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    assignments = add_assignments(session, line)
    assignment_ids = [row.id for row in assignments]
    barrier = Barrier(2)

    def request(assignment_id):
        try:
            barrier.wait(timeout=5)
            result = queue_orders(assignment_ids=[assignment_id])
            session.commit()
            return result
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(request, assignment_ids))
    assert [result["newly_queued"] for result in results] == [1, 1]
    from Web.models import AllocationQueue
    rows = session.query(AllocationQueue).order_by(AllocationQueue.wave_assignment_id).all()
    assert [(row.wave_assignment_id, row.requested_quantity) for row in rows] == [(1, 4), (2, 6)]


def test_splitting_picked_stock_keeps_assignment_and_pick_marker(allocation_db):
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    add_assignments(session, line)
    allocation = Allocations(inventory_id=1, orderline_id=line.id, quantity=4,
                             wave_assignment_id=1, status="COMMITTED",
                             allocation_queue_id=queue_row(session, line.id, wave_assignment_id=1))
    session.add(allocation)
    session.commit()
    first, second = split_allocation(allocation.id, 2)
    session.commit()
    assert [(row.quantity, row.wave_assignment_id, row.status) for row in (first, second)] == [
        (2, 1, "COMMITTED"), (2, 1, "COMMITTED"),
    ]


@pytest.mark.parametrize("invalid_state", ["global_overcommit", "assignment_overallocation", "unassigned_overallocation"])
def test_invalid_commitments_block_queue_and_worker_without_reserving_more_stock(allocation_db, invalid_state):
    from Web.models import AllocationQueue, QueueStatus
    from Web.engine.allocation.allocate_orders import _allocate_to_orderline
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    assignments = add_assignments(session, line)
    if invalid_state == "global_overcommit":
        assignments[0].quantity = 8
    else:
        assignment_id = 1 if invalid_state == "assignment_overallocation" else None
        session.add(Allocations(inventory_id=1, orderline_id=line.id, wave_assignment_id=assignment_id,
            allocation_queue_id=queue_row(session, line.id, wave_assignment_id=assignment_id),
            quantity=5 if invalid_state == "assignment_overallocation" else 1, status="ALLOCATED"))
    entry = AllocationQueue(orderline_id=line.id, wave_assignment_id=2, product_id="SKU", owner_id="OWNER",
                            requested_quantity=6, allocation_type="PICK", status=QueueStatus.PROCESSING)
    session.add(entry)
    session.commit()
    count_before = session.query(Allocations).count()
    with pytest.raises(ValueError, match="commitments are inconsistent"):
        queue_orders(assignment_ids=[2])
    session.rollback()
    success, message = _allocate_to_orderline(session.get(AllocationQueue, entry.id), line)
    assert not success and "commitments are inconsistent" in message
    assert session.query(Allocations).count() == count_before


@pytest.fixture
def task_creation_db(command_db):
    with command_db.bind.begin() as connection:
        for model in (Containers, ContainerTypes, Products):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    command_db.add(Products(id="SKU", client_id="CLIENT", description="SKU"))
    _, line, _ = add_order(command_db, queue=False)
    add_assignments(command_db, line)
    command_db.add_all([
        Allocations(inventory_id=1, orderline_id=line.id, quantity=4, wave_assignment_id=1, status="ALLOCATED",
                    allocation_queue_id=queue_row(command_db, line.id, wave_assignment_id=1)),
        Allocations(inventory_id=1, orderline_id=line.id, quantity=6, wave_assignment_id=2, status="ALLOCATED",
                    allocation_queue_id=queue_row(command_db, line.id, wave_assignment_id=2)),
    ])
    command_db.commit()
    return command_db


def test_task_api_rejects_mixed_waves_and_preserves_allocation_ownership(task_creation_db, command_client):
    client, session = command_client, task_creation_db
    mixed = client.post("/api/tasks", json={"task_type": "PICK", "details": [{"allocation_id": 1}, {"allocation_id": 2}]})
    assert mixed.status_code == 422, mixed.get_json()
    assert session.query(TaskHeader).count() == session.query(TaskDetail).count() == 0
    session.rollback()

    first = client.post("/api/tasks", json={"task_type": "PICK", "details": [{"allocation_id": 1}]})
    assert first.status_code == 201, first.get_json()
    header = session.query(TaskHeader).one()
    detail = session.query(TaskDetail).one()
    assert (header.wave_id, detail.wave_assignment_id, detail.planned_quantity) == (1, 1, 4)

    repeat = client.post("/api/tasks", json={"task_type": "PICK", "details": [{"allocation_id": 1}]})
    assert repeat.status_code == 422, repeat.get_json()
    assert session.query(TaskHeader).count() == 1
    session.rollback()
    sibling = client.post("/api/tasks", json={"task_type": "PICK", "details": [{"allocation_id": 2}]})
    assert sibling.status_code == 201, sibling.get_json()
    assert [(row.wave_id, row.details[0].wave_assignment_id) for row in session.query(TaskHeader).order_by(TaskHeader.id)] == [(1, 1), (2, 2)]


def test_task_api_rejects_repick_of_packed_split_allocation(task_creation_db, command_client):
    session = task_creation_db
    original = session.get(Allocations, 1)
    original.status = "COMMITTED"
    session.commit()
    _, packed_split = split_allocation(original.id, 2)
    session.commit()
    response = command_client.post("/api/tasks", json={"task_type": "PICK", "details": [{"allocation_id": packed_split.id}]})
    assert response.status_code == 422, response.get_json()
    assert "already been picked" in str(response.get_json())
    assert session.query(TaskHeader).count() == 0


def test_existing_request_api_accepts_assignment_selector_without_queuing_balance(command_db, command_client):
    from Web.models import AllocationQueue
    _, line, _ = add_order(command_db, queue=False)
    add_assignments(command_db, line, quantities=(4,))
    response = command_client.post("/api/allocations/requests", json={"assignment_ids": [1]},
                                   headers={"Idempotency-Key": "assignment-selector"})
    assert response.status_code == 202, response.get_json()
    row = command_db.query(AllocationQueue).one()
    assert (row.wave_assignment_id, row.requested_quantity) == (1, 4)
    repeated = command_client.post("/api/allocations/requests", json={"assignment_ids": [1]},
                                   headers={"Idempotency-Key": "assignment-selector"})
    assert repeated.status_code == 202, repeated.get_json()
    assert repeated.get_json() == response.get_json()
    assert command_db.query(AllocationQueue).count() == 1
    ambiguous = command_client.post("/api/allocations/requests", json={"assignment_ids": [1], "order_ids": ["ORDER"]})
    assert ambiguous.status_code == 422, ambiguous.get_json()
