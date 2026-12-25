"""Real transaction regressions for generic allocation/wave/task commands."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

import pytest
from sqlalchemy.schema import CreateTable
from Web.models import AllocationQueue, Allocations, AllocationTemplates, GlobalSettings, QueueStatus, Waves, WaveOrderlines, TaskHeader, TaskDetail, APIRequest
from Web.engine.allocation.requests import queue_orders, execute_queue
from Web.engine.waves import commands
from Web.engine.tasks.priorities import update_priorities
from tests.web.engine.allocation.test_allocation_postgres import allocation_db, add_order, add_shipment_line, queue_row

pytestmark = pytest.mark.skipif(os.environ.get('ALLOCATION_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL test schema')


@pytest.fixture
def command_db(allocation_db):
    with allocation_db.bind.begin() as connection:
        for model in [TaskHeader, TaskDetail, APIRequest]:
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    return allocation_db


def test_requests_exclude_reserved_and_shipped_stock_and_retain_retry_identity(command_db):
    session = command_db
    _, line, _ = add_order(session, quantity=10, queue=False)
    add_shipment_line(session, line.id, 3)
    session.add(Allocations(inventory_id=1, orderline_id=line.id, quantity=2, status='ALLOCATED',
                            allocation_queue_id=queue_row(session, line.id)))
    session.commit()
    result = queue_orders(['ORDER'])
    session.commit()
    entry = session.get(AllocationQueue, result['queue_ids'][0])
    assert entry.requested_quantity == 5
    assert queue_orders(['ORDER'])['already_queued'] == 1
    entry.status = QueueStatus.FAILED
    session.commit()
    assert queue_orders(['ORDER'])['retried'] == 0
    retried = queue_orders(['ORDER'], retry_failed=True)
    session.commit()
    assert retried['queue_ids'] == result['queue_ids']
    assert retried['retried'] == 1
    assert entry.status == QueueStatus.UNPROCESSED


def test_concurrent_requests_create_only_one_queue_row(command_db):
    session = command_db
    add_order(session, queue=False)
    barrier = Barrier(2)
    def worker():
        barrier.wait(timeout=5)
        try:
            result = queue_orders(['ORDER'])
            session.commit()
            return result['queue_ids']
        finally:
            session.remove()
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(worker) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert results[0] == results[1]
    assert session.query(AllocationQueue).count() == 1


def test_request_validation_is_atomic_and_line_selection_is_precise(command_db):
    session = command_db
    _, line, _ = add_order(session, order_id='GOOD', queue=False)
    add_order(session, order_id='BAD', status='CANCELLED', queue=False)
    with pytest.raises(ValueError, match='[Cc]ancelled'):
        queue_orders(['GOOD', 'BAD'])
    assert session.query(AllocationQueue).count() == 0
    result = queue_orders(orderline_ids=[line.id])
    assert result['order_ids'] == ['GOOD']
    assert result['newly_queued'] == 1


def test_execution_is_bounded_and_never_reopens_failed_rows(command_db):
    session = command_db
    _, _, entry = add_order(session)
    entry.status = QueueStatus.FAILED
    session.commit()
    calls = []
    def processor(**kwargs):
        calls.append(kwargs)
        rows = session.query(AllocationQueue).filter_by(status=QueueStatus.UNPROCESSED).all()
        for row in rows:
            row.status = QueueStatus.FAILED
        session.commit()
        return {'rows_considered_in_batch': len(rows), 'failed_count': len(rows), 'succeeded_count': 0, 'errors_encountered': 0}
    # FAILED rows wait for a stock change; retry_failed is ignored.
    result = execute_queue(batch_size=1, max_batches=2, retry_failed=True, processor=processor)
    assert result['summary_report']['total_rows_considered'] == 0
    assert result['summary_report']['retried_count'] == 0
    assert len(calls) == 1
    session.expire_all()
    assert session.get(AllocationQueue, entry.id).status == QueueStatus.FAILED
    entry = session.get(AllocationQueue, entry.id)
    entry.status = QueueStatus.UNPROCESSED
    session.commit()
    calls.clear()
    result = execute_queue(batch_size=1, max_batches=2, processor=processor)
    assert result['summary_report']['total_rows_considered'] == 1
    assert len(calls) == 2
    calls.clear()
    execute_queue(batch_size=1, max_batches=20, processor=processor)
    assert len(calls) == 1
    with pytest.raises(ValueError):
        execute_queue(max_batches=21, processor=processor)


def test_wave_release_checks_readiness_before_writing_facts(command_db):
    session = command_db
    wave = Waves(id=1, name='Test', status='CREATED', wave_strategy_id='TEST')
    session.add(wave)
    session.commit()
    with pytest.raises(commands.WaveOperationError, match='no assigned quantities'):
        commands.change_status(1, 'RELEASED')
    assert wave.released_at is None
    assert wave.status == 'CREATED'
    with pytest.raises(commands.WaveOperationError, match='Unsupported wave command'):
        commands.change_status(1, 'SHIPPED')
    with pytest.raises(commands.WaveOperationError, match='conflict'):
        commands.change_status(1, 'CLUSTERING', expected_current_status='ALLOCATED')


def test_cancelled_wave_cannot_be_reopened(command_db):
    session = command_db
    session.add(Waves(id=1, name='Test', status='CANCELLED', wave_strategy_id='TEST', cancelled_at=datetime.now(timezone.utc)))
    session.commit()
    with pytest.raises(commands.WaveOperationError, match='[Cc]ancelled'):
        commands.change_status(1, 'READY')


def test_priority_changes_are_atomic_and_protect_terminal_tasks(command_db):
    session = command_db
    session.add_all([TaskHeader(id=1, task_type='REPLENISHMENT', status='PLANNED', priority=10),
                     TaskHeader(id=2, task_type='REPLENISHMENT', status='CANCELLED', priority=10)])
    session.commit()
    with pytest.raises(ValueError, match='no longer open'):
        update_priorities([1, 2], 70)
    assert session.get(TaskHeader, 1).priority == 10
    with pytest.raises(ValueError, match='changed'):
        update_priorities([1], 70, expected_priority=5)
    result = update_priorities([1], 70, expected_priority=10)
    assert result['tasks_updated'] == 1
    assert session.get(TaskHeader, 1).priority == 70


@pytest.fixture
def command_client(command_db, monkeypatch):
    from flask import Flask, g
    from flask_smorest import Api
    from Web.api import allocations, waves, tasks, auth_utils
    from Web.engine import lifecycle
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Command regressions', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    for module in [allocations, waves, tasks]:
        api.register_blueprint(module.blp)
    def authenticate():
        g.api_key_name = 'test'
        return True
    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticate)
    # Isolate command response/replay from the independently tested lifecycle.
    monkeypatch.setattr(lifecycle, 'recompute_for_orders', lambda ids: {})
    return app.test_client()


def test_allocation_api_replay_and_queue_read_contract(command_db, command_client):
    add_order(command_db, queue=False)
    payload = {'order_ids': ['ORDER']}
    headers = {'Idempotency-Key': 'allocation-regression'}
    response = command_client.post('/api/allocations/requests', json=payload, headers=headers)
    assert response.status_code == 202, response.get_json()
    queue_id = response.get_json()['data']['queue_ids'][0]
    repeated = command_client.post('/api/allocations/requests', json=payload, headers=headers)
    assert repeated.status_code == 202
    assert repeated.get_json() == response.get_json()
    assert repeated.headers['Idempotency-Replayed'] == 'true'
    conflict = command_client.post('/api/allocations/requests', json={**payload, 'priority': 99}, headers=headers)
    assert conflict.status_code == 409
    read = command_client.get(f'/api/allocations/queue/{queue_id}')
    assert read.get_json()['data']['status'] == 'UNPROCESSED'
    assert read.get_json()['data']['attempt_count'] == 0
    assert command_client.get('/api/allocations/queue?filter[status]=BOGUS').status_code == 422
    assert command_client.post('/api/allocations/requests', json={}).status_code == 422


def test_public_wave_release_uses_shared_guard(command_db, command_client):
    wave = Waves(id=1, name='Test', status='CREATED', wave_strategy_id='TEST')
    command_db.add(wave)
    command_db.commit()
    for path, data in [('/api/waves/1/release', {}), ('/api/waves/1/status', {'status': 'RELEASED'})]:
        method = command_client.patch if path.endswith('status') else command_client.post
        response = method(path, json=data)
        assert response.status_code == 409, response.get_json()
        assert 'no assigned quantities' in response.get_json()['message']
    assert command_db.get(Waves, 1).released_at is None


def test_priority_api_replay_preserves_optimistic_guard(command_db, command_client):
    command_db.add(TaskHeader(id=1, task_type='REPLENISHMENT', status='PLANNED', priority=10))
    command_db.commit()
    payload = {'priority': 70, 'expected_priority': 10}
    headers = {'Idempotency-Key': 'priority-regression'}
    first = command_client.patch('/api/tasks/1', json=payload, headers=headers)
    assert first.status_code == 200, first.get_json()
    repeated = command_client.patch('/api/tasks/1', json=payload, headers=headers)
    assert repeated.status_code == 200
    assert repeated.get_json() == first.get_json()
    assert command_client.patch('/api/tasks/1', json=payload).status_code == 409


def test_scheduled_execution_is_also_the_sweep(command_db, command_client):
    from datetime import timedelta
    from Web.models import utc_now

    _, _, entry = add_order(command_db, quantity=5)
    entry.status = QueueStatus.FAILED
    entry.attempt_count = 1
    entry.last_attempt_at = utc_now() - timedelta(hours=2)
    command_db.commit()
    # Without a sweep age, a FAILED row is left alone.
    plain = command_client.post('/api/allocations/executions', json={'batch_size': 10})
    assert plain.status_code == 200, plain.get_json()
    command_db.expire_all()
    assert command_db.get(AllocationQueue, entry.id).status == QueueStatus.FAILED
    # The scheduled processor sends its own interval as the sweep age.
    swept = command_client.post('/api/allocations/executions',
                                json={'batch_size': 10, 'sweep_max_age_minutes': 60, 'sweep_max_groups': 50})
    assert swept.status_code == 200, swept.get_json()
    assert swept.get_json()['sweep']['groups'] == 1
    command_db.expire_all()
    current = command_db.get(AllocationQueue, entry.id)
    assert current.status == QueueStatus.COMPLETED
    assert 'Not tried for 60 minutes' in current.log


def test_wave_strategy_chooses_the_allocation_template(command_db):
    session = command_db
    setting = GlobalSettings(key='wave_allocation_templates', value=json.dumps({'STORE_PICK': 'Store Picking'}))
    session.add_all([AllocationTemplates(id=5, code='Store Picking'), AllocationTemplates(id=6, code='Other'), setting])
    for wave_id, strategy in ((1, 'STORE_PICK'), (2, 'SINGLES_BULK')):
        add_order(session, order_id=f'ORDER-{wave_id}', queue=False)
        session.add_all([
            Waves(id=wave_id, name=f'Wave {wave_id}', status='CREATED', wave_strategy_id=strategy),
            WaveOrderlines(id=wave_id, wave_id=wave_id, orderline_id=f'ORDER-{wave_id}-LINE', quantity=10),
        ])
    session.commit()

    def queued_template(wave_id, **options):
        ids = queue_orders([f'ORDER-{wave_id}'], assignment_ids=[wave_id], **options)['queue_ids']
        template_id = session.get(AllocationQueue, ids[0]).allocation_template_id
        session.rollback()
        return template_id

    assert queued_template(1) == 5
    assert queued_template(2) is None
    assert queued_template(1, allocation_template_id=6) == 6  # An explicit choice wins.
    session.query(GlobalSettings).update({'value': json.dumps({'STORE_PICK': 'Missing'})})
    session.commit()
    with pytest.raises(ValueError, match='STORE_PICK uses allocation template Missing'):
        queued_template(1)
