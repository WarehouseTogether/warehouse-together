from flask import Blueprint, render_template, redirect, url_for, flash, current_app
from flask_wtf import FlaskForm
from wtforms import EmailField, PasswordField
from wtforms.validators import DataRequired, Email, EqualTo, Length
from flask_security import hash_password
from Web.database import db  # Adjust the import if necessary
from Web.models import User  # Adjust according to your project structure
from Web.permissions import ensure_builtin_roles
from datetime import datetime, timezone
import uuid

# Create a blueprint for setup
setup_bp = Blueprint('setup', __name__, template_folder='templates')

# Define the setup form
class SetupForm(FlaskForm):
    email = EmailField("Email address", validators=[DataRequired(), Email()])
    password = PasswordField(
        "Password (at least 12 characters)",
        validators=[DataRequired(), Length(min=12, message="Use at least 12 characters.")],
    )
    password_confirm = PasswordField(
        "Type it again", validators=[EqualTo("password", message="The two passwords are not the same.")]
    )


def setup_is_complete() -> bool:
    return db.session.query(User.id).first() is not None


# Define the setup route
@setup_bp.route('/setup', methods=['GET', 'POST'])
def setup():
    # Setup is only for the first account. Once any user exists, admin
    # provisioning must happen through authenticated admin tools.
    if setup_is_complete():
        return redirect(url_for('security.login'))  # Redirect to login if setup is done

    form = SetupForm()
    if form.validate_on_submit():
        # Create necessary roles first
        roles = ensure_builtin_roles(current_app.security.datastore)
        # Create the admin user using the submitted form data
        admin_user = current_app.security.datastore.create_user(
            email=form.email.data.strip().lower(),
            password=hash_password(form.password.data),
            active=True,
            fs_uniquifier=str(uuid.uuid4()),
            confirmed_at=datetime.now(timezone.utc),
        )
        # Assign roles to the user
        current_app.security.datastore.add_role_to_user(admin_user, roles["admin"])
        db.session.commit()
        flash("Your account is ready. Sign in to continue.", "success")
        return redirect(url_for('security.login'))
    return render_template("setup/setup.html", form=form)
