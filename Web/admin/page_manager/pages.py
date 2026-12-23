"""
GUI Admin page manager - page routes.

Handles page CRUD operations:
- POST /gui/admin/pages/reorder - Reorder pages within folder
- POST /gui/admin/pages/page/<id>/visibility - Toggle visibility
- POST /gui/admin/pages/page/<id>/active - Toggle active
- POST /gui/admin/pages/page/<id>/move - Move to folder
- POST /gui/admin/pages/page/create - Create page
- POST /gui/admin/pages/page/<id>/attributes - Update name/alias
- POST /gui/admin/pages/page/<id>/duplicate - Duplicate page
- POST /gui/admin/pages/page/<id>/delete - Delete page
- GET/POST /gui/admin/pages/page/<id>/permissions - Page permissions
"""

from flask import Blueprint, jsonify, request, current_app
from flask_security import login_required
from Web.database import db
from Web.models import Pages, PageVersions, PageFolders, Role
from Web.page_system.operations import build_initial_page_config, canonicalize_page_type, PageOpsError
from Web.admin.security import protect_admin_blueprint

gui_admin_pages_bp = Blueprint('gui_admin_pages', __name__)
protect_admin_blueprint(gui_admin_pages_bp)


@gui_admin_pages_bp.route('/gui/admin/pages/reorder', methods=['POST'])
@login_required
def gui_admin_reorder_pages():
    """Reorder pages within a folder.

    Body: { folder_id: number, ordered_ids: number[] }
    """
    try:
        payload = request.get_json(silent=True) or {}
        folder_id = payload.get('folder_id')
        ordered_ids = payload.get('ordered_ids') or []
        if not isinstance(folder_id, int) or not isinstance(ordered_ids, list):
            return jsonify({'error': 'Invalid payload'}), 400

        seq = 1
        for pid in ordered_ids:
            try:
                pid_int = int(pid)
            except Exception:
                continue
            page = db.session.query(Pages).get(pid_int)
            if page and page.folder_id == folder_id:
                page.weight = seq
                seq += 1
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error reordering pages via GUI admin endpoint')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/visibility', methods=['POST'])
@login_required
def gui_admin_set_page_visibility(page_id: int):
    """Toggle page visibility on menu.

    Body: { visible: boolean }
    """
    try:
        payload = request.get_json(silent=True) or {}
        visible = bool(payload.get('visible'))
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        page.visible_on_menu = visible
        db.session.commit()
        return jsonify({'status': 'ok', 'visible_on_menu': bool(page.visible_on_menu)})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error toggling page visibility')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/active', methods=['POST'])
@login_required
def gui_admin_set_page_active(page_id: int):
    """Enable/disable a page (active flag).

    Body: { active: boolean }
    """
    try:
        payload = request.get_json(silent=True) or {}
        active = bool(payload.get('active'))
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        page.active = active
        db.session.commit()
        return jsonify({'status': 'ok', 'active': bool(page.active)})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error toggling page active flag')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/move', methods=['POST'])
@login_required
def gui_admin_move_page(page_id: int):
    """Move page to a different folder.

    Body: { folder_id: number }
    """
    try:
        payload = request.get_json(silent=True) or {}
        folder_id = payload.get('folder_id')
        if not isinstance(folder_id, int):
            return jsonify({'error': 'Invalid payload'}), 400
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        folder = db.session.query(PageFolders).get(folder_id)
        if not folder:
            return jsonify({'error': 'Folder not found'}), 404
        page.folder_id = folder_id
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error moving page to folder')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/create', methods=['POST'])
@login_required
def gui_admin_create_page():
    """Create a new page with initial version.

    Body: {
      folder_id: number,
      name: string,
      alias: string,
      type: 'Table'|'Form'|'NewForm'|'report'|'label'|'wave_order_selection'|
            'process_flow'|'packing_bench'|'inbound_schedule'|'timeline'|'matrix'|'workbench'
    }
    """
    try:
        data = request.get_json(silent=True) or {}
        folder_id = data.get('folder_id')
        name = (data.get('name') or '').strip()
        alias = (data.get('alias') or '').strip()
        ptype = (data.get('type') or 'Table').strip()
        if not isinstance(folder_id, int) or not name or not alias:
            return jsonify({'error': 'Missing or invalid fields'}), 400

        folder = db.session.query(PageFolders).get(folder_id)
        if not folder:
            return jsonify({'error': 'Folder not found'}), 404

        try:
            canonical_type = canonicalize_page_type(ptype)
        except PageOpsError as exc:
            return jsonify({'error': str(exc)}), 400

        new_page = Pages(name=name, alias=alias, type=canonical_type, folder_id=folder_id, weight=99, active=True, visible_on_menu=canonical_type != "widget")
        db.session.add(new_page)
        db.session.flush()

        initial = build_initial_page_config(canonical_type, alias)

        version = PageVersions(page_id=new_page.id, version='default', data=initial, live_version=True)
        db.session.add(version)
        db.session.commit()

        return jsonify({
            'status': 'ok',
            'page': {
                'id': new_page.id,
                'name': new_page.name,
                'alias': new_page.alias,
                'type': new_page.type,
                'folder_id': new_page.folder_id,
                'weight': int(new_page.weight or 0),
                'active': bool(new_page.active),
                'visible_on_menu': bool(new_page.visible_on_menu)
            },
            'version': {'id': version.id, 'version': version.version}
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error creating page')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/attributes', methods=['POST'])
@login_required
def gui_admin_update_page_attributes(page_id: int):
    """Update page name/alias."""
    try:
        data = request.get_json(silent=True) or {}
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        name = data.get('name')
        alias = data.get('alias')
        if name is not None:
            page.name = str(name).strip()
        if alias is not None:
            page.alias = str(alias).strip()
        db.session.commit()
        return jsonify({'status': 'ok', 'page': {'id': page.id, 'name': page.name, 'alias': page.alias}})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error updating page attributes')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/duplicate', methods=['POST'])
@login_required
def gui_admin_duplicate_page(page_id: int):
    """Duplicate a page with all its versions.

    Body: { name: string, alias: string, folder_id?: number }
    """
    try:
        data = request.get_json(silent=True) or {}

        # Get the source page
        source_page = db.session.query(Pages).get(page_id)
        if not source_page:
            return jsonify({'error': 'Source page not found'}), 404

        # Get new page details
        new_name = (data.get('name') or '').strip()
        new_alias = (data.get('alias') or '').strip()
        folder_id = data.get('folder_id')

        # Use source folder if not specified
        if folder_id is None:
            folder_id = source_page.folder_id

        # Default names if not provided
        if not new_name:
            new_name = f"{source_page.name}_copy"
        if not new_alias:
            new_alias = f"{source_page.alias} (Copy)"

        # Validate folder exists
        if not isinstance(folder_id, int):
            return jsonify({'error': 'Invalid folder_id'}), 400
        folder = db.session.query(PageFolders).get(folder_id)
        if not folder:
            return jsonify({'error': 'Folder not found'}), 404

        # Create the new page
        new_page = Pages(
            name=new_name,
            alias=new_alias,
            type=source_page.type,
            folder_id=folder_id,
            weight=99,
            active=source_page.active,
            visible_on_menu=source_page.visible_on_menu
        )
        db.session.add(new_page)
        db.session.flush()

        # Copy all versions from source page
        source_versions = db.session.query(PageVersions).filter_by(page_id=page_id).order_by(PageVersions.id.asc()).all()
        for source_version in source_versions:
            new_version = PageVersions(
                page_id=new_page.id,
                version=source_version.version,
                data=source_version.data,
                live_version=source_version.live_version
            )
            db.session.add(new_version)

        db.session.commit()

        return jsonify({
            'status': 'ok',
            'page': {
                'id': new_page.id,
                'name': new_page.name,
                'alias': new_page.alias,
                'type': new_page.type,
                'folder_id': new_page.folder_id,
                'weight': int(new_page.weight or 0),
                'active': bool(new_page.active),
                'visible_on_menu': bool(new_page.visible_on_menu)
            }
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error duplicating page')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/delete', methods=['POST'])
@login_required
def gui_admin_delete_page(page_id: int):
    """Delete a page and all of its versions.

    Returns JSON { status: 'ok', folder_id: number } on success.
    """
    try:
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        folder_id = page.folder_id
        versions = db.session.query(PageVersions).filter_by(page_id=page_id).all()
        for v in versions:
            db.session.delete(v)
        db.session.delete(page)
        db.session.commit()
        return jsonify({'status': 'ok', 'folder_id': folder_id})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error deleting page via GUI admin endpoint')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/permissions')
@login_required
def gui_admin_get_page_permissions(page_id: int):
    try:
        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404
        role_ids = [r.id for r in getattr(page, 'roles', [])]
        role_names = [r.name for r in getattr(page, 'roles', [])]
        return jsonify({'role_ids': role_ids, 'role_names': role_names})
    except Exception:
        current_app.logger.exception('Error getting page permissions')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_pages_bp.route('/gui/admin/pages/page/<int:page_id>/permissions', methods=['POST'])
@login_required
def gui_admin_set_page_permissions(page_id: int):
    """Replace the set of roles permitted to view the page.

    Body: { role_ids: number[] }
    """
    try:
        payload = request.get_json(silent=True) or {}
        role_ids = payload.get('role_ids') or []
        if not isinstance(role_ids, list):
            return jsonify({'error': 'Invalid payload'}), 400

        page = db.session.query(Pages).get(page_id)
        if not page:
            return jsonify({'error': 'Page not found'}), 404

        # Coerce to ints and filter out invalids
        cleaned_ids = []
        for rid in role_ids:
            try:
                cleaned_ids.append(int(rid))
            except Exception:
                continue

        roles = []
        if cleaned_ids:
            roles = db.session.query(Role).filter(Role.id.in_(cleaned_ids)).all()

        # Assign relationship (replaces existing)
        page.roles = roles
        db.session.commit()
        return jsonify({'status': 'ok', 'role_ids': [r.id for r in roles]})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error setting page permissions')
        return jsonify({'error': 'Internal server error'}), 500
