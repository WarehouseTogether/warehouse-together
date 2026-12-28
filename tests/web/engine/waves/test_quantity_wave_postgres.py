"""Wave ownership regressions in disposable schemas; no application data changes."""

import os
from datetime import datetime, timezone

import pytest
from sqlalchemy.schema import CreateTable


from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas'
)


@pytest.fixture
def waves(stock_db):  # noqa: F811
    from Web.models import AllocationQueue, Waves, WaveProfiles, OrderlineQuantityAdjustments

    with stock_db.get_bind().begin() as connection:
        for model in (Waves, WaveProfiles):  # stock_db creates OrderlineQuantityAdjustments
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    a = Waves(name='Wave A', wave_strategy_id='TEST')
    b = Waves(name='Wave B', wave_strategy_id='TEST')
    stock_db.add_all([a, b])
    stock_db.commit()
    return stock_db, a, b


def assign(session, wave, quantity):
    from Web.models import WaveOrderlines

    row = WaveOrderlines(wave_id=wave.id, orderline_id='OL', quantity=quantity)
    session.add(row)
    session.flush()
    return row


def reserve(session, assignment, quantity, picked=False):
    from Web.models import Allocations, Inventory

    allocation = Allocations(
        inventory_id=session.query(Inventory.id).first()[0],
        orderline_id='OL',
        wave_assignment_id=assignment.id,
        allocation_queue_id=queue_row(session, 'OL', wave_assignment_id=assignment.id),
        quantity=quantity,
        status='COMMITTED' if picked else 'ALLOCATED',
    )
    session.add(allocation)
    session.flush()
    return allocation


def test_single_sql_selects_separate_quantities_and_rejects_duplicates(waves):
    from Web.models import WaveProfiles, WaveOrderlines
    from Web.engine.waves.commands import change_membership
    from Web.engine.waves.selection import select_wave_lines

    session, a, b = waves
    profile = WaveProfiles(
        id='FOUR',
        wave_strategy_id='TEST',
        filter_sql="SELECT orderline_id, LEAST(available_quantity, 4) AS quantity FROM wave_candidates WHERE order_id='ORDER' AND available_quantity > 0",
    )
    session.add(profile)
    session.flush()
    a.wave_profile_id = profile.id
    session.flush()
    assert select_wave_lines(profile=profile)[0]['quantity'] == 4
    change_membership(a.id, ['ORDER'])
    change_membership(b.id, ['ORDER'])
    assert [(row.wave_id, row.quantity) for row in session.query(WaveOrderlines).order_by(WaveOrderlines.id)] == [
        (a.id, 4),
        (b.id, 6),
    ]
    assert select_wave_lines(order_ids=['ORDER']) == []
    with pytest.raises(ValueError, match='more than once'):
        select_wave_lines(sql="SELECT 'OL' AS orderline_id, 0 AS quantity UNION ALL SELECT 'OL',0")


def test_a_long_selection_reads_balances_in_batches(waves, monkeypatch):
    """One read with thousands of line ids took up to 24 seconds on a database with a million orders."""
    from Web.engine.waves import selection
    from Web.models import Orderlines

    session, a, _ = waves
    session.add_all(
        Orderlines(
            id=f'OL{n}', order_id='ORDER', product_id='SKU', owner_id='OWNER', ordered_quantity=n, fulfilment_quantity=n
        )
        for n in range(1, 5)
    )
    assign(session, a, 4)
    reads, build = [], selection.candidate_query
    monkeypatch.setattr(selection, 'BALANCE_BATCH', 2)
    monkeypatch.setattr(
        selection, 'candidate_query', lambda **scope: reads.append(scope.get('orderline_ids')) or build(**scope)
    )

    lines = selection.select_wave_lines(order_ids=['ORDER'])

    assert {line['orderline_id']: line['quantity'] for line in lines} == {'OL': 6, 'OL1': 1, 'OL2': 2, 'OL3': 3, 'OL4': 4}
    # The first read offers every line to the profile. The rest read the chosen lines, two at a time.
    assert reads == [None, ['OL', 'OL1'], ['OL2', 'OL3'], ['OL4']]


@pytest.mark.parametrize('picked', [True, False])
def test_unwaved_pick_work_is_not_offered_for_waving(waves, picked):
    from Web.models import Allocations, Inventory, TaskDetail, TaskHeader, WaveOrderlines
    from Web.engine.waves.commands import change_membership
    from Web.engine.waves.selection import select_wave_lines

    session, a, _ = waves
    allocation = Allocations(
        inventory_id=session.query(Inventory.id).first()[0],
        orderline_id='OL',
        allocation_queue_id=queue_row(session, 'OL'),
        quantity=4,
        status='COMMITTED' if picked else 'ALLOCATED',
    )
    session.add(allocation)
    session.flush()
    if not picked:
        task = TaskHeader(task_type='PICK', status='RELEASED')
        session.add(task)
        session.flush()
        session.add(
            TaskDetail(task_header_id=task.id, allocation_id=allocation.id, orderline_id='OL', planned_quantity=4)
        )
        session.flush()
    assert select_wave_lines(order_ids=['ORDER']) == []
    change_membership(a.id, ['ORDER'])
    assert session.query(WaveOrderlines).count() == 0


@pytest.mark.parametrize(
    'sql',
    [
        'DELETE FROM wave_candidates',
        'SELECT orderline_id FROM wave_candidates; SELECT 1',
        'WITH bad AS (DELETE FROM wave_orderlines RETURNING *) SELECT * FROM bad',
        'SELECT orderline_id INTO temporary_table FROM wave_candidates',
    ],
)
def test_sql_commands_are_rejected(waves, sql):
    from Web.engine.waves.selection import select_wave_lines

    with pytest.raises(ValueError, match='SELECT'):
        select_wave_lines(sql=sql)


@pytest.mark.parametrize('quantity', ['-1', '1.5', '11', 'NULL'])
def test_invalid_sql_quantities_are_rejected(waves, quantity):
    from Web.engine.waves.selection import select_wave_lines

    with pytest.raises(ValueError):
        select_wave_lines(
            sql=f"SELECT orderline_id, {quantity} AS quantity FROM wave_candidates WHERE orderline_id='OL'"
        )


def test_defer_releases_only_unpicked_ownership_while_other_wave_is_active(waves):
    from Web.models import Allocations, WaveOrderlines
    from Web.engine.waves.commands import change_status, change_membership
    from Web.engine.waves.demand import unassigned_demand

    session, a, b = waves
    assignment = assign(session, a, 10)
    picked = reserve(session, assignment, 4, picked=True)
    a.released_at = datetime.now(timezone.utc)
    preview = change_status(a.id, 'DEFER_REMAINDER', preview=True)
    assert preview['changes'][0]['quantity'] == 6
    assert assignment.quantity == 10
    change_status(a.id, 'DEFER_REMAINDER', expected_versions=preview['expected_versions'])
    assert assignment.quantity == 4
    assert session.get(Allocations, picked.id).status == 'COMMITTED'
    assert session.execute(unassigned_demand(orderline_ids=['OL'])).mappings().one()['available_quantity'] == 6
    change_membership(b.id, ['ORDER'])
    assert session.query(WaveOrderlines).filter_by(wave_id=b.id).one().quantity == 6
    assert a.closed_at is None
    with pytest.raises(ValueError, match='changed'):
        change_status(a.id, 'DEFER_REMAINDER', expected_versions=preview['expected_versions'])


def test_completed_historical_task_does_not_cover_new_reservation(waves):
    from Web.models import TaskHeader, TaskDetail
    from Web.engine.lifecycle.signals import compute_wave_readiness

    session, a, b = waves
    old_assignment = assign(session, a, 4)
    assignment = assign(session, b, 6)
    allocation = reserve(session, assignment, 6)
    old = TaskHeader(task_type='PICK', wave_id=a.id, status='COMPLETE', completed_at=datetime.now(timezone.utc))
    session.add(old)
    session.flush()
    session.add(
        TaskDetail(
            task_header_id=old.id,
            orderline_id='OL',
            wave_assignment_id=old_assignment.id,
            status='COMPLETE',
            actual_quantity=4,
            planned_quantity=4,
            sequence=1,
        )
    )
    session.flush()
    assert not compute_wave_readiness(b)['all_orderlines_have_pick_task']
    header = TaskHeader(task_type='PICK', wave_id=b.id, status='PLANNED')
    session.add(header)
    session.flush()
    session.add(
        TaskDetail(
            task_header_id=header.id,
            orderline_id='OL',
            wave_assignment_id=assignment.id,
            allocation_id=allocation.id,
            status='PLANNED',
            planned_quantity=6,
            sequence=1,
        )
    )
    session.flush()
    assert compute_wave_readiness(b)['all_orderlines_have_pick_task']


def test_shipping_b_finishes_b_while_a_waits_for_two_parcels(waves):
    from Web.models import OutboundShipmentLines
    from Web.engine.lifecycle.service import recompute_wave_status
    from Web.engine.waves.service import serialize_wave_progress
    from Web.engine.waves.commands import change_status

    session, a, b = waves
    aa = assign(session, a, 4)
    bb = assign(session, b, 6)
    reserve(session, aa, 4, picked=True)
    session.add(
        OutboundShipmentLines(
            id='B-LINE',
            outbound_shipment_id='SHIP',
            allocation_id=9999,
            orderline_id='OL',
            wave_assignment_id=bb.id,
            quantity=6,
            status='SHIPPED',
            owner_id_snapshot='OWNER',
        )
    )
    a.released_at = b.released_at = datetime.now(timezone.utc)
    session.flush()
    recompute_wave_status(a.id)
    recompute_wave_status(b.id)
    assert b.status == 'COMPLETE'
    assert b.closed_at is not None
    assert a.closed_at is None
    assert serialize_wave_progress(a.id)[0]['shipped_units'] == 0
    assert serialize_wave_progress(b.id)[0]['shipped_units'] == 6
    with pytest.raises(ValueError, match='still need shipping'):
        change_status(a.id, 'FINISH')


def test_release_only_touches_its_own_headers(waves):
    from Web.models import TaskHeader
    from Web.engine.lifecycle.service import release_wave_tasks

    session, a, b = waves
    headers = [TaskHeader(task_type='PICK', wave_id=w.id, status='PLANNED') for w in (a, b)]
    session.add_all(headers)
    session.flush()
    release_wave_tasks(a.id)
    assert [h.status for h in headers] == ['RELEASED', 'PLANNED']


def test_api_records_commands_without_key_and_replays_client_key(waves, monkeypatch):
    from flask import Flask
    from Web.models import APIRequest
    from Web.api import waves as api
    from Web.engine.waves.commands import change_membership

    session, a, b = waves
    with session.get_bind().begin() as connection:
        connection.execute(CreateTable(APIRequest.__table__, include_foreign_key_constraints=[]))
    app = Flask(__name__)
    monkeypatch.setattr(api, 'current_user', type('User', (), {'id': 1})())
    with app.test_request_context(f'/api/waves/{a.id}/orders', method='POST'):
        response, status, replayed = api._record_command(change_membership, a.id, ['ORDER'])
    assert status == 200 and not replayed
    assert response['changes'][0]['before_quantity'] == 0
    assert response['changes'][0]['after_quantity'] == 10
    saved = session.query(APIRequest).one()
    assert saved.response['audit']['actor'] == 'user:1'
    assert saved.response['changes'][0]['after_quantity'] == 10
    # A lost successful response is replayed without executing the command again.
    calls = []

    def command():
        calls.append(1)
        return dict(success=True, changes=[])

    with app.test_request_context(
        f'/api/waves/{b.id}/status', method='PATCH', headers={'Idempotency-Key': 'same-request'}
    ):
        first = api._record_command(command)
    with app.test_request_context(
        f'/api/waves/{b.id}/status', method='PATCH', headers={'Idempotency-Key': 'same-request'}
    ):
        second = api._record_command(command)
    assert calls == [1]
    assert second[0] == first[0]
    assert second[2] is True


def test_same_line_cannot_be_assigned_while_another_transaction_owns_order(waves):
    from sqlalchemy.orm import sessionmaker
    from Web.engine.waves.commands import change_membership, WaveOperationError
    from Web.models import Orders, WaveOrderlines

    session, a, b = waves
    # Use a separate session to hold the row lock just as concurrent waving does.
    independent = sessionmaker(bind=session.get_bind())()
    independent.query(Orders).filter_by(id='ORDER').with_for_update().one()
    try:
        with pytest.raises(WaveOperationError, match='currently being updated'):
            change_membership(b.id, ['ORDER'])
        assert session.query(WaveOrderlines).count() == 0
    finally:
        independent.rollback()
        independent.close()


@pytest.mark.parametrize('queued', [False, True])
def test_remove_and_readd_preserves_assignment_identity(waves, queued):
    from Web.models import WaveOrderlines, AllocationQueue, QueueStatus
    from Web.engine.waves.commands import change_membership

    session, a, b = waves
    change_membership(a.id, ['ORDER'])
    assignment = session.query(WaveOrderlines).one()
    original_id = assignment.id
    if queued:
        session.add(
            AllocationQueue(
                product_id='SKU',
                owner_id='OWNER',
                orderline_id='OL',
                wave_assignment_id=original_id,
                requested_quantity=10,
                status=QueueStatus.UNPROCESSED,
            )
        )
        session.flush()
    change_membership(a.id, ['ORDER'], remove=True)
    assert assignment.quantity == 0
    assert a.closed_at is None
    if queued:
        assert session.query(AllocationQueue).one().status == QueueStatus.COMPLETED
    change_membership(a.id, ['ORDER'])
    assert session.query(WaveOrderlines).one().id == original_id
    assert assignment.quantity == 10
    assert assignment.settled_at is None
