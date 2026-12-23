"""Regressions for min/max top-ups and dynamic destination capacity.

Run with REPLENISHMENT_POSTGRES_TESTS=1.
"""
import os

import pytest

from Web.models import (
    AllocationQueue, Allocations, Inventory, ReplenishmentTriggerLevels, TaskDetail, TaskHeader,
)
from tests.web.engine.movement.test_replenishment_postgres import (  # noqa: F401
    add_demand, generate, queue_row, repl, replenishment_db,
)

pytestmark = pytest.mark.skipif(
    os.environ.get('REPLENISHMENT_POSTGRES_TESTS') != '1',
    reason='requires PostgreSQL and permission to create an isolated test schema',
)


def open_replen(session, quantity, to_location='FACE-A', source_id=1):
    allocation = Allocations(inventory_id=source_id, quantity=quantity, status='ALLOCATED',
                             allocation_type='REPLENISHMENT',
                             allocation_queue_id=queue_row(session, None, allocation_type='REPLENISHMENT',
                                                           to_location_id=to_location))
    header = TaskHeader(task_type='REPLENISHMENT', status='RELEASED')
    session.add_all([allocation, header])
    session.flush()
    session.add(TaskDetail(task_header_id=header.id, status='RELEASED', product_id='SKU', planned_quantity=quantity,
                           actual_quantity=0, allocation_id=allocation.id, from_location_id='BULK',
                           to_location_id=to_location))
    session.commit()


def test_min_max_tops_up_on_top_of_short_open_work(replenishment_db):
    session = replenishment_db
    session.add_all([
        Inventory(id=1, product_id='SKU', owner_id='OWNER', location_id='BULK', quantity=40),
        Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=2),
        ReplenishmentTriggerLevels(location_id='FACE-A', item_id='SKU', owner_id='OWNER', min=10, max=20),
    ])
    session.commit()
    open_replen(session, 5)  # Reserve was short last time: only 5 were tasked.

    result = repl.calculate_replenishments_by_product_and_location('FACE-A', 'SKU', owner_id='OWNER')

    assert result['status'] == 'created', result
    assert result['allocated_quantity'] == 13  # 20 max - 2 on hand - 5 already tasked.
    assert repl._sum_incomplete_replenishment_quantity('FACE-A', 'SKU', 'OWNER') == 18


def test_min_max_skip_releases_trigger_row_lock(replenishment_db):
    session = replenishment_db
    session.add_all([
        Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=15),
        ReplenishmentTriggerLevels(location_id='FACE-A', item_id='SKU', owner_id='OWNER', min=10, max=20),
    ])
    session.commit()
    result = repl.calculate_replenishments_by_product_and_location('FACE-A', 'SKU', owner_id='OWNER')
    assert result['status'] == 'skipped'
    # A second connection can edit the trigger without waiting on this one.
    with session.get_bind().connect() as other:
        other.exec_driver_sql("set lock_timeout = '1s'")
        table = ReplenishmentTriggerLevels.__table__
        other.execute(table.update().where(table.c.location_id == 'FACE-A').values(max=25))
        other.commit()


def test_reused_queue_entry_requests_the_current_shortfall(replenishment_db):
    session = replenishment_db
    session.add(AllocationQueue(product_id='SKU', owner_id='OWNER', to_location_id='FACE-A',
                                allocation_type='REPLENISHMENT', requested_quantity=50, status='FAILED'))
    session.commit()
    entry, created, _ = repl._get_or_create_replenishment_queue_context('SKU', 'OWNER', 'FACE-A', 7)
    assert not created
    assert entry.requested_quantity == 7


def test_dynamic_cap_spills_demand_across_destinations(replenishment_db):
    session = replenishment_db
    add_demand(session, quantity=30)

    result = generate(max_units_per_location=12)

    assert result['tasks_created'] == 2
    planned = {
        detail.to_location_id: int(detail.planned_quantity)
        for detail in session.query(TaskDetail).filter(TaskDetail.product_id == 'SKU')
    }
    assert planned == {'FACE-A': 12, 'FACE-B': 12}

    # Both faces are full; the six-unit remainder is reported, not forced in.
    rerun = generate(max_units_per_location=12)
    assert rerun['tasks_created'] == 0
    assert 'full' in rerun['results'][0]['message']


def test_dynamic_without_cap_still_sends_all_demand_to_one_face(replenishment_db):
    session = replenishment_db
    add_demand(session, quantity=30)
    assert generate()['tasks_created'] == 1
    assert {detail.to_location_id for detail in session.query(TaskDetail)} == {'FACE-A'}
