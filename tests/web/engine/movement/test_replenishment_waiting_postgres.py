"""A replenishment with no source stock waits; a stock change reopens and tasks it (real PostgreSQL)."""
import os

import pytest

from Web.models import AllocationQueue, Allocations, Inventory, QueueStatus, ReplenishmentTriggerLevels, TaskDetail
from Web.engine.allocation.opportunities import (
    clear_pending_opportunities,
    drain_allocation_opportunities,
    register_allocation_opportunity,
)
from tests.web.engine.movement.test_replenishment_postgres import repl, replenishment_db  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('REPLENISHMENT_POSTGRES_TESTS') != '1',
    reason='requires PostgreSQL and permission to create an isolated test schema',
)


def test_waiting_replenishment_is_not_retried_by_generation_and_reopens_on_putaway(replenishment_db):
    session = replenishment_db
    clear_pending_opportunities()
    session.add_all([
        Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=2),
        ReplenishmentTriggerLevels(location_id='FACE-A', item_id='SKU', owner_id='OWNER', min=10, max=20),
    ])
    session.commit()

    first = repl.calculate_replenishments_by_product_and_location('FACE-A', 'SKU', owner_id='OWNER')
    assert first['status'] == 'skipped'
    row = session.query(AllocationQueue).filter_by(to_location_id='FACE-A').one()
    assert (row.status, row.attempt_count) == (QueueStatus.FAILED, 1)

    # Later generation runs keep its quantity current but don't search again.
    for _ in range(3):
        again = repl.calculate_replenishments_by_product_and_location('FACE-A', 'SKU', owner_id='OWNER')
        assert again['message'].startswith('Waiting for source stock')
    session.expire_all()
    row = session.get(AllocationQueue, row.id)
    assert (row.status, row.attempt_count, row.requested_quantity) == (QueueStatus.FAILED, 1, 18)

    # Stock is put away into bulk: the request reopens and is tasked at once.
    session.add(Inventory(id=1, product_id='SKU', owner_id='OWNER', location_id='BULK', quantity=40))
    register_allocation_opportunity(session, 'Putaway into BULK', location_ids=['BULK'])
    session.commit()
    report = drain_allocation_opportunities()
    assert report['allocated'] == 1
    session.expire_all()
    row = session.get(AllocationQueue, row.id)
    assert row.status == QueueStatus.COMPLETED
    assert 'Reopened (was FAILED): Putaway into BULK' in row.log
    allocation = session.query(Allocations).filter_by(allocation_queue_id=row.id).one()
    assert (allocation.inventory_id, allocation.quantity) == (1, 18)
    assert session.query(TaskDetail).filter_by(allocation_id=allocation.id).count() == 1


def test_a_reopened_replenishment_no_longer_needed_is_closed(replenishment_db):
    session = replenishment_db
    clear_pending_opportunities()
    session.add_all([
        Inventory(id=2, product_id='SKU', owner_id='OWNER', location_id='FACE-A', quantity=2),
        ReplenishmentTriggerLevels(location_id='FACE-A', item_id='SKU', owner_id='OWNER', min=10, max=20),
    ])
    session.commit()
    repl.calculate_replenishments_by_product_and_location('FACE-A', 'SKU', owner_id='OWNER')
    row = session.query(AllocationQueue).filter_by(to_location_id='FACE-A').one()
    # The face was filled some other way, then bulk stock arrived.
    session.get(Inventory, 2).quantity = 15
    session.add(Inventory(id=1, product_id='SKU', owner_id='OWNER', location_id='BULK', quantity=40))
    register_allocation_opportunity(session, 'Putaway into BULK', location_ids=['BULK'])
    session.commit()
    drain_allocation_opportunities()
    session.expire_all()
    row = session.get(AllocationQueue, row.id)
    assert row.status == QueueStatus.COMPLETED
    assert 'Closed: No replenishment needed' in row.log
    assert session.query(Allocations).filter_by(allocation_queue_id=row.id).count() == 0
