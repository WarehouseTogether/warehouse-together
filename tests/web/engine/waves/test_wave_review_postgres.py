"""Independent wave safety checks using disposable PostgreSQL schemas."""

from datetime import datetime, timezone

import pytest

from tests.web.engine.waves.test_quantity_wave_postgres import (  # noqa: F401
    assign, reserve, stock_db, waves, pytestmark,
)


def pick_task(session, wave, assignment, allocation, *, status='PLANNED'):
    from Web.models import TaskDetail, TaskHeader

    header = TaskHeader(task_type='PICK', wave_id=wave.id, status=status)
    session.add(header)
    session.flush()
    detail = TaskDetail(
        task_header_id=header.id, allocation_id=allocation.id,
        orderline_id=assignment.orderline_id, wave_assignment_id=assignment.id,
        status=status, planned_quantity=allocation.quantity, sequence=1,
    )
    session.add(detail)
    session.flush()
    return header, detail


def test_partial_reservation_can_release_after_deferring_unallocated_balance(waves):
    from Web.engine.waves.commands import change_status
    from Web.engine.lifecycle.signals import compute_wave_readiness

    session, a, _b = waves
    assignment = assign(session, a, 10)
    allocation = reserve(session, assignment, 4)
    assert not compute_wave_readiness(a)['all_orderlines_allocated']
    with pytest.raises(ValueError, match='not fully allocated'):
        change_status(a.id, 'RELEASED')
    preview = change_status(a.id, 'DEFER_REMAINDER', preview=True)
    assert preview['changes'][0]['quantity'] == 6
    change_status(a.id, 'DEFER_REMAINDER', expected_versions=preview['expected_versions'])
    assert assignment.quantity == 4
    assert allocation.status == 'ALLOCATED'
    change_status(a.id, 'CLUSTERING')
    header, _detail = pick_task(session, a, assignment, allocation)
    change_status(a.id, 'READY')
    assert header.status == 'PLANNED'
    change_status(a.id, 'RELEASED')
    assert header.status == 'RELEASED'
    assert a.status == 'RELEASED'


def test_finish_before_release_deallocates_all_unpicked_work(waves):
    from Web.engine.waves.commands import change_status
    from Web.engine.waves.demand import unassigned_demand

    session, a, _b = waves
    assignment = assign(session, a, 10)
    allocation = reserve(session, assignment, 4)
    preview = change_status(a.id, 'FINISH', preview=True)
    assert preview['changes'][0]['quantity'] == 10
    change_status(a.id, 'FINISH', expected_versions=preview['expected_versions'])
    assert assignment.quantity == 0
    assert allocation.status == 'RELEASED'
    assert a.status == 'COMPLETE'
    assert session.execute(unassigned_demand(orderline_ids=['OL'])).mappings().one()['available_quantity'] == 10


def test_in_progress_work_prevents_deferral_without_releasing_reservations(waves):
    from Web.engine.waves.commands import change_status

    session, a, _b = waves
    assignment = assign(session, a, 10)
    allocation = reserve(session, assignment, 10)
    _header, detail = pick_task(session, a, assignment, allocation, status='IN_PROGRESS')
    a.released_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match='picker is working'):
        change_status(a.id, 'DEFER_REMAINDER')
    assert assignment.quantity == 10
    assert allocation.status == 'ALLOCATED'
    assert detail.status == 'IN_PROGRESS'


def test_open_shipment_blocks_finish_even_when_no_picked_marker_remains(waves):
    from Web.models import OutboundShipmentLines
    from Web.engine.waves.commands import change_status

    session, a, _b = waves
    assignment = assign(session, a, 10)
    allocation = reserve(session, assignment, 4)
    session.add(OutboundShipmentLines(
        id='OPEN-LINE', outbound_shipment_id='SHIP', allocation_id=allocation.id,
        orderline_id='OL', wave_assignment_id=assignment.id, quantity=4,
        status='OPEN', owner_id_snapshot='OWNER',
    ))
    session.flush()
    with pytest.raises(ValueError, match='open shipments'):
        change_status(a.id, 'FINISH', preview=True)
    assert assignment.quantity == 10
    assert a.closed_at is None


def test_cancelled_current_tasks_cannot_make_reservations_ready(waves):
    from Web.engine.lifecycle.signals import compute_wave_readiness

    session, a, _b = waves
    assignment = assign(session, a, 10)
    allocation = reserve(session, assignment, 10)
    header, detail = pick_task(session, a, assignment, allocation)
    assert compute_wave_readiness(a)['all_orderlines_have_pick_task']
    detail.status = 'CANCELLED'
    session.flush()
    assert not compute_wave_readiness(a)['all_orderlines_have_pick_task']
    detail.status = 'PLANNED'
    header.status = 'CANCELLED'
    session.flush()
    assert not compute_wave_readiness(a)['all_orderlines_have_pick_task']


def test_zero_sql_quantity_keeps_balance_unassigned(waves):
    from Web.models import WaveProfiles, WaveOrderlines
    from Web.engine.waves.commands import change_membership
    from Web.engine.waves.selection import select_wave_lines

    session, a, b = waves
    profile = WaveProfiles(
        id='ZERO', wave_strategy_id='TEST',
        filter_sql='SELECT orderline_id, 0 AS quantity FROM wave_candidates',
    )
    session.add(profile)
    session.flush()
    a.wave_profile_id = profile.id
    change_membership(a.id, ['ORDER'])
    assert not session.query(WaveOrderlines).filter_by(wave_id=a.id).all()
    assert select_wave_lines(order_ids=['ORDER'])[0]['quantity'] == 10
    change_membership(b.id, ['ORDER'])
    assert session.query(WaveOrderlines).one().quantity == 10
