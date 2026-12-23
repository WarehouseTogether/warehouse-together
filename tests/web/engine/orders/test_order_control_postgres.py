"""Cancelling, holding and reassigning work, against disposable PostgreSQL schemas."""

import os
from datetime import datetime, timezone

import pytest

from tests.web.engine.test_stock_regressions_postgres import stock_db  # noqa: F401
from tests.web.engine.waves.test_quantity_wave_postgres import assign, reserve, waves  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas'
)


def picking(session, wave, *, status='RELEASED', released=True, picked=False):
    """The order's ten units reserved in a wave with one pick task."""
    from Web.models import TaskDetail, TaskHeader

    allocation = reserve(session, assign(session, wave, 10), 10, picked=picked)
    wave.released_at = datetime.now(timezone.utc) if released else None
    task = TaskHeader(task_type='PICK', wave_id=wave.id, status=status,
                      completed_at=datetime.now(timezone.utc) if picked else None)
    session.add(task)
    session.flush()
    session.add(TaskDetail(task_header_id=task.id, allocation_id=allocation.id, orderline_id='OL', product_id='SKU',
                           planned_quantity=10, actual_quantity=10 if picked else None, from_location_id='SOURCE',
                           status='COMPLETE' if picked else 'RELEASED'))
    session.commit()
    return allocation, task


def order(session):
    from Web.models import Orders

    return session.get(Orders, 'ORDER')


def test_cancelling_a_released_order_gives_the_stock_back(waves):  # noqa: F811
    from Web.engine.orders.documents import cancel_order
    from Web.models import AllocationQueue, ACTIVE_QUEUE_STATUSES, WaveOrderlines

    session, wave, _ = waves
    allocation, task = picking(session, wave)
    order(session).hold_reason, order(session).held_at = 'Payment', datetime.now(timezone.utc)
    cancel_order('ORDER', 'Changed mind')
    session.commit()
    assert (order(session).status, order(session).cancel_reason, order(session).held_at) == ('CANCELLED', 'Changed mind', None)
    assert allocation.status == 'RELEASED'
    assert task.status in ('COMPLETE', 'CANCELLED')
    assert session.query(WaveOrderlines).one().quantity == 0
    assert not session.query(AllocationQueue).filter(AllocationQueue.status.in_(ACTIVE_QUEUE_STATUSES)).count()


@pytest.mark.parametrize('status,picked,message', [
    ('IN_PROGRESS', False, 'picking this order now'),
    ('COMPLETE', True, 'Unpick Stock'),
])
def test_an_order_being_picked_or_picked_cannot_be_cancelled(waves, status, picked, message):  # noqa: F811
    from Web.engine.orders.documents import OrderConflict, cancel_order

    session, wave, _ = waves
    allocation, _ = picking(session, wave, status=status, picked=picked)
    before = allocation.status
    with pytest.raises(OrderConflict, match=message):
        cancel_order('ORDER', 'x')
    session.rollback()
    assert order(session).cancelled_at is None and allocation.status == before


def test_a_hold_pauses_unstarted_picking_and_release_resumes_it(waves):  # noqa: F811
    from Web.engine.orders.holds import hold_order, release_order
    from Web.engine.tasks.service import assert_task_wave_released

    session, wave, _ = waves
    _, task = picking(session, wave)
    assert hold_order('ORDER', 'Payment', 'Sam')['paused_tasks'] == 1
    assert task.status == 'PLANNED' and order(session).held_by == 'Sam'
    with pytest.raises(ValueError, match='on hold'):
        assert_task_wave_released(session, task)
    release_order('ORDER')
    assert task.status == 'RELEASED' and order(session).held_at is None


def test_a_hold_lets_started_picking_finish(waves):  # noqa: F811
    from Web.engine.orders.holds import hold_order

    session, wave, _ = waves
    _, task = picking(session, wave, status='IN_PROGRESS')
    result = hold_order('ORDER', 'Payment')
    assert (result['paused_tasks'], result['tasks_carrying_on'], task.status) == (0, 1, 'IN_PROGRESS')


def test_releasing_a_wave_skips_held_orders(waves):  # noqa: F811
    from Web.engine.lifecycle.service import release_wave_tasks
    from Web.engine.orders.holds import hold_order

    session, wave, _ = waves
    _, task = picking(session, wave, status='PLANNED', released=False)
    hold_order('ORDER', 'Payment')
    release_wave_tasks(wave.id)
    assert task.status == 'PLANNED'


def test_a_held_order_is_not_waved_allocated_or_shipped(waves):  # noqa: F811
    from Web.engine.allocation.allocate_orders import _fetch_pending_rows
    from Web.engine.orders.holds import hold_order
    from Web.engine.shipping import service as shipping
    from Web.engine.waves.selection import select_wave_lines
    from Web.models import AllocationQueue

    session, wave, _ = waves
    session.add(AllocationQueue(product_id='SKU', owner_id='OWNER', requested_quantity=10, orderline_id='OL'))
    session.commit()
    assert _fetch_pending_rows(10)
    hold_order('ORDER', 'Payment')
    session.commit()
    assert select_wave_lines(order_ids=['ORDER']) == []
    assert _fetch_pending_rows(10) == []
    session.query(AllocationQueue).delete()
    reserve(session, assign(session, wave, 10), 10, picked=True)
    session.commit()
    with pytest.raises(ValueError, match='on hold'):
        shipping.add_lines_from_containers('SHIP', container_ids=['TOTE'])


def test_a_hold_needs_a_reason_and_an_open_order(waves):  # noqa: F811
    from Web.engine.orders.documents import OrderConflict, cancel_order
    from Web.engine.orders.holds import hold_order

    session, _, _ = waves
    with pytest.raises(ValueError, match='Say why'):
        hold_order('ORDER', '  ')
    cancel_order('ORDER')
    with pytest.raises(OrderConflict, match='already cancelled'):
        hold_order('ORDER', 'x')


def test_delivery_details_can_change_while_picking_but_not_the_order(waves):  # noqa: F811
    from Web.engine.orders.documents import OrderConflict, update_order

    session, wave, _ = waves
    picking(session, wave)
    order(session).status = 'RELEASED'
    session.commit()
    row = update_order('ORDER', {'delivery_address_1': '1 High St', 'delivery_postcode': 'LS1 1AA', 'delivery_country': 'gb'})
    assert row.shipping_address == '1 High St, LS1 1AA, GB'
    with pytest.raises(OrderConflict):
        update_order('ORDER', {'customer': 'Someone else', 'delivery_postcode': 'LS2'})


def test_counts_are_requested_once_and_cancelled_until_started(stock_db):  # noqa: F811
    from Web.engine.counts.requests import cancel_counts, request_counts
    from Web.models import TaskHeader

    result = request_counts(stock_db, location_id='SOURCE', to_location_id='DEST', priority=60, note='Looks wrong')
    assert result['locations'] == ['DEST', 'SOURCE']  # the run works either way round
    assert request_counts(stock_db, product_id='SKU')['already_open'] == ['SOURCE']
    tasks = stock_db.query(TaskHeader).order_by(TaskHeader.id).all()
    assert [t.priority for t in tasks] == [60, 60]
    tasks[1].status = 'IN_PROGRESS'
    stock_db.commit()
    with pytest.raises(ValueError, match='has been started'):
        cancel_counts(stock_db, task_ids=[t.id for t in tasks])
    stock_db.rollback()
    cancel_counts(stock_db, task_ids=[tasks[0].id])
    assert tasks[0].status == 'CANCELLED'
    with pytest.raises(ValueError, match='not both'):
        request_counts(stock_db, location_id='SOURCE', product_id='SKU')
    with pytest.raises(ValueError, match='not found'):
        request_counts(stock_db, location_id='NOWHERE')
