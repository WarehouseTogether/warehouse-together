"""Independent command regressions: busy worker locks and atomic validation."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import text
from Web.models import AllocationQueue, Allocations, QueueStatus, TaskHeader, Orders, Waves, WaveOrderlines
from Web.engine.allocation.requests import queue_orders
from Web.engine.allocation.allocate_orders import _fetch_pending_rows
from Web.engine.waves.commands import _cancel_queue, WaveOperationError
from Web.engine.waves import commands
from Web.engine.waves.service import cancel_allocation_queue_for_orderlines
from tests.web.engine.allocation.test_allocation_commands_postgres import command_db, command_client
from tests.web.engine.allocation.test_allocation_postgres import allocation_db, add_order

pytestmark = pytest.mark.skipif(os.environ.get('ALLOCATION_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')


@pytest.mark.parametrize('cancel', [False, True])
def test_busy_allocation_worker_never_deadlocks_command_holding_order(command_db, cancel):
    session = command_db
    _, line, entry = add_order(session)
    entry.status = QueueStatus.UNPROCESSED
    session.commit()
    queue_locked, finished = Event(), Event()
    def worker_claim():
        try:
            assert len(_fetch_pending_rows()) == 1
            queue_locked.set()
            assert finished.wait(5)
        finally:
            session.rollback()
            session.remove()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker_claim)
        assert queue_locked.wait(5)
        try:
            session.execute(text("SET LOCAL lock_timeout = '500ms'"))
            if cancel:
                with pytest.raises(WaveOperationError, match='currently processing') as error:
                    _cancel_queue(orderline_ids=[line.id])
                assert error.value.status_code == 409
            else:
                result = queue_orders(['ORDER'], retry_failed=True)
                assert result['already_queued'] == 1
                assert result['newly_queued'] == result['retried'] == 0
                session.commit()
        finally:
            session.rollback()
            finished.set()
            future.result(timeout=6)


def test_wave_queue_cancellation_preserves_allocation_reference_and_request_history(command_db):
    session = command_db
    _, line, entry = add_order(session)
    entry.status = QueueStatus.FAILED
    session.add(Allocations(inventory_id=1, orderline_id=line.id, quantity=2,
                            status='ALLOCATED', allocation_queue_id=entry.id))
    session.commit()
    queue_id = entry.id
    assert cancel_allocation_queue_for_orderlines([line.id]) == 1
    session.commit()
    retained = session.get(AllocationQueue, queue_id)
    assert retained is not None and retained.status == QueueStatus.COMPLETED
    assert 'Cancelled by wave operation' in retained.log
    assert session.query(Allocations).one().allocation_queue_id == queue_id


@pytest.mark.parametrize('operation', ['queue', 'cancel', 'membership'])
def test_wave_command_does_not_wait_for_order_worker_that_refreshes_wave(command_db, operation):
    session = command_db
    add_order(session, queue=False)
    session.add(Waves(id=1, name='Busy wave', status='CREATED', wave_strategy_id='TEST'))
    session.add(WaveOrderlines(wave_id=1, orderline_id='ORDER-LINE', quantity=10))
    session.commit()
    locked, finished = Event(), Event()

    def worker():
        try:
            session.query(Orders).filter_by(id='ORDER').with_for_update().one()
            locked.set()
            assert finished.wait(5)
        finally:
            session.rollback()
            session.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker)
        assert locked.wait(5)
        try:
            session.execute(text("SET LOCAL lock_timeout = '500ms'"))
            with pytest.raises(WaveOperationError, match='currently being updated') as error:
                if operation == 'queue':
                    commands.queue_wave(1)
                elif operation == 'cancel':
                    commands.change_status(1, 'CANCELLED')
                else:
                    commands.change_membership(1, ['ORDER'], remove=True)
            assert error.value.status_code == 409
        finally:
            session.rollback()
            finished.set()
            future.result(timeout=6)
    assert session.get(Waves, 1).status == 'CREATED'
    assert session.query(WaveOrderlines).count() == 1
    assert session.query(AllocationQueue).count() == 0


@pytest.mark.parametrize('payload', [{'priority': 3.5}, {'priority':True},
    {'priority':3,'expected_priority':1.5}])
def test_task_priority_rejects_fractional_or_boolean_values(command_db, command_client, payload):
    command_db.add(TaskHeader(id=1, task_type='REPLENISHMENT', status='PLANNED', priority=10))
    command_db.commit()
    assert command_client.patch('/api/tasks/1',json=payload).status_code == 422
    assert command_db.get(TaskHeader,1).priority == 10


def test_bulk_priority_cannot_truncate_a_task_identifier(command_db, command_client):
    command_db.add(TaskHeader(id=1, task_type='REPLENISHMENT', status='PLANNED', priority=10))
    command_db.commit()
    response=command_client.post('/api/tasks/priorities',json={'task_ids':[1.5],'priority':70})
    assert response.status_code == 422
    assert command_db.get(TaskHeader,1).priority == 10


@pytest.mark.parametrize('payload',[{'batch_size':1.5},{'max_batches':1.5},{'allocation_template_id':1.5}])
def test_execution_rejects_fractional_limits_or_template_ids(command_client,payload):
    assert command_client.post('/api/allocations/executions',json=payload).status_code == 422
