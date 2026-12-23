from flask_smorest import Blueprint, abort
from flask.views import MethodView
from flask_security import current_user, roles_required
from marshmallow import Schema, fields, validate

from Web.database import db
from Web.services import user_management
from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from .auth_utils import require_session_or_api_key

blp = Blueprint(
    "users",
    __name__,
    url_prefix="/api",
    description="User and role management",
)


class RoleSchema(Schema):
    id = fields.Int(dump_only=True)
    name = fields.Str(required=True)
    description = fields.Str()


class UserSchema(Schema):
    id = fields.Int(dump_only=True)
    email = fields.Email(required=True)
    username = fields.Str(allow_none=True)
    active = fields.Bool()
    force_password_change = fields.Bool()
    roles = fields.List(fields.Nested(RoleSchema), dump_only=True)
    role_ids = fields.List(fields.Int(), load_only=True)
    password = fields.Str(load_only=True)


class UserCreateSchema(Schema):
    email = fields.Email(required=True)
    username = fields.Str(allow_none=True)
    active = fields.Bool(load_default=True)
    force_password_change = fields.Bool(load_default=False)
    role_ids = fields.List(fields.Int(), required=True, validate=validate.Length(min=1))
    password = fields.Str(required=True, validate=validate.Length(min=8))


class UserPaginationParameters(PaginationParameters):
    active = fields.Bool(data_key="filter[active]")


UserEnvelope = wrap_schema_data(UserSchema)
UserListEnvelope = wrap_schema_list(UserSchema)
RoleEnvelope = wrap_schema_data(RoleSchema)
RoleListEnvelope = wrap_schema_list(RoleSchema)


def _page(rows, params):
    page_number = params.get("page_number", 1)
    page_size = params.get("page_size", 50)
    total = len(rows)
    start = (page_number - 1) * page_size
    return {
        "data": rows[start:start + page_size],
        "meta": {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            }
        },
    }


def _actor_user_id():
    return getattr(current_user, "id", None)


def _abort_user_management_error(error):
    abort(error.status_code, message=str(error))


@blp.route("/users")
class UsersResource(MethodView):
    @require_session_or_api_key
    @roles_required("admin")
    @blp.arguments(UserPaginationParameters, location="query")
    @blp.response(200, UserListEnvelope)
    def get(self, params):
        """List all users"""
        users = user_management.list_users(db.session)
        if params.get("active") is not None:
            users = [user for user in users if bool(user.active) == params["active"]]
        return _page(users, params)

    @require_session_or_api_key
    @roles_required("admin")
    @blp.arguments(UserCreateSchema)
    @blp.response(201, UserEnvelope)
    def post(self, user_data):
        """Create a new user"""
        try:
            return {"data": user_management.create_user(db.session, **user_data)}
        except user_management.UserManagementError as error:
            _abort_user_management_error(error)


@blp.route("/users/<int:user_id>")
class UserResource(MethodView):
    @require_session_or_api_key
    @roles_required("admin")
    @blp.response(200, UserEnvelope)
    def get(self, user_id):
        """Get user details"""
        try:
            return {"data": user_management.get_user(db.session, user_id)}
        except user_management.UserManagementError as error:
            _abort_user_management_error(error)

    @require_session_or_api_key
    @roles_required("admin")
    @blp.arguments(UserSchema(partial=True))
    @blp.response(200, UserEnvelope)
    def patch(self, user_data, user_id):
        """Update a user"""
        try:
            return {
                "data": user_management.update_user(
                    db.session,
                    user_id,
                    actor_user_id=_actor_user_id(),
                    **user_data,
                )
            }
        except user_management.UserManagementError as error:
            _abort_user_management_error(error)

    @require_session_or_api_key
    @roles_required("admin")
    @blp.response(204)
    def delete(self, user_id):
        """Delete a user"""
        try:
            user_management.delete_user(
                db.session,
                user_id,
                actor_user_id=_actor_user_id(),
            )
        except user_management.UserManagementError as error:
            _abort_user_management_error(error)


@blp.route("/roles")
class RolesResource(MethodView):
    @require_session_or_api_key
    @roles_required("admin")
    @blp.arguments(PaginationParameters, location="query")
    @blp.response(200, RoleListEnvelope)
    def get(self, params):
        """List all roles"""
        return _page(user_management.list_roles(db.session), params)

    @require_session_or_api_key
    @roles_required("admin")
    @blp.arguments(RoleSchema)
    @blp.response(201, RoleEnvelope)
    def post(self, role_data):
        """Create a new role"""
        try:
            return {"data": user_management.create_role(db.session, **role_data)}
        except user_management.UserManagementError as error:
            _abort_user_management_error(error)
