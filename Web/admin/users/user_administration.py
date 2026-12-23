from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_security import current_user, login_required, roles_required
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    PasswordField,
    SelectMultipleField,
    StringField,
    SubmitField,
)
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional

from Web.database import db
from Web.services import user_management


user_administration = Blueprint(
    "user_administration",
    __name__,
    template_folder="templates",
)


class CreateUserForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    username = StringField("Username", validators=[Optional()])
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=user_management.MINIMUM_PASSWORD_LENGTH)],
    )
    password_confirm = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(),
            EqualTo("password", message="Passwords must match"),
        ],
    )
    roles = SelectMultipleField("Groups", coerce=int, validators=[DataRequired()])
    active = BooleanField("Active", default=True)
    force_password_change = BooleanField("Require password change on next login")
    submit = SubmitField("Create User")


class EditUserForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    username = StringField("Username", validators=[Optional()])
    submit = SubmitField("Save")


class ChangePasswordForm(FlaskForm):
    password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=user_management.MINIMUM_PASSWORD_LENGTH)],
    )
    confirm = PasswordField(
        "Repeat Password",
        validators=[
            DataRequired(),
            EqualTo("password", message="Passwords must match"),
        ],
    )
    submit = SubmitField("Change Password")


class UserSettingsChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current Password", validators=[DataRequired()])
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=user_management.MINIMUM_PASSWORD_LENGTH)],
    )
    confirm_new_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(),
            EqualTo("new_password", message="New passwords must match"),
        ],
    )
    submit = SubmitField("Change My Password")


class RoleForm(FlaskForm):
    name = StringField("Group Name", validators=[DataRequired()])
    description = StringField("Description", validators=[Optional()])
    submit = SubmitField("Save")


class DefaultPageForm(FlaskForm):
    default_page = StringField("Default Page")
    submit = SubmitField("Save")


def _current_user_id():
    return getattr(current_user, "id", None)


def _get_user_or_404(user_id):
    try:
        return user_management.get_user(db.session, user_id)
    except user_management.UserManagementNotFoundError:
        abort(404)


def _get_role_or_404(role_id):
    try:
        return user_management.get_role(db.session, role_id)
    except user_management.UserManagementNotFoundError:
        abort(404)


def _role_choices():
    return [(role.id, role.display_name) for role in user_management.list_roles(db.session)]


def _flash_form_errors(form):
    for field_name, error_messages in form.errors.items():
        label = getattr(getattr(form, field_name, None), "label", None)
        display_name = label.text if label is not None else field_name
        for error_message in error_messages:
            flash(f"{display_name}: {error_message}", "error")


@user_administration.route("/users")
@roles_required("admin")
def list_users():
    users = user_management.list_users(db.session)
    return render_template("list_users.html", users=users)


@user_administration.route("/user/create", methods=["GET", "POST"])
@roles_required("admin")
def create_user():
    form = CreateUserForm()
    form.roles.choices = _role_choices()
    if form.validate_on_submit():
        try:
            user_management.create_user(
                db.session,
                email=form.email.data,
                username=form.username.data,
                password=form.password.data,
                active=form.active.data,
                force_password_change=form.force_password_change.data,
                role_ids=form.roles.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("User created successfully!", "success")
            return redirect(url_for("user_administration.list_users"))
    elif request.method == "POST":
        _flash_form_errors(form)
    return render_template("create_user.html", form=form)


@user_administration.route("/user/edit/<int:user_id>", methods=["GET", "POST"])
@roles_required("admin")
def edit_user(user_id):
    user = _get_user_or_404(user_id)
    form = EditUserForm(obj=user)
    if form.validate_on_submit():
        try:
            user_management.update_user(
                db.session,
                user.id,
                actor_user_id=_current_user_id(),
                email=form.email.data,
                username=form.username.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("User updated successfully!", "success")
            return redirect(url_for("user_administration.list_users"))
    elif request.method == "POST":
        _flash_form_errors(form)
    return render_template("edit_user.html", form=form, user_id=user.id)


@user_administration.route(
    "/user/change-password/<int:user_id>",
    methods=["GET", "POST"],
)
@roles_required("admin")
def change_password(user_id):
    user = _get_user_or_404(user_id)
    form = ChangePasswordForm()
    if form.validate_on_submit():
        try:
            user_management.update_user(
                db.session,
                user.id,
                actor_user_id=_current_user_id(),
                password=form.password.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("Password changed successfully!", "success")
            return redirect(url_for("user_administration.list_users"))
    elif request.method == "POST":
        _flash_form_errors(form)
    return render_template("change_password.html", form=form, user_id=user.id)


@user_administration.route(
    "/user/assign-roles/<int:user_id>",
    methods=["GET", "POST"],
)
@roles_required("admin")
def assign_roles(user_id):
    user = _get_user_or_404(user_id)
    if user.id == _current_user_id():
        flash("You cannot change your own permissions", "error")
        return redirect(url_for("user_administration.list_users"))

    all_roles = user_management.list_roles(db.session)
    roles_data = [{"id": role.id, "name": role.name, "display_name": role.display_name} for role in all_roles]
    user_roles = [role.id for role in user.roles]
    title = f"Assign permissions for {user.email}"

    if request.method == "POST":
        assigned_role_ids = [role_id for role_id in request.form.get("assignedRoles", "").split(",") if role_id]
        try:
            user_management.update_user(
                db.session,
                user.id,
                actor_user_id=_current_user_id(),
                role_ids=assigned_role_ids,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("Roles updated successfully!", "success")
            return redirect(url_for("user_administration.list_users"))

    return render_template(
        "assign_roles.html",
        roles=roles_data,
        title=title,
        user_roles=user_roles,
    )


@user_administration.post("/user/enable/<int:user_id>")
@roles_required("admin")
def enable_user(user_id):
    try:
        user_management.update_user(
            db.session,
            user_id,
            actor_user_id=_current_user_id(),
            active=True,
        )
    except user_management.UserManagementNotFoundError:
        abort(404)
    except user_management.UserManagementError as error:
        flash(str(error), "error")
    else:
        flash("User enabled successfully!", "success")
    return redirect(url_for("user_administration.list_users"))


@user_administration.post("/user/disable/<int:user_id>")
@roles_required("admin")
def disable_user(user_id):
    try:
        user_management.update_user(
            db.session,
            user_id,
            actor_user_id=_current_user_id(),
            active=False,
        )
    except user_management.UserManagementNotFoundError:
        abort(404)
    except user_management.UserManagementError as error:
        flash(str(error), "error")
    else:
        flash("User disabled successfully!", "success")
    return redirect(url_for("user_administration.list_users"))


@user_administration.route("/roles")
@roles_required("admin")
def list_roles():
    roles = user_management.list_roles(db.session)
    return render_template("list_roles.html", roles=roles, is_builtin_role_name=user_management.is_builtin_role_name)


@user_administration.route("/add_role", methods=["GET", "POST"])
@roles_required("admin")
def add_role():
    form = RoleForm()
    if form.validate_on_submit():
        try:
            user_management.create_role(
                db.session,
                name=form.name.data,
                description=form.description.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("Role added successfully!", "success")
            return redirect(url_for("user_administration.list_roles"))
    elif request.method == "POST":
        _flash_form_errors(form)
    return render_template("add_role.html", form=form)


@user_administration.route(
    "/rename_role/<int:role_id>",
    methods=["GET", "POST"],
)
@roles_required("admin")
def rename_role(role_id):
    role = _get_role_or_404(role_id)
    form = RoleForm(obj=role)
    built_in = user_management.is_builtin_role_name(role.name)
    if built_in:
        form.name.render_kw = {"readonly": True}
    if form.validate_on_submit():
        try:
            user_management.update_role(
                db.session,
                role.id,
                name=form.name.data,
                description=form.description.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            flash("Role updated successfully!", "success")
            return redirect(url_for("user_administration.list_roles"))
    elif request.method == "POST":
        _flash_form_errors(form)
    return render_template("rename_role.html", role=role, form=form, built_in=built_in)


@user_administration.post("/delete_role/<int:role_id>")
@roles_required("admin")
def delete_role(role_id):
    try:
        user_management.delete_role(db.session, role_id)
    except user_management.UserManagementNotFoundError:
        abort(404)
    except user_management.UserManagementError as error:
        flash(str(error), "error")
    else:
        flash("Role deleted successfully!", "success")
    return redirect(url_for("user_administration.list_roles"))


@user_administration.route("/settings")
@login_required
def user_settings():
    settings_links = [
        {
            "name": "Change Password",
            "endpoint": "user_administration.user_change_password",
        },
        {
            "name": "Default Login Page",
            "endpoint": "user_administration.user_default_page",
        },
    ]
    return render_template(
        "user_settings.html",
        title="User Settings",
        settings_links=settings_links,
    )


@user_administration.route(
    "/settings/change-password",
    methods=["GET", "POST"],
)
@login_required
def user_change_password():
    password_form = UserSettingsChangePasswordForm()
    if password_form.validate_on_submit():
        try:
            user_management.change_own_password(
                db.session,
                current_user,
                current_password=password_form.current_password.data,
                new_password=password_form.new_password.data,
            )
        except user_management.UserManagementError as error:
            flash(str(error), "error")
        else:
            from Web.security import refresh_password_session
            refresh_password_session(current_user)
            flash("Your password has been changed successfully!", "success")
            return redirect(url_for("user_administration.user_settings"))
    elif request.method == "POST":
        _flash_form_errors(password_form)

    return render_template(
        "user_change_password.html",
        title="Change Password",
        password_form=password_form,
    )


@user_administration.route("/settings/default-page", methods=["GET", "POST"])
@login_required
def user_default_page():
    form = DefaultPageForm()
    if form.validate_on_submit():
        current_user.default_page = form.default_page.data or None
        db.session.commit()
        flash("Default page updated.", "success")
        return redirect(url_for("user_administration.user_settings"))
    if request.method == "GET":
        form.default_page.data = current_user.default_page or ""

    return render_template(
        "user_default_page.html",
        title="Default Page",
        form=form,
    )
