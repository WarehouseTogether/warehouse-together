"""
GUI module for React frontend support.

Contains routes for:
- /ui - Serve React app
- /gui/menu - Navigation menu

Note: Admin routes have moved to admin/ module.
"""

from .main import gui_main_bp, init_gui_main

__all__ = [
    'gui_main_bp',
    'init_gui_main',
]
