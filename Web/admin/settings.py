"""
GUI Admin settings routes.

Handles global settings CRUD:
- GET/POST /gui/admin/settings - List or upsert settings
- DELETE /gui/admin/settings/<key> - Delete a setting
"""

from flask import Blueprint, jsonify, request, current_app
from flask_security import login_required
from Web.database import db
from Web.models import GlobalSettings
from Web.admin.security import protect_admin_blueprint
from Web.services import secret_settings

gui_admin_settings_bp = Blueprint('gui_admin_settings', __name__)
protect_admin_blueprint(gui_admin_settings_bp)


@gui_admin_settings_bp.route('/gui/admin/settings', methods=['GET', 'POST'])
@login_required
def gui_admin_settings():
    """List or upsert global settings for the Admin UI."""
    try:
        if request.method == 'GET':
            rows = db.session.query(GlobalSettings).order_by(GlobalSettings.key.asc()).all()
            return jsonify({
                'settings': [
                    {
                        'key': r.key,
                        # Provider keys are write-only here.
                        'value': None if r.key in secret_settings.PROVIDER_KEYS else r.value,
                        'description': r.description,
                        'updated_at': r.updated_at.isoformat() if r.updated_at else None,
                    } for r in rows
                ]
            })
        else:
            payload = request.get_json(silent=True) or {}
            key = (payload.get('key') or '').strip()
            if not key:
                return jsonify({'error': 'Missing key'}), 400
            try:
                value = secret_settings.protect(key, payload.get('value'))
            except secret_settings.SecretSettingError as exc:
                return jsonify({'error': str(exc)}), 400
            description = payload.get('description')
            rec = db.session.query(GlobalSettings).filter_by(key=key).first()
            if rec:
                rec.value = value
                if description is not None:
                    rec.description = description
            else:
                rec = GlobalSettings(key=key, value=value, description=description)
                db.session.add(rec)
            db.session.commit()
            return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error handling admin settings')
        return jsonify({'error': 'Internal server error'}), 500


@gui_admin_settings_bp.route('/gui/admin/settings/<key>', methods=['DELETE'])
@login_required
def gui_admin_settings_delete(key: str):
    try:
        rec = db.session.query(GlobalSettings).filter_by(key=key).first()
        if not rec:
            return jsonify({'status': 'ok'})
        db.session.delete(rec)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error deleting admin setting')
        return jsonify({'error': 'Internal server error'}), 500
