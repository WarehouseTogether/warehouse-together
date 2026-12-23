"""
Configurable-page UI support routes.

Routes for page configuration, saved table views, and SQL preview.
"""

from .config import gui_pages_config_bp
from .sql_preview import gui_sql_preview_bp
from .views import gui_page_views_bp

__all__ = ['gui_pages_config_bp', 'gui_sql_preview_bp', 'gui_page_views_bp']
