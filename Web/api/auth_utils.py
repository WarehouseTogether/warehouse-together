from functools import wraps
from dataclasses import dataclass
from typing import Optional, Tuple
from datetime import datetime, timezone

from flask import request, abort, current_app, g, session
from flask_security import current_user
# from flask_security.utils import verify_hash  # Remove this import
from passlib.hash import pbkdf2_sha256  # Import pbkdf2_sha256 for verification
from passlib.exc import UnknownHashError  # Import the exception

from Web.models import APIKey, User, HandsetProcessInstalls, HandsetProcesses, Role
from Web.database import db
from Web.permissions import BUILTIN_ROLE_NAMES, effective_role_names
from Handset_Server.support_auth import bearer_is_ended

__all__ = [
    "require_session_or_api_key",
    "validate_session_or_api_key",
    "require_operational_access",
    "check_operational_access",
]


def _get_session_authenticated_user():
    try:
        if hasattr(current_user, 'is_authenticated') and current_user.is_authenticated:
            return current_user

        user_id = session.get('_user_id')
        if user_id:
            try:
                user = User.query.get(int(user_id))
                if user and user.active:
                    return user
            except (ValueError, TypeError):
                pass
    except Exception as e:
        current_app.logger.debug(f"Session check error: {e}")
    return None


def _store_request_audit_actor(*, user=None, api_key_name=None):
    actor = {}

    if user is not None:
        actor["user_id"] = getattr(user, "id", None)
        actor["username"] = (
            getattr(user, "username", None)
            or getattr(user, "email", None)
            or None
        )
    elif api_key_name:
        actor["username"] = f"api_key:{api_key_name}"

    g.audit_actor = {key: value for key, value in actor.items() if value is not None}



@dataclass(frozen=True)
class APIKeyPrincipal:
    """Request identity detached from commit-expired ORM credential rows."""
    id: int
    name: str
    scopes: Optional[Tuple[str, ...]]
    client_ids: Optional[Tuple[str, ...]]
    owner_ids: Optional[Tuple[str, ...]]

    @classmethod
    def from_record(cls, record):
        def frozen_list(name):
            value = getattr(record, name, None)
            return None if value is None else tuple(value)
        return cls(record.id, record.name, frozen_list('scopes'),
                   frozen_list('client_ids'), frozen_list('owner_ids'))


def authenticate_api_key(provided_key):
    """Shared credential verification; capability checks run outside catches."""
    if not provided_key:
        return False
    for key_obj in APIKey.query.filter_by(is_active=True):
        expiry = getattr(key_obj, "expires_at", None)
        if expiry is not None:
            expiry = expiry.replace(tzinfo=timezone.utc) if expiry.tzinfo is None else expiry
            if expiry <= datetime.now(timezone.utc):
                continue
        try:
            matches = pbkdf2_sha256.verify(provided_key, key_obj.key_hash)
        except (UnknownHashError, ValueError, TypeError):
            current_app.logger.warning("API key %s has an invalid hash; skipping", key_obj.id)
            continue
        if not matches:
            continue
        principal = APIKeyPrincipal.from_record(key_obj)
        key_obj.last_used_at = datetime.now(timezone.utc)
        db.session.commit()
        # The scope loader runs on every subsequent ORM SELECT. Keeping an
        # expired ORM key in g would recursively SELECT its scope fields.
        g.api_key = principal
        g.api_key_name = principal.name
        _store_request_audit_actor(api_key_name=principal.name)
        return True
    return False


def validate_session_or_api_key():
    """Validate that the request has either:
    1) an authenticated Flask-Security session (browser login), OR
    2) a valid global API key provided in the configured header (default: 'X-API-Key'), OR
    3) a valid handset token provided in the 'X-Handset-Token' header.

    If validation fails, aborts with HTTP 401.
    If validation succeeds, returns True.
    """
    # --- 1. Check for authenticated session --------------------------------
    session_user = _get_session_authenticated_user()
    if session_user:
        if getattr(session_user, "force_password_change", False) is True and request.endpoint not in {
            "session.WhoAmI", "session.ChangePassword",
        }:
            abort(403, description="Change your password before continuing")
        _store_request_audit_actor(user=session_user)
        return True

    # --- 2. Check for handset token in request header ----------------------
    handset_token = request.headers.get("X-Handset-Token")
    if handset_token:
        if bearer_is_ended(handset_token):
            abort(401, description="Handset session ended; sign in again")
        user = User.query.filter_by(handset_token=handset_token).first()
        if user and user.active:
            if getattr(user, "force_password_change", False) is True:
                abort(403, description="Change your password in the web application before using the handset")
            # Stash user info for downstream use if needed
            g.handset_user = user
            _store_request_audit_actor(user=user)
            return True

    # --- 3. Check for API key in request header -----------------------------
    header_name = current_app.config.get("API_KEY_HEADER_NAME", "X-API-Key")
    provided_key = request.headers.get(header_name)

    if not provided_key:
        abort(401, description="Authentication required: session, handset token, or API key")

    if authenticate_api_key(provided_key):
        from Web.api.scopes import check_request_capability
        check_request_capability()
        return True

    abort(401, description="Invalid or inactive API key or handset token")


# ---------------------------------------------------------------------------
# Decorator
# ---------------------------------------------------------------------------

def require_session_or_api_key(f):
    """Route decorator that enforces session or API key authentication."""

    @wraps(f)
    def decorated(*args, **kwargs):
        validate_session_or_api_key()
        return f(*args, **kwargs)

    return decorated 


def check_operational_access(*role_names, process_scripts=(), allow_api_key=True):
    """Check operation permissions for an already authenticated request.

    Use this after request parsing when permission depends on the actual
    operation or persisted task type. Callers must authenticate first.
    """
    allowed_roles = frozenset(role_names) | {"admin"}
    actor = getattr(g, "audit_actor", {}) or {}
    user_id = actor.get("user_id")
    if user_id is None:
        # Trust the authenticated principal, never a supplied header.
        if allow_api_key and getattr(g, "api_key_name", None):
            return
        abort(403, description="You do not have permission for this operation")

    user = db.session.get(User, user_id)
    if user is None or not user.active:
        abort(403, description="You do not have permission for this operation")
    roles = list(user.roles)
    if allowed_roles.intersection(effective_role_names(role.name for role in roles)):
        return

    # Canonical groups have fixed boundaries. A legacy installation that
    # exposes a stock-control process to Operative must not elevate it. Custom
    # groups retain their explicit process grants while sites migrate.
    process_roles = [role for role in roles if role.name not in BUILTIN_ROLE_NAMES]
    if process_scripts and process_roles:
        permitted = db.session.query(HandsetProcessInstalls.id).filter(
            HandsetProcessInstalls.active.is_(True),
            HandsetProcessInstalls.roles.any(Role.id.in_([role.id for role in process_roles])),
            HandsetProcessInstalls.process.has(
                (HandsetProcesses.active.is_(True))
                & HandsetProcesses.script_location.in_(process_scripts)
            ),
        ).first()
        if permitted is not None:
            return

    abort(403, description="You do not have permission for this operation")


def require_operational_access(*role_names, process_scripts=(), allow_api_key=True):
    """Authorize a stock operation after authenticating its actual caller.

    Named operational roles cover desktop users. Assigned active handset
    processes also grant access, including installations with custom groups.
    Global integration keys retain their existing application-wide access,
    except configuration surfaces that explicitly require an interactive user.
    """
    def decorate(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            validate_session_or_api_key()
            check_operational_access(*role_names, process_scripts=process_scripts, allow_api_key=allow_api_key)
            return f(*args, **kwargs)
        return decorated
    return decorate
