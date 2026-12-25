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
from sqlalchemy import func, or_, text

from Web.api.login_rate_limit import limiter
from Web.database import db
from Web.engine.receiving.order_validation import create_order_with_lines
from Web.models import Clients, InboundOrderLines, InboundOrders, Owners, Receipts, Role, User

VISITOR_DOMAIN = "@visitor.invalid"  # .invalid addresses can never receive mail.
VISITOR_ROLE = "superuser"  # Everything except the admin tools, which can run SQL and change code.
VISIT_LENGTH = timedelta(hours=4)
MAX_VISITORS = 500
START_PAGE = "/ui#/pages/warehouse_control"
GUIDE_URL = "https://warehousetogether.com/docs/first-steps/"  # Also in gui/src/components/DemoGuide.tsx.
FULL = "The demo is full at the moment. Please try again in a little while."
TOO_MANY_VISITS = "The demo has been opened many times from your network. Please try again in an hour."
# What each visitor receives on the tour. The names come from deployment/demo/seed.py.
DELIVERY_OWNER, DELIVERY_SUPPLIER, DELIVERY_PRODUCT, DELIVERY_QUANTITY = "NORTHGATE", "KILNWORKS", "MUG-BLU-350", 24
# The getting started guide has every reader receive 24 from this one order.
GUIDE_ORDER, GUIDE_ORDER_QUANTITY = "PO-10490", 4800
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


def _one_at_a_time(what: str) -> None:
    if db.session.get_bind().dialect.name == "postgresql":
        db.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:what))"), {"what": what})


def _create_visitor() -> User | None:
    # One at a time, so a burst of visits cannot pass the limit together.
    _one_at_a_time("demo-visitors")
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


def _received(order_id: str) -> int:
    return (
        db.session.query(func.coalesce(func.sum(Receipts.quantity), 0))
        .join(InboundOrderLines, Receipts.inbound_order_line_id == InboundOrderLines.id)
        .filter(InboundOrderLines.inbound_order_id == order_id)
        .scalar()
    )


def visitor_delivery(visitor_id: int) -> str:
    """A purchase order of the visitor's own, so nobody else can have received it already.

    Starting the tour again gives the same order until something on it has been received.
    """
    _one_at_a_time("demo-deliveries")
    reference = f"PO-{30000 + visitor_id}"
    orders = (
        db.session.query(InboundOrders)
        .filter(or_(InboundOrders.id == reference, InboundOrders.id.like(f"{reference}-%")))
        .all()
    )
    for order in orders:
        if order.status == "OPEN" and not _received(order.id):
            reference = order.id
            db.session.commit()
            return reference
    if orders:
        reference = f"{reference}-{len(orders) + 1}"
    owner = db.session.get(Owners, DELIVERY_OWNER)
    now = datetime.now(timezone.utc)
    create_order_with_lines(
        {
            "id": reference, "supplier": DELIVERY_SUPPLIER, "status": "OPEN",
            "creation_date": now - timedelta(days=6), "expected_arrival_date": now,
            "lines": [{"id": f"{reference}-L1", "product_id": DELIVERY_PRODUCT,
                       "expected_quantity": DELIVERY_QUANTITY, "status": "OPEN"}],
        },
        owner=owner, client=db.session.get(Clients, owner.client_id), order_type="PURCHASE_ORDER",
    )  # fmt: skip
    return reference


def refill_guide_order() -> None:
    """Any visitor can use up or close the order that the getting started guide names. Make it ready again."""
    order = db.session.get(InboundOrders, GUIDE_ORDER)
    line = db.session.query(InboundOrderLines).filter_by(inbound_order_id=GUIDE_ORDER).first()
    if order is None or line is None:
        return
    received = _received(GUIDE_ORDER)
    if order.status == "OPEN" and line.expected_quantity - received >= GUIDE_ORDER_QUANTITY / 10:
        return
    order.status, order.closure_date = "OPEN", None
    line.status, line.expected_quantity = "OPEN", received + GUIDE_ORDER_QUANTITY
    db.session.commit()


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
    refill_guide_order()
    login_user(visitor)
    return redirect(START_PAGE)


@demo_bp.post("/demo/delivery")
@limiter.limit("60 per hour")
def delivery():
    if not (current_user.is_authenticated and is_visitor(current_user)):
        return jsonify(message="Only visitors to the demo can do this"), 403
    return jsonify(purchase_order=visitor_delivery(current_user.id))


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
