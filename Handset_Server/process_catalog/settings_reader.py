"""Read the settings a handset script declares, without running the script.

The process catalog and Refresh From Script both use this reader, so an install starts with
the settings that a refresh would give it.
"""

from __future__ import annotations

import ast
from typing import Any, Dict, Optional

# The order of positional arguments, after ``config`` in the ``_config_get`` wrapper.
ARGUMENTS = ("key", "default", "type", "description", "options", "category", "sort_order")
ALIASES = {"setting_key": "key", "setting_type": "type", "order": "sort_order"}
SETTING_TYPES = ("String", "Integer", "Boolean", "Float")


class _Unreadable(Exception):
    """The value is only known when the script runs."""


class SettingsVisitor(ast.NodeVisitor):
    """Collect settings from ``config.get(...)`` and ``_config_get(config, ...)`` calls."""

    def __init__(self) -> None:
        self.settings: Dict[str, Dict[str, Any]] = {}
        self._constants: Dict[str, Any] = {}

    def visit_Module(self, node: ast.Module) -> None:
        for statement in node.body:
            if isinstance(statement, ast.Assign):
                targets = statement.targets
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                targets = [statement.target]
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    try:
                        self._constants[target.id] = self._read(statement.value)
                    except _Unreadable:
                        self._constants.pop(target.id, None)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        function = node.func
        if isinstance(function, ast.Attribute) and function.attr == "get":
            if isinstance(function.value, ast.Name) and function.value.id == "config":
                self._add_setting(node.args, node.keywords)
        elif isinstance(function, ast.Name) and function.id == "_config_get":
            if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id == "config":
                self._add_setting(node.args[1:], node.keywords)
        self.generic_visit(node)

    def _read(self, node: ast.AST) -> Any:
        """The value of a literal, a module-level constant, or a list or sum of them."""
        if isinstance(node, ast.Name) and node.id in self._constants:
            return self._constants[node.id]
        if isinstance(node, (ast.List, ast.Tuple)):
            items = [self._read(item) for item in node.elts]
            return items if isinstance(node, ast.List) else tuple(items)
        try:
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                return self._read(node.left) + self._read(node.right)
            return ast.literal_eval(node)
        except (TypeError, ValueError) as exc:
            raise _Unreadable from exc

    def _add_setting(self, args: list, keywords: list) -> None:
        if any(isinstance(arg, ast.Starred) for arg in args):
            return
        nodes = dict(zip(ARGUMENTS, args))
        nodes.update({ALIASES.get(item.arg, item.arg): item.value for item in keywords if item.arg})

        values: Dict[str, Any] = {}
        for name, node in nodes.items():
            if name in ARGUMENTS:
                try:
                    values[name] = self._read(node)
                except _Unreadable:
                    pass

        # SettingsManager.get itself takes the description before the type.
        if len(args) >= 4 and values.get("description") in SETTING_TYPES and values.get("type") not in SETTING_TYPES:
            values["type"], values["description"] = values["description"], values.get("type")

        entry = self._entry(values)
        if entry is not None:
            self.settings[values["key"]] = entry

    @staticmethod
    def _entry(values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        key, setting_type, description = (values.get(name) for name in ("key", "type", "description"))
        if not key or not isinstance(key, str) or setting_type is None or description is None:
            return None
        # A default that is not known here must not be stored: it would replace the script's own.
        # Only text can be stored with no value.
        if "default" not in values or (values["default"] is None and setting_type != "String"):
            return None

        entry: Dict[str, Any] = {
            "type": setting_type,
            "description": description,
            "default": values["default"],
            "value": values["default"],
        }
        if isinstance(values.get("options"), (list, tuple)):
            entry["options"] = [str(option) for option in values["options"]]
        for name in ("category", "sort_order"):
            if values.get(name) is not None:
                entry[name] = values[name]
        return entry


def read_settings(tree: ast.AST) -> Dict[str, Dict[str, Any]]:
    visitor = SettingsVisitor()
    visitor.visit(tree)
    return visitor.settings
