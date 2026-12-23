import asyncio
import json
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer, TestClient

from ClientManager import ClientManager, SessionReset
from Handset_Server.diagnostics import TraceStore, SessionTrace, active_client, SessionLogHandler, sanitize
from Handset_Server.diagnostic_http import handset_session
from Handset_Server.session_support import install_support
from Handset_Server.support_auth import sign, verify, BadData


class TraceFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'trace.sqlite3'
        self.store = TraceStore(self.path)
        self.client = ClientManager('operator-socket', AsyncMock())
        self.client.user = {'id': 12, 'username': 'Picker'}
        self.client.handset_token = 'private-bearer'
        self.client.trace = SessionTrace(self.client, self.store)
        self.context = active_client.set(self.client)

    async def asyncTearDown(self):
        active_client.reset(self.context)
        self.store.close()
        self.directory.cleanup()


class TraceTest(TraceFixture):

    async def test_prompt_response_and_code_logs_share_identity_and_hide_credentials(self):
        self.client.trace.run_id = 'run-1'
        prompt = asyncio.create_task(self.client.handset_input('Scan tote', options=['back']))
        await asyncio.sleep(0)
        request_id = self.client.pending_request['request_id']
        handler = SessionLogHandler()
        handler.emit(logging.LogRecord('pick', logging.WARNING, 'pick.py', 42,
                                      'Unexpected value private-bearer', (), None, 'choose_tote'))
        self.assertTrue(self.client.accept_response({'input': 'TOTE-1', 'request_id': request_id}))
        self.assertFalse(self.client.accept_response({'input': 'TOTE-1', 'request_id': request_id}))
        self.assertEqual(await prompt, 'TOTE-1')
        self.store.flush()
        detail = self.store.detail(self.client.trace.id)
        events = detail['events']
        self.assertEqual([e['kind'] for e in events], ['prompt', 'code_log', 'response_accepted'])
        self.assertTrue(all(e['run_id'] == 'run-1' for e in events))
        self.assertNotIn('private-bearer', json.dumps(detail))
        self.assertEqual(events[1]['data']['line'], 42)
        self.assertEqual(events[-1]['action_id'], request_id)

    async def test_sensitive_response_is_not_stored(self):
        prompt = asyncio.create_task(self.client.handset_input('Private value', sensitive=True))
        await asyncio.sleep(0)
        self.client.accept_response({'input': 'unlogged-value', 'request_id': self.client.pending_request['request_id']})
        await prompt
        self.store.flush()
        self.assertNotIn('unlogged-value', json.dumps(self.store.detail(self.client.trace.id)))

    async def test_debug_scope_expires_and_other_sessions_do_not_leak(self):
        record = logging.LogRecord('pick', logging.DEBUG, 'pick.py', 2, 'selected branch', (), None)
        handler = SessionLogHandler()
        handler.emit(record)
        self.client.trace.debug_until = time.time() + 30
        handler.emit(record)
        token = active_client.set(None)
        handler.emit(record)
        active_client.reset(token)
        self.client.trace.debug_until = 1
        handler.emit(record)
        self.store.flush()
        self.assertEqual(len(self.store.detail(self.client.trace.id)['events']), 1)

    async def test_history_paginates_and_survives_restart_without_live_controls(self):
        for n in range(6):
            self.client.record('step', {'n': n})
        self.store.revoke('private-bearer')
        self.store.flush()
        first = self.store.detail(self.client.trace.id, limit=2)
        self.assertEqual([e['seq'] for e in first['events']], [5, 6])
        self.assertTrue(first['has_older'])
        self.assertEqual([e['seq'] for e in self.store.detail(self.client.trace.id, before=5, limit=2)['events']], [3, 4])
        self.store.close()
        self.store = TraceStore(self.path)
        self.assertEqual(self.store.detail(self.client.trace.id)['session']['status'], 'interrupted')
        self.assertTrue(self.store.is_revoked('private-bearer'))
        self.assertFalse(self.store.is_revoked('new-sign-in'))

    async def test_retention_bounds_history_and_keeps_sequence_numbers(self):
        self.store.max_events = 3
        for n in range(101):
            self.client.record('step', {'n': n})
        self.store.flush()
        self.assertEqual([e['seq'] for e in self.store.detail(self.client.trace.id)['events']], [99, 100, 101])

    async def test_writer_failure_does_not_interrupt_operator_input(self):
        from unittest.mock import patch
        with patch.object(self.store, 'connect', side_effect=OSError('disk unavailable')):
            prompt = asyncio.create_task(self.client.handset_input('Scan'))
            await asyncio.sleep(0)
            self.client.accept_response({'input': 'SKU1', 'request_id': self.client.pending_request['request_id']})
            self.assertEqual(await prompt, 'SKU1')
            self.store.flush()
        self.assertGreater(self.store.dropped, 0)
        self.assertEqual(self.store.error, 'OSError')

    async def test_reset_breaks_prompt_and_blocks_stale_input_and_launch(self):
        prompt = asyncio.create_task(self.client.handset_input('Scan'))
        await asyncio.sleep(0)
        request_id = self.client.pending_request['request_id']
        self.client.request_reset()
        self.assertFalse(self.client.accept_response({'input': 'SKU', 'request_id': request_id}))
        self.assertFalse(self.client.request_install(42))
        with self.assertRaises(asyncio.CancelledError):
            await prompt
        with self.assertRaises(SessionReset):
            await self.client.handset_input('Must not appear')

    async def test_reset_waits_for_http_outcome_and_prevents_cleanup_mutations(self):
        entered, release = asyncio.Event(), asyncio.Event()
        seen = []
        async def operation(request):
            seen.append(request.headers.get('X-Request-Id'))
            entered.set()
            await release.wait()
            return web.json_response({'data': {'id': 123}}, status=201)
        app = web.Application()
        app.router.add_post('/move', operation)
        async with TestServer(app) as server:
            async def workflow():
                async with handset_session() as session:
                    try:
                        async with session.post(server.make_url('/move'), json={'quantity': 2}) as response:
                            self.assertEqual((await response.json())['data']['id'], 123)
                        await self.client.handset_input('Next')
                    finally:
                        async with session.post(server.make_url('/move')):
                            pass
            task = asyncio.create_task(workflow())
            await entered.wait()
            self.client.request_reset()
            self.assertFalse(task.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0])
        self.assertFalse(self.client.trace.unknown_operations)
        self.store.flush()
        events = self.store.detail(self.client.trace.id)['events']
        finished = next(event for event in events if event['kind'] == 'request_finished')
        self.assertEqual(finished['data']['status'], 201)
        self.assertEqual(finished['data']['result_ids'], {'id': 123})

    async def test_mutating_timeout_remains_uncertain(self):
        async def operation(request):
            return web.json_response({'message': 'outcome unavailable'}, status=503)
        app = web.Application()
        app.router.add_post('/move', operation)
        async with TestServer(app) as server:
            async with handset_session() as session:
                async with session.post(server.make_url('/move')):
                    pass
        self.assertEqual(len(self.client.trace.unknown_operations), 1)


class SupportTest(TraceFixture):
    async def support_app(self, recovery_server):
        self.clients = {self.client.sid: self.client}
        self.sessions = {self.client.handset_token: self.client.sid}
        app = web.Application()
        install_support(app, clients=self.clients, sessions=self.sessions, sio=self.client.sio,
                        get_store=lambda: self.store, restart=AsyncMock(), cancel_cleanup=lambda _: None,
                        app_base_url=str(recovery_server.make_url('')).rstrip('/'))
        return TestClient(TestServer(app))

    async def test_admin_view_does_not_replace_operator_and_commands_are_idempotent(self):
        from unittest.mock import patch
        calls = []
        async def recover(request):
            message = verify('test-secret', 'recover', request.headers['X-Handset-Support'])
            calls.append(message)
            return web.json_response({'task_ids': [10], 'equipment_ids': ['E1']})
        app = web.Application()
        app.router.add_post('/handset/sessions/recovery', recover)
        self.client.task = asyncio.create_task(self.client.handset_input('Scan'))
        await asyncio.sleep(0)
        self.store.flush()
        with patch.dict('os.environ', {'SECRET_KEY': 'test-secret'}):
            async with TestServer(app) as recovery_server:
                async with await self.support_app(recovery_server) as browser:
                    rejected = await browser.post('/support')
                    self.assertEqual(rejected.status, 403)
                    def headers(action, **extra):
                        return {'X-Handset-Support': sign('test-secret', 'control',
                            {'actor_id': 1, 'session_id': self.client.trace.id, 'action': action, **extra})}
                    result = await browser.post('/support', headers=headers('detail'))
                    self.assertEqual(result.status, 200)
                    self.client.sio.disconnect.assert_not_called()
                    self.assertFalse(self.client.task.done())
                    result = await browser.post('/support', headers=headers('reset', command_id='command-1'))
                    self.assertEqual(result.status, 202)
                    await self.client.recovery_task
                    result = await browser.post('/support', headers=headers('reset', command_id='command-1'))
                    self.assertEqual(result.status, 202)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(self.client.trace.status, 'active')
                    self.assertFalse(self.client.reset_requested)
                    await self.client.task

    async def test_unknown_outcome_blocks_detach(self):
        from unittest.mock import patch
        app = web.Application()
        self.client.trace.unknown_operations['request-1'] = {'request_id': 'request-1'}
        with patch.dict('os.environ', {'SECRET_KEY': 'test-secret'}):
            async with TestServer(app) as recovery_server:
                async with await self.support_app(recovery_server) as browser:
                    token = sign('test-secret', 'control', {'actor_id': 1, 'session_id': self.client.trace.id, 'action': 'reset', 'command_id': 'c1'})
                    await browser.post('/support', headers={'X-Handset-Support': token})
                    await self.client.recovery_task
                    self.assertEqual(self.client.trace.status, 'recovery_required')
                    self.assertTrue(self.client.reset_requested)
                    self.assertIn('unknown outcome', self.client.trace.recovery_error)

    async def test_end_revokes_old_bearer_and_repeat_command_returns_ended_session(self):
        from unittest.mock import patch
        app = web.Application()
        async def recover(request):
            return web.json_response({'equipment_ids': ['E1'], 'task_ids': [10]})
        app.router.add_post('/handset/sessions/recovery', recover)
        with patch.dict('os.environ', {'SECRET_KEY': 'test-secret'}):
            async with TestServer(app) as recovery_server:
                async with await self.support_app(recovery_server) as browser:
                    token = sign('test-secret', 'control', {'actor_id': 1, 'session_id': self.client.trace.id, 'action': 'end', 'command_id': 'end-1'})
                    await browser.post('/support', headers={'X-Handset-Support': token})
                    await self.client.recovery_task
                    self.store.flush()
                    self.assertTrue(self.store.is_revoked(self.client.handset_token))
                    self.assertFalse(self.clients)
                    self.assertFalse(self.sessions)
                    self.client.sio.disconnect.assert_awaited_once_with(self.client.sid)
                    result = await browser.post('/support', headers={'X-Handset-Support': token})
                    self.assertEqual(result.status, 200)
                    self.assertEqual((await result.json())['session']['status'], 'ended')

    async def test_reviewed_uncertain_outcome_is_audited_before_recovery(self):
        from unittest.mock import patch
        app = web.Application()
        async def recover(request):
            return web.json_response({'equipment_ids': [], 'task_ids': []})
        app.router.add_post('/handset/sessions/recovery', recover)
        self.client.trace.unknown_operations['request-1'] = {'request_id': 'request-1'}
        with patch.dict('os.environ', {'SECRET_KEY': 'test-secret'}):
            async with TestServer(app) as recovery_server:
                async with await self.support_app(recovery_server) as browser:
                    token = sign('test-secret', 'control', {'actor_id': 1, 'session_id': self.client.trace.id, 'action': 'reset', 'command_id': 'reset-reviewed', 'outcome_review': 'Checked inventory audit: movement committed once.'})
                    await browser.post('/support', headers={'X-Handset-Support': token})
                    await self.client.recovery_task
                    await self.client.task
        self.store.flush()
        events = self.store.detail(self.client.trace.id)['events']
        reviewed = next(event for event in events if event['kind'] == 'outcomes_reviewed')
        requested = next(event for event in events if event['kind'] == 'recovery_requested')
        self.assertLess(reviewed['seq'], requested['seq'])
        self.assertEqual(reviewed['data']['actor_id'], 1)
        self.assertFalse(self.client.trace.unknown_operations)


def test_nested_credentials_and_wrong_purpose_are_rejected():
    data = sanitize({'headers': {'Authorization': 'Bearer xyz', 'Cookie': 'session=secret'}, 'password': 'secret', 'scan': 'TOTE1'})
    assert 'xyz' not in json.dumps(data)
    assert 'secret' not in json.dumps(data)
    assert data['scan'] == 'TOTE1'
    text = sanitize("Failed password='several secret words' Authorization: Basic YWJjMTIz")
    assert 'several secret words' not in text
    assert 'YWJjMTIz' not in text
    with unittest.TestCase().assertRaises(BadData):
        verify('secret', 'recover', sign('secret', 'control', {}))
