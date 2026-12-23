import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Handset.Common import UserMenu as menu
from Handset.Common import ProcessManager as processes


class MenuAndLaunchTest(unittest.IsolatedAsyncioTestCase):
    async def choose(self, installs, selections):
        client = SimpleNamespace(
            handset_token='test-token', handset_input=AsyncMock(side_effect=selections), alert=AsyncMock()
        )
        with patch.object(menu, 'fetch_user_processes', AsyncMock(return_value=installs)):
            result = await menu.user_menu(client)
        return result, client

    async def test_mixed_folders_and_leaves_can_launch_and_navigate(self):
        installs = [
            {'id': 1, 'menu_path': 'Receive', 'display_name': 'Receive'},
            {'id': 2, 'menu_path': 'Stock/Count', 'display_name': 'Count'},
        ]
        result, _ = await self.choose(installs, ['Receive'])
        self.assertEqual(result['id'], 1)
        result, _ = await self.choose(installs, ['Stock', 'back', 'Stock', 'Count'])
        self.assertEqual(result['id'], 2)

    async def test_duplicate_labels_cannot_hide_an_install_or_folder(self):
        installs = [
            {'id': 1, 'menu_path': 'Stock/Count', 'display_name': 'Count'},
            {'id': 2, 'menu_path': 'Stock', 'display_name': 'Stock'},
            {'id': 3, 'menu_path': 'Stock', 'display_name': 'Stock'},
            {'id': 4, 'menu_path': 'Stock', 'display_name': 'Stock (1)'},
        ]
        result, client = await self.choose(installs, ['Stock (1) (1)'])
        self.assertEqual(result['id'], 4)
        options = client.handset_input.call_args.kwargs['options']
        self.assertEqual(len(options), len(set(options)))
        self.assertIn('Stock', options)

    async def test_root_back_or_unknown_choice_does_not_corrupt_menu_depth(self):
        result, client = await self.choose([{'id': 1, 'menu_path': 'Receive'}], ['back', 'missing', 'Receive'])
        self.assertEqual(result['id'], 1)
        self.assertEqual(client.alert.await_count, 2)
        self.assertTrue(all(call.args[0] == 'Select item' for call in client.handset_input.call_args_list))

    async def test_denied_disabled_and_unverifiable_installs_never_load_script(self):
        client = SimpleNamespace(handset_token='test-token', alert=AsyncMock())
        for rows in ([], [{'id': 7}], [{'id': 42, 'active': False}]):
            with (
                patch.object(processes, 'fetch_user_processes', AsyncMock(return_value=rows)),
                patch.object(processes.aiohttp, 'ClientSession') as session,
            ):
                result = await processes.call_process_install(client, {'id': 1}, 42)
                self.assertEqual(result['status'], 'error')
                session.assert_not_called()
        with (
            patch.object(processes, 'fetch_user_processes', AsyncMock(side_effect=RuntimeError('offline'))),
            patch.object(processes.aiohttp, 'ClientSession') as session,
        ):
            result = await processes.call_process_install(client, {'id': 1}, 42)
            self.assertEqual(result['status'], 'error')
            session.assert_not_called()

    async def test_allowed_install_executes_but_freshly_disabled_detail_does_not(self):
        client = SimpleNamespace(handset_token='test-token', alert=AsyncMock())
        response = AsyncMock(status=200)
        session = AsyncMock()
        # aiohttp get returns an async context manager, not a coroutine.
        session.get = lambda *args, **kwargs: response
        response.__aenter__.return_value = response
        session.__aenter__.return_value = session
        execute = AsyncMock(return_value={'status': 'ok'})
        with (
            patch.object(processes, 'fetch_user_processes', AsyncMock(return_value=[{'id': 42, 'active': True}])),
            patch.object(processes.aiohttp, 'ClientSession', return_value=session),
            patch.object(processes, '_execute_process_install', execute),
        ):
            response.json.return_value = {'id': 42, 'active': True, 'display_name': 'Receive'}
            self.assertEqual(await processes.call_process_install(client, {'id': 1}, 42), {'status': 'ok'})
            execute.assert_awaited_once()
            execute.reset_mock()
            response.json.return_value = {'id': 42, 'active': False}
            self.assertEqual((await processes.call_process_install(client, {'id': 1}, 42))['status'], 'error')
            execute.assert_not_awaited()

    async def test_process_path_is_absolute_and_independent_of_launch_directory(self):
        path = processes._resolve_process_path('Stock/CheckSKUInBin.py')
        self.assertTrue(Path(path).is_absolute())
        self.assertTrue(Path(path).is_file())
        # Both installation and subprocess execution use the same resolver.
        for escaped in ('../../ClientManager.py', '/tmp/outside.py'):
            with self.assertRaises(ValueError):
                processes._resolve_process_path(escaped)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'example.py'
            source.write_text('loaded = True\n')
            loaded = processes._load_process_module(str(source), 'handset.test_loader')
            self.assertTrue(loaded.loaded)

    async def test_menu_fetch_failure_raises_useful_error_instead_of_returning_text(self):
        session = AsyncMock()
        session.__aenter__.return_value = session
        session.get = lambda *args, **kwargs: response
        response = AsyncMock(status=503)
        response.__aenter__.return_value = response
        with patch.object(menu.aiohttp, 'ClientSession', return_value=session):
            with self.assertRaisesRegex(ValueError, 'HTTP 503'):
                await menu.fetch_user_processes('test-token')
            response.status = 200
            response.json.return_value = 'bad payload'
            with self.assertRaisesRegex(ValueError, 'Unexpected handset process list'):
                await menu.fetch_user_processes('test-token')
