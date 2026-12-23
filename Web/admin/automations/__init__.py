"""
Automations admin module.

Provides database trigger automation management:
- /gui/admin/automations/triggers - Trigger management
- /gui/admin/automations/functions - Function management
"""

from .main import automations_bp

__all__ = ['automations_bp']
