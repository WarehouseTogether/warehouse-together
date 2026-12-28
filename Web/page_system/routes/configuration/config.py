"""
Configurable-page configuration routes.

Handles page config loading and saving:
- /gui/page/<name> - Get page configuration
- /gui/page/<name>/save-header - Save page header only
- /gui/page/<name>/save-config - Save full page config (creates new version)
"""

from flask import Blueprint, jsonify, request, current_app
from flask_security import current_user, login_required
from Web.database import db
from Web.models import PageVersions
from Web.page_system.access import (
    get_live_version,
    get_page_by_name,
    parse_page_config,
    user_has_access_to_page,
)
from Web.page_system.rendering.helpers.form_config_normalizer import (
    normalize_page_config_for_storage,
)
from sqlalchemy.orm.attributes import flag_modified
from datetime import datetime
from urllib.parse import unquote

gui_pages_config_bp = Blueprint('gui_pages_config', __name__)


def _require_admin_for_page_edit(page_obj):
    """Enforce admin-only page config writes."""
    try:
        if hasattr(current_user, 'has_role') and current_user.has_role('admin'):
            return None
    except Exception:
        current_app.logger.exception('Error evaluating admin role for page edit')
        return jsonify({"error": "Internal server error"}), 500

    current_app.logger.warning(
        "Blocked non-admin page edit attempt for page '%s' by user '%s'",
        getattr(page_obj, 'name', '<unknown>'),
        getattr(current_user, 'email', getattr(current_user, 'id', '<unknown>')),
    )
    return jsonify({"error": "Admin access required"}), 403


@gui_pages_config_bp.route('/gui/page/<page_name>')
@login_required
def gui_page_config(page_name):
    """Return page configuration JSON for React GUI rendering"""
    try:
        page_name = unquote(page_name)
        page_obj = get_page_by_name(page_name)
        if not page_obj:
            return jsonify({"error": "Page not found"}), 404
        if not bool(page_obj.active):
            return jsonify({"error": "Page not found"}), 404

        # Permission check
        try:
            if not user_has_access_to_page(page_obj):
                return jsonify({"error": "Permission denied"}), 403
        except Exception:
            current_app.logger.exception('Error during page permission check')
            return jsonify({"error": "Internal server error"}), 500

        # Get live version
        page_version = get_live_version(page_obj)
        if not page_version:
            return jsonify({"error": "No live version found"}), 404

        data = page_version.data
        if page_obj.type.lower() == 'widget' and not current_user.has_role('admin'):
            data = parse_page_config(page_version)
            data = {**data, 'widget': {k: v for k, v in data.get('widget', {}).items() if k != 'sql'}}
        if page_obj.type.lower() == 'timeline' and not current_user.has_role('admin'):
            from Web.page_system.timelines import public_config
            data = public_config(parse_page_config(page_version))
        if page_obj.type.lower() == 'record' and not current_user.has_role('admin'):
            from Web.page_system.records import public_config as public_record_config
            data = public_record_config(parse_page_config(page_version))
        if page_obj.type.lower() == 'agent' and not current_user.has_role('admin'):
            from Web.page_system.agents import public_config as public_agent_config
            data = public_agent_config(parse_page_config(page_version))
        if page_obj.type.lower() == 'matrix' and not current_user.has_role('admin'):
            from Web.page_system.matrices import public_config as public_matrix_config
            data = public_matrix_config(parse_page_config(page_version))
        # Return page config with metadata
        return jsonify({
            "page": {
                "id": page_obj.id,
                "name": page_obj.name,
                "alias": page_obj.alias,
                "type": page_obj.type,
                "folder_id": page_obj.folder_id
            },
            "version": {
                "id": page_version.id,
                "version": page_version.version
            },
            "config": data
        })

    except Exception as e:
        current_app.logger.error(f"Error loading page config for '{page_name}': {e}", exc_info=True)
        return jsonify({"error": "Internal server error"}), 500


@gui_pages_config_bp.route('/gui/page/<page_name>/save-header', methods=['POST'])
@login_required
def gui_save_page_header(page_name):
    """Persist only the page header (e.g., title) for the live version of the page."""
    try:
        page_name = unquote(page_name)
        page_obj = get_page_by_name(page_name)
        if not page_obj:
            return jsonify({"error": "Page not found"}), 404
        auth_error = _require_admin_for_page_edit(page_obj)
        if auth_error:
            return auth_error

        page_version = get_live_version(page_obj)
        if not page_version:
            return jsonify({"error": "No live version found"}), 404

        data = request.get_json(silent=True) or {}
        header = data.get('header', {})
        title = header.get('title')
        if title is None:
            return jsonify({"error": "Missing 'header.title'"}), 400

        # Update in place
        cfg = parse_page_config(page_version)
        cfg.setdefault('header', {})
        cfg['header']['title'] = title
        page_version.data = cfg
        flag_modified(page_version, 'data')
        db.session.commit()

        return jsonify({"status": "ok", "page": page_obj.name, "header": cfg['header']})

    except Exception as e:
        current_app.logger.error(f"Error saving header for '{page_name}': {e}", exc_info=True)
        db.session.rollback()
        return jsonify({"error": "Internal server error"}), 500


@gui_pages_config_bp.route('/gui/page/<page_name>/save-config', methods=['POST'])
@login_required
def gui_save_page_config(page_name):
    """Replace the live page JSON config with the provided JSON body.

    Accepts either a raw JSON object (treated as the config), or
    { "config": { ... } } payload.
    """
    try:
        page_name = unquote(page_name)
        page_obj = get_page_by_name(page_name)
        if not page_obj:
            return jsonify({"error": "Page not found"}), 404
        auth_error = _require_admin_for_page_edit(page_obj)
        if auth_error:
            return auth_error

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON body"}), 400

        new_config = payload.get('config') if 'config' in payload else payload
        if not isinstance(new_config, dict):
            return jsonify({"error": "Config must be an object"}), 400

        new_config = normalize_page_config_for_storage(new_config)

        from Web.page_system.config_validator import ConfigValidator
        valid, errors = ConfigValidator.validate_config(new_config, page_type=page_obj.type)
        if not valid:
            return jsonify({"error": "Configuration is invalid: " + "; ".join(errors), "validation_errors": errors}), 400

        if 'expected_version' in payload and 'config' in payload:
            live = PageVersions.query.filter_by(page_id=page_obj.id, live_version=True).with_for_update().first()
            if not live or live.id != payload['expected_version']:
                return jsonify(error="Page changed. Reload before publishing your draft."), 409
        # Determine version name
        requested_name = (payload.get('version_name') or '').strip() if 'version_name' in payload else ''
        version_name = requested_name or datetime.utcnow().strftime('auto %Y-%m-%d %H:%M')

        # Create a new live version (set existing to not live)
        PageVersions.query.filter_by(page_id=page_obj.id).update({PageVersions.live_version: False})
        new_version = PageVersions(page_id=page_obj.id, version=version_name, data=new_config, live_version=True)
        db.session.add(new_version)
        db.session.commit()

        return jsonify({
            "status": "ok",
            "page": page_obj.name,
            "version": {"id": new_version.id, "version": new_version.version, "live": True}
        })

    except Exception as e:
        current_app.logger.error(f"Error saving config for '{page_name}': {e}", exc_info=True)
        db.session.rollback()
        return jsonify({"error": "Internal server error"}), 500


@gui_pages_config_bp.route('/gui/page/<page_name>/widgets', methods=['GET', 'POST'])
@login_required
def gui_page_widgets(page_name):
    from Web.page_system.access import check_page_access
    from Web.page_system import dashboards

    access, error = check_page_access(page_name)
    if error:
        return error
    page = access['page']
    if page.type.lower() not in ('dashboard', 'widget'):
        return jsonify(error='Expected a dashboard or widget'), 400
    preview = request.method == 'POST'
    config = access['config']
    if preview:
        error = _require_admin_for_page_edit(page)
        if error:
            return error
        config = request.get_json(silent=True)
        from Web.page_system.config_validator import ConfigValidator
        valid, errors = ConfigValidator.validate_config(config, page.type)
        if not valid:
            return jsonify(error=' · '.join(errors)), 400
    try:
        response = jsonify(widgets=dashboards.render(access, config, request.args, preview))
        response.cache_control.no_store = True
        return response
    except (ValueError, TypeError):
        return jsonify(error='Invalid dashboard or widget configuration'), 400


@gui_pages_config_bp.route('/gui/page/<page_name>/timeline')
@login_required
def gui_page_timeline(page_name):
    """Lanes, items and summary for the visible range of a timeline page."""
    from Web.page_system.access import check_page_access
    from Web.page_system import timelines

    access, error = check_page_access(unquote(page_name))
    if error:
        return error
    if access['page'].type.lower() != 'timeline':
        return jsonify(error='Expected a timeline page'), 400
    try:
        response = jsonify(timelines.load(access['config'], request.args))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        current_app.logger.warning("Timeline %s failed to load", page_name, exc_info=True)
        message = 'Unable to load this timeline.'
        if current_user.has_role('admin'):
            message += ' ' + str(getattr(exc, 'orig', exc)).split('\n')[0][:240]
        return jsonify(error=message), 500
    response.cache_control.no_store = True
    return response


@gui_pages_config_bp.route('/gui/page/<page_name>/record')
@login_required
def gui_page_record(page_name):
    """The row a record page shows, or null when there is no such record."""
    from Web.page_system.access import check_page_access
    from Web.page_system import records

    page_name = unquote(page_name)
    access, error = check_page_access(page_name)
    if error:
        return error
    if access['page'].type.lower() != 'record':
        return jsonify(error='Expected a record page'), 400
    try:
        response = jsonify(record=records.load(access['config'], request.args, page_name))
    except ValueError as exc:
        db.session.rollback()
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning("Record page %s failed to load", page_name, exc_info=True)
        message = 'Unable to load this record.'
        if current_user.has_role('admin'):
            message += ' ' + str(getattr(exc, 'orig', exc)).split('\n')[0][:240]
        return jsonify(error=message), 500
    response.cache_control.no_store = True
    return response


def _matrix_access(page_name):
    from Web.page_system.access import check_page_access

    access, error = check_page_access(unquote(page_name))
    if error:
        return None, error
    if access['page'].type.lower() != 'matrix':
        return None, (jsonify(error='Expected a matrix page'), 400)
    return access, None


@gui_pages_config_bp.route('/gui/page/<page_name>/matrix')
@login_required
def gui_page_matrix(page_name):
    """Cells of a matrix page for the current page parameters."""
    from Web.page_system import matrices

    access, error = _matrix_access(page_name)
    if error:
        return error
    try:
        response = jsonify(matrices.load(access['config'], request.args))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        current_app.logger.warning("Matrix %s failed to load", page_name, exc_info=True)
        message = 'Unable to load this matrix.'
        if current_user.has_role('admin'):
            message += ' ' + str(getattr(exc, 'orig', exc)).split('\n')[0][:240]
        return jsonify(error=message), 500
    response.cache_control.no_store = True
    return response


@gui_pages_config_bp.route('/gui/page/<page_name>/matrix/save', methods=['POST'])
@login_required
def gui_page_matrix_save(page_name):
    """Save changed cells with the page's save_action, all or nothing."""
    from Web.page_system import matrices
    from Web.page_system.routes.forms.routes import _build_submit_error_response

    access, error = _matrix_access(page_name)
    if error:
        return error
    config = access['config']
    try:
        cells = matrices.changed_cells(request.get_json(silent=True) or {})
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    try:
        saved = matrices.save(config, request.args, cells, access['page'].name)
    except Exception as exc:
        return _build_submit_error_response(exc, page_name=access['page'].name, action_id='save_action', form_structure=[])
    on_success = (config['matrix'].get('save_action') or {}).get('on_success') or {}
    message = on_success.get('message') or f"Saved {saved} change{'' if saved == 1 else 's'}"
    return jsonify(status='ok', saved=saved, message=message)


@gui_pages_config_bp.route('/gui/page/<page_name>/assistant', methods=['POST'])
@login_required
def gui_page_assistant(page_name):
    from Web.page_system import assistant_run, page_assistant

    page = get_page_by_name(unquote(page_name))
    if not page or not page.active:
        return jsonify(error="Page not found"), 404
    denied = _require_admin_for_page_edit(page)
    if denied:
        return denied
    if not user_has_access_to_page(page):
        return jsonify(error="Permission denied"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('config'), dict):
        return jsonify(error="Page configuration required"), 400
    live = get_live_version(page)
    if not live or live.id != body.get('version'):
        return jsonify(error="Page changed. Reload before continuing."), 409
    action = body.get("action")
    if action == "library_page":
        name = body.get("referencePage")
        target = get_page_by_name(name) if isinstance(name, str) and name else None
        published = get_live_version(target) if target and target.active and user_has_access_to_page(target) else None
        if not published:
            return jsonify(error="Published page not found"), 404
        return jsonify(config=parse_page_config(published))
    if action in ("save_draft", "load_draft", "publish_draft"):
        return _assistant_version(page, live, body)
    kind = page.type.lower()
    run = None
    if action == 'suggest':
        try:
            run = _assistant_run(body)
        except ValueError:
            return jsonify(error="Reload the page before using the designer."), 409
    # Release the DB connection before waiting on an external service.
    db.session.rollback()
    try:
        if body.get('action') == 'patch':
            return jsonify(page_assistant.patch_page(body['config'], body.get('operations'), kind))
        if body.get('action') == 'check':
            return jsonify(columns=page_assistant.sql_check(body['config'], kind))
        if body.get('action') == 'suggest':
            with assistant_run.use(run):
                proposal = page_assistant.propose(body['config'], kind, body, page_name=page_name)
            return jsonify({**proposal, "run": run.summary()})
        return jsonify(error="Unknown design action"), 400
    except assistant_run.RunLimitReached as exc:
        return jsonify(error=str(exc)), 429
    except page_assistant.ProviderError as exc:
        return jsonify(error=str(exc)), 503
    except ValueError as exc:
        return jsonify(error=str(exc)[:500]), 400
    except (KeyError, TypeError, AttributeError, IndexError):
        return jsonify(error="Invalid page or suggestion. Try a smaller change."), 400


def _assistant_run(body, lower=None):
    """The token count for this run, using the administrator's limit or a lower one."""
    from Web.api.login_rate_limit import limiter
    from Web.models import GlobalSettings
    from Web.page_system import assistant_run
    from Web.services import secret_settings

    secret_settings.encrypt_saved()
    saved = db.session.query(GlobalSettings.value).filter_by(key=assistant_run.SETTING).scalar()
    limit = assistant_run.parse_limit(saved)
    return assistant_run.Run(
        limiter.storage, current_user.id, body.get('runId'), min(limit, lower) if lower else limit
    )


def _assistant_version(page, live, body):
    from Web.page_system.config_validator import ConfigValidator
    from Web.page_system.page_assistant import sql_check

    action = body["action"]
    kind = page.type.lower()
    prefix = f"AI draft from {live.id} · "
    if action == "save_draft":
        config = normalize_page_config_for_storage(body["config"])
    else:
        draft = PageVersions.query.filter_by(
            page_id=page.id, id=body.get("draftId"), live_version=False
        ).first()
        if not draft or not (draft.version or "").startswith("AI draft from "):
            return jsonify(error="Draft not found for this page."), 404
        config = parse_page_config(draft)
    try:
        valid, errors = ConfigValidator.validate_config(config, page_type=kind)
        if not valid:
            return jsonify(error=" ".join(errors[:3])), 400
        sample = {}
        if kind in ("table", "widget"):
            sample = sql_check(config, kind, sample=kind == "table")
            if kind == "widget":
                sample = {"columns": sample}
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        return jsonify(error=str(exc)[:500]), 400

    if action != "load_draft":
        current = PageVersions.query.filter_by(page_id=page.id, live_version=True).with_for_update().first()
        if not current or current.id != live.id:
            return jsonify(error="Live page changed. Reload before continuing."), 409
        if action == "save_draft":
            draft = PageVersions(page_id=page.id, version=prefix + datetime.utcnow().isoformat(), data=config, live_version=False)
            db.session.add(draft)
        else:
            if not draft.version.startswith(prefix) or config != body["config"]:
                return jsonify(error="Draft or live version changed. Reload before publishing."), 409
            current.live_version = False
            db.session.flush()
            draft.live_version = True
            draft.version = "AI published " + datetime.utcnow().isoformat()
        db.session.flush()
    response = jsonify(draftId=draft.id, config=config, stale=action=="load_draft" and not draft.version.startswith(prefix), **sample)
    response.cache_control.no_store = True
    if action != "load_draft":
        db.session.commit()
    return response
