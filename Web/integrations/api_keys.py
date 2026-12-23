from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, jsonify, abort
from flask_security import roles_required
from flask_wtf import FlaskForm
from wtforms import StringField, TextAreaField, SubmitField
from wtforms.validators import DataRequired, Length
from passlib.hash import pbkdf2_sha256
import secrets
from datetime import datetime, timezone
from Web.api.scopes import CAPABILITIES

from Web.database import db
from Web.models import APIKey

api_keys_bp = Blueprint('api_keys', __name__, template_folder='templates')

class CreateAPIKeyForm(FlaskForm):
    name = StringField('Key Name', validators=[DataRequired(), Length(min=3, max=100)],
                      render_kw={'placeholder': 'e.g., External Integration, Mobile App'})
    description = TextAreaField('Description',
                               render_kw={'placeholder': 'Optional: What will this key be used for?', 'rows': 3})
    scopes = StringField('Capabilities (comma separated; blank grants full legacy access)')
    client_ids = StringField('Client IDs (optional; restricts key to supported reads)')
    owner_ids = StringField('Owner IDs (optional; restricts key to supported reads)')
    expires_at = StringField('Expiry (optional ISO 8601 UTC date/time)')
    submit = SubmitField('Generate API Key')


def allowed_scopes():
    """Every value a key's scopes may hold: capabilities, family wildcards and ``*``."""
    return set(CAPABILITIES) | {'*'} | {name.split(':')[0] + ':*' for name in CAPABILITIES}


def _key_policy(payload):
    result = {}
    for name in ('scopes', 'client_ids', 'owner_ids'):
        value = payload.get(name)
        if isinstance(value, str):
            value = [part.strip() for part in value.split(',') if part.strip()] or None
        if value is not None and (not isinstance(value, list) or len(value) > 100 or
                                  any(not isinstance(item, str) or not item.strip() or len(item) > 100 for item in value)):
            raise ValueError(f'{name} must be a list of at most 100 nonempty strings')
        result[name] = list(dict.fromkeys(value)) if value is not None else None
    if result['scopes'] is not None and not set(result['scopes']).issubset(allowed_scopes()):
        raise ValueError('Unknown capability; use a documented resource:read or resource:write capability')
    expiry = payload.get('expires_at')
    if expiry:
        try:
            expiry = datetime.fromisoformat(str(expiry).replace('Z', '+00:00'))
            if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
                raise ValueError()
        except ValueError:
            raise ValueError('expires_at must be a future ISO 8601 date/time with timezone') from None
    result['expires_at'] = expiry or None
    return result

class APIKeyCreateError(ValueError):
    """A rejected create request: ``message`` for the user, ``errors`` by field."""

    def __init__(self, message, errors, status_code=400):
        super().__init__(message)
        self.message = message
        self.errors = errors
        self.status_code = status_code


def create_api_key(payload):
    """Validate ``payload``, generate a key, store only its hash, and commit.

    Shared by the JSON create endpoint and the admin page operation
    (``Web/page_system/admin_operations/api_keys.py``). Returns
    ``(APIKey, raw_key)``; the raw key is never stored or logged. Raises
    ``APIKeyCreateError`` for invalid input.
    """
    name = (payload.get('name') or '').strip()
    description = (payload.get('description') or '').strip() or None
    try:
        policy = _key_policy(payload)
    except ValueError as exc:
        raise APIKeyCreateError(str(exc), {'policy': str(exc)}, 422) from None
    errors = {}
    if not name:
        errors['name'] = 'Key name is required.'
    elif len(name) < 3 or len(name) > 100:
        errors['name'] = 'Key name must be between 3 and 100 characters.'
    if errors:
        raise APIKeyCreateError('Invalid payload', errors)

    if APIKey.query.filter_by(name=name).first():
        raise APIKeyCreateError(f'A key with the name "{name}" already exists.',
                                {'name': 'A key with this name already exists.'})

    raw_api_key = secrets.token_urlsafe(32)
    new_key = APIKey(
        name=name,
        key_hash=pbkdf2_sha256.hash(raw_api_key),
        description=description,
        **policy,
        is_active=True,
        created_at=datetime.utcnow()
    )
    try:
        db.session.add(new_key)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error creating API key: {e}")
        raise
    return new_key, raw_api_key

def _wants_json_response() -> bool:
    if request.args.get('format') == 'json':
        return True
    if request.is_json:
        return True
    best = request.accept_mimetypes.best_match(['application/json', 'text/html'])
    if best == 'application/json':
        return request.accept_mimetypes[best] >= request.accept_mimetypes['text/html']
    return False

def _key_to_dict(key: APIKey) -> dict:
    return {
        'id': key.id,
        'name': key.name,
        'description': key.description,
        'is_active': bool(key.is_active),
        'created_at': key.created_at.isoformat() if key.created_at else None,
        'last_used_at': key.last_used_at.isoformat() if key.last_used_at else None,
        'scopes': key.scopes,
        'client_ids': key.client_ids,
        'owner_ids': key.owner_ids,
        'expires_at': key.expires_at.isoformat() if key.expires_at else None,
    }

@api_keys_bp.route('/api-keys')
@roles_required('admin')
def list_keys():
    """List all API keys with their metadata (but not the actual keys)"""
    keys = APIKey.query.order_by(APIKey.created_at.desc()).all()
    if _wants_json_response():
        return jsonify({'keys': [_key_to_dict(key) for key in keys], 'capabilities': CAPABILITIES})
    return render_template('api_keys/list_keys.html', keys=keys, title="API Key Management")

@api_keys_bp.route('/api-keys/create', methods=['GET', 'POST'])
@roles_required('admin')
def create_key():
    """Create a new API key"""
    form = CreateAPIKeyForm()
    wants_json = _wants_json_response()

    if request.method == 'POST' and wants_json:
        payload = request.get_json(silent=True) or {}
        try:
            new_key, raw_api_key = create_api_key(payload)
        except APIKeyCreateError as exc:
            return jsonify({'error': exc.message, 'errors': exc.errors}), exc.status_code
        except Exception:
            return jsonify({'error': 'An error occurred while creating the API key.'}), 500
        return jsonify({
            'status': 'ok',
            'key': _key_to_dict(new_key),
            'raw_key': raw_api_key
        })

    if form.validate_on_submit():
        try:
            policy = _key_policy(form.data)
        except ValueError as exc:
            flash(str(exc), 'error')
            return render_template('api_keys/create_key.html', form=form, title="Create API Key"), 422
        # Check if a key with this name already exists
        existing_key = APIKey.query.filter_by(name=form.name.data).first()
        if existing_key:
            flash(f'A key with the name "{form.name.data}" already exists. Please choose a different name.', 'error')
            return render_template('api_keys/create_key.html', form=form, title="Create API Key")

        # Generate a secure random API key
        raw_api_key = secrets.token_urlsafe(32)  # 256 bits of entropy, URL-safe

        # Hash the key for storage using pbkdf2_sha256
        key_hash = pbkdf2_sha256.hash(raw_api_key)

        # Create the API key record
        new_key = APIKey(
            name=form.name.data,
            key_hash=key_hash,
            description=form.description.data or None,
            **policy,
            is_active=True,
            created_at=datetime.utcnow()
        )

        try:
            db.session.add(new_key)
            db.session.commit()

            flash(f'API key "{form.name.data}" created successfully!', 'success')

            # Show the raw key to the user (this is the ONLY time they'll see it)
            return render_template('api_keys/key_created.html',
                                 key_name=form.name.data,
                                 raw_key=raw_api_key,
                                 title="API Key Created")

        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error creating API key: {e}")
            flash('An error occurred while creating the API key. Please try again.', 'error')
    elif request.method == 'POST' and wants_json:
        return jsonify({'error': 'Invalid payload'}), 400

    return render_template('api_keys/create_key.html', form=form, title="Create API Key")

@api_keys_bp.route('/api-keys/<int:key_id>/toggle', methods=['POST'])
@roles_required('admin')
def toggle_key_status(key_id):
    """Toggle the active status of an API key"""
    key = APIKey.query.get(key_id)
    if not key:
        if _wants_json_response():
            return jsonify({'error': 'API key not found'}), 404
        abort(404)

    try:
        key.is_active = not key.is_active
        db.session.commit()

        status = "activated" if key.is_active else "deactivated"
        if _wants_json_response():
            return jsonify({'status': 'ok', 'message': f'API key "{key.name}" has been {status}.', 'key': _key_to_dict(key)})
        flash(f'API key "{key.name}" has been {status}.', 'success')

    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error toggling API key status: {e}")
        if _wants_json_response():
            return jsonify({'error': 'An error occurred while updating the API key.'}), 500
        flash('An error occurred while updating the API key.', 'error')

    return redirect(url_for('api_keys.list_keys'))

@api_keys_bp.route('/api-keys/<int:key_id>/delete', methods=['POST'])
@roles_required('admin')
def delete_key(key_id):
    """Delete an API key (with confirmation)"""
    key = APIKey.query.get(key_id)
    if not key:
        if _wants_json_response():
            return jsonify({'error': 'API key not found'}), 404
        abort(404)

    try:
        key_name = key.name
        db.session.delete(key)
        db.session.commit()

        if _wants_json_response():
            return jsonify({'status': 'ok', 'message': f'API key "{key_name}" has been permanently deleted.', 'deleted_id': key_id})
        flash(f'API key "{key_name}" has been permanently deleted.', 'success')

    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error deleting API key: {e}")
        if _wants_json_response():
            return jsonify({'error': 'An error occurred while deleting the API key.'}), 500
        flash('An error occurred while deleting the API key.', 'error')

    return redirect(url_for('api_keys.list_keys'))
