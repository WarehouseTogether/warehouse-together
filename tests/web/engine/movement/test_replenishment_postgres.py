"""Real replenishment arithmetic and concurrency in disposable PostgreSQL schemas.

Run with REPLENISHMENT_POSTGRES_TESTS=1; no warehouse business rows are changed.
"""
import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier, local
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.models import (
    ConditionCode, AllocationQueue, Allocations, AreaZones, Inventory, LocationLocks, Locations,
    LocationTypes, Orderlines, Orders, OutboundShipmentLines, QueueStatus, ReplenishmentTriggerLevels,
    TaskDetail, TaskHeader,
)

repl = importlib.import_module('Web.engine.movement.generate_replenishments')
pytestmark = pytest.mark.skipif(
    os.environ.get('REPLENISHMENT_POSTGRES_TESTS') != '1',
    reason='requires PostgreSQL and permission to create an isolated test schema',
)


@pytest.fixture
def replenishment_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from Web.engine.inventory import service as inventory_service

    schema = 'replenishment_test_' + uuid4().hex
    engine = create_engine(SQLALCHEMY_DATABASE_URI)
    bind = engine.execution_options(schema_translate_map={'wms': schema, 'engine': schema})
    models = [ConditionCode, Orders, Orderlines, Inventory, Locations, LocationTypes, LocationLocks,
              Allocations, AllocationQueue, OutboundShipmentLines, AreaZones,
              ReplenishmentTriggerLevels, TaskHeader, TaskDetail]
    sessions = None
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            for model in models:
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, 'session', sessions)
        monkeypatch.setattr(inventory_service, 'get_inventory_adjustment_suspense_location', lambda _session: None)
        sessions.add_all([
            ConditionCode(code="GOOD", description="Good stock", allocatable=True),
            ConditionCode(code="DAMAGED", description="Damaged stock", allocatable=False),
            LocationTypes(id='PICK', pick_from=True, replenish_from=False),
            LocationTypes(id='RESERVE', pick_from=False, replenish_from=True),
            Locations(id='FACE-A', location_type_id='PICK', sort_sequence=1),
            Locations(id='FACE-B', location_type_id='PICK', sort_sequence=2),
            Locations(id='BULK', location_type_id='RESERVE'),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def queue_row(session, orderline_id, product_id='SKU', owner_id='OWNER', *, wave_assignment_id=None,
              allocation_type='PICK', to_location_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    row = AllocationQueue(orderline_id=orderline_id, product_id=product_id, owner_id=owner_id, requested_quantity=0,
                          allocation_type=allocation_type, status=QueueStatus.COMPLETED,
                          wave_assignment_id=wave_assignment_id, to_location_id=to_location_id)
    session.add(row)
    session.flush()
    return row.id


def add_demand(session, product='SKU', quantity=10, *, order_id=None, cancelled_at=None, status='NEW', source_id=1):
    order_id = order_id or product
    session.add(Orders(id=order_id, client_id='CLIENT', status=status, cancelled_at=cancelled_at))
    line = Orderlines(id=order_id + '-LINE', order_id=order_id, product_id=product, owner_id='OWNER',
                     ordered_quantity=quantity, fulfilment_quantity=quantity)
    session.add(line)
    if source_id is not None:
        session.add(Inventory(id=source_id, product_id=product, owner_id='OWNER', location_id='BULK', quantity=40))
    session.commit()
    return line


def generate(**kwargs):
    result = repl.generate_dynamic_replenishments(only_consider_orders_in_waves=False, **kwargs)
    assert result['errors'] == 0, result
    return result


def test_damaged_pick_face_stock_does_not_cover_demand(replenishment_db):
    session = replenishment_db
    add_demand(session)
    session.add(Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A',
                          quantity=10, condition_code='DAMAGED'))
    session.commit()
    assert repl._sum_dynamic_current_quantity('SKU', 'OWNER') == 0
    assert generate()['results'][0]['allocated_quantity'] == 10


def test_damaged_reserve_stock_cannot_supply_replenishment(replenishment_db):
    session = replenishment_db
    add_demand(session)
    session.get(Inventory, 1).condition_code = 'DAMAGED'
    session.commit()
    assert generate()['tasks_created'] == 0
    assert session.query(Allocations).count() == 0


def test_reserved_face_stock_does_not_cover_another_orders_demand(replenishment_db):
    session = replenishment_db
    first = add_demand(session, order_id='FIRST')
    add_demand(session, order_id='SECOND', source_id=None)
    session.add(Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=10))
    session.add(Allocations(inventory_id=2, orderline_id=first.id, quantity=10, status='ALLOCATED',
                            allocation_queue_id=queue_row(session, first.id)))
    session.commit()
    assert repl._sum_dynamic_current_quantity('SKU', 'OWNER') == 0
    result = generate()
    assert result['tasks_created'] == 1
    assert result['results'][0]['allocated_quantity'] == 10
    assert session.query(TaskDetail).one().to_location_id == 'FACE-A'


@pytest.mark.parametrize('cancelled_at,status', [(None, 'CANCELLED'), (datetime.now(timezone.utc), 'NEW')])
def test_cancelled_demand_is_excluded_with_blank_status_filter(replenishment_db, cancelled_at, status):
    session = replenishment_db
    add_demand(session, cancelled_at=cancelled_at, status=status)
    result = generate(order_statuses_to_consider='')
    assert result['processed'] == result['tasks_created'] == 0
    assert session.query(Allocations).count() == 0


def test_shipped_quantity_is_removed_from_dynamic_demand(replenishment_db):
    session = replenishment_db
    line = add_demand(session)
    session.add(OutboundShipmentLines(id='SHIPPED', outbound_shipment_id='SHIPMENT', allocation_id=999,
        orderline_id=line.id, owner_id_snapshot='OWNER', quantity=4, status='SHIPPED'))
    session.commit()
    assert generate()['results'][0]['allocated_quantity'] == 6


def test_partial_work_covers_only_remaining_six_and_allows_four_more(replenishment_db):
    session = replenishment_db
    line = add_demand(session)
    assert generate()['results'][0]['allocated_quantity'] == 10
    detail = session.query(TaskDetail).one()
    detail.actual_quantity = 4
    detail.status = 'PARTIAL'
    detail.header.status = 'IN_PROGRESS'
    detail.allocation.quantity = 6
    session.get(Inventory, 1).quantity -= 4
    session.add(Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=4))
    line.fulfilment_quantity = 14
    session.commit()
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OWNER') == 6
    assert repl._sum_incomplete_replenishment_quantity('FACE-A', 'SKU', 'OWNER') == 6
    result = generate()
    assert result['tasks_created'] == 1
    assert result['results'][0]['allocated_quantity'] == 4
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OWNER') == 10
    assert generate()['tasks_created'] == 0


@pytest.mark.parametrize('status', ['SHORT', 'CANCELLED', 'COMPLETE'])
def test_terminal_details_do_not_cover_demand_or_consume_sku_slots(replenishment_db, status):
    session = replenishment_db
    add_demand(session)
    generate()
    detail = session.query(TaskDetail).one()
    detail.status = status
    detail.actual_quantity = 0
    session.commit()
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OWNER') == 0
    assert repl._sum_incomplete_replenishment_quantity('FACE-A', 'SKU', 'OWNER') == 0
    assert all('SKU' not in row['product_ids'] for row in repl._get_dynamic_location_snapshots('OTHER'))
    assert generate()['tasks_created'] == 1


def test_outstanding_work_is_capped_by_live_allocation_and_owner(replenishment_db):
    session = replenishment_db
    add_demand(session)
    generate()
    detail = session.query(TaskDetail).one()
    detail.allocation.quantity = 3
    session.commit()
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OWNER') == 3
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OTHER-OWNER') == 0
    detail.allocation.status = 'RELEASED'
    session.commit()
    assert repl._sum_dynamic_open_replenishment_quantity('SKU', 'OWNER') == 0


def test_batch_size_one_scans_past_covered_and_unfulfillable_demand(replenishment_db):
    session = replenishment_db
    add_demand(session, 'A-COVERED', source_id=None)
    session.add(Inventory(id=2, product_id='A-COVERED', owner_id='OWNER', location_id='FACE-A', quantity=10))
    add_demand(session, 'B-NO-SOURCE', source_id=None)
    add_demand(session, 'Z-NEEDED')
    result = generate(batch_size=1)
    assert result['processed'] == 3
    assert result['tasks_created'] == 1
    assert result['results'][-1]['product_id'] == 'Z-NEEDED'
    assert session.query(TaskDetail).one().product_id == 'Z-NEEDED'


def test_in_locked_destination_is_skipped_but_its_free_pick_stock_counts(replenishment_db):
    session = replenishment_db
    add_demand(session)
    lock = LocationLocks(reason_code='TEST', comment='Test', in_lock=True, out_lock=False)
    session.add(lock)
    session.flush()
    session.get(Locations, 'FACE-A').location_lock_id = lock.id
    session.add(Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=2))
    session.commit()
    assert repl._sum_dynamic_current_quantity('SKU', 'OWNER') == 2
    result = generate()
    assert result['results'][0]['location_id'] == 'FACE-B'
    assert result['results'][0]['allocated_quantity'] == 8


def test_out_locked_face_stock_is_not_available_for_demand(replenishment_db):
    session = replenishment_db
    add_demand(session)
    lock = LocationLocks(reason_code='TEST', comment='Test', in_lock=False, out_lock=True)
    session.add(lock)
    session.flush()
    session.get(Locations, 'FACE-A').location_lock_id = lock.id
    session.add(Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=10))
    session.commit()
    assert repl._sum_dynamic_current_quantity('SKU', 'OWNER') == 0


def test_area_scope_and_other_owners_stock_are_respected(replenishment_db):
    session = replenishment_db
    add_demand(session)
    session.get(Locations, 'FACE-B').zone_id = 'SELECTED-ZONE'
    session.add(AreaZones(area_id='SELECTED-AREA', zone_id='SELECTED-ZONE'))
    session.add_all([
        Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=10),
        Inventory(id=3, product_id='SKU', owner_id='OTHER-OWNER', location_id='FACE-B', quantity=10),
    ])
    session.commit()
    assert repl._sum_dynamic_current_quantity('SKU', 'OWNER', area_id='SELECTED-AREA') == 0
    result = generate(area_id='SELECTED-AREA')
    assert result['results'][0]['location_id'] == 'FACE-B'
    assert result['results'][0]['allocated_quantity'] == 10


def test_two_generators_cannot_claim_one_sku_slot_for_different_products(replenishment_db, monkeypatch):
    sessions = replenishment_db
    sessions.query(Locations).filter(Locations.id == 'FACE-B').delete(synchronize_session=False)
    add_demand(sessions, 'SKU-A', source_id=1)
    add_demand(sessions, 'SKU-B', source_id=2)
    sessions.remove()
    thread_state = local()
    barrier = Barrier(2)
    demand_query = repl._build_dynamic_demand_query
    lock = repl._lock_dynamic_destination_scope

    def scoped_demand(**kwargs):
        return demand_query(**kwargs).filter(Orderlines.product_id == thread_state.product)

    def synchronized_lock(location):
        barrier.wait(timeout=10)
        return lock(location)

    monkeypatch.setattr(repl, '_build_dynamic_demand_query', scoped_demand)
    monkeypatch.setattr(repl, '_lock_dynamic_destination_scope', synchronized_lock)

    def worker(product):
        thread_state.product = product
        try:
            return generate(max_skus_per_location=1)
        finally:
            sessions.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ['SKU-A', 'SKU-B']))
    assert sorted(result['tasks_created'] for result in results) == [0, 1]
    assert sessions.query(TaskDetail).count() == 1
    assert sessions.query(func.count(func.distinct(TaskDetail.product_id))).scalar() == 1


def test_concurrent_same_product_demand_does_not_duplicate_work(replenishment_db, monkeypatch):
    sessions = replenishment_db
    add_demand(sessions)
    sessions.remove()
    barrier = Barrier(2)
    lock = repl._lock_replenishment_scope

    def synchronized_lock(location, product, owner):
        if location == 'DYNAMIC_DEMAND':
            barrier.wait(timeout=10)
        return lock(location, product, owner)

    monkeypatch.setattr(repl, '_lock_replenishment_scope', synchronized_lock)

    def worker(_):
        try:
            return generate()
        finally:
            sessions.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, range(2)))
    assert sorted(result['tasks_created'] for result in results) == [0, 1]
    assert sessions.query(func.sum(TaskDetail.planned_quantity)).scalar() == 10
