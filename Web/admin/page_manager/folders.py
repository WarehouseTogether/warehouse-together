"""
GUI Admin page manager - folder routes.

Handles folder CRUD operations:
- GET /gui/admin/pages/folders - List folders with pages
- POST /gui/admin/pages/folders/reorder - Reorder folders
- POST /gui/admin/pages/folder/create - Create folder
- POST /gui/admin/pages/folder/<id> - Update folder
- POST /gui/page-manager/folders/create - Create folder (alias)
- DELETE /gui/page-manager/folders/<id> - Delete folder
"""

from collections import defaultdict

from flask import Blueprint, jsonify, request, current_app
from flask_security import login_required
from Web.database import db
from Web.models import PageFolders, Pages, PageVersions
from Web.admin.security import protect_admin_blueprint

gui_admin_folders_bp = Blueprint('gui_admin_folders', __name__)
protect_admin_blueprint(gui_admin_folders_bp)


def _serialize_folder(folder, pages=None):
    return {
        'id': folder.id,
        'name': folder.name,
        'icon': folder.icon,
        'weight': int(folder.weight or 0),
        'parent_id': folder.parent_id,
        'pages': pages or [],
    }


def _resolve_parent_id(raw_parent_id, folder_id=None):
    if raw_parent_id in (None, ''):
        return None, None
    try:
        parent_id = int(raw_parent_id)
    except Exception:
        return None, (jsonify({'error': 'Invalid parent folder'}), 400)

    if folder_id is not None and parent_id == folder_id:
        return None, (jsonify({'error': 'A folder cannot be its own parent'}), 400)

    parent = db.session.query(PageFolders).get(parent_id)
    if not parent:
        return None, (jsonify({'error': 'Parent folder not found'}), 404)

    seen = set()
    cursor = parent
    while cursor and cursor.parent_id:
        if cursor.parent_id == folder_id or cursor.parent_id in seen:
            return None, (jsonify({'error': 'Folder parent would create a cycle'}), 400)
        seen.add(cursor.parent_id)
        cursor = db.session.query(PageFolders).get(cursor.parent_id)

    return parent_id, None


@gui_admin_folders_bp.route('/gui/admin/pages/folders')
@login_required
def gui_admin_list_folders():
    """Return folders with pages for the React Page Manager.

    Shape:
    {
      folders: [
        { id, name, icon, weight, parent_id, pages: [
            { id, name, alias, weight, active, visible_on_menu, type, live_version: { id, version } }
          ]
        }
      ]
    }
    """
    try:
        folders = db.session.query(PageFolders).order_by(PageFolders.weight, PageFolders.name).all()
        folder_ids = [f.id for f in folders]
        pages_by_folder_id = defaultdict(list)

        if folder_ids:
            pages = (
                db.session.query(Pages)
                .filter(Pages.folder_id.in_(folder_ids))
                .order_by(Pages.folder_id, Pages.weight, Pages.name)
                .all()
            )
            page_ids = [p.id for p in pages]
            live_versions_by_page_id = {}

            if page_ids:
                live_versions = (
                    db.session.query(PageVersions)
                    .filter(PageVersions.page_id.in_(page_ids), PageVersions.live_version.is_(True))
                    .order_by(PageVersions.page_id, PageVersions.id.desc())
                    .all()
                )
                for version in live_versions:
                    live_versions_by_page_id.setdefault(version.page_id, version)

            for page in pages:
                live = live_versions_by_page_id.get(page.id)
                pages_by_folder_id[page.folder_id].append({
                    'id': page.id,
                    'name': page.name,
                    'alias': page.alias,
                    'weight': int(page.weight or 0),
                    'active': bool(page.active),
                    'visible_on_menu': bool(page.visible_on_menu),
                    'type': page.type,
                    'live_version': ({'id': live.id, 'version': live.version} if live else None),
                })

        folder_dicts = []
        for f in folders:
            folder_dicts.append(_serialize_folder(f, pages_by_folder_id.get(f.id, [])))
        return jsonify({'folders': folder_dicts})
    except Exception:
        current_app.logger.exception('Error building folder list for GUI Page Manager')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_folders_bp.route('/gui/admin/pages/folders/reorder', methods=['POST'])
@login_required
def gui_admin_reorder_folders():
    """Reorder folders.

    Body: { ordered_ids: number[] }
    """
    try:
        payload = request.get_json(silent=True) or {}
        ordered_ids = payload.get('ordered_ids') or []
        if not isinstance(ordered_ids, list):
            return jsonify({'error': 'Invalid payload'}), 400

        seq = 1
        for folder_id in ordered_ids:
            try:
                folder_id_int = int(folder_id)
            except Exception:
                continue
            folder = db.session.query(PageFolders).get(folder_id_int)
            if folder:
                folder.weight = seq
                seq += 1
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error reordering folders via GUI admin endpoint')
        return jsonify({'error': 'Internal server error'}), 500


def _create_folder_logic(data):
    """Shared folder creation logic."""
    name = (data.get('name') or '').strip()
    icon = (data.get('icon') or 'package').strip()
    weight = data.get('weight')
    if not name:
        return None, (jsonify({'error': 'Missing name'}), 400)
    parent_id, error = _resolve_parent_id(data.get('parent_id'))
    if error:
        return None, error
    folder = PageFolders(name=name, icon=icon, parent_id=parent_id)
    if isinstance(weight, int):
        folder.weight = weight
    db.session.add(folder)
    db.session.commit()
    return folder, None


@gui_admin_folders_bp.route('/gui/admin/pages/folder/create', methods=['POST'])
@login_required
def gui_admin_create_folder():
    """Create a new folder for pages.

    Body: { name: string, icon?: string, weight?: number }
    """
    try:
        data = request.get_json(silent=True) or {}
        folder, error = _create_folder_logic(data)
        if error:
            return error
        return jsonify({
            'status': 'ok',
            'folder': _serialize_folder(folder)
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error creating folder')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_folders_bp.route('/gui/page-manager/folders/create', methods=['POST'])
@login_required
def gui_pm_create_folder():
    """Dedicated Page Manager route for creating folders.

    Kept separate for clarity; legacy alias exists at /gui/admin/pages/folder/create.
    """
    try:
        data = request.get_json(silent=True) or {}
        folder, error = _create_folder_logic(data)
        if error:
            return error
        return jsonify({
            'status': 'ok',
            'folder': _serialize_folder(folder)
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error creating folder (pm)')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_folders_bp.route('/gui/page-manager/folders/<int:folder_id>', methods=['DELETE'])
@login_required
def gui_pm_delete_folder(folder_id: int):
    """Delete a folder only if it has no pages."""
    try:
        folder = db.session.query(PageFolders).get(folder_id)
        if not folder:
            return jsonify({'error': 'Folder not found'}), 404
        has_pages = db.session.query(Pages).filter_by(folder_id=folder_id).first() is not None
        if has_pages:
            return jsonify({'error': 'Folder not empty'}), 400
        has_child_folders = db.session.query(PageFolders).filter_by(parent_id=folder_id).first() is not None
        if has_child_folders:
            return jsonify({'error': 'Folder has child folders'}), 400
        db.session.delete(folder)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error deleting folder (pm)')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_folders_bp.route('/gui/admin/pages/folder/<int:folder_id>', methods=['POST'])
@login_required
def gui_admin_update_folder(folder_id: int):
    """Update a folder's name/icon/weight.

    Body: { name?: string, icon?: string, weight?: number }
    """
    try:
        folder = db.session.query(PageFolders).get(folder_id)
        if not folder:
            return jsonify({'error': 'Folder not found'}), 404
        payload = request.get_json(silent=True) or {}
        if 'name' in payload:
            folder.name = str(payload.get('name') or '').strip() or folder.name
        if 'icon' in payload:
            folder.icon = str(payload.get('icon') or '').strip() or folder.icon
        if 'weight' in payload and isinstance(payload.get('weight'), int):
            folder.weight = payload.get('weight')
        if 'parent_id' in payload:
            parent_id, error = _resolve_parent_id(payload.get('parent_id'), folder_id=folder.id)
            if error:
                return error
            folder.parent_id = parent_id
        db.session.commit()
        return jsonify({
            'status': 'ok',
            'folder': _serialize_folder(folder)
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error updating folder')
        return jsonify({'error': 'Internal server error'}), 500
