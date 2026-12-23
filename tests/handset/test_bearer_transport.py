"""All handset identity/menu requests keep the bearer out of their URL."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from Handset.Common import UserMenu
from Handset.Processes import Login
with patch('Web.logging_config.init_service_logger'):
    import handset_server


class HandsetBearerTransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_socket_login_and_menu_only_send_bearer_in_header(self):
        token = 'test-private-bearer'
        for module, call, suffix, payload in (
            (handset_server, lambda: handset_server._validate_handset_token(token), '', {'id': 42}),
            (Login, lambda: Login.Login(SimpleNamespace(handset_token=token)), '', {'id': 42}),
            (UserMenu, lambda: UserMenu.fetch_user_processes(token), '/process-installs', [{'id': 3}]),
        ):
            response = AsyncMock(status=200)
            response.json.return_value = payload
            response.__aenter__.return_value = response
            session = AsyncMock()
            session.__aenter__.return_value = session
            session.get = MagicMock(return_value=response)
            with patch.object(module.aiohttp, 'ClientSession', return_value=session):
                self.assertEqual(await call(), payload)
            args, kwargs = session.get.call_args
            self.assertEqual(args[0], module.APP_BASE_URL + '/handset/user/self' + suffix)
            self.assertNotIn(token, args[0])
            self.assertEqual(kwargs['headers'], {'X-Handset-Token': token})


if __name__ == '__main__':
    unittest.main()
