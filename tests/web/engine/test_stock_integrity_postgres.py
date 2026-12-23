"""Stock-review regressions. STOCK_POSTGRES_TESTS=1 uses disposable schemas."""
import os
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import func, text

from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.shipping import service as shipping
from Web.engine.journeys import service as journeys
from Web.models import (
    Allocations, Containers, GlobalSettings, Inventory, Journeys, Locations,
    LocationTypes, OutboundShipments, OutboundShipmentLines,
    ReasonCode, ReasonCodeType, ReasonCodeTypeLink,
)
from tests.web.engine.test_stock_regressions_postgres import stock_db, reserve
from tests.web.engine.test_stock_controls_postgres import controls_db, register

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL")


@pytest.fixture(autouse=True)
def stock_foreign_keys(stock_db):
    # Retain the production references relevant to movement and hierarchy locks.
    with stock_db.get_bind().begin() as connection:
        connection.execute(text("ALTER TABLE wms.containers ADD FOREIGN KEY (parent_container_id) REFERENCES wms.containers(id)"))
        connection.execute(text("ALTER TABLE wms.inventory ADD FOREIGN KEY (container_id) REFERENCES wms.containers(id)"))
        connection.execute(text("ALTER TABLE wms.inventory ADD FOREIGN KEY (location_id) REFERENCES wms.locations(id)"))
        connection.execute(text("ALTER TABLE wms.inventory ADD FOREIGN KEY (receipt_id) REFERENCES wms.inbound_receipts(id)"))
        connection.execute(text("ALTER TABLE wms.allocations ADD FOREIGN KEY (inventory_id) REFERENCES wms.inventory(id)"))


def setup_adjustment(session):
    session.add_all([
        LocationTypes(id="SUSPENSE", allow_negative_inventory=True, merge_inventory_entries=True),
        Locations(id="SUSPENSE", location_type_id="SUSPENSE"),
        GlobalSettings(key=inventory.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value="SUSPENSE"),
        ReasonCode(code="COUNT", description="Count adjustment"),
        ReasonCodeType(code="ADJUSTMENT_NEGATIVE", description="Negative adjustment"),
        ReasonCodeType(code="ADJUSTMENT_POSITIVE", description="Positive adjustment"),
        ReasonCodeTypeLink(reason_code="COUNT", type_code="ADJUSTMENT_NEGATIVE"),
        ReasonCodeTypeLink(reason_code="COUNT", type_code="ADJUSTMENT_POSITIVE"),
    ])
    session.commit()


def adjustment_args(delta=-2):
    return dict(product_id="SKU", owner_id="OWNER", location_id="SOURCE", container_id="TOTE",
                quantity_change=delta, reason_code="COUNT", reconciliation_mode="SUSPEND", expiry_date=date(2027, 1, 1))


@pytest.mark.parametrize("delta", [-2, 2])
@pytest.mark.parametrize("failed_merge", [1, 2])
def test_adjustment_and_both_merges_are_atomic(controls_db, monkeypatch, delta, failed_merge):
    session = controls_db
    setup_adjustment(session)
    real_merge = inventory.merge_inventory_records
    calls = []

    def failing_merge(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == failed_merge:
            raise RuntimeError("Simulated merge failure")
        return real_merge(*args, **kwargs)

    monkeypatch.setattr(inventory, "merge_inventory_records", failing_merge)
    with pytest.raises(RuntimeError, match="Simulated merge failure"):
        inventory.adjust_inventory(**adjustment_args(delta))
    session.remove()
    assert session.query(Inventory.quantity).filter_by(location_id="SOURCE").scalar() == 10
    assert session.query(Inventory).filter_by(location_id="SUSPENSE").count() == 0
    monkeypatch.setattr(inventory, "merge_inventory_records", real_merge)
    inventory.adjust_inventory(**adjustment_args(delta))
    session.remove()
    assert session.query(Inventory.quantity).filter_by(location_id="SOURCE").scalar() == 10 + delta
    assert session.query(func.sum(Inventory.quantity)).filter_by(location_id="SUSPENSE").scalar() == -delta
    assert session.query(func.sum(Inventory.quantity)).scalar() == 10


@pytest.mark.parametrize("nested", [False, True])
def test_loose_move_cannot_split_container_hierarchy(stock_db, nested):
    if nested:
        stock_db.add(Containers(id="CHILD", parent_container_id="TOTE"))
        stock_db.commit()
    with pytest.raises(ValueError, match="split a container hierarchy"):
        inventory.move_loose("SOURCE", "SKU", "DEST", 4, owner_id="OWNER",
                             from_container="TOTE", to_container="CHILD" if nested else "TOTE")
    stock_db.remove()
    assert [(row.location_id, row.quantity, row.container_id) for row in stock_db.query(Inventory)] == [("SOURCE", 10, "TOTE")]


@pytest.mark.parametrize("destination", [None, "NEW-TOTE", "TOTE"])
def test_valid_loose_moves_preserve_stock(stock_db, destination):
    amount = 10 if destination == "TOTE" else 4
    inventory.move_loose("SOURCE", "SKU", "DEST", amount, owner_id="OWNER", from_container="TOTE", to_container=destination)
    stock_db.remove()
    assert stock_db.query(func.sum(Inventory.quantity)).scalar() == 10
    moved = stock_db.query(Inventory).filter_by(location_id="DEST").one()
    assert (moved.quantity, moved.container_id) == (amount, destination)


def test_allocated_move_also_cannot_split_container(stock_db):
    reserve(stock_db, 4)
    allocation_id = stock_db.query(Allocations.id).scalar()
    with pytest.raises(ValueError, match="split a container hierarchy"):
        inventory.move_allocated(allocation_id, 4, "DEST", to_container="TOTE")
    stock_db.rollback()
    assert stock_db.query(Inventory).one().quantity == 10
    assert stock_db.query(Inventory).one().location_id == "SOURCE"


@pytest.mark.parametrize("journey", [False, True])
@pytest.mark.parametrize("same_row", [False, True])
def test_dispatch_rechecks_all_current_contents(controls_db, journey, same_row):
    session = controls_db
    register(session, journey=journey)
    # Emulate previously added stock, including data created before these guards.
    if same_row:
        session.query(Inventory).one().quantity += 3
    else:
        session.add(Inventory(product_id="OTHER", owner_id="OWNER", quantity=3, container_id="TOTE", location_id="SOURCE"))
    session.commit()
    with pytest.raises(ValueError, match="not registered on this shipment"):
        if journey:
            journeys._dispatch(session.get(Journeys, "JOURNEY"))
        else:
            shipping.ship_outbound_shipment("SHIP")
    session.rollback()
    assert session.query(func.sum(Inventory.quantity)).scalar() == 13
    assert session.get(OutboundShipments, "SHIP").status == "OPEN"
    assert session.query(OutboundShipmentLines).one().status == "OPEN"
    assert session.query(Allocations).one().quantity == 10


def test_receipt_after_registration_requires_reregistration(stock_db):
    reserve(stock_db, 10)
    shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    receiving.receive("OTHER", 3, "SOURCE", owner_id="OWNER", container="TOTE")
    with pytest.raises(ValueError, match="not registered on this shipment"):
        shipping.ship_outbound_shipment("SHIP")
    stock_db.rollback()
    assert stock_db.query(func.sum(Inventory.quantity)).scalar() == 13


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("writer", ["move", "receipt", "adjustment"])
def test_loaded_container_rejects_content_writers(controls_db, writer, nested):
    session = controls_db
    register(session, journey=True, nested=nested)
    container_id = "CHILD" if nested else "TOTE"
    session.add(Inventory(product_id="OTHER", owner_id="OWNER", location_id="DEST", quantity=3))
    session.commit()
    if writer == "adjustment":
        setup_adjustment(session)
    with pytest.raises(ValueError, match="directed unloading"):
        if writer == "move":
            inventory.move_loose("DEST", "OTHER", "SOURCE", 3, owner_id="OWNER", to_container=container_id)
        elif writer == "receipt":
            receiving.receive("OTHER", 3, "SOURCE", owner_id="OWNER", container=container_id)
        else:
            args = adjustment_args(2)
            args["container_id"] = container_id
            inventory.adjust_inventory(**args)
    session.rollback()
    assert session.query(Inventory.quantity).filter_by(product_id="OTHER").scalar() == 3
    assert session.query(Inventory).filter_by(product_id="OTHER").one().location_id == "DEST"
    assert session.query(func.sum(Inventory.quantity)).scalar() == 13


@pytest.mark.parametrize("writer", ["move", "receipt", "adjustment"])
def test_dispatch_blocks_concurrent_addition_to_carton(controls_db, monkeypatch, writer):
    session = controls_db
    if writer == "adjustment":
        setup_adjustment(session)
    reserve(session, 10)
    shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    session.add(Inventory(product_id="OTHER", owner_id="OWNER", location_id="DEST", quantity=3))
    session.commit()
    validated = Event()
    allow_commit = Event()
    original = shipping._set_orderline_shipped_flags

    def pause(*args):
        validated.set()
        assert allow_commit.wait(10)
        return original(*args)

    monkeypatch.setattr(shipping, "_set_orderline_shipped_flags", pause)

    def dispatch():
        try:
            return shipping.ship_outbound_shipment("SHIP")
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(dispatch)
        assert validated.wait(10)
        try:
            with pytest.raises(ValueError, match="being changed"):
                if writer == "move":
                    inventory.move_loose("DEST", "OTHER", "SOURCE", 3, owner_id="OWNER", to_container="TOTE")
                elif writer == "receipt":
                    receiving.receive("OTHER", 3, "SOURCE", owner_id="OWNER", container="TOTE")
                else:
                    inventory.adjust_inventory(**adjustment_args(2))
        finally:
            session.rollback()
            allow_commit.set()
        assert future.result(timeout=10)["shipped_quantity"] == 10
    session.remove()
    assert [(row.quantity, row.location_id, row.container_id) for row in session.query(Inventory)] == [(3, "DEST", None)]
