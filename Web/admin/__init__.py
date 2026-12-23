"""
Admin module.

Consolidates all admin functionality:
- page_manager/ - Page and folder management
- users/ - User administration
- processes/ - Process administration
- scheduler/ - Scheduler job management
- automations/ - Database trigger automations
- settings.py - Global settings
"""

from .settings import gui_admin_settings_bp
from .page_manager import gui_admin_folders_bp, gui_admin_pages_bp, gui_admin_versions_bp
from .scheduler import scheduler_bp
from .automations import automations_bp
from .users import user_administration

__all__ = [
    # Page manager
    'gui_admin_settings_bp',
    'gui_admin_folders_bp',
    'gui_admin_pages_bp',
    'gui_admin_versions_bp',
    # Scheduler
    'scheduler_bp',
    # Automations
    'automations_bp',
    # Users
    'user_administration',
]
