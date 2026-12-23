"""Web-admin bridge and shared detach policy for handset recovery."""
import os
from datetime import datetime, timezone

import requests
from flask import current_app

from Handset_Server.diagnostics import credential_hash
from Handset_Server.support_auth import sign
from Web.models import Equipment, TaskHeader, User


def operator_work(session, user_id):
    equipment = session.query(Equipment.id).filter(Equipment.current_user_id == user_id).order_by(Equipment.id).limit(100).all()
    tasks = session.query(TaskHeader.id, TaskHeader.reference, TaskHeader.container_id, TaskHeader.equipment_id).filter(
        TaskHeader.user_id == user_id, TaskHeader.status.notin_(['COMPLETE', 'CANCELLED'])
    ).order_by(TaskHeader.id).limit(100).all()
    return {'equipment_ids': [row.id for row in equipment],
            'tasks': [{'id': row.id, 'reference': row.reference, 'container_id': row.container_id, 'equipment_id': row.equipment_id} for row in tasks],
            'possibly_truncated': len(equipment) == 100 or len(tasks) == 100}


def proxy(payload):
    origin = current_app.config.get("HANDSET_INTERNAL_URL") or os.getenv(
        "HANDSET_INTERNAL_URL", f"http://127.0.0.1:{os.getenv('HANDSET_SERVER_PORT', '8081')}"
    )
    token = sign(current_app.config["SECRET_KEY"], "control", payload)
    try:
        response = requests.post(f"{origin.rstrip('/')}/support", headers={"X-Handset-Support": token}, timeout=10)
        data = response.json()
    except (requests.RequestException, ValueError):
        return {"message": "Handset session service is unavailable. Refresh the session to check whether a requested action completed."}, 503
    return data, response.status_code


def detach_operator(session, *, user_id, expected_credential, actor_id, end_session=False):
    """Detach ownership, retaining load links, completed details and stock facts.

    Called only after the handset's workflow has stopped at a safe boundary.
    Assignment remains on the equipment/container so normal scanning can reclaim
    it. Work without either association returns to the available pool.
    """
    actor = session.get(User, actor_id)
    if not actor or not actor.active or not actor.has_role("admin"):
        raise PermissionError("Administrator access is no longer available")
    user = session.query(User).filter(User.id == user_id).with_for_update().one_or_none()
    ended_marker = 'revoked:' + expected_credential
    if user and end_session and user.handset_token == ended_marker:
        # An earlier response may have been lost after this transaction committed.
        return {'equipment_ids': [], 'task_ids': [], 'already_ended': True}
    if not user or credential_hash(user.handset_token) != expected_credential:
        raise ValueError("The operator's sign-in has changed. Review their current session before releasing work.")
    equipment = session.query(Equipment).filter(Equipment.current_user_id == user_id).order_by(Equipment.id).with_for_update().all()
    tasks = session.query(TaskHeader).filter(TaskHeader.user_id == user_id,
                                             TaskHeader.status.notin_(["COMPLETE", "CANCELLED"])).order_by(TaskHeader.id).with_for_update().all()
    now = datetime.now(timezone.utc)
    for task in tasks:
        task.user_id = None
        task.assigned_at = None
        task.status = "ASSIGNED" if task.equipment_id or task.container_id else "RELEASED"
    for item in equipment:
        item.current_user_id = None
        item.logged_on_at = None
        item.last_logged_off_at = now
    result = {"equipment_ids": [item.id for item in equipment], "task_ids": [task.id for task in tasks]}
    if end_session:
        # Prevent WhoAmI from silently reissuing a handset bearer. Only a fresh
        # sign-in replaces this marker, without invalidating other web sessions.
        user.handset_token = ended_marker
    session.commit()
    return result
