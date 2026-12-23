"""
GUI main routes.

Serves the React application and navigation menu:
- /ui - Serve React app
- /gui/menu - Navigation menu JSON
"""

from flask import Blueprint, render_template, jsonify, current_app, request, redirect
from flask_security import login_required
import os

gui_main_bp = Blueprint('gui_main', __name__)

# Will be set during initialization
_menu = None


def init_gui_main(menu):
    """Initialize the GUI main blueprint with the menu instance.

    Args:
        menu: The menu instance from page_system.rendering.menu
    """
    global _menu
    _menu = menu


@gui_main_bp.route('/ui')
@gui_main_bp.route('/handset')
def ui_app():
    """Serve the React UI under the /ui or /handset path."""
    dev = os.getenv('NEO_DEV', '0') == '1'
    dev_server_url = os.getenv('NEO_DEV_SERVER', 'http://127.0.0.1:5173') if dev else None
    build_index_js = os.path.join(current_app.root_path, 'static', 'neo', 'assets', 'index.js')
    build_styles_css = os.path.join(current_app.root_path, 'static', 'neo', 'assets', 'index.css')
    build_exists = os.path.exists(build_index_js) and os.path.exists(build_styles_css)

    # Check if we are on the /handset route
    is_handset = request.path == '/handset'

    return render_template(
        'neo/index.html',
        dev_server_url=dev_server_url,
        build_exists=build_exists,
        is_handset=is_handset,
    )


@gui_main_bp.route('/admin')
@gui_main_bp.route('/admin/<path:subpath>')
def admin_react_route(subpath: str = ''):
    """Redirect direct admin URLs into the React hash router."""
    suffix = f"/{subpath}" if subpath else ""
    return redirect(f"/ui#/admin{suffix}")


@gui_main_bp.route('/gui/menu')
@login_required
def gui_menu():
    """Return navigation menu JSON built by the page-system rendering package."""
    return jsonify(_menu.build_gui_menu())
