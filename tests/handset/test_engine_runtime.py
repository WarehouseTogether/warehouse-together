"""Regression coverage for session ownership and reconnect/input boundaries."""

import asyncio
import unittest
import tempfile
from unittest.mock import AsyncMock, patch

from ClientManager import ClientManager

with patch('Web.logging_config.init_service_logger'):
    import handset_server as server


class EngineRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.trace_directory = tempfile.TemporaryDirectory()
        self.sio = AsyncMock()
        self.patches = [patch.object(server, 'sio', self.sio),
                        patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 1})),
                        patch.dict('os.environ', {'WT_HANDSET_TRACE_JOURNAL': self.trace_directory.name + '/traces.sqlite3'})]
        for name in ('clients', 'sessions', 'disconnect_cleanup_tasks'):
            self.patches.append(patch.object(server, name, {}))
        for mock_patch in self.patches:
            mock_patch.start()
        self.client = ClientManager('first', self.sio)
        self.client.handset_token = 'test-token'
        self.client.user = {'id': 1}
        server.clients['first'] = self.client
        server.sessions['test-token'] = 'first'

    async def asyncTearDown(self):
        await server.shutdown_clients(None)
        for mock_patch in reversed(self.patches):
            mock_patch.stop()
        self.trace_directory.cleanup()

    async def prompt(self, title):
        for _ in range(100):
            request = self.client.pending_request
            if request and request['title'] == title:
                return request
            await asyncio.sleep(0)
        self.fail(f'Prompt did not appear: {title}')

    async def test_direct_launch_uses_original_workflow_and_rejects_second_launch(self):
        async def menu(client):
            await client.handset_input('Menu', type='buttons', options=['Receive'])
            self.fail('Desktop launch should transfer control out of menu')

        results = []

        async def process(client, user, install_id):
            results.append((install_id, await client.handset_input('Scan item')))
            await asyncio.Future()

        with patch.object(server, 'user_menu', menu), patch.object(server, 'call_process_install', process):
            owner = asyncio.create_task(server.main(self.client))
            self.client.task = owner
            await self.prompt('Menu')
            self.assertEqual(await server.on_start_install('first', {'install_id': 42}), {'accepted': True})
            self.assertEqual(await server.on_start_install('first', {'install_id': 43}), {'accepted': False})
            request = await self.prompt('Scan item')
            self.assertIs(self.client.task, owner)
            await server.on_input_response('first', {'input': 'SKU-42', 'request_id': request['request_id']})
            await asyncio.sleep(0)
            self.assertEqual(results, [(42, 'SKU-42')])

    async def test_revoked_bearer_cannot_answer_prompt_or_launch_on_existing_socket(self):
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value=None)):
            for event, payload in (
                (server.on_input_response, {'input': 'answer', 'request_id': 'old'}),
                (server.on_start_install, {'install_id': 42}),
            ):
                self.assertEqual(await event('first', payload), {'accepted': False})
        self.assertTrue(self.client.reset_requested)
        self.assertEqual(self.sio.disconnect.await_count, 2)

    async def test_launch_queued_while_menu_is_loading(self):
        loading = asyncio.Event()
        release = asyncio.Event()

        async def menu(client):
            loading.set()
            await release.wait()
            await client.handset_input('Menu')

        async def process(client, user, install_id):
            self.assertEqual(install_id, 42)
            await client.handset_input('Process')

        with patch.object(server, 'user_menu', menu), patch.object(server, 'call_process_install', process):
            self.client.task = asyncio.create_task(server.main(self.client))
            await loading.wait()
            await server.on_start_install('first', {'install_id': 42})
            release.set()
            await self.prompt('Process')
            self.assertTrue(self.client.is_running)

    async def test_takeover_disconnects_previous_socket_and_preserves_owner_and_header(self):
        async def workflow():
            await self.client.title('Receiving')
            await self.client.handset_input('Scan item')

        owner = self.client.task = asyncio.create_task(workflow())
        request = await self.prompt('Scan item')
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 1})):
            await server.on_connect('second', {}, {'handsetToken': 'test-token'})
        self.assertNotIn('first', server.clients)
        self.assertIs(server.clients['second'].task, owner)
        self.sio.disconnect.assert_awaited_once_with('first')
        self.sio.emit.assert_any_await('title', {'title': 'Receiving'}, room='second')
        self.sio.emit.assert_any_await('input_request', request, room='second')
        await server.on_disconnect('first')
        self.assertFalse(server.disconnect_cleanup_tasks)
        await server.on_input_response('first', {'input': 'stale', 'request_id': request['request_id']})
        self.assertFalse(self.client.future.done())

    async def test_distinct_tokens_keep_workflow_and_prompt_ownership_separate(self):
        async def workflow(client):
            await client.handset_input('Own prompt')
            await asyncio.Future()

        self.client.task = asyncio.create_task(workflow(self.client))
        first_request = await self.prompt('Own prompt')
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 2})), patch.object(server, 'main', workflow):
            await server.on_connect('other', {}, {'handsetToken': 'other-test-token'})
        other = server.clients['other']
        for _ in range(100):
            if other.pending_request:
                break
            await asyncio.sleep(0)
        self.assertIsNotNone(other.pending_request)
        self.assertIs(server.clients['first'], self.client)
        self.assertEqual(server.sessions, {'test-token': 'first', 'other-test-token': 'other'})
        self.sio.disconnect.assert_not_awaited()
        wrong = await server.on_input_response('first', {'input': 'other answer', 'request_id': other.pending_request['request_id']})
        self.assertEqual(wrong, {'accepted': False})
        self.assertFalse(self.client.future.done())
        self.assertFalse(other.future.done())
        accepted = await server.on_input_response('first', {'input': 'own answer', 'request_id': first_request['request_id']})
        self.assertEqual(accepted, {'accepted': True})
        self.assertFalse(other.future.done())

    async def test_late_response_cannot_answer_next_prompt(self):
        result = []

        async def workflow():
            result.append(await self.client.handset_input('First'))
            result.append(await self.client.handset_input('Second'))

        self.client.task = asyncio.create_task(workflow())
        first = await self.prompt('First')
        self.assertEqual(
            await server.on_input_response('first', {'input': 'A', 'request_id': first['request_id']}),
            {'accepted': True},
        )
        second = await self.prompt('Second')
        for data in (
            {'input': 'A', 'request_id': first['request_id']},
            {'input': 'A'},
            None,
            [],
            {'input': 3, 'request_id': second['request_id']},
        ):
            self.assertEqual(await server.on_input_response('first', data), {'accepted': False})
            self.assertFalse(self.client.future.done())
        await server.on_input_response('first', {'input': 'B', 'request_id': second['request_id']})
        await self.client.task
        self.assertEqual(result, ['A', 'B'])

    async def test_reconnect_during_processing_does_not_replay_completed_request(self):
        processing = asyncio.Event()

        async def workflow():
            await self.client.title('Receiving')
            await self.client.handset_input('Scan item')
            processing.set()
            await asyncio.Future()

        self.client.task = asyncio.create_task(workflow())
        request = await self.prompt('Scan item')
        self.client.accept_response({'input': 'SKU', 'request_id': request['request_id']})
        # Also cover the interval before the awaiting workflow resumes.
        self.sio.emit.reset_mock()
        await self.client.handle_reconnection()
        self.sio.emit.assert_awaited_with('input_request', None, room='first')
        await processing.wait()
        self.assertIsNone(self.client.pending_request)

    async def test_expiration_cancels_direct_process_during_io(self):
        processing = asyncio.Event()
        cancelled = asyncio.Event()

        async def menu(client):
            await client.handset_input('Menu')

        async def process(*args):
            processing.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        with (
            patch.object(server, 'user_menu', menu),
            patch.object(server, 'call_process_install', process),
            patch.object(server, 'DISCONNECT_GRACE_SECONDS', 0),
        ):
            self.client.task = asyncio.create_task(server.main(self.client))
            await self.prompt('Menu')
            await server.on_start_install('first', {'install_id': 42})
            await processing.wait()
            await server._cleanup_disconnected_client('test-token', 'first')
            self.assertTrue(cancelled.is_set())
            self.assertTrue(self.client.task.cancelled())
            self.assertFalse(server.clients)
            self.assertFalse(server.sessions)

    async def test_reconnect_cancels_pending_expiration(self):
        self.client.task = asyncio.create_task(self.client.handset_input('Scan'))
        await self.prompt('Scan')
        await server.on_disconnect('first')
        cleanup = server.disconnect_cleanup_tasks['test-token']
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 1})):
            await server.on_connect('second', {}, {'handsetToken': 'test-token'})
        await asyncio.gather(cleanup, return_exceptions=True)
        self.assertTrue(cleanup.cancelled())
        self.assertIs(server.clients['second'], self.client)

    async def test_invalid_launch_payload_is_rejected_without_ending_workflow(self):
        for data in (None, [], {}, {'install_id': True}, {'install_id': '42'}, {'install_id': -1}):
            self.assertEqual(await server.on_start_install('first', data), {'accepted': False})
        self.assertIsNone(self.client.pending_install_id)

    async def test_fresh_login_retires_previous_workflow_before_new_run(self):
        self.client.task = asyncio.create_task(self.client.handset_input('Old prompt'))
        await self.prompt('Old prompt')
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 1})), patch.object(server, 'main', AsyncMock()):
            await server.on_connect('second', {}, {'handsetToken': 'new-login-token'})
        self.assertTrue(self.client.task.done())
        self.assertTrue(self.client.reset_requested)
        self.assertNotIn('first', server.clients)
        self.assertEqual(server.sessions, {'new-login-token': 'second'})
        await server.clients['second'].task

    async def test_ended_token_cannot_reconnect_and_error_has_client_readable_code(self):
        store = server.get_trace_store()
        store.revoke('revoked-test-token')
        with patch.object(server, '_validate_handset_token', AsyncMock(return_value={'id': 1})):
            with self.assertRaises(server.socketio.exceptions.ConnectionRefusedError) as caught:
                await server.on_connect('second', {}, {'handsetToken': 'revoked-test-token'})
        self.assertEqual(caught.exception.error_args['data']['code'], 'SESSION_ENDED')
        self.assertNotIn('second', server.clients)
