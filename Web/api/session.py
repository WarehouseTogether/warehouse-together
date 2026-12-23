from flask_smorest import Blueprint, abort
from flask.views import MethodView
from flask import jsonify, request
from flask_security import current_user, login_user
from flask_security.utils import verify_password
from sqlalchemy import func, text
from marshmallow import Schema, fields, validate
import uuid

from .auth_utils import require_session_or_api_key
from Web.database import db
from Web.models import User, GlobalSettings
from Web.api.login_rate_limit import login_rate_limited
from Web.services import user_management
from Web.services.mail import is_ready
from Handset_Server.support_auth import bearer_is_ended


blp = Blueprint(
    "session",
    __name__,
    url_prefix="/api/session",
    description="Session and authentication utilities",
)


class ChangePasswordSchema(Schema):
    current_password = fields.Str(required=True)
    new_password = fields.Str(required=True, validate=validate.Length(min=8))


# Only in-app SPA routes are stored: /login_redirect sends the browser straight
# to this value, so external or protocol-relative URLs must never be accepted.
DEFAULT_PAGE_PATTERN = r"^/ui#/(pages/[^#\s]+|admin(/[^#\s]*)?)$"


class DefaultPageSchema(Schema):
    default_page = fields.Str(
        required=True,
        allow_none=True,
        validate=validate.And(
            validate.Length(max=255),
            validate.Regexp(DEFAULT_PAGE_PATTERN, error="Choose a page inside Warehouse Together."),
        ),
    )


def _is_admin() -> bool:
    return bool(current_user.is_authenticated and current_user.has_role("admin"))


@blp.route("/login")
class Login(MethodView):
    @login_rate_limited
    def post(self):
        """Log in with email and password (JSON)"""
        data = request.get_json()
        if not data:
            abort(400, message="No data provided")

        email = str(data.get("email") or "").strip()
        password = data.get("password")
        remember = data.get("remember", False)

        if not email or not password:
            abort(400, message="Email and password are required")

        user = User.query.filter(func.lower(User.email) == email.lower()).first()
        if user and user.active and verify_password(password, user.password):
            login_user(user, remember=remember)
            return jsonify(
                {
                    "status": "ok",
                    "user": {
                        "id": user.id,
                        "email": user.email,
                        "username": user.username,
                        "roles": [r.name for r in user.roles],
                        "default_page": user.default_page,
                        "handset_token": None if user.force_password_change else user.handset_token,
                        "force_password_change": user.force_password_change,
                    },
                }
            )

        abort(401, message="Invalid email or password")


@blp.route("/branding")
class Branding(MethodView):
    def get(self):
        """Get what the sign-in screen needs: the logo, and whether reset emails can be sent."""
        logo_rec = GlobalSettings.query.filter_by(key="branding_logo_url").first()
        return jsonify({"logo_url": logo_rec.value if logo_rec else None, "password_reset": is_ready()})


@blp.route("/whoami")
class WhoAmI(MethodView):
    @require_session_or_api_key
    def get(self):
        if not current_user.is_authenticated:
            return jsonify({"authenticated": False}), 401

        roles = []
        try:
            roles = [r.name for r in getattr(current_user, "roles", [])]
        except Exception:
            roles = []

        # Ensure handset_token exists, generate if needed
        handset_token = getattr(current_user, "handset_token", None)
        if getattr(current_user, "force_password_change", False):
            handset_token = None
        elif not handset_token:
            handset_token = str(uuid.uuid4())
            current_user.handset_token = handset_token
            db.session.commit()

        return jsonify(
            {
                "authenticated": True,
                "user": {
                    "id": getattr(current_user, "id", None),
                    "email": getattr(current_user, "email", None),
                    "username": getattr(current_user, "username", None),
                    "roles": roles,
                    "default_page": getattr(current_user, "default_page", None),
                    "handset_token": None if bearer_is_ended(handset_token) else handset_token,
                    "handset_reauthentication_required": bearer_is_ended(handset_token),
                    "force_password_change": bool(getattr(current_user, "force_password_change", False)),
                },
            }
        )


@blp.route("/change-password")
class ChangePassword(MethodView):
    @require_session_or_api_key
    @blp.arguments(ChangePasswordSchema)
    def post(self, password_data):
        """Change the signed-in user's password."""
        if not current_user.is_authenticated:
            abort(401, message="Authentication required")

        try:
            user_management.change_own_password(
                db.session,
                current_user,
                current_password=password_data["current_password"],
                new_password=password_data["new_password"],
            )
        except user_management.UserManagementError as error:
            abort(error.status_code, message=str(error))
        from Web.security import refresh_password_session
        refresh_password_session(current_user)
        return jsonify({"status": "ok"})


GETTING_STARTED_HIDDEN = "getting_started_hidden"


@blp.route("/getting-started")
class GettingStarted(MethodView):
    @require_session_or_api_key
    def get(self):
        """Get what an administrator still has to set up on a new system."""
        if not _is_admin() or GlobalSettings.query.filter_by(key=GETTING_STARTED_HIDDEN).first():
            return jsonify({"steps": []})
        # In working order: a location needs a type, and an item needs a client.
        tables = {"location_types": "location_types", "locations": "locations", "clients": "clients", "items": "products"}
        found = db.session.execute(
            text("SELECT " + ", ".join(f"EXISTS (SELECT 1 FROM wms.{table})" for table in tables.values()))
        ).one()
        done = {
            **dict(zip(tables, found)),
            "email": is_ready(),
            "users": User.query.filter(User.id != current_user.id).first() is not None,
        }
        return jsonify({"steps": [{"key": key, "done": bool(value)} for key, value in done.items()]})


@blp.route("/getting-started/hide")
class HideGettingStarted(MethodView):
    @require_session_or_api_key
    def post(self):
        """Hide the setup list for every administrator."""
        if not _is_admin():
            abort(403, message="Administrator access is required")
        if not GlobalSettings.query.filter_by(key=GETTING_STARTED_HIDDEN).first():
            db.session.add(
                GlobalSettings(
                    key=GETTING_STARTED_HIDDEN, value="true", description="The setup list on the start screen is hidden"
                )
            )
            db.session.commit()
        return jsonify({"status": "ok"})


@blp.route("/default-page")
class DefaultPage(MethodView):
    @require_session_or_api_key
    @blp.arguments(DefaultPageSchema)
    def put(self, payload):
        """Set (or clear, with null) the signed-in user's own homepage."""
        if not current_user.is_authenticated:
            abort(401, message="Authentication required")

        current_user.default_page = payload["default_page"] or None
        db.session.commit()
        return jsonify({"status": "ok", "default_page": current_user.default_page})
