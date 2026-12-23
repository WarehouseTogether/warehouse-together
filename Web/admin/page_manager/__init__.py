"""
Page Manager module.

Routes for managing pages, folders, and versions in the GUI admin.
"""

from .folders import gui_admin_folders_bp
from .pages import gui_admin_pages_bp
from .versions import gui_admin_versions_bp

__all__ = ['gui_admin_folders_bp', 'gui_admin_pages_bp', 'gui_admin_versions_bp']
