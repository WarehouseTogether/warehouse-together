import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask, g
from sqlalchemy import create_engine
from sqlalchemy.orm import Session as SASession, scoped_session, sessionmaker


WEB_ROOT = Path(__file__).resolve().parents[2] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import audit


class _DummyDB:
    pass


class _ScopedAuditSession(SASession):
    @property
    def change_type(self):
        return (self.info.get("audit_action") or {}).get("change_type")

    @change_type.setter
    def change_type(self, value):
        action = dict(self.info.get("audit_action") or {})
        value = audit._normalize_upper(value)
        if value is None:
            action.pop("change_type", None)
        else:
            action["change_type"] = value
        if action:
            self.info["audit_action"] = action

    @property
    def change_source(self):
        return (self.info.get("audit_action") or {}).get("change_source")

    @change_source.setter
    def change_source(self, value):
        action = dict(self.info.get("audit_action") or {})
        value = audit._normalize_text(value)
        if value is None:
            action.pop("change_source", None)
        else:
            action["change_source"] = value
        if action:
            self.info["audit_action"] = action

    @property
    def reason_code(self):
        return (self.info.get("audit_action") or {}).get("reason_code")

    @reason_code.setter
    def reason_code(self, value):
        action = dict(self.info.get("audit_action") or {})
        value = audit._normalize_upper(value)
        if value is None:
            action.pop("reason_code", None)
        else:
            action["reason_code"] = value
        if action:
            self.info["audit_action"] = action


class _FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class _FakeConnection:
    def __init__(self, active_codes=None):
        self.active_codes = set(active_codes or [])
        self.audit_actor = None
        self.audit_action = None

    def execute(self, stmt, params=None):
        sql = str(stmt)
        params = params or {}

        if "to_regclass" in sql:
            return _FakeResult(True)

        if "FROM wms.reason_codes" in sql:
            code = params.get("code")
            return _FakeResult(code if code in self.active_codes else None)

        if "set_config('wms.audit_actor'" in sql:
            self.audit_actor = json.loads(params["payload"])
            return _FakeResult(None)

        if "set_config('wms.audit_action'" in sql:
            self.audit_action = json.loads(params["payload"])
            return _FakeResult(None)

        raise AssertionError(f"Unexpected SQL in test fake: {sql}")


class AuditSessionTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)

    def test_push_audit_context_normalizes_action_and_api_key_actor(self):
        session = audit.AuditSession(_DummyDB())
        fake_connection = _FakeConnection(active_codes={"DAMAGE"})
        session.connection = MagicMock(return_value=fake_connection)

        audit.set_inventory_audit_action(
            session,
            change_type="move",
            change_source=" api.move.move_loose ",
            reason_code=" damage ",
        )

        with self.app.test_request_context(headers={"X-Request-Id": "req-123"}):
            g.api_key_name = "scanner"
            with patch.object(audit, "current_user", SimpleNamespace(is_authenticated=False)):
                audit._push_audit_context(session, None, None)

        self.assertEqual(
            fake_connection.audit_actor,
            {"request_id": "req-123", "username": "api_key:scanner"},
        )
        self.assertEqual(
            fake_connection.audit_action,
            {
                "change_type": "MOVE",
                "change_source": "api.move.move_loose",
                "reason_code": "DAMAGE",
            },
        )
        self.assertEqual(session.info["audit_action"]["reason_code"], "DAMAGE")

    def test_invalid_reason_code_is_removed_from_action_payload(self):
        session = audit.AuditSession(_DummyDB())
        session.info["audit_action"] = {
            "change_type": "adjustment",
            "change_source": " api.inventory.adjust ",
            "reason_code": "unknown",
        }

        payload = audit._build_action_payload(session, _FakeConnection(active_codes={"DAMAGE"}))

        self.assertEqual(
            payload,
            {
                "change_type": "ADJUSTMENT",
                "change_source": "api.inventory.adjust",
            },
        )
        self.assertNotIn("reason_code", session.info["audit_action"])

    def test_actor_resolution_prefers_browser_then_handset_then_api_key(self):
        with self.app.test_request_context(headers={"X-Request-Id": "req-browser"}):
            with patch.object(
                audit,
                "current_user",
                SimpleNamespace(
                    is_authenticated=True,
                    id=7,
                    username="browser-user",
                    email="browser@example.com",
                ),
            ):
                actor = audit._resolve_actor()
            self.assertEqual(
                actor,
                {
                    "request_id": "req-browser",
                    "user_id": 7,
                    "username": "browser-user",
                },
            )

        with self.app.test_request_context(headers={"X-Request-Id": "req-handset"}):
            g.handset_user = SimpleNamespace(id=8, username=None, email="handset@example.com")
            with patch.object(audit, "current_user", SimpleNamespace(is_authenticated=False)):
                actor = audit._resolve_actor()
            self.assertEqual(
                actor,
                {
                    "request_id": "req-handset",
                    "user_id": 8,
                    "username": "handset@example.com",
                },
            )

        with self.app.test_request_context(headers={"X-Request-Id": "req-api"}):
            g.api_key_name = "integration"
            with patch.object(audit, "current_user", SimpleNamespace(is_authenticated=False)):
                actor = audit._resolve_actor()
            self.assertEqual(
                actor,
                {
                    "request_id": "req-api",
                    "username": "api_key:integration",
                },
            )

    def test_clear_audit_action_only_runs_on_outer_transaction_end(self):
        session = audit.AuditSession(_DummyDB())
        session.info["audit_action"] = {"change_type": "MOVE"}

        audit._clear_audit_action(session, SimpleNamespace(parent=object()))
        self.assertEqual(session.info["audit_action"], {"change_type": "MOVE"})

        audit._clear_audit_action(session, SimpleNamespace(parent=None))
        self.assertNotIn("audit_action", session.info)

    def test_set_inventory_audit_action_unwraps_scoped_session(self):
        engine = create_engine("sqlite:///:memory:")
        registry = scoped_session(sessionmaker(bind=engine, class_=_ScopedAuditSession))

        audit.set_inventory_audit_action(
            registry,
            change_type="receipt",
            change_source=" api.receipts.receive_blind ",
            reason_code=" damage ",
        )

        self.assertEqual(
            registry().info["audit_action"],
            {
                "change_type": "RECEIPT",
                "change_source": "api.receipts.receive_blind",
                "reason_code": "DAMAGE",
            },
        )
        registry.remove()


if __name__ == "__main__":
    unittest.main()
