"""Dispatch holds, loaded relocation, and concurrent counts in disposable schemas."""
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event

import pytest
from sqlalchemy import func
from sqlalchemy.schema import CreateTable

from Web.engine.counts import service as counts
from Web.engine.inventory import service as inventory
from Web.engine.journeys import service as journeys
from Web.engine.shipping import service as shipping
from Web.models import (
    Allocations, Containers, CountResult, CountSubmission, GlobalSettings, Inventory, Journeys,
    LocationLocks, Locations, LocationTypes, OutboundShipmentLines, OutboundShipments,
    ReasonCode, ReasonCodeType, ReasonCodeTypeLink, TaskDetail, TaskHeader,
)
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db, reserve

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL test schema")


@pytest.fixture
def controls_db(stock_db):
    with stock_db.get_bind().begin() as connection:
        for model in (Journeys, CountResult, CountSubmission, ReasonCode, ReasonCodeType, ReasonCodeTypeLink):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    return stock_db


def register(session, *, journey=False, nested=False):
    if nested:
        session.add(Containers(id="CHILD", parent_container_id="TOTE"))
        session.flush()
        session.query(Inventory).one().container_id = "CHILD"
        session.commit()
        row = session.query(Inventory).one()
        session.add(Allocations(inventory_id=row.id, orderline_id="OL", quantity=10, status="ALLOCATED",
                                allocation_queue_id=queue_row(session, "OL", row.product_id, row.owner_id)))
        session.commit()
    else:
        reserve(session, 10)
    shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    if journey:
        session.add(Journeys(id="JOURNEY", reference="JOURNEY", status="LOADED", dock_location_id="SOURCE"))
        session.get(OutboundShipments, "SHIP").journey_id = "JOURNEY"
        session.get(Containers, "TOTE").planned_outbound_shipment_id = "SHIP"
        session.commit()


@pytest.mark.parametrize("journey", [False, True])
def test_dispatch_rechecks_out_hold_applied_after_registration(controls_db, journey):
    session = controls_db
    register(session, journey=journey)
    # These are already allocated shipment goods: a location policy must still
    # block dispatch even when allocation rows remain active.
    hold = LocationLocks(reason_code="HOLD", comment="Dispatch hold", in_lock=False, out_lock=True, status="ACTIVE")
    session.add(hold)
    session.flush()
    session.get(Locations, "SOURCE").location_lock_id = hold.id
    session.commit()
    with pytest.raises(ValueError, match="OUT lock"):
        if journey:
            journeys._dispatch(session.get(Journeys, "JOURNEY"))
        else:
            shipping.ship_outbound_shipment("SHIP")
    session.rollback()
    assert session.query(Inventory).one().quantity == 10
    assert session.query(Allocations).one().quantity == 10
    assert session.query(OutboundShipmentLines).one().status == "OPEN"
    assert session.get(OutboundShipments, "SHIP").status == "OPEN"
    if journey:
        assert session.get(Journeys, "JOURNEY").status == "LOADED"


@pytest.mark.parametrize("nested", [False, True])
def test_loaded_allocation_requires_directed_unloading(controls_db, monkeypatch, nested):
    session = controls_db
    register(session, journey=True, nested=nested)
    allocation_id = session.query(Allocations.id).scalar()
    with pytest.raises(ValueError, match="directed unloading"):
        inventory.move_allocated(allocation_id, 4, "DEST", auto_commit=False)
    session.rollback()
    assert session.query(Allocations).one().quantity == 10
    assert session.query(Inventory).one().location_id == "SOURCE"
    assert session.query(OutboundShipmentLines).one().status == "OPEN"
    # The authorized path deregisters the loaded carton before moving it.
    monkeypatch.setattr(journeys, "get_journey_snapshot", lambda _id: {})
    result = journeys.unload_journey_container("JOURNEY", "TOTE", to_location_id="DEST")
    assert result["status"] == "UNLOADED"
    assert session.query(Inventory).one().location_id == "DEST"
    assert session.query(Allocations).one().quantity == 10
    assert session.get(Journeys, "JOURNEY").status == "RELEASED"
    assert session.get(Journeys, "JOURNEY").loaded_at is None
    assert session.query(OutboundShipmentLines).count() == 0


@pytest.mark.parametrize("initial_quantity", [0, 3])
def test_concurrent_counts_use_serialized_snapshot_and_create_tasks(controls_db, monkeypatch, initial_quantity):
    session = controls_db
    session.add(LocationTypes(id="SUSPENSE", allow_negative_inventory=True))
    session.add(Locations(id="SUSPENSE", location_type_id="SUSPENSE"))
    session.add(GlobalSettings(key=inventory.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value="SUSPENSE"))
    session.add(ReasonCode(code="COUNT", description="Count adjustment"))
    session.add(ReasonCodeType(code="ADJUSTMENT_POSITIVE", description="Positive adjustment"))
    session.add(ReasonCodeTypeLink(reason_code="COUNT", type_code="ADJUSTMENT_POSITIVE"))
    if initial_quantity:
        session.add(Inventory(product_id="OTHER", owner_id="OWNER", quantity=initial_quantity, location_id="DEST"))
    session.commit()

    first_snapshot = Event()
    allow_commit = Event()
    second_started = Event()
    original_snapshot = counts._build_expected_quantity_by_key

    def pause_first_snapshot(*args, **kwargs):
        snapshot = original_snapshot(*args, **kwargs)
        if not first_snapshot.is_set():
            first_snapshot.set()
            assert allow_commit.wait(10), "first count not released"
        return snapshot

    monkeypatch.setattr(counts, "_build_expected_quantity_by_key", pause_first_snapshot)

    def submit(second=False):
        try:
            if second:
                second_started.set()
            return counts.submit_location_count(
                location_id="DEST", lines=[{"product_id": "OTHER", "owner_id": "OWNER", "counted_quantity": 5}],
                counted_by_user_id=1, count_mode="COUNT", reason_code="COUNT",
            )
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit)
        assert first_snapshot.wait(10)
        second = pool.submit(submit, True)
        try:
            assert second_started.wait(10)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.3)
        finally:
            allow_commit.set()
        first.result(timeout=15)
        second.result(timeout=15)
    session.expire_all()
    assert session.query(func.sum(Inventory.quantity)).filter(Inventory.location_id == "DEST").scalar() == 5
    results = session.query(CountResult).order_by(CountResult.id).all()
    assert [row.expected_quantity for row in results] == [initial_quantity, 5]
    assert [row.variance_quantity for row in results] == [5 - initial_quantity, 0]
    assert session.query(TaskHeader).count() == 2
    assert {row.status for row in session.query(TaskHeader)} == {"COMPLETE"}
    assert {row.status for row in session.query(TaskDetail)} == {"COMPLETE"}


def test_dispatch_refreshes_hold_after_location_lock_wait(controls_db):
    session = controls_db
    register(session)
    primed = Event()
    start_dispatch = Event()

    def dispatch():
        try:
            # Cache the unlocked policy before another transaction changes it.
            assert session.get(Locations, "SOURCE").location_lock is None
            primed.set()
            assert start_dispatch.wait(10)
            with pytest.raises(ValueError, match="OUT lock"):
                shipping.ship_outbound_shipment("SHIP")
        finally:
            session.rollback()
            session.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(dispatch)
        assert primed.wait(10)
        hold = LocationLocks(reason_code="HOLD", comment="Concurrent hold", in_lock=False, out_lock=True, status="ACTIVE")
        session.add(hold)
        session.flush()
        session.get(Locations, "SOURCE").location_lock_id = hold.id
        session.flush()
        start_dispatch.set()
        try:
            with pytest.raises(TimeoutError):
                future.result(timeout=0.3)
        finally:
            session.commit()
        future.result(timeout=10)
    assert session.query(Inventory).one().quantity == 10
    assert session.get(OutboundShipments, "SHIP").status == "OPEN"


@pytest.mark.parametrize("force", [False, True])
def test_relocation_endpoint_cannot_override_loaded_container(controls_db, monkeypatch, force):
    from flask import Flask
    from flask_smorest import Api
    from Web.api import allocations, auth_utils

    register(controls_db, journey=True)
    allocation_id = controls_db.query(Allocations.id).scalar()
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE="UAT", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
    api = Api(app)
    api.register_blueprint(allocations.blp)
    def authenticated_integration():
        from flask import g
        g.api_key_name = "stock-test-integration"
        g.audit_actor = {}
        return True
    monkeypatch.setattr(auth_utils, "validate_session_or_api_key", authenticated_integration)
    response = app.test_client().post(f"/api/allocations/{allocation_id}/relocate", json={
        "to_location_id": "DEST", "quantity": 4, "force": force,
    })
    assert response.status_code == 400, response.get_json()
    assert "directed unloading" in response.get_json()["message"]
    controls_db.expire_all()
    assert controls_db.query(Inventory).one().quantity == 10
    assert controls_db.query(Inventory).one().location_id == "SOURCE"
    assert controls_db.query(Allocations).one().quantity == 10


def test_allocation_cannot_be_added_to_loaded_destination(controls_db):
    session = controls_db
    register(session, journey=True)
    loose = Inventory(product_id="OTHER", owner_id="OWNER", quantity=2, location_id="DEST")
    session.add(loose)
    session.flush()
    allocation = Allocations(inventory_id=loose.id, orderline_id="OL", quantity=2, status="ALLOCATED",
                             allocation_queue_id=queue_row(session, "OL", loose.product_id, loose.owner_id))
    session.add(allocation)
    session.commit()
    with pytest.raises(ValueError, match="directed unloading"):
        inventory.move_allocated(allocation.id, 2, "SOURCE", "TOTE")
    session.rollback()
    assert session.get(Inventory, loose.id).location_id == "DEST"
    assert session.get(Inventory, loose.id).container_id is None


def test_unloaded_allocation_can_still_be_relocated(controls_db):
    reserve(controls_db, 10)
    allocation_id = controls_db.query(Allocations.id).scalar()
    result = inventory.move_allocated(allocation_id, 4, "DEST")
    assert result["moved_quantity"] == 4
    assert sorted((row.location_id, row.quantity) for row in controls_db.query(Inventory)) == [("DEST", 4), ("SOURCE", 6)]
    assert sorted(row.quantity for row in controls_db.query(Allocations)) == [4, 6]


def test_relocation_does_not_deadlock_with_concurrent_container_operation(controls_db):
    session = controls_db
    reserve(session, 10)
    allocation_id = session.query(Allocations.id).scalar()
    session.query(Containers).filter_by(id="TOTE").with_for_update().one()

    def relocate():
        try:
            with pytest.raises(ValueError, match="another operation"):
                inventory.move_allocated(allocation_id, 4, "DEST")
        finally:
            session.rollback()
            session.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(relocate)
        try:
            # The container remains locked for the whole attempt. Returning a
            # retryable error releases allocation locks for the loading worker.
            future.result(timeout=5)
            session.query(Allocations).filter_by(id=allocation_id).with_for_update(nowait=True).one()
        finally:
            session.rollback()
    assert session.query(Inventory).one().location_id == "SOURCE"
    assert session.query(Allocations).one().quantity == 10
