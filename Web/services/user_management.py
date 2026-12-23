from __future__ import annotations

import re
from typing import Any, Iterable
from uuid import uuid4

from flask_security.utils import hash_password, verify_password
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from Web.models import Role, RolesUsers, User
from Web.permissions import BUILTIN_ROLE_NAMES, role_display_name


MINIMUM_PASSWORD_LENGTH = 8
UNSET = object()


class UserManagementError(ValueError):
    status_code = 400


class UserManagementNotFoundError(UserManagementError):
    status_code = 404


class UserManagementConflictError(UserManagementError):
    status_code = 400


def list_users(session: Session) -> list[User]:
    return session.query(User).order_by(User.email.asc()).all()


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise UserManagementNotFoundError("User not found")
    return user


def list_roles(session: Session) -> list[Role]:
    return session.query(Role).order_by(Role.name.asc()).all()


def get_role(session: Session, role_id: int) -> Role:
    role = session.get(Role, role_id)
    if role is None:
        raise UserManagementNotFoundError("Role not found")
    return role


def create_user(
    session: Session,
    *,
    email: str,
    password: str,
    role_ids: Iterable[int],
    username: str | None = None,
    active: bool = True,
    force_password_change: bool = False,
) -> User:
    normalized_email = _normalize_email(email)
    normalized_username = _normalize_optional_text(username)
    _ensure_unique_user_identity(
        session,
        email=normalized_email,
        username=normalized_username,
    )
    roles = _roles_for_ids(session, role_ids)

    user = User(
        email=normalized_email,
        username=normalized_username,
        password=_hash_valid_password(password),
        active=bool(active),
        force_password_change=bool(force_password_change),
        fs_uniquifier=str(uuid4()),
        roles=roles,
    )
    session.add(user)
    _commit(session, "A user with that email or username already exists")
    return user


def update_user(
    session: Session,
    user_id: int,
    *,
    actor_user_id: int | None = None,
    email: Any = UNSET,
    username: Any = UNSET,
    active: Any = UNSET,
    force_password_change: Any = UNSET,
    role_ids: Any = UNSET,
    password: Any = UNSET,
) -> User:
    user = get_user(session, user_id)

    normalized_email = user.email
    normalized_username = user.username
    if email is not UNSET:
        normalized_email = _normalize_email(email)
    if username is not UNSET:
        normalized_username = _normalize_optional_text(username)
    if email is not UNSET or username is not UNSET:
        _ensure_unique_user_identity(
            session,
            email=normalized_email,
            username=normalized_username,
            excluding_user_id=user.id,
        )

    normalized_role_ids = UNSET
    if role_ids is not UNSET:
        normalized_role_ids = _normalize_role_ids(role_ids)

    if actor_user_id == user.id:
        if active is not UNSET and not bool(active):
            raise UserManagementError("You cannot deactivate your own account")
        if normalized_role_ids is not UNSET:
            current_role_ids = {role.id for role in user.roles}
            if normalized_role_ids != current_role_ids:
                raise UserManagementError("You cannot change your own permissions")

    if email is not UNSET:
        user.email = normalized_email
    if username is not UNSET:
        user.username = normalized_username
    if active is not UNSET:
        user.active = bool(active)
    if force_password_change is not UNSET:
        user.force_password_change = bool(force_password_change)
    if normalized_role_ids is not UNSET:
        user.roles = _roles_for_ids(session, normalized_role_ids)
    if password is not UNSET:
        user.password = _hash_valid_password(password)
        invalidate_user_credentials(user)

    _commit(session, "A user with that email or username already exists")
    return user


def delete_user(
    session: Session,
    user_id: int,
    *,
    actor_user_id: int | None = None,
) -> None:
    user = get_user(session, user_id)
    if actor_user_id == user.id:
        raise UserManagementError("You cannot delete your own account")
    session.delete(user)
    _commit(session, "Unable to delete user")


def change_own_password(
    session: Session,
    user: User,
    *,
    current_password: str,
    new_password: str,
) -> User:
    if not verify_password(current_password, user.password):
        raise UserManagementError("Current password is incorrect")
    if new_password == current_password:
        raise UserManagementError("Choose a password that is different from the current one")

    user.password = _hash_valid_password(new_password)
    invalidate_user_credentials(user)
    user.force_password_change = False
    _commit(session, "Unable to change password")
    return user


def invalidate_user_credentials(user: User) -> None:
    """Invalidate browser/remember cookies and handset bearers in this transaction."""
    user.fs_uniquifier = str(uuid4())
    user.handset_token = None


def create_role(
    session: Session,
    *,
    name: str,
    description: str | None = None,
) -> Role:
    normalized_name = _normalize_role_name(name)
    if is_builtin_role_name(normalized_name):
        raise UserManagementError("Built-in group names are reserved")
    _ensure_unique_role_name(session, normalized_name)
    role = Role(
        name=normalized_name,
        description=_normalize_optional_text(description),
    )
    session.add(role)
    _commit(session, "A role with that name already exists")
    return role


def update_role(
    session: Session,
    role_id: int,
    *,
    name: str,
    description: Any = UNSET,
) -> Role:
    role = get_role(session, role_id)
    normalized_name = _normalize_role_name(name)
    builtin_name = _builtin_role_name(role.name)
    if builtin_name and normalized_name != builtin_name:
        raise UserManagementError(f"The {role_display_name(builtin_name)} group cannot be renamed")
    if not builtin_name and is_builtin_role_name(normalized_name):
        raise UserManagementError("Built-in group names are reserved")

    _ensure_unique_role_name(session, normalized_name, excluding_role_id=role.id)
    role.name = normalized_name
    if description is not UNSET:
        role.description = _normalize_optional_text(description)
    _commit(session, "A role with that name already exists")
    return role


def delete_role(session: Session, role_id: int) -> None:
    role = get_role(session, role_id)
    if is_builtin_role_name(role.name):
        raise UserManagementError(f"The {role_display_name(_builtin_role_name(role.name))} group cannot be deleted")
    if session.query(RolesUsers.id).filter(RolesUsers.role_id == role.id).first() is not None:
        raise UserManagementError("Roles assigned to users cannot be deleted")

    session.delete(role)
    _commit(session, "Unable to delete role")


def _normalize_email(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        raise UserManagementError("Email is required")
    return normalized


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _builtin_role_name(value: Any) -> str | None:
    compact = re.sub(r"[\s_-]+", "", str(value or "").casefold())
    return next((name for name in BUILTIN_ROLE_NAMES if name.replace("_", "") == compact), None)


def is_builtin_role_name(value: Any) -> bool:
    return _builtin_role_name(value) is not None


def _normalize_role_name(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        raise UserManagementError("Role name is required")
    return normalized


def _hash_valid_password(value: Any) -> str:
    password = str(value or "")
    if len(password) < MINIMUM_PASSWORD_LENGTH:
        raise UserManagementError(f"Password must be at least {MINIMUM_PASSWORD_LENGTH} characters")
    return hash_password(password)


def _normalize_role_ids(role_ids: Iterable[int]) -> set[int]:
    if role_ids is None:
        raise UserManagementError("At least one role is required")
    try:
        normalized = {int(role_id) for role_id in role_ids}
    except (TypeError, ValueError) as exc:
        raise UserManagementError("One or more selected roles are invalid") from exc
    if not normalized:
        raise UserManagementError("At least one role is required")
    return normalized


def _roles_for_ids(session: Session, role_ids: Iterable[int]) -> list[Role]:
    normalized_ids = _normalize_role_ids(role_ids)
    roles = session.query(Role).filter(Role.id.in_(normalized_ids)).all()
    if len(roles) != len(normalized_ids):
        raise UserManagementError("One or more selected roles do not exist")
    return roles


def _ensure_unique_user_identity(
    session: Session,
    *,
    email: str,
    username: str | None,
    excluding_user_id: int | None = None,
) -> None:
    email_query = session.query(User.id).filter(func.lower(User.email) == email.lower())
    if excluding_user_id is not None:
        email_query = email_query.filter(User.id != excluding_user_id)
    if email_query.first() is not None:
        raise UserManagementConflictError("User with this email already exists")

    if username is None:
        return
    username_query = session.query(User.id).filter(func.lower(User.username) == username.lower())
    if excluding_user_id is not None:
        username_query = username_query.filter(User.id != excluding_user_id)
    if username_query.first() is not None:
        raise UserManagementConflictError("User with this username already exists")


def _ensure_unique_role_name(
    session: Session,
    name: str,
    *,
    excluding_role_id: int | None = None,
) -> None:
    query = session.query(Role.id).filter(func.lower(Role.name) == name.lower())
    if excluding_role_id is not None:
        query = query.filter(Role.id != excluding_role_id)
    if query.first() is not None:
        raise UserManagementConflictError("Role with this name already exists")


def _commit(session: Session, conflict_message: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise UserManagementConflictError(conflict_message) from exc
