"""Handset bearer transport and log privacy regressions; no database required."""
import io
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask
from werkzeug.exceptions import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'Web'))
from Web.api import auth_utils, handset, logs
from flask_smorest import Api
from Web.logging_config import JSONFormatter, RedactingFormatter, setup_service_logger


class HandsetUserHeaderTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.user = SimpleNamespace(id=42, active=True)
        self.model = MagicMock()
        self.model.query.filter_by.return_value.first.return_value = self.user
        self.mock_user = patch.object(handset, 'User', self.model)
        self.mock_user.start()
        self.addCleanup(self.mock_user.stop)

    def resolve(self, path_id='self', token=None):
        headers = {'X-Handset-Token': token} if token else {}
        with self.app.test_request_context('/handset/user/' + path_id, headers=headers):
            return handset._user_for_handset_request(path_id)

    def test_self_uses_header_and_never_treats_self_as_a_token(self):
        self.assertIs(self.resolve(token='test-bearer'), self.user)
        self.model.query.filter_by.assert_called_once_with(handset_token='test-bearer')

    def test_self_without_header_rejects_even_if_caller_has_other_auth(self):
        with self.assertRaises(HTTPException) as caught:
            self.resolve()
        self.assertEqual(caught.exception.code, 401)
        self.model.query.filter_by.assert_not_called()

    def test_legacy_client_header_must_match_path(self):
        with self.assertRaises(HTTPException) as caught:
            self.resolve('test-bearer', 'someone-else')
        self.assertEqual(caught.exception.code, 403)
        self.model.query.filter_by.assert_not_called()
        self.assertIs(self.resolve('test-bearer', 'test-bearer'), self.user)

    def test_unknown_and_inactive_user_rejected(self):
        for user in (None, SimpleNamespace(active=False)):
            self.model.query.filter_by.return_value.first.return_value = user
            with self.assertRaises(HTTPException) as caught:
                self.resolve(token='test-bearer')
            self.assertEqual(caught.exception.code, 404)


class HandsetUserRouteTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY='test-only', API_TITLE='Test',
                               API_VERSION='1', OPENAPI_VERSION='3.0.3')
        Api(self.app).register_blueprint(handset.blp)
        self.client = self.app.test_client()
        self.user = SimpleNamespace(id=42, username='operator', email='operator@example.test', active=True)
        self.model = MagicMock()
        self.model.query.filter_by.return_value.first.return_value = self.user
        for mock_patch in (patch.object(handset, 'User', self.model),
                           patch.object(auth_utils, 'User', self.model),
                           patch.object(auth_utils, '_get_session_authenticated_user', return_value=None)):
            mock_patch.start()
            self.addCleanup(mock_patch.stop)

    def test_existing_route_serializes_header_user_without_credential(self):
        response = self.client.get('/handset/user/self', headers={'X-Handset-Token': 'test-bearer'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {'id': 42, 'username': 'operator', 'email': 'operator@example.test'})
        self.assertNotIn('test-bearer', response.get_data(as_text=True))

    def test_all_three_user_routes_still_require_authentication(self):
        for suffix in ('', '/processes', '/process-installs'):
            response = self.client.get('/handset/user/self' + suffix)
            self.assertEqual(response.status_code, 401)
        self.model.query.filter_by.assert_not_called()

    def test_invalid_or_inactive_header_never_returns_identity_or_menu(self):
        for user in (None, SimpleNamespace(active=False)):
            self.model.query.filter_by.return_value.first.return_value = user
            for suffix in ('', '/processes', '/process-installs'):
                response = self.client.get('/handset/user/self' + suffix,
                                           headers={'X-Handset-Token': 'test-bearer'})
                self.assertEqual(response.status_code, 401)


class HandsetLogPrivacyTest(unittest.TestCase):
    def record(self, message, *args, **extras):
        record = logging.LogRecord('werkzeug', logging.INFO, __file__, 1, message, args, None)
        record.__dict__.update(extras)
        return record

    def test_json_masks_encoded_legacy_paths_and_nested_headers(self):
        token = 'private%2Fbearer'
        record = self.record('GET %s HTTP/1.1', '/handset/user/' + token + '/process-installs',
                             request={'url': '/handset/user/' + token,
                                      'headers': {'X-Handset-Token': 'private-bearer'}})
        result = JSONFormatter().format(record)
        self.assertNotIn(token, result)
        self.assertNotIn('private-bearer', result)
        self.assertEqual(json.loads(result)['message'],
                         'GET /handset/user/[REDACTED]/process-installs HTTP/1.1')

    def test_console_masks_exceptions_and_preserves_self_route(self):
        try:
            raise ValueError('http://localhost/handset/user/private-bearer/processes')
        except ValueError:
            record = self.record('GET /handset/user/self/process-installs')
            record.exc_info = sys.exc_info()
        for formatter in (RedactingFormatter(), JSONFormatter()):
            result = formatter.format(record)
            self.assertNotIn('private-bearer', result)
            self.assertIn('/handset/user/self/process-installs', result)
            self.assertIn('[REDACTED]', result)

    def test_installed_service_handlers_redact_file_and_console(self):
        with tempfile.TemporaryDirectory() as directory, patch('sys.stdout', new_callable=io.StringIO) as console:
            with patch('Web.logging_config.LOG_DIRS', {'privacy-test': Path(directory)}):
                logger = setup_service_logger('privacy-test')
                try:
                    logger.info('GET /handset/user/private-bearer/process-installs HTTP/1.1')
                    text = (Path(directory) / 'privacy-test.log').read_text()
                    self.assertNotIn('private-bearer', text + console.getvalue())
                    self.assertIn('[REDACTED]', text)
                    self.assertIn('[REDACTED]', console.getvalue())
                finally:
                    for handler in logger.handlers:
                        handler.close()
                    logger.handlers.clear()

    def test_historical_json_and_plain_logs_mask_before_search_and_return(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'web.log'
            source.write_text(json.dumps({'timestamp': '2026-09-18T12:00:00', 'message':
                             'GET /handset/user/private-bearer/process-installs'}) + '\n' +
                             '2026-09-18 12:00:01,000 [INFO] werkzeug: GET /handset/user/private-bearer\n')
            original = source.read_text()
            with patch.object(logs, 'get_log_files', return_value=[source]):
                entries = logs.get_log_entries('web')
                self.assertEqual(len(entries), 2)
                self.assertNotIn('private-bearer', json.dumps(entries))
                self.assertEqual(logs.get_log_entries('web', search='private-bearer'), [])
                self.assertEqual(len(logs.get_log_entries('web', search='process-installs')), 1)
            self.assertEqual(source.read_text(), original)


if __name__ == '__main__':
    unittest.main()
