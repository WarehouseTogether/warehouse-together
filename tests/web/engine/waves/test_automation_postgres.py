"""Waves take the steps their profile makes automatic, and only those (real PostgreSQL)."""

import os
from types import SimpleNamespace

import pytest
from sqlalchemy.schema import CreateTable

from tests.web.engine.test_stock_regressions_postgres import stock_db  # noqa: F401
from tests.web.engine.waves.test_quantity_wave_postgres import assign, reserve, waves  # noqa: F401
from tests.web.engine.waves.test_wave_review_postgres import pick_task
from Web.database import db
from Web.engine.allocation.opportunities import clear_pending_opportunities, drain_allocation_opportunities
from Web.engine.lifecycle import recompute_wave_status, update_wave_header
from Web.engine.waves import automation
from Web.engine.waves.automation import advance_due_waves, next_step

needs_postgres = pytest.mark.skipif(
    os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas'
)


@pytest.mark.parametrize(
    'allocated, requested, tasks, cluster, release, expected',
    [
        (True, False, False, True, True, 'CLUSTERING'),
        (True, False, False, False, True, None),  # clustering is manual, so release waits for it
        (True, False, True, False, True, 'RELEASED'),
        (True, False, True, True, False, None),
        (True, True, False, True, True, None),  # the clustering job has it
        (False, False, True, True, True, None),  # short of stock
    ],
)
def test_next_step_depends_only_on_the_waves_own_state(allocated, requested, tasks, cluster, release, expected):
    wave = SimpleNamespace(
        released_at=None, cancelled_at=None, closed_at=None, auto_cluster=cluster, auto_release=release
    )
    readiness = dict(
        all_orderlines_allocated=allocated, clustering_requested=requested, all_orderlines_have_pick_task=tasks
    )
    assert next_step(wave, readiness) == expected
    for finished in ('released_at', 'cancelled_at', 'closed_at'):
        assert next_step(SimpleNamespace(**{**vars(wave), finished: 'now'}), readiness) is None


@pytest.fixture
def auto(waves):  # noqa: F811
    """Wave A with one line, which nothing covers yet."""
    from Web.models import APIRequest

    session, wave, _other = waves
    with session.get_bind().begin() as connection:
        connection.execute(CreateTable(APIRequest.__table__, include_foreign_key_constraints=[]))
    clear_pending_opportunities()
    yield session, wave, assign(session, wave, 10)
    clear_pending_opportunities()


def settle(session, wave):
    """Commit a change to the wave as any command does, then let the worker run."""
    recompute_wave_status(wave.id)
    session.commit()
    report = drain_allocation_opportunities()
    session.refresh(wave)
    return report['waves_advanced']


@needs_postgres
def test_an_automatic_wave_goes_from_allocated_to_released(auto):
    from Web.models import APIRequest, TaskHeader

    session, wave, line = auto
    wave.auto_cluster = wave.auto_release = True
    partial = reserve(session, line, 6)
    assert settle(session, wave) == 0  # four units are still short, so the wave waits
    assert wave.clustering_requested_at is None

    rest = reserve(session, line, 4)
    assert settle(session, wave) == 1
    assert (wave.status, wave.released_at) == ('CLUSTERING', None)

    # The clustering job adds the tasks and clears the request; that alone brings on the release.
    for allocation in (partial, rest):
        pick_task(session, wave, line, allocation)
    update_wave_header(wave.id, {'clustering_requested_at': None})
    session.commit()
    assert drain_allocation_opportunities()['waves_advanced'] == 1
    session.refresh(wave)
    assert wave.status == 'RELEASED' and wave.released_at
    assert {task.status for task in session.query(TaskHeader)} == {'RELEASED'}
    history = session.query(APIRequest.actor, APIRequest.operation, APIRequest.response).order_by(APIRequest.created_at).all()
    assert [(row.actor, row.operation, row.response['new_status']) for row in history] == [
        (automation.ACTOR, f'WAVE:{wave.id}', 'CLUSTERING'),
        (automation.ACTOR, f'WAVE:{wave.id}', 'RELEASED'),
    ]


@needs_postgres
def test_a_manual_wave_is_never_moved(auto):
    session, wave, line = auto
    allocation = reserve(session, line, 10)
    assert settle(session, wave) == 0
    pick_task(session, wave, line, allocation)
    assert settle(session, wave) == 0
    assert (advance_due_waves(), wave.status) == (0, 'READY')


@needs_postgres
def test_the_scheduled_sweep_takes_a_step_that_was_missed(auto):
    session, wave, line = auto
    wave.auto_cluster = True
    reserve(session, line, 10)
    recompute_wave_status(wave.id)
    session.commit()
    clear_pending_opportunities()  # as if the web server had restarted
    assert advance_due_waves() == 1
    session.refresh(wave)
    assert wave.clustering_requested_at
    assert advance_due_waves() == 0


@needs_postgres
def test_a_step_that_fails_is_left_for_the_sweep(auto, monkeypatch):
    from Web.engine.waves import commands

    session, wave, line = auto
    wave.auto_cluster = True
    reserve(session, line, 10)
    with monkeypatch.context() as broken:
        broken.setattr(commands, 'change_status', lambda *_a, **_k: 1 / 0)
        assert settle(session, wave) == 0
    assert wave.clustering_requested_at is None
    assert advance_due_waves() == 1


@needs_postgres
def test_a_new_wave_copies_the_automatic_steps_of_its_profile(auto, monkeypatch):
    from Web.engine.waves.commands import create_wave
    from Web.models import WaveProfiles, Waves

    session, _wave, _line = auto
    monkeypatch.setattr(type(db), 'engine', property(lambda _db: session.get_bind()))
    session.add(WaveProfiles(id='P', name='P', wave_strategy_id='TEST', auto_allocate=True, auto_release=True))
    session.commit()

    def steps(name, **options):
        wave = session.get(Waves, create_wave(name, 'P', **options)['wave_id'])
        return wave.auto_allocate, wave.auto_cluster, wave.auto_release

    assert steps('From the profile') == (True, False, True)
    assert steps('Chosen for this wave', auto_allocate=False, auto_cluster=True) == (False, True, True)
