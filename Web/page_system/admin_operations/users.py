"""Page operations for the admin user and permission-group pages.

Every write goes through ``Web.services.user_management``, the same service the
``/api/users`` and ``/api/roles`` endpoints use, so password hashing, the
"at least one group" rule, the self-protection rules (an admin can't deactivate
themselves or change their own groups) and the reserved built-in group names
stay in one place. Payloads are checked with the same marshmallow schemas as
those endpoints.

Errors are raised as ``ValueError`` so the page shows their message.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

ADMIN_REQUIRED_MESSAGE = "Only administrators can manage users and permission groups."
PASSWORD_MISMATCH_MESSAGE = "Passwords do not match."

_FIELD_LABELS = {
    "email": "Email",
    "username": "Username",
    "password": "Password",
    "role_ids": "Permission group",
    "default_page": "Home page",
    "name": "Group name",
    "description": "Description",
}


def _current_user():
    from flask_security import current_user

    return current_user


def _require_admin() -> int:
    """Match the ``roles_required("admin")`` guard on the user endpoints."""
    user = _current_user()
    try:
        allowed = bool(getattr(user, "is_authenticated", False)) and user.has_role("admin")
    except Exception:
        allowed = False
    if not allowed:
        raise ValueError(ADMIN_REQUIRED_MESSAGE)
    return user.id


def _session():
    from Web.database import db

    return db.session


def _text(params: Mapping[str, Any], name: str) -> Optional[str]:
    value = params.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(params: Mapping[str, Any], name: str, label: str) -> int:
    value = params.get(name)
    try:
        if isinstance(value, bool) or value is None or str(value).strip() == "":
            raise ValueError
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} is required.") from None


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _load(schema, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate with an API schema and turn its errors into one readable message."""
    from marshmallow import ValidationError

    try:
        return schema.load(payload)
    except ValidationError as error:
        messages = error.messages if isinstance(error.messages, dict) else {"": error.messages}
        parts = []
        for field, problems in messages.items():
            problem = problems[0] if isinstance(problems, list) and problems else problems
            if isinstance(problem, dict):
                problem = next(iter(problem.values()), "is invalid")
                problem = problem[0] if isinstance(problem, list) and problem else problem
            label = _FIELD_LABELS.get(field, field)
            parts.append(f"{label}: {problem}" if label else str(problem))
        raise ValueError(" ".join(parts) or "Invalid values.") from None


def _role_ids(params: Mapping[str, Any]) -> list:
    """One ``role_id`` today; a ``role_ids`` list once forms have multi-selects."""
    raw = params.get("role_ids")
    if isinstance(raw, (list, tuple)):
        try:
            return [int(value) for value in raw if str(value).strip() != ""]
        except (TypeError, ValueError):
            raise ValueError("One or more selected permission groups are invalid.") from None
    return [_int(params, "role_id", "Permission group")]


def _check_passwords(params: Mapping[str, Any]) -> str:
    password = str(params.get("password") or "")
    if password != str(params.get("confirm_password") or ""):
        raise ValueError(PASSWORD_MISMATCH_MESSAGE)
    return password


def _summary(user) -> Dict[str, Any]:
    return {"id": user.id, "email": user.email, "active": bool(user.active)}


def create_user(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Create an active user with one starting group (more are added on the groups page)."""
    _require_admin()
    from Web.api.users import UserCreateSchema
    from Web.services import user_management

    password = _check_passwords(params)
    payload: Dict[str, Any] = {
        "email": _text(params, "email") or "",
        "username": _text(params, "username"),
        "password": password,
        "active": True,
        "force_password_change": _bool(params.get("force_password_change")),
        "role_ids": _role_ids(params),
    }
    data = _load(UserCreateSchema(), payload)
    user = user_management.create_user(_session(), **data)
    return _summary(user)


def update_user(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Save email, username and home page."""
    actor_id = _require_admin()
    from Web.api.session import DefaultPageSchema
    from Web.api.users import UserSchema
    from Web.services import user_management

    user_id = _int(params, "user_id", "User")
    data = _load(UserSchema(partial=True), {"email": _text(params, "email") or "", "username": _text(params, "username")})
    default_page = _load(DefaultPageSchema(), {"default_page": _text(params, "default_page")})["default_page"]

    session = _session()
    user = user_management.get_user(session, user_id)
    # update_user commits, so the home page is saved with the other fields or not at all.
    user.default_page = default_page
    user = user_management.update_user(session, user_id, actor_user_id=actor_id, **data)
    return _summary(user)


def reset_password(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Set a new password; this also signs the user out of browsers and handsets."""
    actor_id = _require_admin()
    from Web.api.users import UserSchema
    from Web.services import user_management

    user_id = _int(params, "user_id", "User")
    password = _check_passwords(params)
    data = _load(
        UserSchema(partial=True),
        {"password": password, "force_password_change": _bool(params.get("force_password_change"))},
    )
    user = user_management.update_user(_session(), user_id, actor_user_id=actor_id, **data)
    return _summary(user)


def set_active(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    actor_id = _require_admin()
    from Web.services import user_management

    user_id = _int(params, "user_id", "User")
    if "active" not in params:
        raise ValueError("active is required.")
    user = user_management.update_user(_session(), user_id, actor_user_id=actor_id, active=_bool(params.get("active")))
    return _summary(user)


def add_role(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    actor_id = _require_admin()
    from Web.services import user_management

    session = _session()
    user_id = _int(params, "user_id", "User")
    role_id = _int(params, "role_id", "Permission group")
    user = user_management.get_user(session, user_id)
    role_ids = {role.id for role in user.roles}
    if role_id in role_ids:
        raise ValueError("This user is already in that permission group.")
    user = user_management.update_user(session, user_id, actor_user_id=actor_id, role_ids=role_ids | {role_id})
    return {**_summary(user), "role_ids": sorted(role.id for role in user.roles)}


def remove_role(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    actor_id = _require_admin()
    from Web.services import user_management

    session = _session()
    user_id = _int(params, "user_id", "User")
    role_id = _int(params, "role_id", "Permission group")
    user = user_management.get_user(session, user_id)
    role_ids = {role.id for role in user.roles}
    if role_id not in role_ids:
        raise ValueError("This user is not in that permission group.")
    if role_ids == {role_id}:
        raise ValueError("A user must stay in at least one permission group. Add another group first.")
    user = user_management.update_user(session, user_id, actor_user_id=actor_id, role_ids=role_ids - {role_id})
    return {**_summary(user), "role_ids": sorted(role.id for role in user.roles)}


def create_group(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.services import user_management

    role = user_management.create_role(
        _session(),
        name=_text(params, "name") or "",
        description=_text(params, "description"),
    )
    return {"id": role.id, "name": role.name}


def update_group(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.services import user_management

    role = user_management.update_role(
        _session(),
        _int(params, "role_id", "Permission group"),
        name=_text(params, "name") or "",
        description=_text(params, "description"),
    )
    return {"id": role.id, "name": role.name}


def delete_group(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.services import user_management

    role_id = _int(params, "role_id", "Permission group")
    user_management.delete_role(_session(), role_id)
    return {"id": role_id}


OPERATIONS = {
    "users.create": create_user,
    "users.update": update_user,
    "users.reset_password": reset_password,
    "users.set_active": set_active,
    "users.add_role": add_role,
    "users.remove_role": remove_role,
    "users.create_group": create_group,
    "users.update_group": update_group,
    "users.delete_group": delete_group,
}
