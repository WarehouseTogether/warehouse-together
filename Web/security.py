"""Browser credential lifecycle and trusted reverse-proxy configuration."""

from flask import current_app, jsonify, request
from flask_security import current_user, login_user
from flask_security.signals import password_changed, password_reset
from werkzeug.middleware.proxy_fix import ProxyFix


def refresh_password_session(user):
    """Keep only the browser that verified the old password signed in."""
    if hasattr(user, '_get_current_object'):
        user = user._get_current_object()
    cookie_name = current_app.config.get('REMEMBER_COOKIE_NAME', 'remember_token')
    login_user(user, remember=cookie_name in request.cookies, authn_via=['change'])


def _allow_after_password_reset(sender, user, **kwargs):
    # The user has just chosen this password from a link sent to them.
    user.force_password_change = False


def _add_email_state():
    from Web.services.mail import is_ready

    return {"email_ready": is_ready()}


def _revoke_handset_after_password_change(sender, user, **kwargs):
    # Flask-Security rotates fs_uniquifier itself on its built-in change/reset
    # paths. Revoke our extra bearer in the same transaction before it commits.
    user.handset_token = None


def require_password_change():
    if request.endpoint in {
        "static", "health", "core.main", "core.login_redirect", "core.logout", "core.get_csrf_token",
        "gui_main.ui_app", "security.logout", "session.WhoAmI", "session.ChangePassword", "session.Branding",
    }:
        return
    if current_user.is_authenticated and getattr(current_user, "force_password_change", False):
        return jsonify(message="Change your password before continuing"), 403


def init_security(app):
    if hasattr(app, "login_manager"):
        app.before_request(require_password_change)
    hops = app.config.get('PROXY_HOPS', 0)
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=0, x_port=0, x_prefix=0)
    password_changed.connect(_revoke_handset_after_password_change, sender=app)
    password_reset.connect(_revoke_handset_after_password_change, sender=app)
    password_reset.connect(_allow_after_password_reset, sender=app)
    if "security" in app.extensions:
        app.extensions["security"].forgot_password_context_processor(_add_email_state)
