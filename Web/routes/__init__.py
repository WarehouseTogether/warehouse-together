"""
Core application routes module.

Contains non-GUI routes:
- core: Authentication, navigation, SSO, CSRF token
- errors: Custom error handlers (403, 404, 500)
"""

from .core import core_bp
from .errors import register_error_handlers

__all__ = ['core_bp', 'register_error_handlers']
