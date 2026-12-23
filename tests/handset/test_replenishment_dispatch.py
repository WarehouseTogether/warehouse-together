"""No-network checks for replenishment dispatch, claim races and back-out."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from Handset.Processes.Move import single_step_replen as process


class Session:
    async def __aenter__(self): return self
    async def __aexit__(self, *args): return False


class Config:
    async def get(self, name, default=None, **kwargs):
        return False if name.startswith('require_') else default


def task(header_id, detail_id=None, **detail):
    return {
        'task_header': {'id': header_id, 'status': 'RELEASED', 'user_id': None},
        'task_detail': {'id': detail_id or header_id, 'from_location_id': 'BULK', 'to_location_id': 'FACE',
                        'product_id': 'SKU', 'planned_quantity': '10', 'actual_quantity': '0', **detail},
    }


def client(answers):
    return SimpleNamespace(handset_token='token', title=AsyncMock(), alert=AsyncMock(), refresh_desktop_ui=AsyncMock(),
                           handset_input=AsyncMock(side_effect=answers))


def run(screen, next_tasks, statuses):
    with patch.object(process, 'get_next_move_task', AsyncMock(side_effect=next_tasks)) as dispatch, \
            patch.object(process, 'update_task_status', AsyncMock(side_effect=statuses)) as update:
        asyncio.run(process.start(screen, {'id': 1}, Config()))
    return dispatch, update


def alerts(screen):
    return [call.args[0] for call in screen.alert.await_args_list]


def test_lost_claim_race_moves_on_to_the_next_task():
    screen = client(['Next', 'Next', '10', 'Next'])
    _, update = run(
        screen,
        [task(1), task(2), None],
        [(False, 'HTTP 409: Task 1 is in status IN_PROGRESS and cannot be claimed'), (True, 'OK'), (True, 'OK')],
    )
    assert [call.args[:2] for call in update.await_args_list] == [('IN PROGRESS', 1), ('IN PROGRESS', 2), ('COMPLETE', 2)]
    assert not any('Failed to claim' in message for message in alerts(screen))


def test_other_claim_failure_still_stops():
    screen = client([])
    run(screen, [task(1)], [(False, 'HTTP 403: Cannot claim')])
    assert alerts(screen) == ['Failed to claim task: HTTP 403: Cannot claim']


def test_refused_release_on_back_out_is_reported():
    screen = client(['back'])
    run(screen, [task(1)], [(True, 'OK'), (False, 'HTTP 409: Task 1 has details in progress')])
    assert 'could not be released and is still assigned to you' in alerts(screen)[-1]


def test_dispatch_error_is_not_reported_as_an_empty_queue():
    screen = client([])
    run(screen, [process.DispatchError('HTTP 401: Authentication required')], [])
    assert alerts(screen) == ['Could not fetch the next replenishment task: HTTP 401: Authentication required']


def test_live_source_location_is_shown():
    screen = client(['back'])
    run(screen, [task(1, effective_from_location_id='MOVED')], [(True, 'OK'), (True, 'OK')])
    assert screen.handset_input.await_args_list[0].args[0] == 'Go to From Location: MOVED'


def _response(status, body):
    response = MagicMock(status=status)
    response.json = AsyncMock(return_value=body)
    response.text = AsyncMock(return_value=str(body))
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)
    return context


class HttpSession(Session):
    def __init__(self, status, body):
        self.status, self.body, self.params = status, body, None

    def get(self, url, params=None, **kwargs):
        self.params = params
        return _response(self.status, self.body)


@pytest.mark.parametrize('status,body,expected', [
    (404, {'message': 'No pending task details found'}, None),
    (200, {'data': {'task_header': {'id': 1}}}, {'task_header': {'id': 1}}),
])
def test_next_task_sends_the_user_filter(status, body, expected):
    session = HttpSession(status, body)
    with patch.object(process, 'handset_session', return_value=session):
        assert asyncio.run(process.get_next_move_task(None, 7, 'token')) == expected
    assert session.params['filter[user_id]'] == 7
    assert 'user_id' not in session.params


def test_next_task_server_error_raises():
    session = HttpSession(500, {'message': 'boom'})
    with patch.object(process, 'handset_session', return_value=session):
        with pytest.raises(process.DispatchError, match='HTTP 500: boom'):
            asyncio.run(process.get_next_move_task(None, 7, 'token'))
