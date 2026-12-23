"""Page operations for admin pages.

Each module in this package may define ``OPERATIONS``: a dict of
``"area.action"`` names to callables ``(params, change_source) -> dict``,
the same signature as ``page_operations.PAGE_OPERATIONS``. They are merged
into the page operation registry, so admin pages call them with
``{"type": "operation", "operation": "area.action"}`` buttons, and table
pages can use them as a row source.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any, Callable, Dict, Mapping

AdminOperation = Callable[[Mapping[str, Any], str], Any]

_REGISTRY: Dict[str, AdminOperation] | None = None


def admin_operations() -> Dict[str, AdminOperation]:
    global _REGISTRY
    if _REGISTRY is None:
        registry: Dict[str, AdminOperation] = {}
        for module_info in sorted(pkgutil.iter_modules(__path__), key=lambda info: info.name):
            module = importlib.import_module(f"{__name__}.{module_info.name}")
            for name, operation in (getattr(module, "OPERATIONS", None) or {}).items():
                if name in registry:
                    raise RuntimeError(f"Page operation {name!r} is defined twice")
                registry[name] = operation
        _REGISTRY = registry
    return _REGISTRY
