from __future__ import annotations

import json
from typing import Any, Dict, Optional
from uuid import uuid4

from flask import g, has_request_context, request
from flask_security import current_user
from flask_sqlalchemy.session import Session as FlaskSession
from sqlalchemy import event, text
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm.scoping import scoped_session


def _normalize_text(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value or None


def _normalize_upper(value: Optional[Any]) -> Optional[str]:
    text_value = _normalize_text(value)
    return text_value.upper() if text_value else None


class AuditSession(FlaskSession):
    @property
    def change_type(self) -> Optional[str]:
        return (self.info.get("audit_action") or {}).get("change_type")

    @change_type.setter
    def change_type(self, value: Optional[str]) -> None:
        self._set_action_value("change_type", _normalize_upper(value))

    @property
    def change_source(self) -> Optional[str]:
        return (self.info.get("audit_action") or {}).get("change_source")

    @change_source.setter
    def change_source(self, value: Optional[str]) -> None:
        self._set_action_value("change_source", _normalize_text(value))

    @property
    def reason_code(self) -> Optional[str]:
        return (self.info.get("audit_action") or {}).get("reason_code")

    @reason_code.setter
    def reason_code(self, value: Optional[str]) -> None:
        self._set_action_value("reason_code", _normalize_upper(value))

    def _set_action_value(self, key: str, value: Optional[str]) -> None:
        action = dict(self.info.get("audit_action") or {})
        if value is None:
            action.pop(key, None)
        else:
            action[key] = value
        if action:
            self.info["audit_action"] = action
        else:
            self.info.pop("audit_action", None)


def _resolve_session(session):
    if isinstance(session, scoped_session):
        return session()
    return session


def set_inventory_audit_action(
    session,
    *,
    change_type: str,
    change_source: str,
    reason_code: Optional[str] = None,
) -> None:
    session = _resolve_session(session)
    session.change_type = change_type
    session.change_source = change_source
    session.reason_code = reason_code


def _get_request_id() -> Optional[str]:
    if not has_request_context():
        return None

    existing = _normalize_text(getattr(g, "request_id", None))
    if existing:
        return existing

    request_id = _normalize_text(request.headers.get("X-Request-Id")) or str(uuid4())
    g.request_id = request_id
    return request_id


def _resolve_actor() -> Dict[str, Any]:
    actor: Dict[str, Any] = {}

    request_id = _get_request_id()
    if request_id:
        actor["request_id"] = request_id

    if not has_request_context():
        return actor

    request_actor = getattr(g, "audit_actor", None)
    if isinstance(request_actor, dict):
        actor.update({key: value for key, value in request_actor.items() if value is not None})
        return actor

    if getattr(current_user, "is_authenticated", False):
        actor["user_id"] = getattr(current_user, "id", None)
        actor["username"] = (
            _normalize_text(getattr(current_user, "username", None))
            or _normalize_text(getattr(current_user, "email", None))
        )
        return {key: value for key, value in actor.items() if value is not None}

    handset_user = getattr(g, "handset_user", None)
    if handset_user is not None:
        actor["user_id"] = getattr(handset_user, "id", None)
        actor["username"] = (
            _normalize_text(getattr(handset_user, "username", None))
            or _normalize_text(getattr(handset_user, "email", None))
        )
        return {key: value for key, value in actor.items() if value is not None}

    api_key_name = _normalize_text(getattr(g, "api_key_name", None))
    if api_key_name:
        actor["username"] = f"api_key:{api_key_name}"

    return {key: value for key, value in actor.items() if value is not None}


def _table_exists(connection, qualified_name: str) -> bool:
    try:
        return bool(
            connection.execute(
                text("SELECT to_regclass(:qualified_name) IS NOT NULL"),
                {"qualified_name": qualified_name},
            ).scalar()
        )
    except Exception:
        return False


def _normalize_reason_code_for_log(connection, reason_code: Optional[str]) -> Optional[str]:
    normalized_code = _normalize_upper(reason_code)
    if not normalized_code:
        return None

    if not _table_exists(connection, "wms.reason_codes"):
        return None

    try:
        return connection.execute(
            text(
                """
                SELECT code
                FROM wms.reason_codes
                WHERE code = :code
                  AND active IS TRUE
                """
            ),
            {"code": normalized_code},
        ).scalar()
    except Exception:
        return None


def _build_action_payload(session: AuditSession, connection) -> Dict[str, str]:
    action = dict(session.info.get("audit_action") or {})
    payload: Dict[str, str] = {}
    if session.info.get('inventory_completion_id') is not None:
        payload['completion_id'] = str(session.info['inventory_completion_id'])

    change_type = _normalize_upper(action.get("change_type"))
    if change_type:
        payload["change_type"] = change_type

    change_source = _normalize_text(action.get("change_source"))
    if change_source:
        payload["change_source"] = change_source

    reason_code = _normalize_reason_code_for_log(connection, action.get("reason_code"))
    if reason_code:
        payload["reason_code"] = reason_code
        action["reason_code"] = reason_code
    else:
        action.pop("reason_code", None)

    if action:
        session.info["audit_action"] = action
    else:
        session.info.pop("audit_action", None)

    return payload


def register_audit_session_events(db) -> None:
    session_factory = getattr(db.session, "session_factory", None)
    session_class = getattr(session_factory, "class_", None)
    if session_class is None:
        return

    if not event.contains(session_class, "before_flush", _push_audit_context):
        event.listen(session_class, "before_flush", _push_audit_context)
    if not event.contains(session_class, "after_transaction_end", _clear_audit_action):
        event.listen(session_class, "after_transaction_end", _clear_audit_action)


@event.listens_for(AuditSession, "before_flush", propagate=True)
def _push_audit_context(session: AuditSession, flush_context, instances) -> None:
    _send_audit_context(session)


def push_audit_context(session) -> None:
    """Send the audit actor and action to the database before a bulk statement.

    The inventory audit triggers read them from transaction settings. A flush
    sends them (``before_flush``), but a bulk UPDATE, INSERT or DELETE run
    through ``session.execute`` fires no flush when nothing is pending, so its
    rows would be logged with the previous action or none. Call this right
    before one. Sessions without the audit hook are left alone.
    """
    real = _resolve_session(session)
    # sessionmaker subclasses the configured class, so look up the hierarchy.
    if isinstance(real, AuditSession) or any(
        event.contains(cls, "before_flush", _push_audit_context)
        for cls in type(real).__mro__
        if isinstance(cls, type) and issubclass(cls, OrmSession)
    ):
        _send_audit_context(real)


def _send_audit_context(session) -> None:
    connection = session.connection()
    actor = _resolve_actor()
    if session.info.get("inventory_request_id"):
        actor["request_id"] = session.info["inventory_request_id"]
    if actor:
        session.info["audit_actor"] = actor
    else:
        session.info.pop("audit_actor", None)

    action = _build_action_payload(session, connection)

    actor_payload = json.dumps(session.info.get("audit_actor") or {})
    action_payload = json.dumps(action)
    # The settings are transaction-local. Skip re-sending what this transaction
    # already holds; any transaction or savepoint end forgets what was sent,
    # since a savepoint rollback restores the earlier values.
    scope = (connection, session.get_nested_transaction() or session.get_transaction())
    pushed = session.info.get("_audit_pushed")
    if pushed is not None and pushed[0][0] is scope[0] and pushed[0][1] is scope[1] and scope[1] is not None:
        if pushed[1] == actor_payload and pushed[2] == action_payload:
            return
    connection.execute(
        text("SELECT set_config('wms.audit_actor', :payload, true)"),
        {"payload": actor_payload},
    )
    connection.execute(
        text("SELECT set_config('wms.audit_action', :payload, true)"),
        {"payload": action_payload},
    )
    session.info["_audit_pushed"] = (scope, actor_payload, action_payload)


@event.listens_for(AuditSession, "after_transaction_end", propagate=True)
def _clear_audit_action(session: AuditSession, transaction) -> None:
    if transaction.parent is None or getattr(transaction, "nested", False):
        # A flush's own subtransaction leaves the settings in place.
        session.info.pop("_audit_pushed", None)
    if transaction.parent is None:
        session.info.pop("audit_action", None)
        session.info.pop('inventory_completion_id', None)
