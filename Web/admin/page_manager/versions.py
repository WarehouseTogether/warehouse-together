"""
GUI Admin page manager - version routes.

Handles version management:
- GET /gui/admin/pages/page/<id>/versions - List versions
- POST /gui/admin/pages/page/<id>/versions/set-live - Set live version
- POST /gui/admin/pages/page/<id>/versions/duplicate - Duplicate version
- POST /gui/admin/pages/page/<id>/versions/rename - Rename version
- POST /gui/admin/pages/page/<id>/versions/delete - Delete version
- POST /gui/admin/pages/page/<id>/versions/revert - Revert to version
"""

from flask import Blueprint, jsonify, request, current_app
from flask_security import login_required
from Web.database import db
from Web.models import PageVersions
from Web.page_system.access import parse_page_config
from Web.page_system.config_validator import ConfigValidator
from Web.admin.security import protect_admin_blueprint

gui_admin_versions_bp = Blueprint('gui_admin_versions', __name__)
protect_admin_blueprint(gui_admin_versions_bp)


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions')
@login_required
def gui_admin_list_versions(page_id: int):
    try:
        versions = db.session.query(PageVersions).filter_by(page_id=page_id).order_by(PageVersions.id.desc()).all()
        out = [{'id': v.id, 'version': v.version, 'live': bool(v.live_version)} for v in versions]
        return jsonify({'versions': out})
    except Exception:
        current_app.logger.exception('Error listing versions')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions/set-live', methods=['POST'])
@login_required
def gui_admin_set_live_version(page_id: int):
    try:
        data = request.get_json(silent=True) or {}
        version_id = data.get('version_id')
        if not isinstance(version_id, int):
            return jsonify({'error': 'Invalid payload'}), 400
        version = db.session.query(PageVersions).get(version_id)
        if not version or version.page_id != page_id:
            return jsonify({'error': 'Version not found'}), 404
        valid, errors = ConfigValidator.validate_config(parse_page_config(version))
        if not valid:
            return jsonify({"error": "Configuration is invalid: " + "; ".join(errors), "validation_errors": errors}), 400
        PageVersions.query.filter_by(page_id=page_id).update({PageVersions.live_version: False})
        version.live_version = True
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error setting live version')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions/duplicate', methods=['POST'])
@login_required
def gui_admin_duplicate_version(page_id: int):
    try:
        data = request.get_json(silent=True) or {}
        version_id = data.get('version_id')
        new_name = (data.get('new_name') or '').strip() or None
        if not isinstance(version_id, int):
            return jsonify({'error': 'Invalid payload'}), 400
        version = db.session.query(PageVersions).get(version_id)
        if not version or version.page_id != page_id:
            return jsonify({'error': 'Version not found'}), 404
        dup = PageVersions(
            page_id=page_id,
            version=new_name or (version.version + ' duplicate'),
            data=version.data,
            live_version=False
        )
        db.session.add(dup)
        db.session.commit()
        return jsonify({'status': 'ok', 'version': {'id': dup.id, 'version': dup.version, 'live': bool(dup.live_version)}})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error duplicating version')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions/rename', methods=['POST'])
@login_required
def gui_admin_rename_version(page_id: int):
    try:
        data = request.get_json(silent=True) or {}
        version_id = data.get('version_id')
        new_name = (data.get('new_name') or '').strip()
        if not isinstance(version_id, int) or not new_name:
            return jsonify({'error': 'Invalid payload'}), 400
        version = db.session.query(PageVersions).get(version_id)
        if not version or version.page_id != page_id:
            return jsonify({'error': 'Version not found'}), 404
        version.version = new_name
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error renaming version')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions/delete', methods=['POST'])
@login_required
def gui_admin_delete_version(page_id: int):
    try:
        data = request.get_json(silent=True) or {}
        version_id = data.get('version_id')
        if not isinstance(version_id, int):
            return jsonify({'error': 'Invalid payload'}), 400
        version = db.session.query(PageVersions).get(version_id)
        if not version or version.page_id != page_id:
            return jsonify({'error': 'Version not found'}), 404
        db.session.delete(version)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error deleting version')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_versions_bp.route('/gui/admin/pages/page/<int:page_id>/versions/revert', methods=['POST'])
@login_required
def gui_admin_revert_version(page_id: int):
    """Create a new version by copying the data from the specified version and make it live.

    Body: { version_id: number, new_name?: string }

    Returns JSON { status: 'ok', version: { id, version, live } }
    """
    try:
        data = request.get_json(silent=True) or {}
        version_id = data.get('version_id')
        new_name = (data.get('new_name') or '').strip() or None
        if not isinstance(version_id, int):
            return jsonify({'error': 'Invalid payload'}), 400
        base = db.session.query(PageVersions).get(version_id)
        if not base or base.page_id != page_id:
            return jsonify({'error': 'Version not found'}), 404

        valid, errors = ConfigValidator.validate_config(parse_page_config(base))
        if not valid:
            return jsonify({"error": "Configuration is invalid: " + "; ".join(errors), "validation_errors": errors}), 400

        # Create a new version based on the selected one and make it live
        PageVersions.query.filter_by(page_id=page_id).update({PageVersions.live_version: False})
        name = new_name or f"Revert to {base.version}"
        new_version = PageVersions(page_id=page_id, version=name, data=base.data, live_version=True)
        db.session.add(new_version)
        db.session.commit()
        return jsonify({'status': 'ok', 'version': {'id': new_version.id, 'version': new_version.version, 'live': True}})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error reverting to version')
        return jsonify({'error': 'Internal server error'}), 500
