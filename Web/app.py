from flask import Flask, jsonify, redirect, url_for, request
from sqlalchemy import text
from flask_security import Security, SQLAlchemySessionUserDatastore, current_user
from flask_login import user_logged_in, user_logged_out
from Web.database import db, init_app
from Web.models import User, Role
from Web.page_system.rendering.menu import menu
from Web.api.app_setup import configure_api
import uuid
import os
from pathlib import Path
from flask_wtf.csrf import CSRFProtect
from Web.api.login_rate_limit import init_app as init_rate_limit
from Web.services.mail import WarehouseMailUtil
from Web.setup import setup_bp
from Web.integrations import api_keys_bp
from Web.api.wave_management import wave_management
from Web.printing import printing_bp
from Web.routes import core_bp, register_error_handlers
from Web.gui import gui_main_bp, init_gui_main
from Web.page_system.routes.configuration import (
    gui_page_views_bp,
    gui_pages_config_bp,
    gui_sql_preview_bp,
)
from Web.page_system.routes.tables import tables_bp
from Web.page_system.routes.forms import forms_bp
from Web.page_system.routes.reports import reports_bp
from Web.page_system.routes.labels import labels_bp

# Admin modules (consolidated in admin/)
from Web.admin.operations import operations_bp
from Web.admin.usage_reports import usage_reports_bp
from Web.admin import (
    gui_admin_settings_bp,
    gui_admin_folders_bp, gui_admin_pages_bp, gui_admin_versions_bp,
    scheduler_bp, automations_bp,
    user_administration,
)

# Load environment variables
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv not available, rely on system environment variables
    pass

# Initialize centralized logging system
from Web.logging_config import init_service_logger, get_web_logger
init_service_logger("web")
logger = get_web_logger(__name__)
logger.info("Starting Warehouse Together Web Application")

# Create app
app = Flask(__name__)
# Reopens FAILED allocation requests after commits that register a stock change.
import Web.engine.allocation.opportunities  # noqa: E402,F401
app.config.from_object('Web.config')
app.config['SESSION_COOKIE_NAME'] = 'warehousetogether_session'

csrf = CSRFProtect(app) # Re-enabled CSRF

# Database configuration is now entirely handled by config.py
init_app(app)

app.register_blueprint(setup_bp)

# Configure API
api = configure_api(app, csrf)


app.register_blueprint(user_administration, url_prefix='/useradmin')
app.register_blueprint(automations_bp)

# Register scheduler blueprint
app.register_blueprint(operations_bp)
app.register_blueprint(usage_reports_bp)
app.register_blueprint(scheduler_bp) # url_prefix is now set in scheduler_ui/__init__.py
app.register_blueprint(api_keys_bp) # Register the API keys blueprint
app.register_blueprint(wave_management) # Register the wave management blueprint


app.register_blueprint(printing_bp) # Register the printing system blueprint
csrf.exempt(printing_bp) # Exempt printing API from CSRF

# Setup Flask-Security
user_datastore = SQLAlchemySessionUserDatastore(db.session, User, Role)
app.security = Security(app, user_datastore, mail_util_cls=WarehouseMailUtil)
from Web.security import init_security
init_security(app)
init_rate_limit(app)
from Web.demo import init_demo
init_demo(app)

@user_logged_in.connect_via(app)
def on_user_logged_in(sender, user):
    user.handset_token = None if user.force_password_change else str(uuid.uuid4())
    print("User logged in!")
    db.session.commit()


@user_logged_out.connect_via(app)
def on_user_logged_out(sender, user):
    """Revoke the handset bearer token whenever its user logs out."""
    if user is None:
        return
    try:
        from Handset_Server.support_auth import bearer_is_ended
        if not bearer_is_ended(user.handset_token):
            user.handset_token = None
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Failed to revoke handset token during logout")

menu = menu()

# Initialize and register extracted route blueprints
init_gui_main(menu)
app.register_blueprint(core_bp)
app.register_blueprint(gui_main_bp)
app.register_blueprint(gui_pages_config_bp)
app.register_blueprint(gui_page_views_bp)
app.register_blueprint(gui_sql_preview_bp)

# Page type handlers
app.register_blueprint(tables_bp)  # /pages/<page>/table/datatables/json/
app.register_blueprint(forms_bp)   # /gui/page/<name>/form/*
app.register_blueprint(reports_bp) # /gui/page/<name>/report/render
app.register_blueprint(labels_bp)  # /gui/page/<name>/label/render
app.register_blueprint(gui_admin_settings_bp)
app.register_blueprint(gui_admin_folders_bp)
app.register_blueprint(gui_admin_pages_bp)
app.register_blueprint(gui_admin_versions_bp)
register_error_handlers(app)

MAINTENANCE_FILE = Path(os.environ.get('WT_MAINTENANCE_FILE', '/var/lib/warehouse-together/maintenance'))


@app.get('/health')
def health():
    """Readiness check used by Compose and release verification."""
    try:
        db.session.execute(text('SELECT 1'))
    except Exception as exc:
        logger.error('Database readiness check failed: %s', exc)
        return jsonify({'status': 'error', 'database': 'unavailable'}), 503
    version_file = Path(__file__).resolve().parent.parent / 'VERSION'
    version = version_file.read_text(encoding='utf-8').strip() if version_file.exists() else 'unknown'
    return jsonify({
        'status': 'ok',
        'database': 'ok',
        'version': version,
        'maintenance': MAINTENANCE_FILE.exists(),
    })

@app.before_request
def require_setup():
    if request.endpoint == 'health':
        return None
    if MAINTENANCE_FILE.exists():
        return jsonify({
            'error': 'maintenance_mode',
            'message': MAINTENANCE_FILE.read_text(encoding='utf-8').strip() or 'Maintenance in progress',
        }), 503
    # Allow access to setup and static files without redirection
    if request.endpoint in ("setup.setup", "static"):
        return
    # If no user exists, redirect to the setup page
    if not app.security.datastore.find_user():
        return redirect(url_for("setup.setup"))


@app.after_request
def disable_neo_asset_caching(response):
    """Prevent stale module graphs for the React GUI build.

    The Neo frontend currently ships stable asset filenames (for example
    `index.js` and `chunk-DynamicForm.js`). Without cache busting, browsers can
    mix an older cached chunk with a newer entry bundle after a deploy and
    produce runtime errors such as "<minified name> is not a function".
    """
    if request.path.startswith('/static/neo/'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response


@app.context_processor
def inject_user_data():
    return {'current_user': current_user}


if __name__ == '__main__':
    app.run(
        debug=app.config.get('DEBUG', False),
        host='0.0.0.0',
        port=int(os.environ.get('WEB_APP_PORT', '5001')),
        use_reloader=app.config.get('DEBUG', False),
    )
