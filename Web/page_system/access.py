"""
Shared access helpers for configurable pages.

Contains page lookup, live-version, configuration, and permission helpers.
"""

import json
from typing import Optional, Tuple
from flask_security import current_user
from Web.database import db
from Web.models import Pages, PageVersions
from Web.permissions import is_admin_only_page


def user_has_access_to_page(page: Pages, user=None) -> bool:
    """
    Check if the current user has permission to access a page.

    Admins always have access. Other users need at least one role
    that matches the page's assigned roles.

    Args:
        page: The Pages object to check access for

    Returns:
        True if user has access, False otherwise
    """
    principal = current_user if user is None else user
    if not getattr(principal, 'is_authenticated', False) or not getattr(principal, 'active', True):
        return False
    try:
        # Admins always have access
        if hasattr(principal, 'has_role') and principal.has_role('admin'):
            return True
    except Exception:
        pass

    if is_admin_only_page(getattr(page, 'name', None)):
        return False
    # Built-in screens are the admin tools, whatever the page showing them is called.
    if str(getattr(page, 'type', None) or '').lower() == 'builtin':
        return False

    try:
        # Check if user has any role that matches the page's roles
        user_role_ids = {r.id for r in getattr(principal, 'roles', [])}
        page_role_ids = {r.id for r in getattr(page, 'roles', [])}
        return len(user_role_ids.intersection(page_role_ids)) > 0
    except Exception:
        return False


def get_page_by_name(page_name: str) -> Optional[Pages]:
    """
    Get a page by its name.

    Args:
        page_name: The page name (should be URL-decoded)

    Returns:
        Pages object or None if not found
    """
    return db.session.query(Pages).filter_by(name=page_name).first()


def get_live_version(page: Pages) -> Optional[PageVersions]:
    """
    Get the live version for a page.

    Args:
        page: The Pages object

    Returns:
        PageVersions object or None if no live version exists
    """
    return db.session.query(PageVersions).filter_by(
        page_id=page.id,
        live_version=True
    ).first()


def parse_page_config(page_version: PageVersions) -> dict:
    """
    Parse the config data from a page version.

    Handles both dict and JSON string formats.

    Args:
        page_version: The PageVersions object

    Returns:
        Parsed config as a dictionary
    """
    if isinstance(page_version.data, dict):
        return page_version.data
    return json.loads(page_version.data or '{}')


def get_live_page_config(page_name: str) -> Tuple[Optional[Pages], Optional[PageVersions], Optional[dict]]:
    """
    Load a page, its live version, and parsed config in one call.

    This is the most common page-system pattern - loading a page
    and its live configuration.

    Args:
        page_name: The page name (should be URL-decoded)

    Returns:
        Tuple of (page, version, config) - any can be None if not found

    Example:
        page, version, config = get_live_page_config(page_name)
        if not page:
            return jsonify({"error": "Page not found"}), 404
        if not version:
            return jsonify({"error": "No live version found"}), 404
    """
    page = get_page_by_name(page_name)
    if not page:
        return None, None, None

    version = get_live_version(page)
    if not version:
        return page, None, None

    config = parse_page_config(version)
    return page, version, config


def check_page_access(page_name: str, check_permission: bool = True) -> Tuple[Optional[dict], Optional[Tuple]]:
    """
    Combined helper that loads page config and optionally checks permission.

    Args:
        page_name: The page name (should be URL-decoded)
        check_permission: Whether to check user permission (default True)

    Returns:
        Tuple of (success_data, error_response):
        - If successful: ({"page": page, "version": version, "config": config}, None)
        - If error: (None, (jsonify_response, status_code))

    Example:
        from flask import jsonify

        data, error = check_page_access(page_name)
        if error:
            return error
        page, version, config = data["page"], data["version"], data["config"]
    """
    from flask import jsonify

    page, version, config = get_live_page_config(page_name)

    if not page:
        return None, (jsonify({"error": "Page not found"}), 404)
    if not bool(page.active):
        return None, (jsonify({"error": "Page not found"}), 404)

    if check_permission and not user_has_access_to_page(page):
        return None, (jsonify({"error": "Permission denied"}), 403)

    if not version:
        return None, (jsonify({"error": "No live version found"}), 404)

    return {"page": page, "version": version, "config": config}, None
