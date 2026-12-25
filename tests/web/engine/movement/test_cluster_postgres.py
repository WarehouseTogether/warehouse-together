"""Container-capacity and exact-wave regressions using isolated PostgreSQL tables.

Run with CLUSTER_POSTGRES_TESTS=1. Every test drops its disposable schema.
"""
import importlib
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.models import (
    AllocationQueue, Allocations, Containers, ContainerTypes, Inventory, Locations, Orderlines,
    Orders, OutboundShipmentLines, Products, QueueStatus, TaskDetail, TaskHeader, WaveOrderlines, Waves, utc_now,
)

cluster = importlib.import_module('Web.engine.movement.cluster_wave_by_order_container')
pytestmark = pytest.mark.skipif(
    os.environ.get('CLUSTER_POSTGRES_TESTS') != '1',
    reason='requires PostgreSQL and permission to create an isolated test schema',
)


@pytest.fixture
def cluster_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from Web.engine import lifecycle

    schema = 'cluster_test_' + uuid4().hex
    engine = create_engine(SQLALCHEMY_DATABASE_URI)
    bind = engine.execution_options(schema_translate_map={'wms': schema, 'engine': schema})
    sessions = None
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            for model in [AllocationQueue, Allocations, Containers, ContainerTypes, Inventory, Locations, Orderlines,
                          Orders, OutboundShipmentLines, Products, TaskDetail, TaskHeader, WaveOrderlines, Waves]:
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, 'session', sessions)

        # Lifecycle derivation has its own tests. Keep all clustering, splitting,
        # container creation, and persisted task quantities real here.
        def update_wave(wave_id, changes, **_kwargs):
            wave = sessions.get(Waves, wave_id)
            for name, value in changes.items():
                setattr(wave, name, value)
            return wave

        monkeypatch.setattr(lifecycle, 'update_wave_header', update_wave)
        from Web.engine.lifecycle import signals
        monkeypatch.setattr(signals, "compute_wave_readiness", lambda wave: {"all_orderlines_allocated": True})
        sessions.add_all([
            ContainerTypes(id='SMALL', cube=5),
            Locations(id='PICK', location_type_id='PICK', sort_sequence=1),
            Products(id='SKU', client_id='CLIENT', length=1, width=1, height=1),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def queue_row(session, orderline_id, product_id='SKU', owner_id='OWNER', *, wave_assignment_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    row = AllocationQueue(orderline_id=orderline_id, product_id=product_id, owner_id=owner_id, requested_quantity=0,
                          allocation_type='PICK', status=QueueStatus.COMPLETED, wave_assignment_id=wave_assignment_id)
    session.add(row)
    session.flush()
    return row.id


def add_wave(session, wave_id=121, quantity=12):
    order_id = f'ORDER-{wave_id}'
    session.add_all([
        Waves(id=wave_id, name=f'WAVE-{wave_id}', status='CLUSTERING', wave_strategy_id='TEST', clustering_requested_at=utc_now()),
        Orders(id=order_id, client_id='CLIENT', status='ALLOCATED'),
        Orderlines(id=order_id+'-LINE', order_id=order_id, product_id='SKU', owner_id='OWNER',
                   ordered_quantity=quantity, fulfilment_quantity=quantity),
        WaveOrderlines(id=wave_id, wave_id=wave_id, orderline_id=order_id+'-LINE', quantity=quantity),
        Inventory(id=wave_id, product_id='SKU', owner_id='OWNER', location_id='PICK', quantity=quantity),
        Allocations(id=wave_id, inventory_id=wave_id, orderline_id=order_id+'-LINE', quantity=quantity, status='ALLOCATED', wave_assignment_id=wave_id,
                    allocation_queue_id=queue_row(session, order_id+'-LINE', wave_assignment_id=wave_id)),
    ])
    session.commit()


def assert_capacity_and_quantity(session, expected_quantity):
    details = session.query(TaskDetail).order_by(TaskDetail.id).all()
    assert sum(detail.planned_quantity for detail in details) == expected_quantity
    for header in session.query(TaskHeader).all():
        volume = sum(detail.planned_quantity * detail.product.cube for detail in header.details)
        assert volume <= header.container.type.calculated_cube
    assert sum(allocation.quantity for allocation in session.query(Allocations).all()) == expected_quantity


def test_twelve_units_split_into_five_five_and_two(cluster_db):
    session = cluster_db
    add_wave(session)
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    assert result['containers_created'] == result['task_headers_created'] == 3
    assert result['allocations_split'] == 2
    assert result['total_volume_packed'] == 12
    details = session.query(TaskDetail).order_by(TaskDetail.id).all()
    assert [detail.planned_quantity for detail in details] == [5, 5, 2]
    assert [detail.allocation.quantity for detail in details] == [5, 5, 2]
    assert_capacity_and_quantity(session, 12)
    # The exact wave already has work, so a repeat must not duplicate tasks.
    session.get(Waves, 121).clustering_requested_at = utc_now()
    session.commit()
    repeat = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert repeat['success'] and repeat['containers_created'] == 0
    assert session.query(TaskHeader).count() == 3


def test_single_unit_larger_than_allowed_capacity_is_rejected_without_writes(cluster_db):
    session = cluster_db
    add_wave(session, quantity=1)
    session.get(Products, 'SKU').length = 6
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert not result['success']
    assert 'exceeds the largest container capacity' in result['errors'][0]
    assert session.query(TaskHeader).count() == 0
    assert session.query(TaskDetail).count() == 0
    assert session.query(Containers).count() == 0
    assert session.query(Allocations).one().quantity == 1
    assert session.get(Waves, 121).status == 'CLUSTERING'


def test_other_wave_with_same_numeric_prefix_does_not_suppress_work(cluster_db):
    session = cluster_db
    add_wave(session, 121, quantity=3)
    add_wave(session, 1210, quantity=1)
    unrelated = TaskHeader(task_type='PICK', status='PLANNED', reference='WAVE_1210_W1210_C001', wave_id=1210)
    session.add(unrelated)
    session.flush()
    session.add(TaskDetail(task_header_id=unrelated.id, sequence=1, status='PLANNED', product_id='SKU',
                           orderline_id='ORDER-1210-LINE', allocation_id=1210, planned_quantity=1))
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    assert result['task_headers_created'] == 1
    detail = session.query(TaskDetail).filter(TaskDetail.orderline_id == 'ORDER-121-LINE').one()
    assert detail.planned_quantity == 3
    assert detail.header.reference == 'WAVE_121_W121_A121_C001'
    assert session.query(TaskHeader).count() == 2


def test_later_oversized_unit_rolls_back_earlier_splits_and_containers(cluster_db):
    session = cluster_db
    add_wave(session)
    session.add_all([
        Products(id='LARGE', client_id='CLIENT', length=6, width=1, height=1),
        Inventory(id=122, product_id='LARGE', owner_id='OWNER', location_id='PICK', quantity=1),
        Orderlines(id='ORDER-121-LARGE', order_id='ORDER-121', product_id='LARGE', owner_id='OWNER',
                   ordered_quantity=1, fulfilment_quantity=1),
        Allocations(id=122, inventory_id=122, orderline_id='ORDER-121-LARGE', quantity=1, status='ALLOCATED', wave_assignment_id=122,
                    allocation_queue_id=queue_row(session, 'ORDER-121-LARGE', 'LARGE', wave_assignment_id=122)),
        WaveOrderlines(id=122, wave_id=121, orderline_id='ORDER-121-LARGE', quantity=1),
    ])
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert not result['success']
    assert 'exceeds the largest container capacity' in result['errors'][0]
    assert session.query(TaskHeader).count() == session.query(Containers).count() == 0
    assert session.query(Allocations).count() == 2
    assert session.get(Allocations, 121).quantity == 12
    assert session.get(Waves, 121).status == 'CLUSTERING'


def test_completed_pick_does_not_hide_new_allocation_in_same_wave(cluster_db):
    session = cluster_db
    add_wave(session, quantity=4)
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    first_header = session.query(TaskHeader).one()
    first_header.completed_at = utc_now()
    first_header.status = 'COMPLETE'
    first_header.details[0].status = 'COMPLETE'
    first_header.details[0].actual_quantity = 4
    session.get(Allocations, 121).status = "COMMITTED"
    session.get(WaveOrderlines, 121).quantity = 10
    session.get(Orderlines, 'ORDER-121-LINE').fulfilment_quantity = 10
    session.add(Allocations(id=122, inventory_id=121, orderline_id='ORDER-121-LINE',
                            wave_assignment_id=121, quantity=6, status='ALLOCATED',
                            allocation_queue_id=queue_row(session, 'ORDER-121-LINE', wave_assignment_id=121)))
    session.get(Waves, 121).clustering_requested_at = utc_now()
    session.get(Waves, 121).released_at = utc_now()
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    assert result['task_details_created'] == 2
    new_headers = session.query(TaskHeader).filter(TaskHeader.id != first_header.id).all()
    assert {header.status for header in new_headers} == {'RELEASED'}
    assert sum(detail.planned_quantity for header in new_headers for detail in header.details) == 6
    assert first_header.details[0].actual_quantity == 4
    assert all(detail.wave_assignment_id == 121 for header in new_headers for detail in header.details)
    assert len({header.container_id for header in session.query(TaskHeader)}) == 3


def test_another_wave_cannot_cluster_same_lines_reservations(cluster_db):
    session = cluster_db
    add_wave(session, quantity=4)
    session.add(Waves(id=122, name='SECOND', wave_strategy_id='TEST', clustering_requested_at=utc_now()))
    session.get(Orderlines, 'ORDER-121-LINE').fulfilment_quantity = 10
    session.add(WaveOrderlines(id=122, wave_id=122, orderline_id='ORDER-121-LINE', quantity=6))
    session.add(Allocations(id=122, inventory_id=121, orderline_id='ORDER-121-LINE',
                            wave_assignment_id=122, quantity=6, status='ALLOCATED',
                            allocation_queue_id=queue_row(session, 'ORDER-121-LINE', wave_assignment_id=122)))
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    assert sum(detail.planned_quantity for detail in session.query(TaskDetail)) == 4
    assert {detail.wave_assignment_id for detail in session.query(TaskDetail)} == {121}
    result = cluster.cluster_wave_by_order_container(122, 'SMALL')
    assert result['success'], result
    assert sum(detail.planned_quantity for detail in session.query(TaskDetail)) == 10
    assert {header.wave_id for header in session.query(TaskHeader)} == {121, 122}


def add_short_line(session, wave_id=121, quantity=2):
    """A second order in the wave whose line has no stock allocated."""
    order_id = f'SHORT-{wave_id}'
    session.add_all([
        Orders(id=order_id, client_id='CLIENT', status='ALLOCATING'),
        Orderlines(id=order_id+'-LINE', order_id=order_id, product_id='SKU', owner_id='OWNER',
                   ordered_quantity=quantity, fulfilment_quantity=quantity),
        WaveOrderlines(id=wave_id + 1000, wave_id=wave_id, orderline_id=order_id+'-LINE', quantity=quantity),
    ])
    session.commit()


def test_released_wave_clusters_a_reallocated_line_while_another_is_short(cluster_db, monkeypatch):
    from Web.engine.lifecycle import signals

    monkeypatch.setattr(signals, "compute_wave_readiness", lambda wave: {"all_orderlines_allocated": False})
    session = cluster_db
    add_wave(session, quantity=4)  # the reallocated line: stock reserved, no task yet
    add_short_line(session)
    session.get(Waves, 121).released_at = utc_now()
    session.commit()
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    header = session.query(TaskHeader).one()
    assert (header.status, header.wave_id) == ('RELEASED', 121)
    assert [(detail.orderline_id, detail.planned_quantity, detail.status) for detail in header.details] == [
        ('ORDER-121-LINE', 4, 'RELEASED'),
    ]


def test_unreleased_wave_still_waits_until_fully_allocated(cluster_db, monkeypatch):
    from Web.engine.lifecycle import signals

    monkeypatch.setattr(signals, "compute_wave_readiness", lambda wave: {"all_orderlines_allocated": False})
    session = cluster_db
    add_wave(session, quantity=4)
    add_short_line(session)
    result = cluster.cluster_wave_by_order_container(121, 'SMALL')
    assert result['success'], result
    assert session.query(TaskHeader).count() == 0
    assert session.get(Waves, 121).clustering_requested_at is not None


def test_whole_pallets_get_their_own_task_and_the_rest_go_in_the_order_container(cluster_db):
    session = cluster_db
    add_wave(session, quantity=14)
    line = 'ORDER-121-LINE'
    session.add_all([Containers(id=lpn) for lpn in ('LP-WHOLE', 'LP-PART', 'LP-MIXED')])
    session.flush()
    # Two units are loose, ten are a whole pallet, one of three and all of one line on a shared pallet.
    session.get(Inventory, 121).quantity = session.get(Allocations, 121).quantity = 2
    for number, lpn, stock, taken in ((1, 'LP-WHOLE', 10, 10), (2, 'LP-PART', 3, 1), (3, 'LP-MIXED', 1, 1)):
        session.add(Inventory(id=number, product_id='SKU', owner_id='OWNER', location_id='PICK', quantity=stock,
                              container_id=lpn))
        session.add(Allocations(id=number, inventory_id=number, orderline_id=line, quantity=taken, status='ALLOCATED',
                                wave_assignment_id=121,
                                allocation_queue_id=queue_row(session, line, wave_assignment_id=121)))
    session.add(Inventory(id=4, product_id='OTHER', owner_id='OWNER', location_id='PICK', quantity=1,
                          container_id='LP-MIXED'))
    session.commit()

    result = cluster.cluster_wave_by_order_container(
        121, 'SMALL', created_task_subtype='store_pick', full_pallet_subtype='FULL_PALLET')

    assert result['success'], result
    headers = {header.task_subtype: header for header in session.query(TaskHeader).all()}
    assert set(headers) == {'STORE_PICK', 'FULL_PALLET'} and session.query(TaskHeader).count() == 2
    pallet = headers['FULL_PALLET']
    assert pallet.container_id == 'LP-WHOLE'  # Bigger than any picking container, and it moves as it is.
    assert [(d.planned_quantity, d.from_container_id, d.to_container_id) for d in pallet.details] == [
        (10, 'LP-WHOLE', 'LP-WHOLE')]
    assert sum(d.planned_quantity for d in headers['STORE_PICK'].details) == 4


def test_whole_pallets_are_split_like_other_stock_unless_asked_for(cluster_db):
    session = cluster_db
    add_wave(session)
    session.add(Containers(id='LP-WHOLE'))
    session.get(Inventory, 121).container_id = 'LP-WHOLE'
    session.commit()
    assert cluster.cluster_wave_by_order_container(121, 'SMALL')['task_headers_created'] == 3
    assert {header.task_subtype for header in session.query(TaskHeader).all()} == {None}
