"""Pick inventory swap against real SQL in a disposable PostgreSQL schema.

Run with STOCK_POSTGRES_TESTS=1 (optionally STOCK_POSTGRES_TEST_URL). No
business tables are read or changed.
"""
import os
from datetime import date
from uuid import uuid4

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import create_engine, event, func
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web import models as m
from Web.api import tasks as tasks_api
from Web.database import db
from Web.engine.tasks import service, swap

pytestmark = pytest.mark.skipif(
    os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL test schema",
)

TABLES = (
    "Allocations AllocationQueue Inventory InventoryLots Locations LocationTypes LocationLocks "
    "Containers Products Owners Clients Receipts TaskHeader TaskDetail Orders Orderlines "
    "OutboundShipmentLines OutboundShipments OrderlineQuantityAdjustments Waves WaveOrderlines "
    "GlobalSettings User Role RolesUsers ReasonCode ReasonCodeType ReasonCodeTypeLink APIKey "
    "ConditionCode WarehouseEvent"
)


@pytest.fixture
def swap_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI

    schema = "pick_swap_test_" + uuid4().hex
    engine = create_engine(os.environ.get("STOCK_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema, None: schema})

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def isolate(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace("wms.", schema + ".").replace("engine.", schema + "."), parameters

    sessions = None
    created = False
    try:
        with bind.begin() as conn:
            conn.execute(CreateSchema(schema))
            created = True
            for name in TABLES.split():
                conn.execute(CreateTable(getattr(m, name).__table__, include_foreign_key_constraints=[]))
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        monkeypatch.setattr(service, "recompute_for_tasks", lambda *_: None)
        sessions.add_all([
            m.ConditionCode(code="GOOD", description="Good", allocatable=True),
            m.ConditionCode(code="REWORK", description="Rework", allocatable=True),
            m.Clients(id="CLIENT", name="Client"),
            m.Owners(id="OWNER", name="Owner", client_id="CLIENT"),
            m.Owners(id="OWNER-B", name="Owner B", client_id="CLIENT"),
            m.Products(id="SKU", client_id="CLIENT"),
            m.Products(id="SKU2", client_id="CLIENT"),
            m.Products(id="RCPT", client_id="CLIENT", receipt_tracked=True),
            m.LocationTypes(id="BIN", merge_inventory_entries=False),
            m.Locations(id="SOURCE", location_type_id="BIN"),
            m.Locations(id="OTHER", location_type_id="BIN"),
            m.Locations(id="DEST", location_type_id="BIN"),
            m.Orders(id="ORDER", client_id="CLIENT", status="OPEN"),
            m.Orders(id="ORDER2", client_id="CLIENT", status="OPEN"),
            m.Orderlines(id="OL", order_id="ORDER", product_id="SKU", owner_id="OWNER",
                         ordered_quantity=10, fulfilment_quantity=10),
            m.Orderlines(id="OL-SKU2", order_id="ORDER", product_id="SKU2", owner_id="OWNER",
                         ordered_quantity=10, fulfilment_quantity=10),
            m.Orderlines(id="OL-RCPT", order_id="ORDER", product_id="RCPT", owner_id="OWNER",
                         ordered_quantity=10, fulfilment_quantity=10),
            m.Orderlines(id="OL2", order_id="ORDER2", product_id="SKU", owner_id="OWNER",
                         ordered_quantity=10, fulfilment_quantity=10),
            m.User(id=19, username="picker", password="unused", fs_uniquifier="picker", active=True,
                   handset_token="picker-token"),
            m.User(id=20, username="other", password="unused", fs_uniquifier="other", active=True,
                   handset_token="other-token"),
            m.Role(id=2, name="picker"),
            m.RolesUsers(user_id=19, role_id=2),
            m.RolesUsers(user_id=20, role_id=2),
            m.ReasonCode(code="DAMAGE", description="Damaged stock"),
            m.ReasonCodeType(code="SHORT_PICK", description="Pick shortage"),
            m.ReasonCodeTypeLink(reason_code="DAMAGE", type_code="SHORT_PICK"),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        if created:
            with engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


@pytest.fixture
def client(swap_db):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test", API_TITLE="Swap test", API_VERSION="v1",
                      OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(tasks_api.blp)
    app.teardown_request(lambda _exc: swap_db.remove())
    return app.test_client()


# --------------------------------------------------------------------------- helpers

def stock(session, row_id, quantity, *, container=None, location="SOURCE", product="SKU", owner="OWNER",
          lot_id=None, expiry=None, condition="GOOD", receipt=None):
    if container and session.get(m.Containers, container) is None:
        session.add(m.Containers(id=container))
    session.add(m.Inventory(
        id=row_id, product_id=product, owner_id=owner, quantity=quantity, location_id=location,
        container_id=container, lot_id=lot_id, expiry_date=expiry, condition_code=condition, receipt_id=receipt,
    ))
    session.flush()
    return row_id


def queue_row(session, orderline_id, product_id=None, owner_id=None, *, wave_assignment_id=None,
              allocation_type="PICK", to_location_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    line = session.get(m.Orderlines, orderline_id) if orderline_id else None
    row = m.AllocationQueue(orderline_id=orderline_id, product_id=product_id or (line.product_id if line else "SKU"),
                            owner_id=owner_id or (line.owner_id if line else "OWNER"), requested_quantity=0,
                            allocation_type=allocation_type, status=m.QueueStatus.COMPLETED,
                            wave_assignment_id=wave_assignment_id, to_location_id=to_location_id)
    session.add(row); session.flush()
    return row.id


def header(session, *, task_type="PICK", status="IN_PROGRESS", user_id=19):
    task = m.TaskHeader(task_type=task_type, status=status, user_id=user_id)
    session.add(task)
    session.flush()
    return task


def pick(session, inventory_id, quantity, *, orderline="OL", task=None, status="RELEASED", actual=0,
         sequence=None, allocation_type="Order", committed=False, task_type="PICK", user_id=19):
    row = session.get(m.Inventory, inventory_id)
    task = task or header(session, task_type=task_type, user_id=user_id)
    replen = str(allocation_type).upper() == "REPLENISHMENT"
    queue_id = (queue_row(session, orderline, row.product_id, row.owner_id,
                          allocation_type="REPLENISHMENT" if replen else "PICK")
                if orderline or replen else None)
    allocation = m.Allocations(inventory_id=inventory_id, orderline_id=orderline, quantity=quantity,
                               status="COMMITTED" if committed else "ALLOCATED", allocation_type=allocation_type,
                               allocation_queue_id=queue_id)
    session.add(allocation)
    session.flush()
    if sequence is None:
        sequence = 1 + (session.query(func.count(m.TaskDetail.id)).filter_by(task_header_id=task.id).scalar() or 0)
    detail = m.TaskDetail(
        task_header_id=task.id, sequence=sequence, status=status, product_id=row.product_id,
        planned_quantity=quantity, actual_quantity=actual, allocation_id=allocation.id, orderline_id=orderline,
        from_location_id=row.location_id, from_container_id=row.container_id, to_location_id="DEST",
    )
    session.add(detail)
    session.commit()
    return detail.id, allocation.id


def complete(detail_id, quantity=10, **kwargs):
    return service.complete_pick_step(detail_id, 19, quantity, "DEST", **kwargs)


def allocation(session, allocation_id):
    session.expire_all()
    return session.get(m.Allocations, allocation_id)


def row_qty(session, inventory_id):
    session.expire_all()
    row = session.get(m.Inventory, inventory_id)
    return None if row is None else int(row.quantity)


def qty_at(session, location):
    session.expire_all()
    return int(session.query(func.coalesce(func.sum(m.Inventory.quantity), 0)).filter_by(location_id=location).scalar())


def events(session):
    session.expire_all()
    return session.query(m.WarehouseEvent).order_by(m.WarehouseEvent.id).all()


# --------------------------------------------------------------------------- line swaps

def test_line_swap_moves_allocation_and_picks_from_the_picked_line(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)

    result = complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)

    assert result["status"] == "success"
    swap_result = result["inventory_swap"]
    assert swap_result["swapped"] and swap_result["mode"] == "line" and not swap_result["exchanged"]
    assert [(m_["from_inventory_id"], m_["to_inventory_id"]) for m_ in swap_result["moves"]] == [(100, 200)]
    assert row_qty(swap_db, 100) == 10  # the allocated line was left alone
    assert qty_at(swap_db, "DEST") == 10
    moved = allocation(swap_db, alloc_id)
    assert moved.status == "COMMITTED"
    assert moved.inventory_id == 200 or swap_db.get(m.Inventory, moved.inventory_id).location_id == "DEST"
    detail = swap_db.get(m.TaskDetail, detail_id)
    assert detail.status == "COMPLETE"
    assert detail.from_container_id == "LP-B"
    assert "Inventory swap (line)" in detail.header.notes
    assert "from inventory 100 (LP LP-A) to inventory 200 (LP LP-B)" in detail.header.notes
    [recorded] = events(swap_db)
    assert recorded.event_type == "allocations.source_swapped"
    assert recorded.resource == "allocations" and recorded.resource_id == str(alloc_id)
    assert recorded.owner_id == "OWNER" and recorded.client_id == "CLIENT"
    assert recorded.transaction_id > 0
    data = recorded.payload["data"]
    assert recorded.payload["operation"] == "source_swapped"
    assert (data["from_inventory_id"], data["to_inventory_id"]) == (100, 200)
    assert (data["from_container_id"], data["to_container_id"], data["kind"]) == ("LP-A", "LP-B", "swap")
    assert data["task_detail_ids"] == [detail_id] and data["user_id"] == 19


def test_partial_pick_after_swap_keeps_remainder_on_the_picked_line(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, _ = pick(swap_db, 100, 10)

    complete(detail_id, 4, picked_inventory_id=200, allow_inventory_swap=True)

    detail = swap_db.get(m.TaskDetail, detail_id)
    remainder = allocation(swap_db, detail.allocation_id)
    assert detail.status == "PARTIAL"
    assert remainder.inventory_id == 200 and remainder.quantity == 6 and remainder.status == "ALLOCATED"
    assert (row_qty(swap_db, 100), row_qty(swap_db, 200), qty_at(swap_db, "DEST")) == (10, 6, 4)
    # The next scan names the same line again: nothing more to swap.
    again = complete(detail_id, 6, picked_inventory_id=200, allow_inventory_swap=True)
    assert again["inventory_swap"]["swapped"] is False
    assert qty_at(swap_db, "DEST") == 10


def test_naming_the_allocated_stock_needs_no_setting(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    detail_id, alloc_id = pick(swap_db, 100, 10)

    result = complete(detail_id, picked_container_id="LP-A")

    assert result["inventory_swap"] == {"swapped": False, "mode": None, "exchanged": False, "moves": []}
    assert qty_at(swap_db, "DEST") == 10
    assert events(swap_db) == []


def test_setting_off_rejects_different_stock_and_changes_nothing(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)

    with pytest.raises(swap.InventorySwapNotAllowed, match="allow_inventory_swap"):
        complete(detail_id, picked_inventory_id=200)

    assert allocation(swap_db, alloc_id).inventory_id == 100
    assert qty_at(swap_db, "DEST") == 0
    assert swap_db.get(m.TaskDetail, detail_id).status == "RELEASED"


def test_serials_are_rejected_for_products_that_do_not_record_them_at_picking(swap_db):
    stock(swap_db, 100, 10)
    detail_id, _ = pick(swap_db, 100, 10)
    with pytest.raises(swap.InventorySwapError, match="does not record serials at picking"):
        complete(detail_id, 1, picked_serial="SN-1", allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="one serial per unit"):
        complete(detail_id, 2, picked_serial="SN-1", allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="once"):
        complete(detail_id, picked_inventory_id=100, picked_container_id="LP-A", allow_inventory_swap=True)


def _lot(session, lot_id, code, attributes=None, product="SKU"):
    session.add(m.InventoryLots(id=lot_id, owner_id="OWNER", product_id=product, lot_code=code,
                                attributes=attributes or {}))
    session.flush()
    return lot_id


@pytest.mark.parametrize("field", [
    "product", "owner", "lot", "expiry", "condition", "lot attributes", "receipt", "location", "locked location",
])
def test_non_equivalent_stock_is_rejected(swap_db, field):
    product = "RCPT" if field == "receipt" else "SKU"
    orderline = "OL-RCPT" if field == "receipt" else "OL"
    original = dict(product=product, lot_id=None, expiry=date(2027, 1, 1), receipt="R1" if field == "receipt" else None)
    picked = dict(original)
    if field in {"lot", "lot attributes"}:
        original["lot_id"] = _lot(swap_db, 1, "LOT-1", {"grade": "A"})
        picked["lot_id"] = _lot(swap_db, 2, "LOT-2", {"grade": "A" if field == "lot" else "B"})
    if field == "expiry":
        picked["expiry"] = date(2027, 2, 1)
    if field == "receipt":
        picked["receipt"] = "R2"
    stock(swap_db, 100, 10, container="LP-A", **original)
    stock(swap_db, 200, 10, container="LP-B",
          product="SKU2" if field == "product" else picked.pop("product"),
          owner="OWNER-B" if field == "owner" else "OWNER",
          condition="REWORK" if field == "condition" else "GOOD",
          location="OTHER" if field == "location" else "SOURCE",
          **{k: v for k, v in picked.items() if k != "product"})
    if field == "locked location":
        lock = m.LocationLocks(reason_code="DAMAGE", comment="Count", out_lock=True, status="ACTIVE")
        swap_db.add(lock)
        swap_db.flush()
        swap_db.get(m.Locations, "SOURCE").location_lock_id = lock.id
    detail_id, alloc_id = pick(swap_db, 100, 10, orderline=orderline)

    expected = "lock" if field == "locked location" else f"{field}.* differ"
    with pytest.raises(swap.InventorySwapError, match=expected):
        complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100
    assert qty_at(swap_db, "DEST") == 0


def test_receipt_only_matters_for_receipt_tracked_products(swap_db):
    stock(swap_db, 100, 10, receipt="R1")
    stock(swap_db, 200, 10, receipt="R2")
    detail_id, _ = pick(swap_db, 100, 10)
    assert complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)["inventory_swap"]["swapped"]


def test_insufficient_unallocated_quantity_is_rejected(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    pick(swap_db, 200, 5, orderline="OL2", user_id=20)  # 5 of LP-B is someone else's, for a different qty

    with pytest.raises(swap.InventorySwapError, match="5 unallocated, 10 needed"):
        complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100


# --------------------------------------------------------------------------- container swaps

def _two_line_container_pick(session):
    stock(session, 100, 6, container="LP-A")
    stock(session, 101, 4, container="LP-A", product="SKU2")
    task = header(session)
    first = pick(session, 100, 6, task=task)
    second = pick(session, 101, 4, orderline="OL-SKU2", task=task)
    return task, first, second


def test_container_pick_moves_every_allocation_to_a_matching_lp(swap_db):
    _, (first_detail, first_alloc), (second_detail, second_alloc) = _two_line_container_pick(swap_db)
    stock(swap_db, 200, 6, container="LP-B")
    stock(swap_db, 201, 5, container="LP-B", product="SKU2")

    result = complete(first_detail, 6, picked_container_id="LP-B", allow_inventory_swap=True)

    assert result["inventory_swap"]["mode"] == "container"
    assert sorted((mv["from_inventory_id"], mv["to_inventory_id"]) for mv in result["inventory_swap"]["moves"]) == [
        (100, 200), (101, 201),
    ]
    assert allocation(swap_db, second_alloc).inventory_id == 201
    assert swap_db.get(m.TaskDetail, second_detail).from_container_id == "LP-B"
    assert len(events(swap_db)) == 2
    # The second step now points at LP-B already, so naming it again is a plain pick.
    second = complete(second_detail, 4, picked_container_id="LP-B", allow_inventory_swap=True)
    assert second["inventory_swap"]["swapped"] is False
    assert (row_qty(swap_db, 100), row_qty(swap_db, 101), qty_at(swap_db, "DEST")) == (6, 4, 10)


@pytest.mark.parametrize("contents", ["missing line", "different lot", "short quantity", "extra line"])
def test_container_pick_rejects_lp_that_does_not_match_line_for_line(swap_db, contents):
    _, (first_detail, first_alloc), (_, second_alloc) = _two_line_container_pick(swap_db)
    stock(swap_db, 200, 6, container="LP-B")
    if contents == "different lot":
        stock(swap_db, 201, 4, container="LP-B", product="SKU2", lot_id=_lot(swap_db, 9, "LOT-9", product="SKU2"))
    elif contents == "short quantity":
        stock(swap_db, 201, 3, container="LP-B", product="SKU2")
    elif contents == "extra line":
        stock(swap_db, 201, 4, container="LP-B", product="SKU2")
        stock(swap_db, 202, 1, container="LP-B", product="SKU2", expiry=date(2030, 1, 1))

    with pytest.raises(swap.InventorySwapError, match="LP LP-B"):
        complete(first_detail, 6, picked_container_id="LP-B", allow_inventory_swap=True)
    assert (allocation(swap_db, first_alloc).inventory_id, allocation(swap_db, second_alloc).inventory_id) == (100, 101)


def test_pick_from_a_container_swaps_onto_a_matching_line_in_the_picked_lp(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 3, container="LP-B", product="SKU2")
    stock(swap_db, 201, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 4)  # only part of LP-A: a pick from the LP

    result = complete(detail_id, 4, picked_container_id="LP-B", allow_inventory_swap=True)

    assert result["inventory_swap"]["mode"] == "line"
    assert [(mv["from_inventory_id"], mv["to_inventory_id"]) for mv in result["inventory_swap"]["moves"]] == [(100, 201)]
    assert (row_qty(swap_db, 100), row_qty(swap_db, 201), qty_at(swap_db, "DEST")) == (10, 6, 4)


def test_lp_shared_with_an_untasked_reservation_is_a_pick_from_the_lp(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 6)
    untasked = m.Allocations(inventory_id=100, orderline_id="OL2", allocation_queue_id=queue_row(swap_db, "OL2"), quantity=4, status="ALLOCATED", allocation_type="Order")
    swap_db.add(untasked)
    swap_db.commit()

    result = complete(detail_id, 6, picked_container_id="LP-B", allow_inventory_swap=True)

    assert result["inventory_swap"]["mode"] == "line"
    assert [mv["allocation_id"] for mv in result["inventory_swap"]["moves"]] == [alloc_id]
    assert allocation(swap_db, untasked.id).inventory_id == 100


def test_pick_from_container_rejects_lp_elsewhere_or_without_match(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B", location="OTHER")
    stock(swap_db, 300, 10, container="LP-C", product="SKU2")
    detail_id, _ = pick(swap_db, 100, 4)
    with pytest.raises(swap.InventorySwapError, match="not in location SOURCE"):
        complete(detail_id, 4, picked_container_id="LP-B", allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="no SKU stock"):
        complete(detail_id, 4, picked_container_id="LP-C", allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="holds no stock"):
        complete(detail_id, 4, picked_container_id="LP-NONE", allow_inventory_swap=True)


# --------------------------------------------------------------------------- exchanges

@pytest.mark.parametrize("named_by", ["picked_container_id", "picked_inventory_id"])
def test_exchange_with_another_orders_unstarted_allocation(swap_db, named_by):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    other_detail, other_alloc = pick(swap_db, 200, 10, orderline="OL2", user_id=20)

    named = {"picked_container_id": "LP-B"} if named_by == "picked_container_id" else {"picked_inventory_id": 200}
    result = complete(detail_id, allow_inventory_swap=True, **named)

    swap_result = result["inventory_swap"]
    assert swap_result["exchanged"] is True
    # LP-A is wholly this task's: naming the LP is a container exchange.
    assert swap_result["mode"] == ("container" if named_by == "picked_container_id" else "line")
    assert sorted((mv["allocation_id"], mv["to_inventory_id"], mv["exchanged_with_allocation_id"])
                  for mv in swap_result["moves"]) == sorted([(alloc_id, 200, other_alloc), (other_alloc, 100, alloc_id)])
    other = allocation(swap_db, other_alloc)
    assert other.inventory_id == 100 and other.status == "ALLOCATED"
    other_task_detail = swap_db.get(m.TaskDetail, other_detail)
    assert other_task_detail.from_container_id == "LP-A" and other_task_detail.status == "RELEASED"
    assert f"exchanged with allocation {alloc_id}" in other_task_detail.header.notes
    assert f"exchanged with allocation {other_alloc}" in swap_db.get(m.TaskDetail, detail_id).header.notes
    assert sorted(e.resource_id for e in events(swap_db)) == sorted([str(alloc_id), str(other_alloc)])
    assert (row_qty(swap_db, 100), qty_at(swap_db, "DEST")) == (10, 10)
    # The other order now picks LP-A as normal.
    service.complete_pick_step(other_detail, 20, 10, "DEST")
    assert qty_at(swap_db, "DEST") == 20


def test_exchange_with_allocation_that_has_no_task_yet(swap_db):
    stock(swap_db, 100, 10)
    stock(swap_db, 200, 10)
    detail_id, _ = pick(swap_db, 100, 10)
    untasked = m.Allocations(inventory_id=200, orderline_id="OL2", allocation_queue_id=queue_row(swap_db, "OL2"), quantity=10, status="ALLOCATED", allocation_type="Order")
    swap_db.add(untasked)
    swap_db.commit()
    assert complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)["inventory_swap"]["exchanged"]
    assert allocation(swap_db, untasked.id).inventory_id == 100


@pytest.mark.parametrize("case", ["picked", "started", "in progress", "replenishment", "different quantity"])
def test_exchange_is_rejected(swap_db, case):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    kwargs = dict(orderline="OL2", user_id=20)
    if case == "picked":
        kwargs["committed"] = True
    elif case == "started":
        kwargs.update(status="PARTIAL", actual=2)
    elif case == "in progress":
        kwargs["status"] = "IN_PROGRESS"
    elif case == "replenishment":
        kwargs.update(orderline=None, allocation_type="REPLENISHMENT", task_type="REPLENISHMENT")
    quantity = 6 if case == "different quantity" else 10
    _, other_alloc = pick(swap_db, 200, quantity, **kwargs)

    # LP-A is wholly this task's, so naming LP-B is a container pick; naming
    # the line is a line swap. Both refuse to change the other allocation.
    with pytest.raises(swap.InventorySwapError, match="LP LP-B inventory 200 cannot take the allocation"):
        complete(detail_id, picked_container_id="LP-B", allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="no other order's allocation can be exchanged"):
        complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100
    assert allocation(swap_db, other_alloc).inventory_id == 200
    assert events(swap_db) == []


def test_exchange_needs_the_setting(swap_db):
    stock(swap_db, 100, 10)
    stock(swap_db, 200, 10)
    detail_id, _ = pick(swap_db, 100, 10)
    pick(swap_db, 200, 10, orderline="OL2", user_id=20)
    with pytest.raises(swap.InventorySwapNotAllowed):
        complete(detail_id, picked_inventory_id=200)


# --------------------------------------------------------------------------- concurrency and rollback

def test_change_between_planning_and_locking_asks_for_a_refresh(swap_db, monkeypatch):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    other_sessions = sessionmaker(bind=swap_db.get_bind())
    original_lock = swap._lock_plan

    def lock_after_concurrent_allocation(session, detail, plan):
        # Another transaction allocates the picked line before our locks land.
        other = other_sessions()
        other.add(m.Allocations(inventory_id=200, orderline_id="OL2", allocation_queue_id=queue_row(other, "OL2"), quantity=3, status="ALLOCATED",
                                allocation_type="Order"))
        other.commit()
        other.close()
        return original_lock(session, detail, plan)

    monkeypatch.setattr(swap, "_lock_plan", lock_after_concurrent_allocation)
    with pytest.raises(swap.InventorySwapConflict, match="refresh the task"):
        complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100
    assert events(swap_db) == []


def test_failed_pick_after_swap_rolls_the_swap_back(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    other_detail, other_alloc = pick(swap_db, 200, 10, orderline="OL2", user_id=20)

    with pytest.raises(ValueError, match="Inventory move failed"):
        service.complete_pick_step(detail_id, 19, 10, "NO-SUCH-LOCATION",
                                   picked_inventory_id=200, allow_inventory_swap=True)

    assert allocation(swap_db, alloc_id).inventory_id == 100
    assert allocation(swap_db, other_alloc).inventory_id == 200
    assert swap_db.get(m.TaskDetail, other_detail).from_container_id == "LP-B"
    assert not (swap_db.get(m.TaskDetail, detail_id).header.notes or "")
    assert events(swap_db) == []


def test_swap_cannot_be_combined_with_a_short_pick(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    with pytest.raises(swap.InventorySwapError, match="short pick"):
        service.complete_pick_step(detail_id, 19, 4, "DEST", exception_reason_code="DAMAGE",
                                   picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100


# --------------------------------------------------------------------------- batch

def _batch(detail_ids, quantity, **kwargs):
    return service.complete_pick_steps_batch(
        task_detail_ids=detail_ids, user_id=19, actual_qty=quantity, to_location_id="DEST", **kwargs,
    )


def test_batch_pick_swaps_every_detail_onto_the_picked_line(swap_db):
    stock(swap_db, 100, 12, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    task = header(swap_db)
    first = pick(swap_db, 100, 4, task=task)
    second = pick(swap_db, 100, 6, orderline="OL2", task=task)

    result = _batch([first[0], second[0]], 10, picked_inventory_id=200, allow_inventory_swap=True)

    assert result["status"] == "batch_completed"
    assert result["inventory_swap"]["swapped"] is True
    assert sorted(mv["allocation_id"] for mv in result["inventory_swap"]["moves"]) == sorted([first[1], second[1]])
    assert (row_qty(swap_db, 100), qty_at(swap_db, "DEST")) == (12, 10)
    assert {swap_db.get(m.TaskDetail, d).from_container_id for d in (first[0], second[0])} == {"LP-B"}


def test_batch_container_pick_and_rejections(swap_db):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    task = header(swap_db)
    first = pick(swap_db, 100, 4, task=task)
    second = pick(swap_db, 100, 6, orderline="OL2", task=task)

    with pytest.raises(swap.InventorySwapNotAllowed):
        _batch([first[0], second[0]], 10, picked_container_id="LP-B")
    with pytest.raises(ValueError, match="short pick"):
        _batch([first[0], second[0]], 8, picked_container_id="LP-B", allow_inventory_swap=True, reason_code="DAMAGE")
    assert {allocation(swap_db, a).inventory_id for a in (first[1], second[1])} == {100}

    result = _batch([first[0], second[0]], 10, picked_container_id="LP-B", allow_inventory_swap=True)
    assert {mv["mode"] for mv in result["inventory_swap"]["moves"]} == {"container"}
    assert (row_qty(swap_db, 100), qty_at(swap_db, "DEST")) == (10, 10)


# --------------------------------------------------------------------------- API

def _post_complete(client, detail_id, quantity=10, **extra):
    return client.post(f"/api/task-details/{detail_id}/complete", headers={"X-Handset-Token": "picker-token"},
                       json={"user_id": 19, "actual_qty": quantity, "to_location_id": "DEST", **extra})


def test_api_completes_with_a_swap(swap_db, client):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)

    refused = _post_complete(client, detail_id, picked_container_id="LP-B")
    assert refused.status_code == 422, refused.json
    assert "allow_inventory_swap" in refused.json["message"]

    response = _post_complete(client, detail_id, picked_container_id="LP-B", allow_inventory_swap=True)
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert data["inventory_swap"]["swapped"] is True
    assert data["inventory_swap"]["moves"][0]["to_container_id"] == "LP-B"
    assert data["task_detail"]["status"] == "COMPLETE"
    assert (row_qty(swap_db, 100), qty_at(swap_db, "DEST")) == (10, 10)


def test_api_rejects_swap_on_short_and_serials(swap_db, client):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    detail_id, alloc_id = pick(swap_db, 100, 10)
    short = _post_complete(client, detail_id, 4, reason_code="DAMAGE", picked_container_id="LP-B",
                           allow_inventory_swap=True)
    assert short.status_code == 422, short.json
    serial = _post_complete(client, detail_id, 1, picked_serial="SN-1", allow_inventory_swap=True)
    assert serial.status_code == 422 and "does not record serials" in serial.json["message"]
    assert allocation(swap_db, alloc_id).inventory_id == 100


def test_api_batch_completes_with_a_swap(swap_db, client):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    task = header(swap_db)
    first = pick(swap_db, 100, 4, task=task)
    second = pick(swap_db, 100, 6, orderline="OL2", task=task)
    response = client.post("/api/task-details/complete-batch", headers={"X-Handset-Token": "picker-token"}, json={
        "task_detail_ids": [first[0], second[0]], "user_id": 19, "actual_qty": 10, "to_location_id": "DEST",
        "picked_inventory_id": 200, "allow_inventory_swap": True,
    })
    assert response.status_code == 200, response.json
    assert response.json["data"]["inventory_swap"]["swapped"] is True
    assert qty_at(swap_db, "DEST") == 10


# --------------------------------------------------------------------------- packed or shipped partners

def test_exchange_partner_on_a_shipment_line_is_rejected(swap_db):
    stock(swap_db, 100, 10)
    stock(swap_db, 200, 10)
    detail_id, alloc_id = pick(swap_db, 100, 10)
    staged = m.Allocations(inventory_id=200, orderline_id="OL2", allocation_queue_id=queue_row(swap_db, "OL2"), quantity=10, status="ALLOCATED", allocation_type="Order")
    swap_db.add(staged)
    swap_db.flush()
    swap_db.add(m.OutboundShipmentLines(id="SL-1", outbound_shipment_id="SHIP", allocation_id=staged.id,
                                        orderline_id="OL2", quantity=10, status="OPEN", owner_id_snapshot="OWNER"))
    swap_db.commit()
    with pytest.raises(swap.InventorySwapError, match="on an outbound shipment"):
        complete(detail_id, picked_inventory_id=200, allow_inventory_swap=True)
    assert allocation(swap_db, staged.id).inventory_id == 200


def test_stock_inside_a_packed_parent_carton_is_never_swapped_onto(swap_db):
    swap_db.add(m.Containers(id="PALLET", packing_close={"closed_at": "2026-11-08T00:00:00"}))
    swap_db.add(m.Containers(id="INNER", parent_container_id="PALLET"))
    swap_db.flush()
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="INNER")
    detail_id, alloc_id = pick(swap_db, 100, 4)
    with pytest.raises(swap.InventorySwapError, match="packed carton PALLET"):
        complete(detail_id, 4, picked_inventory_id=200, allow_inventory_swap=True)
    with pytest.raises(swap.InventorySwapError, match="packed carton PALLET"):
        complete(detail_id, 4, picked_container_id="INNER", allow_inventory_swap=True)
    assert allocation(swap_db, alloc_id).inventory_id == 100
