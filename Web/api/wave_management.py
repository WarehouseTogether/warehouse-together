import logging
from functools import wraps

from flask import Blueprint, request, jsonify
from flask_security import auth_required, current_user
from sqlalchemy import or_
from Web.database import db
from Web.error_text import admin_error_text
from Web.models import (
    Pages,
    PageVersions,
    WaveProfiles,
    Orders,
    AllocationQueue,
    QueueStatus,
)
from Web.engine.waves.service import (
    serialize_available_orders,
)


logger = logging.getLogger(__name__)
# Being able to open this page is what allows someone to run wave commands.
WAVE_PAGE = "wave_order_selection"

wave_management = Blueprint('wave_management', __name__, url_prefix='/wave_management')


def _wave_permission_required(*, operational=False):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if not getattr(current_user, "is_authenticated", False):
                return jsonify({"success": False, "error": "Authentication required"}), 401
            permitted = current_user.has_role("admin")
            if not permitted and operational:
                from Web.page_system.access import user_has_access_to_page

                pages = (
                    db.session.query(Pages)
                    .join(PageVersions, PageVersions.page_id == Pages.id)
                    .filter(
                        Pages.active.is_(True),
                        # Manage Wave, plus pages that still use the earlier screen. Its page type keeps working in 1.x.
                        or_(Pages.name == WAVE_PAGE, Pages.type == "wave_order_selection"),
                        PageVersions.live_version.is_(True),
                    )
                    .all()
                )
                permitted = any(user_has_access_to_page(page) for page in pages)
            if not permitted:
                message = "Wave operation access required" if operational else "Admin access required"
                return jsonify({"success": False, "error": message}), 403
            return f(*args, **kwargs)

        return decorated

    return decorator


wave_admin_required = _wave_permission_required()
wave_operation_required = _wave_permission_required(operational=True)


def _is_admin_user() -> bool:
    try:
        return bool(getattr(current_user, "is_authenticated", False) and current_user.has_role("admin"))
    except Exception:
        return False


def _serialize_profile(profile: WaveProfiles) -> dict:
    data = {
        'id': profile.id,
        'description': profile.description,
        'wave_strategy_id': profile.wave_strategy_id,
    }
    if _is_admin_user():
        data['filter_sql'] = profile.filter_sql
    return data


@wave_management.route('/api/profiles', methods=['GET'])
@auth_required()
def list_profiles_api():
    """API endpoint to list all active wave profiles"""
    profiles = WaveProfiles.query.filter_by(active=True).order_by(WaveProfiles.id).all()

    profiles_data = [_serialize_profile(profile) for profile in profiles]

    return jsonify({'success': True, 'profiles': profiles_data})


@wave_management.route('/api/orders/available', methods=['POST'])
@auth_required()
def get_available_orders():
    """Get orders available for waving based on profile's SQL filter"""
    profile_id = request.json.get('profile_id', None)

    profile = WaveProfiles.query.get(profile_id) if profile_id else None
    if profile_id and profile is None:
        return jsonify(success=False, error='Profile not found', orders=[], count=0), 404

    try:
        orders_data = serialize_available_orders(
            profile=profile, exclude_wave_id=(request.get_json(silent=True) or {}).get("wave_id")
        )
    except Exception as e:
        db.session.rollback()
        logger.exception('Available orders query failed for wave profile %s', profile_id)
        message = 'Error executing query: ' + admin_error_text(e, "check this wave profile's filter")
        return jsonify({'success': False, 'error': message, 'orders': [], 'count': 0})

    return jsonify({'success': True, 'orders': orders_data, 'count': len(orders_data)})


@wave_management.route('/api/profiles/<profile_id>/preview', methods=['GET'])
@auth_required()
def preview_profile_orders(profile_id):
    profile = WaveProfiles.query.get_or_404(profile_id)
    try:
        orders_data = serialize_available_orders(profile=profile)
        return jsonify(success=True, orders=orders_data, count=len(orders_data))
    except ValueError as error:
        return jsonify(success=False, error=str(error)), 422


@wave_management.route('/api/test-filter-sql', methods=['POST'])
@auth_required()
@wave_admin_required
def test_filter_sql():
    try:
        orders = serialize_available_orders(sql=(request.get_json(silent=True) or {}).get('filter_sql', ''))
        return jsonify(success=True, count=len(orders), orders=orders)
    except Exception as error:
        db.session.rollback()
        return jsonify(success=False, error=str(error), count=0), 422


@wave_management.route('/api/orders/<order_id>/allocation-failures', methods=['GET'])
@auth_required()
def get_order_allocation_failures(order_id):
    """Get detailed allocation failure information for an order"""
    order = Orders.query.get_or_404(order_id)

    failures = []
    for line in order.orderlines:
        # Get failed allocation queue entries for this orderline
        failed_entries = AllocationQueue.query.filter_by(orderline_id=line.id, status=QueueStatus.FAILED).all()

        for entry in failed_entries:
            failures.append(
                {
                    'orderline_id': line.id,
                    'product_id': line.product_id,
                    'product_description': line.product.description if line.product else 'Unknown',
                    'requested_quantity': entry.requested_quantity,
                    'orderline_quantity': line.fulfilment_quantity,
                    'allocation_type': entry.allocation_type,
                    'priority': entry.priority,
                    'created_at': entry.created_at.isoformat() if entry.created_at else None,
                    'log': entry.log or "No failure details available",
                    'queue_entry_id': entry.id,
                }
            )

    return jsonify({'success': True, 'order_id': order_id, 'customer': order.customer, 'failures': failures})


@wave_management.route('/api/profiles/<profile_id>', methods=['GET'])
@auth_required()
def get_profile_api(profile_id):
    """API endpoint to get a single profile"""
    profile = WaveProfiles.query.get_or_404(profile_id)

    return jsonify({'success': True, 'profile': _serialize_profile(profile)})
