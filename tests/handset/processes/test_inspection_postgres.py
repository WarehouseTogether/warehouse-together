"""Handset/desktop handoff against the real engine in disposable test schemas."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from Handset.Common.Flows import inspection
from Web.engine.inspection import service
from Web.models import Inventory, InspectionResults
from tests.web.engine.test_stock_regressions_postgres import stock_db  # noqa: F401
from tests.web.engine.inspection.test_uat_snapshots_postgres import inspection_db  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas'
)


@pytest.fixture
def handset_request(monkeypatch, inspection_db):
    async def request(_client, method, path, payload=None):
        parts = path.strip('/').split('/')
        if method == 'GET':
            return service.state(int(parts[0]))
        if parts[1] == 'cancel':
            return service.cancel(int(parts[0]), payload['revision'], payload['reason'])
        return service.submit(int(parts[0]), payload, channel='HANDSET')

    monkeypatch.setattr(inspection, 'request', request)


@pytest.mark.parametrize('answer,outcome', [('Yes', 'QUARANTINE'), ('No', 'ACCEPT')])
def test_handset_completes_same_conditional_profile_as_desktop(inspection_db, handset_request, answer, outcome):
    stock = inspection_db.query(Inventory).one()
    state = service.start(stock.id, 'RETURN', 'handset-test')
    client = SimpleNamespace(
        title=AsyncMock(), handset_input=AsyncMock(side_effect=[answer, 'Continue', 'Finish', 'Done'])
    )
    asyncio.run(inspection.call(client, state['id']))
    result = service.state(state['id'])
    assert result['status'] == 'COMPLETED' and result['outcome'] == outcome
    saved = inspection_db.query(InspectionResults).filter_by(inspection_id=state['id'], status='COMPLETED').all()
    assert {r.channel for r in saved} == {'HANDSET'}
    assert stock.quantity == 10


def test_handset_resumes_desktop_answer_and_keeps_audit_channels(inspection_db, handset_request):
    stock = inspection_db.query(Inventory).one()
    state = service.start(stock.id, 'RETURN', 'desktop-test')
    service.submit(
        state['id'],
        {'step_code': 'damage', 'revision': state['revision'], 'request_key': 'desktop-answer', 'answer': False},
        channel='DESKTOP',
    )
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['Continue', 'Finish', 'Done']))
    asyncio.run(inspection.call(client, state['id']))
    assert 'Record outcome: ACCEPT' in client.handset_input.call_args_list[0].args[0]
    result = service.state(state['id'])
    assert result['status'] == 'COMPLETED'
    saved = {r['step_code']: r for r in result['results']}
    assert saved['damage']['channel'] == 'DESKTOP'
    assert saved['damage']['result']['answer'] is False
    assert saved['good']['channel'] == 'HANDSET'


def test_handset_cancellation_retains_saved_result(inspection_db, handset_request):
    stock = inspection_db.query(Inventory).one()
    state = service.start(stock.id, 'RETURN', 'cancel-test')
    service.submit(
        state['id'], {'step_code': 'damage', 'revision': 0, 'request_key': 'answer', 'answer': False}, channel='DESKTOP'
    )
    client = SimpleNamespace(
        title=AsyncMock(),
        handset_input=AsyncMock(
            side_effect=[
                'Inspection options',
                'Cancel inspection',
                'Wrong answer',
                'Cancel inspection',
                'Done',
            ]
        ),
    )
    asyncio.run(inspection.call(client, state['id']))
    result = service.state(state['id'])
    assert result['status'] == 'CANCELLED'
    assert result['subject']['cancellation_reason'] == 'Wrong answer'
    assert next(r for r in result['results'] if r['step_code'] == 'damage')['result']['answer'] is False
    assert stock.quantity == 10
