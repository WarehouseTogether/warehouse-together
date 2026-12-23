"""
Configurable-page saved table-view routes.

Stores per-page saved table views without modifying page JSON/version history.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from flask import Blueprint, current_app, jsonify, request
from flask_security import current_user, login_required
from sqlalchemy import and_, func, or_

from Web.database import db
from Web.page_system.access import (
    get_live_version,
    get_page_by_name,
    parse_page_config,
    user_has_access_to_page,
)
from Web.models import PageViews
from Web.page_system.table_filters import column_filter_conditions

gui_page_views_bp = Blueprint('gui_page_views', __name__)


def _is_admin() -> bool:
    try:
        return bool(hasattr(current_user, 'has_role') and current_user.has_role('admin'))
    except Exception:
        current_app.logger.exception('Error checking admin role for page views')
        return False


def _error(message: str, status: int):
    return jsonify({'error': message}), status


def _load_table_page(page_name: str):
    page_name = unquote(page_name)
    page = get_page_by_name(page_name)
    if not page:
        return None, None, None, _error('Page not found', 404)

    if not user_has_access_to_page(page):
        return None, None, None, _error('Permission denied', 403)

    if str(page.type).lower() != 'table':
        return None, None, None, _error('Views are only supported for table pages', 400)

    version = get_live_version(page)
    if not version:
        return None, None, None, _error('No live version found', 404)

    config = parse_page_config(version)
    table_cfg = ((config or {}).get('elements') or {}).get('table') or {}
    columns = table_cfg.get('columns') or {}
    if not isinstance(columns, dict):
        columns = {}

    return page, config, columns, None


def _allowed_columns(columns: dict[str, Any]) -> set[str]:
    return {str(key) for key in columns.keys()}


def _allowed_hide_columns(columns: dict[str, Any]) -> set[str]:
    allowed: set[str] = set()
    for key, value in (columns or {}).items():
        if isinstance(value, dict) and value.get('visible') is False:
            continue
        allowed.add(str(key))
    return allowed


def _sanitize_filters(raw_filters: Any, allowed_columns: set[str]) -> dict[str, Any]:
    if isinstance(raw_filters, str):
        try:
            import json
            raw_filters = json.loads(raw_filters)
        except Exception:
            return {}

    if not isinstance(raw_filters, dict):
        return {}

    sanitized: dict[str, Any] = {}
    for key, value in raw_filters.items():
        if str(key) not in allowed_columns or not isinstance(value, dict):
            continue
        operator, conditions = column_filter_conditions(value)
        cleaned = [
            {'type': condition['type'], 'value': condition.get('value')}
            for condition in conditions
            if isinstance(condition.get('type'), str) and condition['type'].strip()
        ]
        if cleaned:
            sanitized[str(key)] = cleaned[0] if len(cleaned) == 1 else {
                'operator': operator, 'conditions': cleaned,
            }
    return sanitized


def _sanitize_state(raw_state: Any, columns: dict[str, Any]) -> dict[str, Any]:
    state = raw_state if isinstance(raw_state, dict) else {}
    allowed_columns = _allowed_columns(columns)
    allowed_hide_columns = _allowed_hide_columns(columns)

    sanitized: dict[str, Any] = {}

    sort_column = state.get('sort_column')
    if isinstance(sort_column, str) and sort_column in allowed_columns:
        sanitized['sort_column'] = sort_column

    sort_dir = str(state.get('sort_dir') or '').lower()
    if sort_dir in {'asc', 'desc'}:
        sanitized['sort_dir'] = sort_dir

    filters = _sanitize_filters(state.get('filters'), allowed_columns)
    if filters:
        sanitized['filters'] = filters

    hidden_columns_raw = state.get('hidden_columns')
    hidden_columns: list[str] = []
    if isinstance(hidden_columns_raw, list):
        for key in hidden_columns_raw:
            if not isinstance(key, str):
                continue
            if key not in allowed_hide_columns or key in hidden_columns:
                continue
            hidden_columns.append(key)
    if hidden_columns:
        sanitized['hidden_columns'] = hidden_columns

    return sanitized


def _visible_views(page_id: int):
    return (
        db.session.query(PageViews)
        .filter(
            PageViews.page_id == page_id,
            or_(
                PageViews.scope == 'GLOBAL',
                and_(PageViews.scope == 'USER', PageViews.owner_user_id == current_user.id),
            ),
        )
        .all()
    )


def _can_edit(view: PageViews) -> bool:
    if _is_admin():
        return True
    return view.scope == 'USER' and view.owner_user_id == current_user.id


def _assert_can_edit(view: PageViews):
    if not _can_edit(view):
        return _error('You do not have permission to modify this view', 403)
    return None


def _find_view(page_id: int, view_id: int) -> PageViews | None:
    return (
        db.session.query(PageViews)
        .filter(PageViews.id == view_id, PageViews.page_id == page_id)
        .first()
    )


def _enforce_unique_name(page_id: int, name: str, scope: str, owner_user_id: int | None, exclude_id: int | None = None):
    q = db.session.query(PageViews).filter(
        PageViews.page_id == page_id,
        func.lower(PageViews.name) == name.lower(),
        PageViews.scope == scope,
    )
    if scope == 'USER':
        q = q.filter(PageViews.owner_user_id == owner_user_id)
    else:
        q = q.filter(PageViews.owner_user_id.is_(None))

    if exclude_id is not None:
        q = q.filter(PageViews.id != exclude_id)

    if q.first():
        if scope == 'GLOBAL':
            return _error('A global view with that name already exists', 400)
        return _error('You already have a view with that name on this page', 400)
    return None


def _set_default_scope(page_id: int, scope: str, owner_user_id: int | None, keep_id: int | None = None):
    q = db.session.query(PageViews).filter(
        PageViews.page_id == page_id,
        PageViews.scope == scope,
        PageViews.is_default.is_(True),
    )
    if scope == 'USER':
        q = q.filter(PageViews.owner_user_id == owner_user_id)
    else:
        q = q.filter(PageViews.owner_user_id.is_(None))
    if keep_id is not None:
        q = q.filter(PageViews.id != keep_id)
    q.update({PageViews.is_default: False}, synchronize_session=False)


def _serialize_view(view: PageViews, columns: dict[str, Any]) -> dict[str, Any]:
    owner_label = None
    if view.owner is not None:
        owner_label = view.owner.username or view.owner.email
    return {
        'id': view.id,
        'name': view.name,
        'scope': view.scope,
        'owner_user_id': view.owner_user_id,
        'owner_label': owner_label,
        'is_default': bool(view.is_default),
        'state': _sanitize_state(view.state_json or {}, columns),
        'can_edit': _can_edit(view),
        'can_delete': _can_edit(view),
    }


def _response_payload(page_id: int, columns: dict[str, Any]) -> dict[str, Any]:
    views = _visible_views(page_id)
    serialized = [_serialize_view(view, columns) for view in views]
    serialized.sort(key=lambda item: (0 if item['scope'] == 'GLOBAL' else 1, item['name'].lower(), item['id']))

    user_default = next((item for item in serialized if item['scope'] == 'USER' and item['is_default']), None)
    global_default = next((item for item in serialized if item['scope'] == 'GLOBAL' and item['is_default']), None)

    return {
        'views': serialized,
        'default_view_id': (user_default or global_default or {}).get('id'),
        'capabilities': {
            'can_create_global': _is_admin(),
        },
    }


@gui_page_views_bp.route('/gui/page/<page_name>/views', methods=['GET'])
@login_required
def list_page_views(page_name: str):
    try:
        page, _, columns, error = _load_table_page(page_name)
        if error:
            return error
        return jsonify(_response_payload(page.id, columns))
    except Exception:
        current_app.logger.exception("Error listing page views for '%s'", page_name)
        return _error('Internal server error', 500)


@gui_page_views_bp.route('/gui/page/<page_name>/views', methods=['POST'])
@login_required
def create_page_view(page_name: str):
    try:
        page, _, columns, error = _load_table_page(page_name)
        if error:
            return error

        payload = request.get_json(silent=True) or {}
        name = str(payload.get('name') or '').strip()
        if not name:
            return _error('View name is required', 400)

        requested_scope = str(payload.get('scope') or 'USER').upper()
        if requested_scope not in {'GLOBAL', 'USER'}:
            return _error('Invalid scope', 400)
        if requested_scope == 'GLOBAL' and not _is_admin():
            return _error('Admin access required for global views', 403)

        owner_user_id = None if requested_scope == 'GLOBAL' else current_user.id
        duplicate_error = _enforce_unique_name(page.id, name, requested_scope, owner_user_id)
        if duplicate_error:
            return duplicate_error

        try:
            state = _sanitize_state(payload.get('state'), columns)
        except ValueError as error:
            return _error(str(error), 400)
        is_default = bool(payload.get('is_default'))

        view = PageViews(
            page_id=page.id,
            name=name,
            scope=requested_scope,
            owner_user_id=owner_user_id,
            is_default=is_default,
            state_json=state,
        )
        db.session.add(view)
        db.session.flush()

        if is_default:
            _set_default_scope(page.id, requested_scope, owner_user_id, keep_id=view.id)

        db.session.commit()
        return jsonify(_response_payload(page.id, columns))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error creating page view for '%s'", page_name)
        return _error('Internal server error', 500)


@gui_page_views_bp.route('/gui/page/<page_name>/views/<int:view_id>', methods=['PATCH'])
@login_required
def update_page_view(page_name: str, view_id: int):
    try:
        page, _, columns, error = _load_table_page(page_name)
        if error:
            return error

        view = _find_view(page.id, view_id)
        if not view:
            return _error('View not found', 404)

        permission_error = _assert_can_edit(view)
        if permission_error:
            return permission_error

        payload = request.get_json(silent=True) or {}

        if 'state' in payload:
            try:
                state = _sanitize_state(payload['state'], columns)
            except ValueError as error:
                return _error(str(error), 400)

        target_scope = view.scope
        if 'scope' in payload:
            target_scope = str(payload.get('scope') or '').upper()
            if target_scope not in {'GLOBAL', 'USER'}:
                return _error('Invalid scope', 400)
            if target_scope == 'GLOBAL' and not _is_admin():
                return _error('Admin access required for global views', 403)

        target_owner_user_id = None if target_scope == 'GLOBAL' else current_user.id
        target_name = str(payload.get('name') if 'name' in payload else view.name).strip()

        if 'name' in payload:
            if not target_name:
                return _error('View name is required', 400)
            duplicate_error = _enforce_unique_name(page.id, target_name, target_scope, target_owner_user_id, exclude_id=view.id)
            if duplicate_error:
                return duplicate_error
            view.name = target_name
        elif 'scope' in payload:
            duplicate_error = _enforce_unique_name(page.id, target_name, target_scope, target_owner_user_id, exclude_id=view.id)
            if duplicate_error:
                return duplicate_error

        if 'state' in payload:
            view.state_json = state

        if 'scope' in payload:
            view.scope = target_scope
            view.owner_user_id = target_owner_user_id

        if 'is_default' in payload:
            view.is_default = bool(payload.get('is_default'))

        if view.is_default:
            _set_default_scope(page.id, view.scope, view.owner_user_id, keep_id=view.id)

        db.session.commit()
        return jsonify(_response_payload(page.id, columns))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error updating page view %s for '%s'", view_id, page_name)
        return _error('Internal server error', 500)


@gui_page_views_bp.route('/gui/page/<page_name>/views/<int:view_id>', methods=['DELETE'])
@login_required
def delete_page_view(page_name: str, view_id: int):
    try:
        page, _, columns, error = _load_table_page(page_name)
        if error:
            return error

        view = _find_view(page.id, view_id)
        if not view:
            return _error('View not found', 404)

        permission_error = _assert_can_edit(view)
        if permission_error:
            return permission_error

        db.session.delete(view)
        db.session.commit()
        return jsonify(_response_payload(page.id, columns))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error deleting page view %s for '%s'", view_id, page_name)
        return _error('Internal server error', 500)
