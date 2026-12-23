"""Task execution regressions using real SQL/movement and isolated PostgreSQL tables.

TASK_POSTGRES_TESTS=1 enables the suite; no business tables are changed.
"""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import create_engine, event, func
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web import models as m
from Web.api import tasks
from Web.engine.tasks import service

pytestmark = pytest.mark.skipif(os.environ.get("TASK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL")


@pytest.fixture
def task_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    schema = "task_execution_test_" + uuid4().hex
    engine = create_engine(os.environ.get("TASK_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema, None: schema})
    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def isolate(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace("wms.", schema + ".").replace("engine.", schema + "."), parameters
    names = ("Allocations AllocationQueue Inventory InventoryLots Locations LocationTypes LocationLocks "
             "Containers Products Owners Clients Receipts TaskHeader TaskDetail Orders Orderlines "
             "OutboundShipmentLines OutboundShipments OrderlineQuantityAdjustments Waves WaveOrderlines "
             "GlobalSettings User Role RolesUsers ReasonCode ReasonCodeType ReasonCodeTypeLink APIKey ConditionCode CountResult CountSubmission")
    sessions = None
    try:
        with bind.begin() as conn:
            conn.execute(CreateSchema(schema))
            for name in names.split():
                conn.execute(CreateTable(getattr(m, name).__table__, include_foreign_key_constraints=[]))
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        # Lifecycle cache refresh is independent of stock/task accounting.
        monkeypatch.setattr(service, "recompute_for_tasks", lambda *_: None)
        sessions.add_all([
            m.Clients(id="CLIENT", name="Client"), m.Owners(id="OWNER", name="Owner", client_id="CLIENT"),
            m.Products(id="SKU", client_id="CLIENT"), m.LocationTypes(id="BIN", merge_inventory_entries=False),
            m.Locations(id="SOURCE", location_type_id="BIN"), m.Locations(id="DEST", location_type_id="BIN"),
            m.Inventory(id=100, product_id="SKU", owner_id="OWNER", quantity=10, location_id="SOURCE"),
            m.Orders(id="ORDER", client_id="CLIENT", status="OPEN"),
            m.Orderlines(id="OL", order_id="ORDER", product_id="SKU", owner_id="OWNER", ordered_quantity=10, fulfilment_quantity=10),
            m.User(id=19, username="picker", password="unused", fs_uniquifier="picker", active=True, handset_token="picker-token"),
            m.User(id=20, username="other", password="unused", fs_uniquifier="other", active=True, handset_token="other-token"),
            m.Role(id=1, name="supervisor"),
            m.Role(id=2, name="picker"),
            m.Role(id=3, name="replenisher"),
            m.User(id=21, username="supervisor", password="unused", fs_uniquifier="supervisor", active=True, handset_token="supervisor-token"),
            m.User(id=22, username="unprivileged", password="unused", fs_uniquifier="unprivileged", active=True, handset_token="unprivileged-token"),
            m.RolesUsers(user_id=21, role_id=1),
            m.RolesUsers(user_id=19, role_id=2),
            m.RolesUsers(user_id=19, role_id=3),
            m.RolesUsers(user_id=20, role_id=2),
            m.ReasonCode(code="DAMAGE", description="Damaged stock"),
            m.ReasonCodeType(code="SHORT_PICK", description="Pick shortage"),
            m.ReasonCodeTypeLink(reason_code="DAMAGE", type_code="SHORT_PICK"),
            m.ConditionCode(code="GOOD", description="Good", allocatable=True),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        with engine.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


@pytest.fixture
def client(task_db):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test", API_TITLE="Task test", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(tasks.blp)
    app.teardown_request(lambda _exc: task_db.remove())
    return app.test_client()


def queue_row(session, orderline_id, product_id="SKU", owner_id="OWNER", *, wave_assignment_id=None,
              allocation_type="PICK", to_location_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    row = m.AllocationQueue(orderline_id=orderline_id, product_id=product_id, owner_id=owner_id,
                            requested_quantity=0, allocation_type=allocation_type, status=m.QueueStatus.COMPLETED,
                            wave_assignment_id=wave_assignment_id, to_location_id=to_location_id)
    session.add(row); session.flush()
    return row.id


def seed_task(session, task_type="PICK", status="IN_PROGRESS", reference=None, user_id=19):
    orderline_id = "OL" if task_type == "PICK" else None
    queue_id = (queue_row(session, orderline_id, allocation_type=task_type)
                if orderline_id or task_type == "REPLENISHMENT" else None)
    alloc = m.Allocations(inventory_id=100, orderline_id=orderline_id, allocation_queue_id=queue_id,
                          quantity=10, status="ALLOCATED", allocation_type=task_type)
    header = m.TaskHeader(task_type=task_type, status=status, user_id=user_id, reference=reference)
    session.add_all([alloc, header]); session.flush()
    detail = m.TaskDetail(task_header_id=header.id, sequence=1, status="RELEASED", product_id="SKU", planned_quantity=10,
                          actual_quantity=0, allocation_id=alloc.id, orderline_id="OL" if task_type == "PICK" else None,
                          from_location_id="SOURCE", to_location_id="DEST")
    session.add(detail); session.commit()
    return header.id, detail.id


def link_task_to_wave(session, detail_id, wave_id=121):
    detail = session.get(m.TaskDetail, detail_id)
    assignment = session.query(m.WaveOrderlines).filter_by(wave_id=wave_id).one()
    detail.header.wave_id = wave_id
    detail.wave_assignment_id = assignment.id
    detail.orderline_id = assignment.orderline_id
    allocation = session.get(m.Allocations, detail.allocation_id)
    allocation.wave_assignment_id = assignment.id
    if allocation.allocation_queue_id:
        session.get(m.AllocationQueue, allocation.allocation_queue_id).wave_assignment_id = assignment.id
    session.commit()


def complete(client, detail_id, quantity, token="picker-token", **extra):
    return client.post(f"/api/task-details/{detail_id}/complete", headers={"X-Handset-Token": token},
                       json={"user_id": 19, "actual_qty": quantity, **extra})


def quantity(session, location):
    return session.query(func.coalesce(func.sum(m.Inventory.quantity), 0)).filter_by(location_id=location).scalar()


def test_assigned_operator_without_operational_role_cannot_move_stock(task_db, client):
    _, detail_id = seed_task(task_db, user_id=22)
    response = complete(client, detail_id, 2, token="unprivileged-token", user_id=22)
    assert response.status_code == 403
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 0)
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 0


@pytest.mark.parametrize("explicit_snapshot", [False, True])
def test_partial_pick_retry_cannot_move_stock_twice(task_db, client, explicit_snapshot):
    _, detail_id = seed_task(task_db)
    snapshot = {"expected_actual_quantity": 0} if explicit_snapshot else {}
    first = complete(client, detail_id, 2, **snapshot)
    assert first.status_code == 200, first.json
    retry = complete(client, detail_id, 2, **snapshot)
    assert retry.status_code == 409, retry.json
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (8, 2)
    next_scan = complete(client, detail_id, 2, expected_actual_quantity=2)
    assert next_scan.status_code == 200, next_scan.json
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (6, 4)


def test_concurrent_duplicate_partial_pick_only_moves_once(task_db, client):
    from concurrent.futures import ThreadPoolExecutor
    _, detail_id = seed_task(task_db)

    def submit():
        with client.application.test_client() as caller:
            return complete(caller, detail_id, 2, expected_actual_quantity=0).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(statuses) == [200, 409]
    task_db.remove()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (8, 2)


@pytest.mark.parametrize("accept", [False, True])
def test_partial_then_short_keeps_cumulative_quantity_and_only_five_short(task_db, client, accept):
    header_id, detail_id = seed_task(task_db)
    first = complete(client, detail_id, 2)
    assert first.status_code == 200, first.json
    second = complete(client, detail_id, 3, expected_actual_quantity=2, reason_code="DAMAGE", accept_short_as_fulfilment=accept)
    assert second.status_code == 200, second.json
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (detail.actual_quantity, detail.status, detail.header.status) == (5, "SHORT", "COMPLETE")
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (5, 5)
    released = task_db.query(func.sum(m.Allocations.quantity)).filter_by(status="RELEASED").scalar()
    assert released == 5
    assert task_db.get(m.Orderlines, "OL").fulfilment_quantity == (5 if accept else 10)
    if accept:
        adjustment = task_db.query(m.OrderlineQuantityAdjustments).one()
        assert (adjustment.previous_fulfilment_quantity, adjustment.new_fulfilment_quantity, adjustment.reason) == (10, 5, "DAMAGE")
    else:
        assert task_db.query(m.AllocationQueue).one().requested_quantity == 5
    # Terminal retry must never move stock or adjust demand a second time.
    retry = complete(client, detail_id, 3, reason_code="DAMAGE", accept_short_as_fulfilment=accept)
    assert retry.status_code == 200, retry.json
    assert quantity(task_db, "DEST") == 5
    assert service.complete_pick_step(detail_id, 19, 3, "DEST")["status"] == "already_completed"


@pytest.mark.parametrize("action", ["single", "batch", "claim", "release"])
def test_authenticated_operator_cannot_impersonate_assignee(task_db, client, action):
    header_id, detail_id = seed_task(task_db, status="ASSIGNED")
    headers = {"X-Handset-Token": "other-token"}
    if action == "single":
        response = complete(client, detail_id, 2, token="other-token")
    elif action == "batch":
        response = client.post("/api/task-details/complete-batch", headers=headers,
                               json={"task_detail_ids": [detail_id], "user_id": 19, "actual_qty": 2})
    elif action == "claim":
        response = client.post("/api/tasks/claim", headers=headers,
                               json={"task_ids": [header_id], "user_id": 19, "set_status": "IN_PROGRESS"})
    else:
        response = client.post("/api/tasks/release", headers=headers,
                               json={"task_ids": [header_id], "clear": ["user_id"], "force": True})
    assert response.status_code == 403, response.json
    assert task_db.get(m.TaskHeader, header_id).user_id == 19
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 0
    assert quantity(task_db, "SOURCE") == 10


def test_supervisor_explicit_reassignment_then_operator_execution(task_db, client):
    header_id, detail_id = seed_task(task_db, status="ASSIGNED")
    response = client.post("/api/tasks/claim", headers={"X-Handset-Token": "supervisor-token"},
                           json={"task_ids": [header_id], "user_id": 20, "set_status": "ASSIGNED"})
    assert response.status_code == 200, response.json
    response = complete(client, detail_id, 10, token="other-token", user_id=20)
    assert response.status_code == 200, response.json
    assert quantity(task_db, "DEST") == 10


@pytest.mark.parametrize("reference", [None, "WAVE_121_GROUP_1"])
@pytest.mark.parametrize("action", ["claim", "complete", "batch", "engine"])
def test_unreleased_wave_rejects_claim_and_execution(task_db, client, reference, action):
    header_id, detail_id = seed_task(task_db, status="PLANNED", reference=reference)
    task_db.add_all([m.Waves(id=121, name="Wave", wave_strategy_id="strategy"), m.WaveOrderlines(wave_id=121, orderline_id="OL", quantity=10)])
    task_db.commit()
    link_task_to_wave(task_db, detail_id)
    if action == "engine":
        with pytest.raises(ValueError, match="released"):
            service.complete_pick_step(detail_id, 19, 10, "DEST")
        task_db.rollback()
    else:
        if action == "claim":
            response = client.post("/api/tasks/claim", headers={"X-Handset-Token": "picker-token"},
                                   json={"task_ids": [header_id], "user_id": 19})
        elif action == "batch":
            response = client.post("/api/task-details/complete-batch", headers={"X-Handset-Token": "picker-token"},
                                   json={"task_detail_ids": [detail_id], "user_id": 19, "actual_qty": 10})
        else:
            response = complete(client, detail_id, 10)
        assert response.status_code == 400, response.json
        assert "released" in response.json["message"]
    assert task_db.get(m.TaskHeader, header_id).status == "PLANNED"
    assert quantity(task_db, "SOURCE") == 10
    # Matching order or reference can execute after both release facts are set.
    task_db.get(m.Waves, 121).released_at = m.utc_now()
    task_db.get(m.TaskHeader, header_id).status = "RELEASED"
    task_db.commit()
    response = complete(client, detail_id, 10)
    assert response.status_code == 200, response.json


def test_valid_short_pick_reason_honors_count_option(task_db, client):
    _, detail_id = seed_task(task_db)
    response = complete(client, detail_id, 4, reason_code="DAMAGE", generate_cycle_count_on_shortage=True)
    assert response.status_code == 200, response.json
    count = task_db.query(m.TaskHeader).filter_by(task_type="COUNT").one()
    assert count.details[0].from_location_id == "SOURCE"
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 6


def test_invalid_short_pick_reason_rolls_back_without_movement(task_db, client):
    _, detail_id = seed_task(task_db)
    response = complete(client, detail_id, 4, reason_code="UNKNOWN", accept_short_as_fulfilment=True)
    assert response.status_code == 400, response.json
    assert quantity(task_db, "SOURCE") == 10
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 0


class _Response:
    def __init__(self, response):
        self.status = response.status_code
        self.body = response.get_json()
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        pass
    async def json(self):
        return self.body
    async def text(self):
        return str(self.body)


class _HandsetSession:
    """Only replace the HTTP transport; use real routes, auth, SQL and movement."""
    def __init__(self, client, requests):
        self.client, self.requests = client, requests
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        pass
    def post(self, url, **kwargs):
        path = "/api" + url.split("/api", 1)[1]
        response = self.client.post(path, json=kwargs["json"], headers=kwargs.get("headers"))
        self.requests.append((path, kwargs["json"], response.status_code, response.json))
        return _Response(response)
    def get(self, url, **kwargs):
        path = "/api" + url.split("/api", 1)[1]
        response = self.client.get(path, query_string=kwargs.get("params"), headers=kwargs.get("headers"))
        return _Response(response)


class _Config:
    def __init__(self, over=False):
        self.over = over
    async def get(self, key, default=None, **_):
        if key in {"require_from_location_scan", "require_product_scan", "require_to_location_scan"}:
            return False
        if key == "allow_over_replenish":
            return self.over
        return default


def run_handset(monkeypatch, client, answers, over=False):
    handset_root = Path(__file__).resolve().parents[4] / "Handset_Server"
    monkeypatch.syspath_prepend(str(handset_root))
    from Handset.Processes.Move import single_step_replen as process
    requests = []
    screen = SimpleNamespace(handset_token="picker-token", title=AsyncMock(), refresh_desktop_ui=AsyncMock(),
                             handset_input=AsyncMock(side_effect=answers), alert=AsyncMock())
    monkeypatch.setattr(
        process.aiohttp, "ClientSession", lambda *args, **kwargs: _HandsetSession(client, requests)
    )
    asyncio.run(process.start(screen, {"id": 19}, _Config(over)))
    assert all(row[2] == 200 for row in requests), requests
    return screen, requests


def test_handset_under_replenishment_finishes_short_without_optional_reason(task_db, client, monkeypatch):
    header_id, detail_id = seed_task(task_db, task_type="REPLENISHMENT")
    screen, requests = run_handset(monkeypatch, client, ["Next", "Next", "4", "yes", "Next"])
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (detail.actual_quantity, detail.status, detail.header.status) == (4, "SHORT", "COMPLETE")
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (6, 4)
    replen_allocations = task_db.query(m.Allocations).filter_by(allocation_type="REPLENISHMENT")
    assert {row.status for row in replen_allocations} == {"RELEASED"}
    # The six units the replenisher did not find are held until the source is counted.
    hold = task_db.query(m.Allocations).filter_by(allocation_type="SHORT_HOLD").one()
    assert (hold.inventory_id, hold.quantity, hold.status) == (100, 6, "ALLOCATED")
    count = task_db.query(m.TaskHeader).filter_by(task_type="COUNT").one()
    assert count.details[0].from_location_id == "SOURCE"
    assert len(requests) == 1 and requests[0][1]["reason_code"] == "UNDER_REPLEN"
    assert [call.args[0] for call in screen.alert.call_args_list] == [
        "Replenishment finished short. The source location is held until it is counted (6 unit(s) held).",
        "No move tasks found",
    ]


def test_handset_partial_resume_instructs_only_remaining_six(task_db, client, monkeypatch):
    _, detail_id = seed_task(task_db, task_type="REPLENISHMENT")
    response = complete(client, detail_id, 4)
    assert response.status_code == 200, response.json
    screen, requests = run_handset(monkeypatch, client, ["Next", "Next", "6", "Next"])
    assert any(call.args[0] == "Take 6 of SKU from SOURCE" for call in screen.handset_input.call_args_list)
    assert requests[0][1]["actual_qty"] == 6
    assert requests[0][1]["expected_actual_quantity"] == "4"
    assert quantity(task_db, "DEST") == 10
    assert task_db.get(m.TaskDetail, detail_id).status == "COMPLETE"


@pytest.mark.parametrize("over", [False, True])
def test_handset_rejects_excess_before_destination_instruction(task_db, client, monkeypatch, over):
    _, detail_id = seed_task(task_db, task_type="REPLENISHMENT")
    screen, requests = run_handset(monkeypatch, client, ["Next", "Next", "12", "10", "Next"], over=over)
    prompts = [call.args[0] for call in screen.handset_input.call_args_list]
    assert prompts[2] == prompts[3]  # Excess stays at quantity entry, never directs a 12-unit move.
    assert prompts[4] == "Go to To Location: DEST"
    assert requests[0][1]["actual_qty"] == 10
    assert any(("not supported" if over else "exceeds") in call.args[0] for call in screen.alert.call_args_list)
    assert quantity(task_db, "DEST") == 10


def test_api_key_keeps_explicit_integration_actor_contract(task_db, client):
    from passlib.hash import pbkdf2_sha256
    _, detail_id = seed_task(task_db)
    task_db.add(m.APIKey(name="integration", key_hash=pbkdf2_sha256.hash("test-key"), is_active=True))
    task_db.commit()
    response = client.post(f"/api/task-details/{detail_id}/complete", headers={"X-API-Key": "test-key"},
                           json={"user_id": 19, "actual_qty": 10})
    assert response.status_code == 200, response.json
    assert quantity(task_db, "DEST") == 10


def test_browser_session_cannot_submit_another_operators_id(task_db, client):
    _, detail_id = seed_task(task_db)
    with client.session_transaction() as browser_session:
        browser_session["_user_id"] = "20"
    response = client.post(f"/api/task-details/{detail_id}/complete", json={"user_id": 19, "actual_qty": 10})
    assert response.status_code == 403, response.json
    assert quantity(task_db, "SOURCE") == 10


def test_operator_cannot_complete_others_task_using_own_id(task_db, client):
    _, detail_id = seed_task(task_db)
    response = complete(client, detail_id, 10, token="other-token", user_id=20)
    assert response.status_code == 403, response.json
    assert quantity(task_db, "SOURCE") == 10


def test_wave_guard_requires_owning_task_release(task_db, client):
    header_id, detail_id = seed_task(task_db, status="PLANNED")
    task_db.add_all([m.Waves(id=121, name="Wave", wave_strategy_id="strategy", released_at=m.utc_now()),
                     m.WaveOrderlines(wave_id=121, orderline_id="OL", quantity=10)])
    task_db.commit()
    link_task_to_wave(task_db, detail_id)
    response = complete(client, detail_id, 10)
    assert response.status_code == 400, response.json
    assert "released" in response.json["message"]
    assert quantity(task_db, "SOURCE") == 10


def test_short_after_partial_cannot_exceed_remaining(task_db, client):
    _, detail_id = seed_task(task_db)
    response = complete(client, detail_id, 8)
    assert response.status_code == 200, response.json
    with pytest.raises(ValueError, match="remaining planned quantity"):
        service.short_pick_step(detail_id, 19, 3, "DEST", accept_short_as_fulfilment=True)
    task_db.rollback()
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 8
    assert quantity(task_db, "DEST") == 8
    assert task_db.get(m.Orderlines, "OL").fulfilment_quantity == 10


def test_unrelated_released_wave_reference_cannot_bypass_order_release(task_db, client):
    _, detail_id = seed_task(task_db, status="RELEASED", reference="WAVE_999_GROUP_1")
    task_db.add_all([
        m.Waves(id=121, name="Actual wave", wave_strategy_id="strategy"),
        m.Waves(id=999, name="Unrelated wave", wave_strategy_id="strategy", released_at=m.utc_now()),
        m.WaveOrderlines(wave_id=121, orderline_id="OL", quantity=10),
    ])
    task_db.commit()
    link_task_to_wave(task_db, detail_id)
    response = complete(client, detail_id, 10)
    assert response.status_code == 400, response.json
    assert "Wave must be released" in response.json["message"]
    assert quantity(task_db, "SOURCE") == 10


@pytest.mark.parametrize("option", ["accept_short_as_fulfilment", "reallocate_short"])
def test_loose_pick_shortage_options_rejected_before_movement(task_db, client, option):
    _, detail_id = seed_task(task_db)
    task_db.get(m.TaskDetail, detail_id).allocation_id = None
    task_db.query(m.Allocations).delete()
    task_db.commit()
    response = complete(client, detail_id, 3, reason_code="DAMAGE", **{option: True})
    assert response.status_code == 400, response.json
    assert "allocation-backed task" in response.json["message"]
    assert quantity(task_db, "SOURCE") == 10
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 0
    assert task_db.get(m.Orderlines, "OL").fulfilment_quantity == 10


def two_assignments(session):
    first_header, first_detail = seed_task(session, status="RELEASED")
    second_header, second_detail = seed_task(session, status="PLANNED")
    session.add_all([
        m.Waves(id=121, name="A", wave_strategy_id="strategy", released_at=m.utc_now()),
        m.Waves(id=122, name="B", wave_strategy_id="strategy"),
        m.WaveOrderlines(wave_id=121, orderline_id="OL", quantity=4),
        m.WaveOrderlines(wave_id=122, orderline_id="OL", quantity=6),
    ])
    session.flush()
    for detail_id, wave_id, amount, tote in [(first_detail, 121, 4, "TOTE-A"), (second_detail, 122, 6, "TOTE-B")]:
        detail = session.get(m.TaskDetail, detail_id)
        detail.planned_quantity = amount
        detail.header.container_id = tote
        allocation = session.get(m.Allocations, detail.allocation_id)
        allocation.quantity = amount
        link_task_to_wave(session, detail_id, wave_id)
    return first_detail, second_detail


def test_pick_uses_own_wave_while_second_wave_is_unreleased(task_db, client):
    first, second = two_assignments(task_db)
    response = complete(client, first, 4)
    assert response.status_code == 200, response.json
    first_detail = task_db.get(m.TaskDetail, first)
    first_allocation = task_db.get(m.Allocations, first_detail.allocation_id)
    assert first_allocation.quantity == 4
    assert first_allocation.status == "COMMITTED"
    assert first_allocation.wave_assignment_id == first_detail.wave_assignment_id
    assert task_db.get(m.TaskDetail, second).status == "RELEASED"
    assert quantity(task_db, "SOURCE") == 6


def test_accepted_short_preserves_other_assignment_work(task_db, client):
    first, second = two_assignments(task_db)
    response = complete(client, first, 2, reason_code="DAMAGE", accept_short_as_fulfilment=True)
    assert response.status_code == 200, response.json
    task_db.expire_all()
    first_detail = task_db.get(m.TaskDetail, first)
    second_detail = task_db.get(m.TaskDetail, second)
    first_assignment = task_db.get(m.WaveOrderlines, first_detail.wave_assignment_id)
    assert task_db.get(m.Orderlines, "OL").fulfilment_quantity == 8
    assert first_assignment.quantity == 2
    assert task_db.get(m.Allocations, second_detail.allocation_id).quantity == 6
    assert second_detail.status == "RELEASED"
    assert task_db.query(m.OrderlineQuantityAdjustments).one().new_fulfilment_quantity == 8


def test_shortage_queue_is_assignment_scoped_and_replay_safe(task_db, client):
    first, second = two_assignments(task_db)
    second_detail = task_db.get(m.TaskDetail, second)
    # The second assignment's own queue row is still open for its six units.
    queued = task_db.get(m.AllocationQueue, task_db.get(m.Allocations, second_detail.allocation_id).allocation_queue_id)
    queued.requested_quantity, queued.status = 6, m.QueueStatus.UNPROCESSED
    task_db.commit()
    response = complete(client, first, 2, reason_code="DAMAGE")
    assert response.status_code == 200, response.json
    replay = complete(client, first, 2, reason_code="DAMAGE")
    assert replay.status_code == 200, replay.json
    first_assignment = task_db.get(m.TaskDetail, first).wave_assignment_id
    assert task_db.query(m.AllocationQueue).filter_by(wave_assignment_id=first_assignment).one().requested_quantity == 2
    assert task_db.query(m.AllocationQueue).filter_by(wave_assignment_id=task_db.get(m.TaskDetail, second).wave_assignment_id).one().requested_quantity == 6


def test_packing_and_shipping_keep_assignment_history_with_other_work_open(task_db, client, monkeypatch):
    from Web.engine import packing
    from Web.engine.shipping import service as shipping
    monkeypatch.setattr(shipping, "recompute_for_orderlines", lambda *_: None)
    first, second = two_assignments(task_db)
    response = complete(client, first, 4)
    assert response.status_code == 200, response.json
    task_db.get(m.LocationTypes, "BIN").ship_from = True
    task_db.add_all([m.OutboundShipments(id="SHIP-A1", reference="SHIP-A1"), m.OutboundShipments(id="SHIP-A2", reference="SHIP-A2")])
    task_db.commit()
    detail = task_db.get(m.TaskDetail, first)
    assignment_id = detail.wave_assignment_id
    allocation_id = detail.allocation_id
    carton = packing.close_carton("PARCEL-A1", None, {
        "source_container_id": "TOTE-A", "destination_id": "DEST",
        "moves": [{"allocation_id": allocation_id, "quantity": 2}],
    })
    remainder = task_db.query(m.Allocations).filter(m.Allocations.wave_assignment_id == assignment_id, m.Allocations.id != allocation_id).one()
    assert remainder.quantity == 2 and remainder.status == "COMMITTED"
    shipping.add_lines_from_containers("SHIP-A1", container_ids=[carton.id])
    result = shipping.ship_outbound_shipment("SHIP-A1")
    assert result["shipped_quantity"] == 2
    assert shipping.ship_outbound_shipment("SHIP-A1") == result
    assert task_db.query(m.OutboundShipmentLines).filter_by(outbound_shipment_id="SHIP-A1").one().wave_assignment_id == assignment_id
    assert task_db.get(m.TaskDetail, first).wave_assignment_id == assignment_id
    assert task_db.get(m.TaskDetail, first).allocation_id is None
    assert task_db.get(m.TaskDetail, second).status == "RELEASED"
    assert task_db.query(m.Allocations).filter_by(wave_assignment_id=assignment_id, status="COMMITTED").one().quantity == 2
    from Web.engine.waves.demand import assignment_demand
    demand = task_db.execute(assignment_demand(assignment_ids=[assignment_id])).mappings().one()
    assert (demand["supply_quantity"], demand["picked_quantity"], demand["shipped_quantity"], demand["remaining_quantity"]) == (4, 2, 2, 2)


def test_task_creation_rejects_duplicate_work_and_wrong_wave(task_db, client):
    first, second = two_assignments(task_db)
    allocation_id = task_db.get(m.TaskDetail, first).allocation_id
    for wave_id in [121, 122]:
        response = client.post("/api/tasks", headers={"X-Handset-Token": "supervisor-token"}, json={
            "task_type": "PICK", "wave_id": wave_id, "details": [{"allocation_id": allocation_id}],
        })
        assert response.status_code == 422, response.json
    assert task_db.query(m.TaskHeader).count() == 2
    assert quantity(task_db, "SOURCE") == 10


def test_task_creation_infers_ownership_and_cannot_invent_progress(task_db, client):
    first, _second = two_assignments(task_db)
    detail = task_db.get(m.TaskDetail, first)
    detail.status = "CANCELLED"
    detail.header.status = "CANCELLED"
    allocation_id, assignment_id = detail.allocation_id, detail.wave_assignment_id
    task_db.commit()
    bad = client.post("/api/tasks", headers={"X-Handset-Token": "supervisor-token"}, json={
        "task_type": "PICK", "details": [{"allocation_id": allocation_id, "actual_quantity": 2}],
    })
    assert bad.status_code == 422, bad.json
    good = client.post("/api/tasks", headers={"X-Handset-Token": "supervisor-token"}, json={
        "task_type": "PICK", "details": [{"allocation_id": allocation_id}],
    })
    assert good.status_code == 201, good.json
    header = task_db.get(m.TaskHeader, good.json["data"]["id"])
    assert header.wave_id == 121
    assert header.details[0].wave_assignment_id == assignment_id


def test_direct_pick_short_uses_the_same_assignment_shortage_queue(task_db):
    first, _second = two_assignments(task_db)
    result = service.complete_pick_step(first, 19, 2, "DEST", exception_reason_code="SHORT_PICK")
    assert result["detail_status"] == "SHORT"
    assignment_id = task_db.get(m.TaskDetail, first).wave_assignment_id
    assert task_db.query(m.AllocationQueue).filter_by(wave_assignment_id=assignment_id).one().requested_quantity == 2
    assert quantity(task_db, "DEST") == 2


@pytest.mark.parametrize("short", [False, True])
def test_unwaved_pick_without_reservation_still_moves_loose_stock(task_db, client, short):
    _, detail_id = seed_task(task_db)
    detail = task_db.get(m.TaskDetail, detail_id)
    allocation_id = detail.allocation_id
    detail.allocation_id = None
    task_db.flush()
    task_db.delete(task_db.get(m.Allocations, allocation_id))
    task_db.commit()
    response = complete(client, detail_id, 3, **({"reason_code": "DAMAGE"} if short else {}))
    assert response.status_code == 200, response.json
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (7, 3)
    assert task_db.get(m.TaskDetail, detail_id).status == ("SHORT" if short else "PARTIAL")


@pytest.mark.parametrize("conflict", ["assignment", "orderline"])
@pytest.mark.parametrize("operation", ["pick", "short", "batch"])
def test_pick_rejects_existing_quantity_overcommit_without_moving_stock(task_db, client, conflict, operation):
    first, _second = two_assignments(task_db)
    if conflict == "assignment":
        assignment = task_db.get(m.WaveOrderlines, task_db.get(m.TaskDetail, first).wave_assignment_id)
        assignment.quantity = 3
    else:
        task_db.get(m.Orderlines, "OL").fulfilment_quantity = 9
    task_db.commit()
    if operation == "batch":
        response = client.post("/api/task-details/complete-batch", headers={"X-Handset-Token": "picker-token"},
                               json={"user_id": 19, "task_detail_ids": [first], "actual_qty": 1})
    else:
        response = complete(client, first, 1, **({"reason_code": "DAMAGE"} if operation == "short" else {}))
    assert response.status_code == 400, response.json
    assert "commitments are inconsistent" in response.json["message"]
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 0)
    assert task_db.get(m.TaskDetail, first).actual_quantity == 0


@pytest.mark.parametrize("operation", ["pack", "register", "dispatch"])
@pytest.mark.parametrize("conflict", ["assignment", "orderline"])
def test_picked_stock_cannot_leave_against_invalid_commitments(task_db, client, monkeypatch, operation, conflict):
    from Web.engine import packing
    from Web.engine.shipping import service as shipping
    monkeypatch.setattr(shipping, "recompute_for_orderlines", lambda *_: None)
    first, _second = two_assignments(task_db)
    assert complete(client, first, 4).status_code == 200
    detail = task_db.get(m.TaskDetail, first)
    task_db.get(m.LocationTypes, "BIN").ship_from = True
    task_db.add(m.OutboundShipments(id="SHIP-A", reference="SHIP-A"))
    task_db.commit()
    if operation == "dispatch":
        shipping.add_lines_from_containers("SHIP-A", container_ids=["TOTE-A"])
    if conflict == "assignment":
        task_db.get(m.WaveOrderlines, detail.wave_assignment_id).quantity = 3
    else:
        task_db.get(m.Orderlines, "OL").fulfilment_quantity = 9
    task_db.commit()
    with pytest.raises(ValueError, match="commitments are inconsistent"):
        if operation == "pack":
            packing.close_carton("BAD-PARCEL", None, {"source_container_id": "TOTE-A", "destination_id": "DEST",
                "moves": [{"allocation_id": detail.allocation_id, "quantity": 4}]})
        elif operation == "register":
            shipping.add_lines_from_containers("SHIP-A", container_ids=["TOTE-A"])
        else:
            shipping.ship_outbound_shipment("SHIP-A")
    task_db.rollback()
    assert task_db.get(m.OutboundShipments, "SHIP-A").status == "OPEN"
    assert task_db.query(m.OutboundShipmentLines).filter_by(status="SHIPPED").count() == 0
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (6, 4)


def test_concurrent_task_builds_cannot_duplicate_the_same_allocation(task_db, client):
    from concurrent.futures import ThreadPoolExecutor
    first, _second = two_assignments(task_db)
    detail = task_db.get(m.TaskDetail, first)
    allocation_id = detail.allocation_id
    detail.status = detail.header.status = "CANCELLED"
    task_db.commit()

    def build():
        with client.application.test_client() as caller:
            response = caller.post("/api/tasks", headers={"X-Handset-Token": "supervisor-token"}, json={
                "task_type": "PICK", "details": [{"allocation_id": allocation_id}],
            })
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: build(), range(2)))
    assert sorted(statuses) == [201, 422]
    task_db.remove()
    assert task_db.query(m.TaskDetail).join(m.TaskHeader).filter(
        m.TaskDetail.allocation_id == allocation_id, m.TaskHeader.status != "CANCELLED",
    ).count() == 1


def test_inline_short_reallocation_keeps_ownership_until_replacement_is_picked(task_db, client, monkeypatch):
    first, second = two_assignments(task_db)
    assignment_id = task_db.get(m.TaskDetail, first).wave_assignment_id
    task_db.get(m.TaskDetail, first).header.equipment_id = "TROLLEY"
    task_db.get(m.LocationTypes, "BIN").pick_from = True
    task_db.add_all([m.Locations(id="REPLACEMENT", location_type_id="BIN"),
        m.Inventory(id=101, product_id="SKU", owner_id="OWNER", quantity=2, location_id="REPLACEMENT")])
    task_db.commit()
    monkeypatch.setattr(service, "_short_reallocation_candidate_steps",
                        lambda *_args, **_kwargs: [([101], "CONTINUE_IF_REMAINING", False)])
    response = complete(client, first, 2, reason_code="DAMAGE", reallocate_short=True)
    assert response.status_code == 200, response.json
    assert response.json["data"]["short_reallocated"] is True, response.json
    replacement = task_db.query(m.TaskDetail).filter_by(reallocated_from_task_detail_id=first).one()
    reservation = task_db.get(m.Allocations, replacement.allocation_id)
    assert replacement.wave_assignment_id == reservation.wave_assignment_id == assignment_id
    assert reservation.quantity == 2 and reservation.status == "ALLOCATED"
    assert task_db.get(m.TaskDetail, second).status == "RELEASED"
    assert complete(client, replacement.id, 2).status_code == 200
    task_db.expire_all()
    assert task_db.get(m.Allocations, replacement.allocation_id).status == "COMMITTED"
    assert quantity(task_db, "DEST") == 4


def test_unrelated_line_inconsistency_does_not_block_valid_picking(task_db, client):
    first, _second = two_assignments(task_db)
    task_db.add_all([m.Orders(id="OTHER", client_id="CLIENT", status="OPEN"),
        m.Orderlines(id="OTHER-OL", order_id="OTHER", product_id="SKU", owner_id="OWNER", ordered_quantity=2, fulfilment_quantity=2),
        m.Waves(id=123, name="Broken other wave", wave_strategy_id="strategy"),
        m.WaveOrderlines(wave_id=123, orderline_id="OTHER-OL", quantity=3)])
    task_db.commit()
    response = complete(client, first, 4)
    assert response.status_code == 200, response.json
    assert quantity(task_db, "DEST") == 4


def configure_counting(session):
    session.add_all([
        m.LocationTypes(id="SUSPENSE", allow_negative_inventory=True, pick_from=False, merge_inventory_entries=False),
        m.Locations(id="SUSPENSE", location_type_id="SUSPENSE"),
        m.GlobalSettings(key="inventory_adjustment_suspense_location_id", value="SUSPENSE"),
        m.ReasonCode(code="COUNT", description="Count"),
        m.ReasonCodeType(code="ADJUSTMENT_NEGATIVE", description="Negative"),
        m.ReasonCodeTypeLink(reason_code="COUNT", type_code="ADJUSTMENT_NEGATIVE"),
    ])
    session.get(m.LocationTypes, "BIN").pick_from = True
    session.commit()


def reserved(session, location, allocation_type=None):
    query = session.query(func.coalesce(func.sum(m.Allocations.quantity), 0)).join(m.Inventory).filter(
        m.Inventory.location_id == location, m.Allocations.status.in_(["ALLOCATED", "COMMITTED"]),
    )
    if allocation_type:
        query = query.filter(m.Allocations.allocation_type == allocation_type)
    return query.scalar()


@pytest.fixture
def allocator(monkeypatch):
    from Web.engine import lifecycle
    from Web.engine.allocation.allocate_orders import allocate_orders

    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", lambda *_: None)
    return allocate_orders


def short_six(task_db, client):
    """Pick 4 of 10; the picker reports the other 6 missing."""
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    response = complete(client, detail_id, 4, reason_code="DAMAGE")
    assert response.status_code == 200, response.json
    return response.json["data"]


def test_short_pick_holds_missing_units_in_place_pending_count(task_db, client, allocator):
    data = short_six(task_db, client)
    assert data["short_held_quantity"] == 6
    hold = task_db.get(m.Allocations, data["short_hold_allocation_id"])
    assert (hold.allocation_type, hold.status, hold.orderline_id, hold.quantity) == ("SHORT_HOLD", "ALLOCATED", None, 6)
    # The stock stays where it is; only its availability changes.
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST"), quantity(task_db, "SUSPENSE")) == (6, 4, 0)
    # Held stock is pending a count even though no count was requested.
    count = task_db.query(m.TaskHeader).filter_by(task_type="COUNT").one()
    assert count.details[0].from_location_id == "SOURCE"
    assert data["short_pick_count_task_id"] == count.id
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 6
    # The queued shortage cannot reserve the units the picker reported missing.
    report = allocator()
    assert (report["succeeded_count"], report["failed_count"]) == (0, 1)
    task_db.expire_all()
    assert reserved(task_db, "SOURCE") == reserved(task_db, "SOURCE", "SHORT_HOLD") == 6


def count_source(task_db, counted):
    from Web.engine.counts.service import submit_location_count

    count = task_db.query(m.TaskHeader).filter_by(task_type="COUNT").one()
    return submit_location_count(
        location_id="SOURCE", task_header_id=count.id, counted_by_user_id=19, count_mode="COUNT", reason_code="COUNT",
        lines=[{"product_id": "SKU", "owner_id": "OWNER", "counted_quantity": counted}],
    )


def test_count_that_finds_the_units_releases_the_hold(task_db, client, allocator):
    data = short_six(task_db, client)
    result = count_source(task_db, 6)
    assert result["released_short_hold_ids"] == [data["short_hold_allocation_id"]]
    task_db.expire_all()
    assert task_db.get(m.Allocations, data["short_hold_allocation_id"]).status == "RELEASED"
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "SUSPENSE")) == (6, 0)
    # Found stock is allocatable again, so the queued shortage now succeeds.
    task_db.query(m.AllocationQueue).one().status = m.QueueStatus.UNPROCESSED
    task_db.commit()
    assert allocator()["succeeded_count"] == 1
    task_db.expire_all()
    assert (reserved(task_db, "SOURCE"), reserved(task_db, "SOURCE", "SHORT_HOLD")) == (6, 0)


def test_count_that_confirms_the_loss_posts_held_units_to_suspense(task_db, client):
    data = short_six(task_db, client)
    result = count_source(task_db, 0)
    assert result["released_short_hold_ids"] == [data["short_hold_allocation_id"]]
    task_db.expire_all()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "SUSPENSE")) == (0, 6)
    assert reserved(task_db, "SOURCE") == 0


def test_short_pick_holds_only_units_no_other_order_holds(task_db, client):
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    task_db.get(m.Inventory, 100).quantity = 14
    task_db.add(m.Orderlines(id="OL2", order_id="ORDER", product_id="SKU", owner_id="OWNER", ordered_quantity=4, fulfilment_quantity=4))
    task_db.flush()
    task_db.add(m.Allocations(inventory_id=100, orderline_id="OL2", allocation_queue_id=queue_row(task_db, "OL2"), quantity=4, status="ALLOCATED", allocation_type="PICK"))
    task_db.commit()
    response = complete(client, detail_id, 4, reason_code="DAMAGE")
    assert response.status_code == 200, response.json
    assert response.json["data"]["short_held_quantity"] == 6
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 4)
    assert (reserved(task_db, "SOURCE"), reserved(task_db, "SOURCE", "SHORT_HOLD")) == (10, 6)


def test_short_pick_holds_the_whole_free_balance_not_just_the_shortage(task_db, client, allocator):
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    # 4 more units sit free in the same location (the pick's 10 are reserved).
    task_db.get(m.Inventory, 100).quantity = 14
    task_db.commit()
    response = complete(client, detail_id, 4, reason_code="DAMAGE")
    assert response.status_code == 200, response.json
    data = response.json["data"]
    # The picker was 6 short, but the location is empty: all 4 free units are held too.
    assert data["short_held_quantity"] == 10
    assert (reserved(task_db, "SOURCE"), reserved(task_db, "SOURCE", "SHORT_HOLD")) == (10, 10)
    # Nothing free remains for the queued shortage to take from this location.
    report = allocator()
    assert report["succeeded_count"] == 0
    task_db.expire_all()
    assert reserved(task_db, "SOURCE", "SHORT_HOLD") == 10


def test_batch_short_holds_missing_units(task_db, client):
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    response = client.post("/api/task-details/complete-batch", headers={"X-Handset-Token": "picker-token"},
                           json={"task_detail_ids": [detail_id], "user_id": 19, "actual_qty": 7, "reason_code": "DAMAGE",
                                 "to_location_id": "DEST"})
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert (data["short_held_quantity"], data["short_pick_count_task_created"]) == (3, True)
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (3, 7)
    assert reserved(task_db, "SOURCE", "SHORT_HOLD") == 3


def write_off(quantity_change, location_id="SOURCE"):
    from Web.engine.inventory.service import adjust_inventory

    return adjust_inventory(product_id="SKU", location_id=location_id, owner_id="OWNER", quantity_change=quantity_change,
                            reason_code="COUNT", reconciliation_mode="DIRECT")


def test_write_off_confirms_held_units_before_free_ones(task_db, client):
    data = short_six(task_db, client)
    task_db.get(m.Inventory, 100).quantity = 9  # 6 held, 3 free
    task_db.commit()
    result = write_off(-2)
    assert (result["released_short_hold_ids"], result["reallocated_allocation_ids"]) == ([data["short_hold_allocation_id"]], [])
    task_db.expire_all()
    assert quantity(task_db, "SOURCE") == 7
    # The write-off was 2 of the missing units: 4 are still held, the 3 free stay free.
    assert (reserved(task_db, "SOURCE"), reserved(task_db, "SOURCE", "SHORT_HOLD")) == (4, 4)


def test_reduction_into_untasked_allocation_requeues_the_line(task_db):
    configure_counting(task_db)
    allocation = m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=5, status="ALLOCATED", allocation_type="PICK")
    task_db.add(allocation)
    task_db.commit()
    result = write_off(-7)  # 5 free, so 2 come out of the allocation
    assert result["reallocated_allocation_ids"] == [allocation.id]
    task_db.expire_all()
    assert quantity(task_db, "SOURCE") == 3
    assert (task_db.get(m.Allocations, allocation.id).quantity, reserved(task_db, "SOURCE")) == (3, 3)
    queued = task_db.query(m.AllocationQueue).one()
    assert (queued.orderline_id, queued.requested_quantity, queued.status) == ("OL", 7, m.QueueStatus.UNPROCESSED)


def test_reduction_takes_back_unpicked_task_work(task_db, client):
    configure_counting(task_db)
    header_id, detail_id = seed_task(task_db)  # all 10 allocated to a pick nobody has started
    allocation_id = task_db.get(m.TaskDetail, detail_id).allocation_id
    result = write_off(-3)
    assert result["reallocated_allocation_ids"] == [allocation_id]
    task_db.expire_all()
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (quantity(task_db, "SOURCE"), task_db.get(m.Allocations, allocation_id).quantity) == (7, 7)
    assert (detail.planned_quantity, detail.status, task_db.get(m.TaskHeader, header_id).status) == (7, "RELEASED", "IN_PROGRESS")
    queued = task_db.query(m.AllocationQueue).one()
    assert (queued.orderline_id, queued.requested_quantity) == ("OL", 3)
    # A picker still holding the old quantity is told the task changed.
    response = complete(client, detail_id, 10)
    assert response.status_code == 409 and "may have changed" in response.json["message"]


def test_writing_off_all_task_stock_cancels_the_pick(task_db, client):
    configure_counting(task_db)
    header_id, detail_id = seed_task(task_db)
    allocation_id = task_db.get(m.TaskDetail, detail_id).allocation_id
    write_off(-10)
    task_db.expire_all()
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (detail.status, detail.planned_quantity, task_db.get(m.TaskHeader, header_id).status) == ("CANCELLED", 0, "CANCELLED")
    assert task_db.get(m.Allocations, allocation_id).status == "RELEASED"
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 10
    response = complete(client, detail_id, 10)
    assert response.status_code == 409 and "pick was cancelled" in response.json["message"]


def test_untasked_reservations_are_taken_before_task_work(task_db):
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    task_db.get(m.Inventory, 100).quantity = 14
    task_db.add(m.Orderlines(id="OL2", order_id="ORDER", product_id="SKU", owner_id="OWNER", ordered_quantity=4, fulfilment_quantity=4))
    task_db.flush()
    untasked = m.Allocations(inventory_id=100, orderline_id="OL2", allocation_queue_id=queue_row(task_db, "OL2"), quantity=4, status="ALLOCATED", allocation_type="PICK")
    task_db.add(untasked)
    task_db.commit()
    write_off(-3)
    task_db.expire_all()
    assert (task_db.get(m.Allocations, untasked.id).quantity, task_db.get(m.TaskDetail, detail_id).planned_quantity) == (1, 10)


def test_partly_picked_task_keeps_its_picked_units(task_db, client):
    configure_counting(task_db)
    header_id, detail_id = seed_task(task_db)
    assert complete(client, detail_id, 4).status_code == 200
    task_db.expire_all()
    picked = task_db.query(m.Allocations).join(m.Inventory).filter(m.Inventory.location_id == "DEST").one()
    assert (picked.status, picked.quantity) == ("COMMITTED", 4)
    write_off(-6)  # the 6 still to pick are gone
    task_db.expire_all()
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (detail.planned_quantity, detail.actual_quantity, detail.status) == (4, 4, "COMPLETE")
    header = task_db.get(m.TaskHeader, header_id)
    assert (header.status, header.completed_at is not None) == ("COMPLETE", True)
    assert task_db.get(m.Allocations, picked.id).status == "COMMITTED"
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 6


def test_committed_stock_cannot_be_written_off(task_db, client):
    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    assert complete(client, detail_id, 10).status_code == 200
    with pytest.raises(ValueError, match="picked or packed"):
        write_off(-1, location_id="DEST")
    task_db.rollback()
    assert quantity(task_db, "DEST") == 10
    # Only seed_task's closed link row exists; nothing was requeued.
    assert task_db.query(m.AllocationQueue).one().status == m.QueueStatus.COMPLETED


def test_reduction_does_not_wait_for_a_pick_in_flight(task_db):
    """A pick holding the task detail makes the write-off fail fast, not deadlock."""
    from sqlalchemy.orm import Session as OrmSession

    configure_counting(task_db)
    _, detail_id = seed_task(task_db)
    with OrmSession(task_db.get_bind()) as picker:
        picker.query(m.TaskDetail).filter_by(id=detail_id).with_for_update().one()
        with pytest.raises(ValueError, match="try again"):
            write_off(-1)
        picker.rollback()
    task_db.rollback()
    assert quantity(task_db, "SOURCE") == 10


def test_count_that_cuts_untasked_allocations_posts_and_requeues(task_db):
    from Web.engine.counts.service import submit_location_count

    configure_counting(task_db)
    allocation = m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=8, status="ALLOCATED", allocation_type="PICK")
    task_db.add(allocation)
    task_db.commit()
    # Only 5 found: 2 free units and 3 of the allocated ones are gone.
    submit_location_count(location_id="SOURCE", counted_by_user_id=19, count_mode="COUNT", reason_code="COUNT",
                          lines=[{"product_id": "SKU", "owner_id": "OWNER", "counted_quantity": 5}])
    task_db.expire_all()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "SUSPENSE")) == (5, 5)
    assert task_db.get(m.Allocations, allocation.id).quantity == 5
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 5


def test_reallocation_refreshes_order_status(task_db, monkeypatch):
    from Web.engine import lifecycle

    refreshed = []
    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", lambda ids: refreshed.append(list(ids)))
    configure_counting(task_db)
    task_db.add(m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=10, status="ALLOCATED", allocation_type="PICK"))
    task_db.commit()
    write_off(-1)
    assert refreshed == [["OL"]]


def test_out_lock_keeps_holds_and_requeues_released_lines(task_db, monkeypatch):
    from Web.engine import lifecycle
    from Web.engine.location_lock import _prepare_out_lock_allocations

    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", lambda *_: None)
    hold = m.Allocations(inventory_id=100, quantity=2, status="ALLOCATED", allocation_type="SHORT_HOLD")
    pick = m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=5, status="ALLOCATED", allocation_type="PICK")
    task_db.add_all([hold, pick])
    task_db.commit()
    assert _prepare_out_lock_allocations(task_db, ["SOURCE"]) == [pick.id]
    task_db.commit()
    task_db.expire_all()
    assert (task_db.get(m.Allocations, hold.id).status, task_db.get(m.Allocations, pick.id).status) == ("ALLOCATED", "RELEASED")
    queued = task_db.query(m.AllocationQueue).one()
    assert (queued.orderline_id, queued.requested_quantity) == ("OL", 10)


def test_dynamic_replenishment_counts_held_units_as_present(task_db, monkeypatch):
    import importlib

    replen = importlib.import_module("Web.engine.movement.generate_replenishments")

    monkeypatch.setattr(replen, "_get_eligible_dynamic_location_ids", lambda **_: ["SOURCE"])
    task_db.add_all([
        m.Allocations(inventory_id=100, quantity=6, status="ALLOCATED", allocation_type="SHORT_HOLD"),
        m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=2, status="ALLOCATED", allocation_type="PICK"),
    ])
    task_db.commit()
    # 10 on hand less the 2 reserved for an order; the 6 held stay counted.
    assert replen._sum_dynamic_current_quantity("SKU", "OWNER") == 8


def test_inventory_api_reports_held_units_apart_from_allocated(task_db):
    from Web.api.inventory import _load_inventory_rows_by_ids

    task_db.add_all([
        m.Allocations(inventory_id=100, quantity=6, status="ALLOCATED", allocation_type="SHORT_HOLD"),
        m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(task_db, "OL"), quantity=2, status="ALLOCATED", allocation_type="PICK"),
    ])
    task_db.commit()
    row = _load_inventory_rows_by_ids([100])[0]
    assert (row.allocated_quantity, row.held_quantity, row.unallocated_quantity) == (2, 6, 2)


def spare_stock(session, quantity=5):
    """Free stock of the same product in another pick location."""
    session.add(m.Inventory(id=101, product_id="SKU", owner_id="OWNER", quantity=quantity, location_id="DEST"))
    session.commit()


def test_taken_back_line_is_allocated_again_after_commit(task_db, allocator):
    from Web.engine.allocation.immediate import reallocate_orderlines

    configure_counting(task_db)
    seed_task(task_db)
    spare_stock(task_db)
    result = write_off(-3)  # commits; the line needs 3 more units
    assert result["requeued_orderline_ids"] == ["OL"]
    reallocate_orderlines(result["requeued_orderline_ids"])
    task_db.expire_all()
    replacement = task_db.query(m.Allocations).filter_by(inventory_id=101).one()
    assert (replacement.orderline_id, replacement.quantity, replacement.status) == ("OL", 3, "ALLOCATED")
    assert task_db.query(m.AllocationQueue).one().status == m.QueueStatus.COMPLETED


def test_reallocation_runs_only_the_given_lines(task_db, allocator):
    from Web.engine.allocation.immediate import reallocate_orderlines

    configure_counting(task_db)
    seed_task(task_db)
    spare_stock(task_db)
    # Another line of the same order waits in the queue; reallocating OL must not run it.
    task_db.add(m.Orderlines(id="OL2", order_id="ORDER", product_id="SKU", owner_id="OWNER", ordered_quantity=1, fulfilment_quantity=1))
    task_db.flush()
    task_db.add(m.AllocationQueue(orderline_id="OL2", product_id="SKU", owner_id="OWNER", requested_quantity=1,
                                  allocation_type="PICK", status=m.QueueStatus.UNPROCESSED))
    task_db.commit()
    reallocate_orderlines(write_off(-3)["requeued_orderline_ids"])
    task_db.expire_all()
    statuses = {row.orderline_id: row.status for row in task_db.query(m.AllocationQueue)}
    assert statuses == {"OL": m.QueueStatus.COMPLETED, "OL2": m.QueueStatus.UNPROCESSED}


def test_nothing_to_reallocate_is_a_no_op(task_db):
    from Web.engine.allocation.immediate import reallocate_orderlines

    assert reallocate_orderlines([]) is None
    assert reallocate_orderlines(None) is None


def wave_task(session):
    _, detail_id = seed_task(session, status="RELEASED")
    session.add_all([
        m.Waves(id=121, name="A", wave_strategy_id="strategy", released_at=m.utc_now()),
        m.WaveOrderlines(wave_id=121, orderline_id="OL", quantity=10),
    ])
    session.flush()
    link_task_to_wave(session, detail_id, 121)
    return detail_id


def test_reallocation_in_a_clustered_wave_requests_clustering(task_db, allocator):
    from Web.engine.allocation.immediate import reallocate_orderlines

    configure_counting(task_db)
    detail_id = wave_task(task_db)
    spare_stock(task_db)
    result = reallocate_orderlines(write_off(-3)["requeued_orderline_ids"])
    assert result["clustering_requested_wave_ids"] == [121]
    task_db.expire_all()
    replacement = task_db.query(m.Allocations).filter_by(inventory_id=101).one()
    assert (replacement.quantity, replacement.wave_assignment_id) == (3, task_db.get(m.TaskDetail, detail_id).wave_assignment_id)
    assert task_db.get(m.Waves, 121).clustering_requested_at is not None


def test_line_still_short_of_stock_does_not_request_clustering(task_db, allocator):
    from Web.engine.allocation.immediate import reallocate_orderlines

    configure_counting(task_db)
    wave_task(task_db)
    result = reallocate_orderlines(write_off(-3)["requeued_orderline_ids"])  # no spare stock anywhere
    assert result["clustering_requested_wave_ids"] == []
    task_db.expire_all()
    assert task_db.get(m.Waves, 121).clustering_requested_at is None
    assert task_db.query(m.AllocationQueue).one().requested_quantity == 3


def test_manual_deallocation_needs_force_for_pick_work(task_db):
    from Web.engine.inventory.service import deallocate_allocation

    _, detail_id = seed_task(task_db)
    with pytest.raises(ValueError, match="open task detail"):
        deallocate_allocation(task_db.get(m.TaskDetail, detail_id).allocation_id)
    task_db.expire_all()
    assert task_db.get(m.TaskDetail, detail_id).status == "RELEASED"


def test_forced_deallocation_cancels_the_pick_and_holds_the_line(task_db, monkeypatch):
    from Web.engine import lifecycle
    from Web.engine.inventory.service import deallocate_allocation

    monkeypatch.setattr(lifecycle, "recompute_for_orderlines", lambda *_: None)
    header_id, detail_id = seed_task(task_db)
    allocation_id = task_db.get(m.TaskDetail, detail_id).allocation_id
    result = deallocate_allocation(allocation_id, force=True)
    # A supervisor's release holds the line until someone releases it.
    assert (result["held_orderline_ids"], result["requeued_orderline_ids"]) == (["OL"], [])
    task_db.expire_all()
    assert task_db.get(m.Allocations, allocation_id).status == "RELEASED"
    assert (task_db.get(m.TaskDetail, detail_id).status, task_db.get(m.TaskHeader, header_id).status) == ("CANCELLED", "CANCELLED")
    row = task_db.query(m.AllocationQueue).one()
    assert (row.status, row.requested_quantity) == (m.QueueStatus.HELD, 10)


def test_manual_deallocation_refuses_picked_stock(task_db, client):
    from Web.engine.inventory.service import AllocationCommittedError, deallocate_allocation

    _, detail_id = seed_task(task_db)
    assert complete(client, detail_id, 10).status_code == 200
    picked = task_db.query(m.Allocations).filter_by(status="COMMITTED").one()
    with pytest.raises(AllocationCommittedError):
        deallocate_allocation(picked.id, force=True)
    task_db.expire_all()
    assert task_db.get(m.Allocations, picked.id).status == "COMMITTED"


# --- Replenishment dispatch, claim and source fixes -------------------------

def test_handset_skips_another_replenishers_in_progress_task(task_db, client, monkeypatch):
    other_header, other_detail = seed_task(task_db, task_type="REPLENISHMENT", status="IN_PROGRESS", user_id=20)
    mine_header, mine_detail = seed_task(task_db, task_type="REPLENISHMENT", status="RELEASED", user_id=None)
    task_db.get(m.TaskHeader, other_header).priority = 99  # Would win dispatch if not filtered out.
    task_db.get(m.Inventory, 100).quantity = 20  # Stock for both tasks.
    task_db.commit()
    screen, requests = run_handset(monkeypatch, client, ["Next", "Next", "10", "Next"])
    assert [row[0] for row in requests] == ["/api/tasks/claim", f"/api/task-details/{mine_detail}/complete"]
    assert task_db.get(m.TaskDetail, mine_detail).status == "COMPLETE"
    assert task_db.get(m.TaskDetail, other_detail).actual_quantity == 0
    assert task_db.get(m.TaskHeader, other_header).user_id == 20
    assert screen.alert.call_args_list[-1].args[0] == "No move tasks found"


def test_detail_dispatch_prefers_the_operators_own_in_progress_task(task_db, client):
    released_header, _ = seed_task(task_db, task_type="REPLENISHMENT", status="RELEASED", user_id=None)
    mine_header, mine_detail = seed_task(task_db, task_type="REPLENISHMENT", status="IN_PROGRESS", user_id=19)
    task_db.get(m.TaskHeader, released_header).priority = 99
    task_db.commit()
    response = client.get("/api/tasks/next", headers={"X-Handset-Token": "picker-token"}, query_string={
        "unit": "detail", "filter[task_type]": "REPLENISHMENT", "filter[user_id]": 19, "prefer": "in_progress",
    })
    assert response.status_code == 200, response.json
    assert response.json["data"]["task_detail"]["id"] == mine_detail
    # Without a filter the authenticated operator is used, never someone else's work.
    response = client.get("/api/tasks/next", headers={"X-Handset-Token": "other-token"}, query_string={
        "unit": "detail", "filter[task_type]": "REPLENISHMENT",
    })
    assert response.status_code == 200, response.json
    assert response.json["data"]["task_header"]["id"] == released_header


def test_handset_directs_to_the_allocations_live_source(task_db, client, monkeypatch):
    task_db.add(m.Locations(id="MOVED", location_type_id="BIN"))
    task_db.get(m.Inventory, 100).location_id = "MOVED"
    task_db.commit()
    _, detail_id = seed_task(task_db, task_type="REPLENISHMENT", status="RELEASED", user_id=None)
    screen, _ = run_handset(monkeypatch, client, ["Next", "Next", "10", "Next"])
    prompts = [call.args[0] for call in screen.handset_input.call_args_list]
    assert prompts[0] == "Go to From Location: MOVED"
    assert quantity(task_db, "DEST") == 10
    assert task_db.get(m.TaskDetail, detail_id).status == "COMPLETE"


def test_lifecycle_refresh_database_error_does_not_abort_the_pick(task_db, client, monkeypatch):
    from sqlalchemy import text

    def failing_refresh(_header_ids):
        db.session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(service, "recompute_for_tasks", service._safe_recompute_for_tasks)
    monkeypatch.setattr(service, "_lifecycle_recompute_for_tasks", failing_refresh)
    _, detail_id = seed_task(task_db)

    response = complete(client, detail_id, 2)

    assert response.status_code == 200, response.json
    task_db.expire_all()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (8, 2)
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 2


def test_pick_into_a_location_held_by_another_move_answers_409(task_db, client):
    from sqlalchemy import text

    _, detail_id = seed_task(task_db)
    other = sessionmaker(bind=task_db.get_bind())()
    try:
        other.execute(text("SELECT id FROM wms.locations WHERE id = 'DEST' FOR UPDATE"))
        response = complete(client, detail_id, 2)
    finally:
        other.rollback()
        other.close()

    assert response.status_code == 409, response.json
    assert "being changed by another operation" in response.json["message"]
    task_db.expire_all()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 0)
