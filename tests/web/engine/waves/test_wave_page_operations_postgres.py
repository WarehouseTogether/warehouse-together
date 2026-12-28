"""What Manage Wave does through its page operations, on real PostgreSQL in throwaway schemas."""

import json
import os
from types import SimpleNamespace

import pytest
from sqlalchemy import func
from sqlalchemy.schema import CreateTable

from tests.web.engine.test_stock_regressions_postgres import stock_db  # noqa: F401
from tests.web.engine.waves.test_quantity_wave_postgres import assign, reserve, waves  # noqa: F401
from tests.web.engine.waves.test_wave_review_postgres import pick_task
from Web.engine.waves.commands import WaveOperationError, change_status
from Web.engine.waves.overview import wave_overview
from Web.page_system.admin_operations.waves import OPERATIONS
from Web.page_system.rendering.helpers import page_operations

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas')


@pytest.fixture
def desk(waves, monkeypatch):  # noqa: F811
    from Web.models import APIRequest

    session, wave, other = waves
    with session.get_bind().begin() as connection:
        connection.execute(CreateTable(APIRequest.__table__, include_foreign_key_constraints=[]))
    who = SimpleNamespace(id=1)
    monkeypatch.setattr('flask_login.current_user', who)

    def press(name, key=None, **params):
        """As the page's button does: recorded, and committed once."""
        params = {'wave_id': str(wave.id), **params}
        return page_operations.execute_page_operation(
            f'waves.{name}', params, page_name='wave_order_selection', button_id=name, request_key=key, payload=params
        )

    return SimpleNamespace(session=session, wave=wave, other=other, press=press, who=who)


def available(session):
    from Web.engine.waves.selection import select_wave_lines

    return sum(line['quantity'] for line in select_wave_lines(order_ids=['ORDER']))


@pytest.mark.parametrize('reserved', [0, 4, 10])
def test_cancelling_a_wave_gives_back_its_reserved_stock_and_units(desk, reserved):
    from Web.models import Allocations

    session, wave = desk.session, desk.wave
    line = assign(session, wave, 10)
    if reserved:
        reserve(session, line, reserved)
    session.commit()

    desk.press('cancel')

    session.expire_all()
    assert (wave.status, line.quantity) == ('CANCELLED', 0) and wave.cancelled_at
    held = session.query(func.coalesce(func.sum(Allocations.quantity), 0)).filter(Allocations.status == 'ALLOCATED').scalar()
    assert held == 0
    # All ten units can go on another wave. Before, reserved ones stayed with the cancelled wave.
    assert available(session) == 10


def test_a_wave_with_picked_stock_is_not_cancelled(desk):
    session, wave = desk.session, desk.wave
    line = assign(session, wave, 10)
    pick_task(session, wave, line, reserve(session, line, 4, picked=True))
    session.commit()
    assert wave_overview(wave.id)['cancel_blocked']
    with pytest.raises(WaveOperationError):
        desk.press('cancel')
    session.rollback()
    session.refresh(line)
    assert line.quantity == 10


def test_the_record_says_why_each_step_is_not_available(desk):
    session, wave = desk.session, desk.wave
    empty = wave_overview(wave.id)
    assert (empty['number_of_orders'], empty['allocation_percentage'], empty['add_blocked']) == (0, None, '')
    assert empty['allocate_blocked'] and empty['cluster_blocked'] and empty['release_blocked'] and empty['remove_blocked']

    line = assign(session, wave, 10)
    reserve(session, line, 4)
    session.commit()
    part = wave_overview(wave.id)
    assert (part['number_of_orders'], part['allocation_percentage'], part['allocate_blocked']) == (1, 40.0, '')
    assert part['cluster_blocked'] and not part['defer_blocked']

    reserve(session, line, 6)
    session.commit()
    ready = wave_overview(wave.id)
    assert ready['allocation_percentage'] == 100.0 and ready['allocate_blocked'] and not ready['cluster_blocked']

    change_status(wave.id, 'CANCELLED')
    session.commit()
    over = wave_overview(wave.id)
    assert all(over[f'{step}_blocked'] for step in ('add', 'remove', 'allocate', 'cluster', 'release', 'defer', 'finish', 'cancel'))
    assert wave_overview(999_999) is None
    assert OPERATIONS['waves.record']({'wave_id': 'x'}, 'test') is None


def orders(session, count):
    from Web.models import Orderlines, Orders

    ids = [f'MANY-{n:04}' for n in range(count)]
    session.add_all([Orders(id=name, client_id='CLIENT', status='NEW') for name in ids])
    session.flush()
    session.add_all(
        [Orderlines(id=f'{name}-1', order_id=name, product_id='SKU', owner_id='OWNER', ordered_quantity=1, fulfilment_quantity=1) for name in ids]
    )
    session.commit()
    return ids


def test_more_than_500_orders_are_added_and_removed_in_one_go(desk):
    from Web.models import WaveOrderlines

    ids = orders(desk.session, 1050)
    result = desk.press('add_orders', order_ids=ids)
    assert (result['order_count'], result['summary']) == (1050, '1,050 orders added.')
    assert desk.session.query(WaveOrderlines).filter_by(wave_id=desk.wave.id).count() == 1050
    result = desk.press('remove_orders', order_ids=ids, deallocate=True)
    assert (result['order_count'], result['summary']) == (1050, '1,050 orders removed.')
    assert wave_overview(desk.wave.id)['number_of_orders'] == 0


def test_a_failure_part_way_adds_none_of_them(desk, monkeypatch):
    from Web.engine.waves import commands
    from Web.models import WaveOrderlines

    ids, real, calls = orders(desk.session, 1050), commands.change_membership, []

    def fails_on_the_third_batch(*args, **options):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError('connection lost')
        return real(*args, **options)

    monkeypatch.setattr(commands, 'change_membership', fails_on_the_third_batch)
    with pytest.raises(RuntimeError):
        desk.press('add_orders', order_ids=ids)
    desk.session.rollback()
    assert desk.session.query(WaveOrderlines).filter_by(wave_id=desk.wave.id).count() == 0


def test_orders_that_can_no_longer_be_waved_are_reported(desk):
    assign(desk.session, desk.other, 10)  # every unit of ORDER is on the other wave
    ids = orders(desk.session, 2)
    result = desk.press('add_orders', order_ids=['ORDER', *ids])
    assert result['summary'] == '2 of 3 orders added. The others no longer have units to wave.'
    with pytest.raises(ValueError, match='None of these orders'):
        desk.press('add_orders', order_ids=['ORDER'])
    desk.session.rollback()


def test_a_repeated_request_gets_the_first_answer_and_does_nothing(desk):
    from Web.models import APIRequest, Waves

    ids = orders(desk.session, 1)
    added = desk.press('add_orders', key='k1', order_ids=ids)
    params = {'wave_id': str(desk.wave.id), 'order_ids': ids}
    desk.press('remove_orders', key='k2', order_ids=ids)

    def repeat(payload):
        return page_operations.repeated_page_operation(
            'waves.add_orders', page_name='wave_order_selection', button_id='add_orders', request_key='k1', payload=payload
        )

    assert repeat(params) == added
    assert wave_overview(desk.wave.id)['number_of_orders'] == 0  # the repeat did not add it again
    with pytest.raises(Exception):  # the same key for something else is refused
        repeat({**params, 'order_ids': ['ORDER']})
    desk.who.id = 2
    assert repeat(params) is None  # another user's key finds nothing
    assert desk.session.query(APIRequest).count() == 2 and desk.session.query(Waves).count() == 2


def test_deferring_uses_what_the_user_was_shown(desk):
    session, wave = desk.session, desk.wave
    line = assign(session, wave, 10)
    reserve(session, line, 4)
    session.commit()

    shown = OPERATIONS['waves.defer_preview']({'wave_id': wave.id}, 'test')
    assert shown['deferred_units'] == 6 and 'Order ORDER, item SKU: 6' in shown['lines']
    session.refresh(line)
    assert line.quantity == 10  # looking changes nothing

    line.version += 1
    session.commit()
    with pytest.raises(WaveOperationError):
        desk.press('defer', reason='Short', expected_versions=shown['expected_versions'])
    session.rollback()
    with pytest.raises(ValueError, match='open it again'):
        desk.press('defer', reason='Short', expected_versions='')
    session.rollback()

    shown = OPERATIONS['waves.defer_preview']({'wave_id': wave.id}, 'test')
    assert json.loads(shown['expected_versions'])
    desk.press('defer', reason='Short', expected_versions=shown['expected_versions'])
    session.refresh(line)
    assert line.quantity == 4
    assert available(session) == 6
