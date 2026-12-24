"""Public demo: give each visitor a temporary account without a password.

Only active when WT_DEMO_MODE is set. Every visitor gets their own account
because signing in cancels the account's earlier handset session, so people
sharing one login would keep cutting each other off.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from flask_security import current_user, hash_password, login_user
from sqlalchemy import text

from Web.api.login_rate_limit import limiter
from Web.database import db
from Web.models import Role, User

VISITOR_DOMAIN = "@visitor.invalid"  # .invalid addresses can never receive mail.
VISITOR_ROLE = "superuser"  # Everything except the admin tools, which can run SQL and change code.
VISIT_LENGTH = timedelta(hours=4)
MAX_VISITORS = 500
START_PAGE = "/ui#/pages/warehouse_control"
GUIDE_URL = "https://warehousetogether.com/docs/first-steps/"  # Also in gui/src/components/DemoGuide.tsx.
FULL = "The demo is full at the moment. Please try again in a little while."
TOO_MANY_VISITS = "The demo has been opened many times from your network. Please try again in an hour."
# A visitor has no password to change, and a changed one would outlive the visit.
CLOSED_TO_VISITORS = {
    "session.ChangePassword",
    "security.change_password",
    "user_administration.user_change_password",
}

demo_bp = Blueprint("demo", __name__)


def is_visitor(user) -> bool:
    return str(getattr(user, "email", None) or "").endswith(VISITOR_DOMAIN)


def _end_old_visits() -> None:
    db.session.query(User).filter(
        User.email.like(f"%{VISITOR_DOMAIN}"),
        User.active.is_(True),
        User.confirmed_at < datetime.now(timezone.utc) - VISIT_LENGTH,
    ).update({"active": False, "handset_token": None}, synchronize_session=False)


def _create_visitor() -> User | None:
    # One at a time, so a burst of visits cannot pass the limit together.
    if db.engine.dialect.name == "postgresql":
        db.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('demo-visitors'))"))
    _end_old_visits()
    current = db.session.query(User).filter(User.email.like(f"%{VISITOR_DOMAIN}"), User.active.is_(True)).count()
    if current >= MAX_VISITORS:
        db.session.commit()
        return None
    code = secrets.token_hex(4)
    visitor = User(
        email=f"{code}{VISITOR_DOMAIN}",
        username=f"Visitor {code[:4].upper()}-{code[4:].upper()}",
        password=hash_password(secrets.token_urlsafe(32)),
        active=True,
        force_password_change=False,
        fs_uniquifier=uuid.uuid4().hex,
        confirmed_at=datetime.now(timezone.utc),
        default_page=START_PAGE,
    )
    visitor.roles = [db.session.query(Role).filter_by(name=VISITOR_ROLE).one()]
    db.session.add(visitor)
    db.session.commit()
    return visitor


def _welcome_page(busy: str | None = None):
    return render_template("demo.html", busy=busy, guide_url=GUIDE_URL)


@demo_bp.errorhandler(429)
def too_many_visits(_error):
    return _welcome_page(TOO_MANY_VISITS), 429


@demo_bp.get("/demo")
def welcome():
    if current_user.is_authenticated:
        return redirect(START_PAGE)
    return _welcome_page()


@demo_bp.post("/demo")
@limiter.limit("10 per hour; 30 per day")
def start():
    if current_user.is_authenticated:
        return redirect(START_PAGE)
    visitor = _create_visitor()
    if visitor is None:
        return _welcome_page(FULL), 503
    login_user(visitor)
    return redirect(START_PAGE)


def _guard():
    if current_user.is_authenticated:
        if request.endpoint in CLOSED_TO_VISITORS and is_visitor(current_user):
            return jsonify(message="Passwords cannot be changed in the demo"), 403
        return None
    if request.endpoint in {"core.main", "gui_main.ui_app"}:
        return redirect(url_for("demo.welcome"))
    return None


def _keep_out_of_search(response):
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def init_demo(app) -> None:
    if not app.config.get("DEMO_MODE"):
        return
    app.register_blueprint(demo_bp)
    app.before_request(_guard)
    app.after_request(_keep_out_of_search)
