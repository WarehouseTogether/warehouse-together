"""
Core application routes.

Contains authentication, navigation, and utility endpoints:
- / - Redirect to React UI
- /login_redirect - Post-login redirect handler
- /logout - Logout handler
- /api/csrf-token - CSRF token for React frontend
- /integrations - Static page
"""

from flask import Blueprint, redirect, url_for, render_template, request, jsonify
from flask_security import current_user, login_required, logout_user
from flask_wtf.csrf import generate_csrf

core_bp = Blueprint('core', __name__)


@core_bp.route('/login_redirect')
@login_required
def login_redirect():
    """Send the user to their configured landing page or the main page."""

    if current_user.default_page:
        return redirect(current_user.default_page)

    # Fallback when no default is set - add parameter to prevent infinite loop
    return redirect(url_for('core.main', from_default='1'))


@core_bp.route('/')
def main():
    # Default to React UI
    return redirect('/ui')


@core_bp.route('/api/csrf-token')
@login_required
def get_csrf_token():
    """Provide CSRF token for React frontend"""
    token = generate_csrf()
    return jsonify({'csrf_token': token})


@core_bp.route('/logout')
def logout():
    logout_user()
    from flask import flash
    flash('You have been logged out successfully.', 'success')

    next_url = request.args.get('next')
    if next_url and next_url.startswith('/') and not next_url.startswith('//'):
        return redirect(next_url)
    
    # If they were on the handset endpoint, send them back there
    if request.referrer and '/handset' in request.referrer:
        return redirect('/handset')
        
    return redirect('/ui')


@core_bp.route('/integrations')
@login_required
def integrations():
    return render_template('integrations.html', title="Integrations")
