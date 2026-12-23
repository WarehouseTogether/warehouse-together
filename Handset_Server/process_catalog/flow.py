"""Derive the screens and flow of a handset process from its source.

Nothing is imported or run: each script is parsed, and the result describes
what the operator can be shown and how the script moves between those screens.

Two flow styles are recognised:

* stage loops -- ``if stage == "x": ... stage = "y"`` -- give one node per
  stage and one edge per assignment;
* everything else gives one node per function that prompts, with an edge for
  each call to another prompting function or shared flow.
"""

from __future__ import annotations

import ast
import copy
import os
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .core import (
    HANDSET_ROOT,
    MANIFEST_PATH,
    PROCESSES_DIR,
    _has_start_function,
    _literal_assignment,
    _load_manifest,
    _matches_exclude,
)

SOURCE_ROOT = HANDSET_ROOT / "Handset"
PROMPT_METHODS = {"handset_input": "input", "alert": "alert", "title": "title"}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = _FUNCTIONS + (ast.Lambda, ast.ClassDef)
_LOOPS = (ast.While, ast.For, ast.AsyncFor)


def _own_nodes(root: ast.AST) -> Iterator[ast.AST]:
    """Every node inside ``root`` that belongs to it, not to a nested function."""
    stack = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _is_text(node: Optional[ast.AST]) -> bool:
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))


def _span(node: ast.AST) -> Dict[str, int]:
    # Columns are UTF-8 byte offsets into the line, as reported by ``ast``.
    return {"line": node.lineno, "col": node.col_offset, "end_line": node.end_lineno, "end_col": node.end_col_offset}


def _prompt_kind(call: ast.Call) -> Optional[str]:
    if isinstance(call.func, ast.Attribute):
        return PROMPT_METHODS.get(call.func.attr)
    return None


def _keyword(call: ast.Call, name: str) -> Optional[ast.AST]:
    return next((keyword.value for keyword in call.keywords if keyword.arg == name), None)


def _stage_test(test: ast.AST) -> Optional[Tuple[str, str]]:
    """``(variable, stage)`` for a test written as ``variable == "stage"``."""
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and isinstance(test.left, ast.Name)
        and isinstance(test.comparators[0], ast.Constant)
        and isinstance(test.comparators[0].value, str)
    ):
        return test.left.id, test.comparators[0].value
    return None


def _assigned_name(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
        return node.target.id
    return None


def _stage_variable(function: ast.AST) -> Optional[str]:
    """The variable a function uses as its stage, if it is written as a stage loop."""
    stages: Dict[str, set] = defaultdict(set)
    moves: set = set()
    for node in _own_nodes(function):
        if not isinstance(node, ast.If):
            continue
        match = _stage_test(node.test)
        if not match:
            continue
        stages[match[0]].add(match[1])
        # A real stage variable is reassigned from inside one of its own branches.
        for statement in node.body:
            for inner in [statement, *_own_nodes(statement)]:
                if _assigned_name(inner) == match[0]:
                    moves.add(match[0])
    candidates = [(len(names), variable) for variable, names in stages.items() if len(names) >= 2 and variable in moves]
    return max(candidates)[1] if candidates else None


def _setting_read(node: ast.AST) -> Optional[Tuple[str, Any]]:
    """``(key, default)`` when ``node`` is ``await config.get(...)`` or the ``_config_get`` wrapper."""
    if isinstance(node, ast.Await):
        node = node.value
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if (
        isinstance(func, ast.Attribute)
        and func.attr == "get"
        and isinstance(func.value, ast.Name)
        and func.value.id == "config"
    ):
        key = node.args[0] if node.args else _keyword(node, "setting_key")
        default = node.args[1] if len(node.args) > 1 else _keyword(node, "default")
    elif isinstance(func, ast.Name) and func.id == "_config_get" and len(node.args) >= 2:
        key = node.args[1]
        default = node.args[2] if len(node.args) > 2 else _keyword(node, "default")
    else:
        return None
    if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
        return None
    try:
        return key.value, ast.literal_eval(default) if default is not None else None
    except (ValueError, SyntaxError):
        return key.value, None


class _Module:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        self.constants: Dict[str, ast.AST] = {}
        self.imports: Dict[str, Tuple[str, Optional[str]]] = {}
        self.functions: Dict[str, ast.AST] = {}
        self.qualnames: Dict[int, str] = {}
        self._locals: Dict[int, Dict[str, List[ast.AST]]] = {}
        self._settings: Dict[int, Dict[str, Dict[str, Any]]] = {}
        self._parents: Dict[int, Dict[int, ast.AST]] = {}

        for node in self.tree.body:
            name = _assigned_name(node)
            if name:
                self.constants[name] = node.value
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (node.module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.imports[alias.asname] = (alias.name, None)
        self._collect_functions(self.tree, "")

    def _collect_functions(self, parent: ast.AST, prefix: str) -> None:
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, _FUNCTIONS):
                qualname = f"{prefix}{node.name}"
                self.functions.setdefault(node.name, node)
                self.qualnames[id(node)] = qualname
                self._collect_functions(node, f"{qualname}.")
            elif not isinstance(node, ast.Lambda):
                self._collect_functions(node, f"{prefix}{node.name}." if isinstance(node, ast.ClassDef) else prefix)

    @property
    def location(self) -> str:
        try:
            return self.path.relative_to(SOURCE_ROOT).as_posix()
        except ValueError:
            return self.path.as_posix()

    def local_values(self, function: ast.AST) -> Dict[str, List[ast.AST]]:
        """Every value assigned to each plain local name in ``function``."""
        if id(function) not in self._locals:
            values: Dict[str, List[ast.AST]] = defaultdict(list)
            for node in _own_nodes(function):
                name = _assigned_name(node)
                if name:
                    values[name].append(node.value)
                elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                    values[node.target.id].append(node)
            self._locals[id(function)] = values
        return self._locals[id(function)]

    def setting_variables(self, function: ast.AST) -> Dict[str, Dict[str, Any]]:
        """Locals of ``function`` that hold a setting: ``name = await config.get("key", default)``."""
        if id(function) not in self._settings:
            found: Dict[str, Dict[str, Any]] = {}
            for name, values in self.local_values(function).items():
                if len(values) != 1 or not isinstance(values[0], ast.expr):
                    continue
                value = values[0]
                reads = [read for read in (_setting_read(node) for node in [value, *ast.walk(value)]) if read]
                reads = list({read[0]: read for read in reads}.values())
                if len(reads) != 1:
                    continue
                key, default = reads[0]
                info: Dict[str, Any] = {"key": key, "default": default}
                # ``_setting_text(await config.get(...), "PO")`` falls back to its second argument when blank.
                if (
                    isinstance(value, ast.Call)
                    and len(value.args) == 2
                    and isinstance(value.args[1], ast.Constant)
                    and _setting_read(value.args[0])
                ):
                    info["blank"] = value.args[1].value
                found[name] = info
            self._settings[id(function)] = found
        return self._settings[id(function)]

    def parents(self, function: ast.AST) -> Dict[int, ast.AST]:
        if id(function) not in self._parents:
            self._parents[id(function)] = {
                id(child): parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)
            }
        return self._parents[id(function)]

    @staticmethod
    def parameter_default(function: ast.AST, name: str) -> Tuple[bool, Optional[ast.AST]]:
        arguments = function.args
        positional = arguments.posonlyargs + arguments.args
        padded = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
        for argument, default in list(zip(positional, padded)) + list(zip(arguments.kwonlyargs, arguments.kw_defaults)):
            if argument.arg == name:
                return True, default
        return False, None


class _Loader:
    """Parses each file once and answers whether a function can show a screen."""

    def __init__(self) -> None:
        self.modules: Dict[Path, Optional[_Module]] = {}
        self._interactive: Dict[Tuple[Path, str], bool] = {}
        self._scans: Dict[Tuple[Path, str], "_FunctionScan"] = {}

    def scan(self, module: _Module, name: str) -> "_FunctionScan":
        key = (module.path, name)
        if key not in self._scans:
            self._scans[key] = _FunctionScan(self, module, module.functions[name])
        return self._scans[key]

    def module(self, path: Path) -> Optional[_Module]:
        path = path.resolve()
        if path not in self.modules:
            try:
                self.modules[path] = _Module(path)
            except (OSError, SyntaxError):
                self.modules[path] = None
        return self.modules[path]

    def _imported(self, dotted: str) -> Optional[_Module]:
        path = HANDSET_ROOT.joinpath(*dotted.split(".")).with_suffix(".py")
        return self.module(path) if path.is_file() else None

    def callee(self, module: _Module, call: ast.Call) -> Optional[Tuple[_Module, str]]:
        """The handset source function a call resolves to, if it is one we can read."""
        func = call.func
        if isinstance(func, ast.Name):
            if func.id in module.functions:
                return module, func.id
            if func.id in module.imports:
                dotted, attribute = module.imports[func.id]
                target = self._imported(dotted)
                if target and attribute in target.functions:
                    return target, attribute
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in module.imports:
            dotted, attribute = module.imports[func.value.id]
            target = self._imported(f"{dotted}.{attribute}" if attribute else dotted)
            if target and func.attr in target.functions:
                return target, func.attr
        return None

    def interactive(self, module: _Module, name: str, _active: Optional[set] = None) -> bool:
        key = (module.path, name)
        if key in self._interactive:
            return self._interactive[key]
        active = _active if _active is not None else set()
        if key in active:
            return False
        active.add(key)
        result = False
        for node in _own_nodes(module.functions[name]):
            if not isinstance(node, ast.Call):
                continue
            target = None if _prompt_kind(node) else self.callee(module, node)
            if _prompt_kind(node) or (target and self.interactive(target[0], target[1], active)):
                result = True
                break
        # A "no" reached while a caller is still being examined may be incomplete.
        if result or _active is None:
            self._interactive[key] = result
        return result


_NEGATED = {"truthy": "falsy", "falsy": "truthy", "eq": "ne", "ne": "eq"}


def _test_atoms(test: ast.AST) -> Optional[List[Tuple[str, str, Any]]]:
    """A condition as ``(variable, op, value)`` checks that must all hold, when it is that simple."""
    if isinstance(test, ast.Name):
        return [(test.id, "truthy", None)]
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Name):
        return [(test.operand.id, "falsy", None)]
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Eq, ast.NotEq))
        and isinstance(test.left, ast.Name)
        and isinstance(test.comparators[0], ast.Constant)
    ):
        return [(test.left.id, "eq" if isinstance(test.ops[0], ast.Eq) else "ne", test.comparators[0].value)]
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        parts = [_test_atoms(value) for value in test.values]
        return [atom for part in parts for atom in part] if all(part is not None for part in parts) else None
    return None


def condition_holds(op: str, expected: Any, actual: Any) -> bool:
    if op == "truthy":
        return bool(actual)
    if op == "falsy":
        return not actual
    return (actual == expected) == (op == "eq")


def _resolve_atoms(
    module: _Module,
    function: ast.AST,
    atoms: Optional[List[Tuple[str, str, Any]]],
    bound: Optional["_Bound"],
    negate: bool,
) -> Optional[List[Dict[str, Any]]]:
    """Setting conditions for some checks, or ``None`` when they can never hold.

    A check on an argument is decided here from what the caller passed; a check on a
    setting is kept for later; anything else is unknown and assumed possible. ``bound`` is
    ``None`` when the callers are not known, so parameter defaults cannot be relied on.
    """
    if atoms is None or (negate and len(atoms) != 1):
        return []
    conditions: List[Dict[str, Any]] = []
    for name, op, expected in atoms:
        op = _NEGATED[op] if negate else op
        setting = None
        if bound and name in bound:
            bound_module, bound_function, argument = bound[name]
            if isinstance(argument, ast.Constant):
                if not condition_holds(op, expected, argument.value):
                    return None
            elif isinstance(argument, ast.Name):
                setting = bound_module.setting_variables(bound_function).get(argument.id)
        else:
            is_parameter, default = module.parameter_default(function, name)
            if is_parameter:
                if (
                    bound is not None
                    and isinstance(default, ast.Constant)
                    and not condition_holds(op, expected, default.value)
                ):
                    return None
            else:
                setting = module.setting_variables(function).get(name)
        if setting:
            conditions.append({"setting": setting["key"], "default": setting["default"], "op": op, "value": expected})
    return conditions


def _conditions(
    module: _Module, function: ast.AST, node: ast.AST, bound: Optional["_Bound"] = None
) -> Optional[List[Dict[str, Any]]]:
    """The setting conditions on reaching ``node``, from the ``if`` statements around it."""
    parents = module.parents(function)
    conditions: List[Dict[str, Any]] = []
    child = node
    while id(child) in parents:
        parent = parents[id(child)]
        if isinstance(parent, ast.If) and child is not parent.test:
            found = _resolve_atoms(
                module, function, _test_atoms(parent.test), bound, negate=any(child is item for item in parent.orelse)
            )
            if found is None:
                return None
            conditions = found + conditions
        child = parent
    return conditions


def _placeholder(value: ast.FormattedValue) -> str:
    """A runtime value in a prompt, written as it would appear between braces."""
    expression = ast.unparse(value.value)
    if value.conversion and value.conversion > 0:
        expression += "!" + chr(value.conversion)
    if value.format_spec is not None:
        spec = value.format_spec
        if isinstance(spec, ast.JoinedStr) and all(isinstance(part, ast.Constant) for part in spec.values):
            expression += ":" + "".join(str(part.value) for part in spec.values)
        else:
            expression += ":" + ast.unparse(spec)
    return expression


def _describe_text(module: _Module, function: ast.AST, node: Optional[ast.AST], depth: int = 0) -> Dict[str, Any]:
    """What a prompt's text is, and where in the source it can be edited."""
    if node is None:
        return {"kind": "dynamic", "source": ""}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {"kind": "literal", "text": node.value, "via": "inline", "span": _span(node)}
    if isinstance(node, ast.JoinedStr):
        parts, placeholders = [], []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                expression = _placeholder(value)
                placeholders.append(expression)
                parts.append("{" + expression + "}")
        return {
            "kind": "template",
            "text": "".join(parts),
            "placeholders": placeholders,
            "via": "inline",
            "span": _span(node),
        }
    if isinstance(node, ast.Name) and depth < 3:
        values = module.local_values(function).get(node.id, [])
        is_parameter, default = module.parameter_default(function, node.id)
        candidates = []
        if len(values) == 1 and not is_parameter:
            candidates.append(("variable", values[0]))
        elif is_parameter and not values and default is not None:
            candidates.append(("parameter", default))
        elif not values and not is_parameter and node.id in module.constants:
            candidates.append(("constant", module.constants[node.id]))
        for via, value in candidates:
            described = _describe_text(module, function, value, depth + 1)
            if described["kind"] != "dynamic":
                return {**described, "via": via, "name": node.id}
    described: Dict[str, Any] = {"kind": "dynamic", "source": ast.unparse(node)}
    # Text worked out at runtime often still has wording we can read: a default after
    # ``or``, a ``.get(..., "default")``, or a variable set to one of a few strings.
    candidates: List[ast.AST] = []
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        candidates = [node.values[-1]]
    elif isinstance(node, ast.IfExp):
        candidates = [node.body, node.orelse]
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and len(node.args) == 2
    ):
        candidates = [node.args[1]]
    elif isinstance(node, ast.Name):
        candidates = sorted(
            (value for value in module.local_values(function).get(node.id, []) if isinstance(value, ast.expr)),
            key=lambda value: (value.lineno, value.col_offset),
        )
    variants: List[Dict[str, Any]] = []
    readable = 0
    if depth < 3:
        for candidate in candidates:
            found = _describe_text(module, function, candidate, depth + 1)
            conditions = _conditions(module, function, candidate)
            if conditions is None:
                readable += 1
                continue
            for variant in [found] if found["kind"] != "dynamic" else found.get("variants", []):
                variants.append({**variant, "conditions": conditions + variant.get("conditions", [])})
            readable += found["kind"] != "dynamic" or bool(found.get("complete"))
    if variants:
        described["fallback"] = variants[0]
        described["variants"] = variants
        # Every wording is known, so settings may narrow this to the one that is shown.
        described["complete"] = isinstance(node, (ast.Name, ast.IfExp)) and readable == len(candidates)
    return described


def _option_text(module: _Module, function: ast.AST, element: ast.AST) -> str:
    described = _describe_text(module, function, element)
    if described["kind"] == "dynamic":
        described = described.get("fallback") or described
    return described["text"] if "text" in described else "{" + ast.unparse(element) + "}"


def _option_sources(function: ast.AST, name: str) -> List[Tuple[str, ast.AST, ast.AST]]:
    """Everything a function puts into the list called ``name``, in source order, with where."""
    found: List[Tuple[int, str, ast.AST, ast.AST]] = []
    for node in _own_nodes(function):
        if _assigned_name(node) == name:
            found.append((node.lineno, "all", node.value, node))
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            found.append((node.lineno, "all", node.value, node))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
            and node.args
        ):
            if node.func.attr == "append":
                found.append((node.lineno, "one", node.args[0], node))
            elif node.func.attr == "extend":
                found.append((node.lineno, "all", node.args[0], node))
            elif node.func.attr == "insert" and len(node.args) == 2:
                found.append((node.lineno, "one", node.args[1], node))
    return [(kind, value, where) for _line, kind, value, where in sorted(found, key=lambda item: item[0])]


_Option = Tuple[str, List[Dict[str, Any]]]


def _option_pairs(
    module: _Module, function: ast.AST, node: Optional[ast.AST], bound: Optional["_Bound"], seen: set
) -> List[_Option]:
    def one(element: ast.AST) -> str:
        if bound and isinstance(element, ast.Name) and element.id in bound:
            return _option_text(*bound[element.id])
        return _option_text(module, function, element)

    def under(conditions: Optional[List[Dict[str, Any]]], options: List[_Option]) -> List[_Option]:
        if conditions is None:
            return []
        return [(option, conditions + own) for option, own in options]

    def walk(value: Optional[ast.AST]) -> List[_Option]:
        if value is None or (isinstance(value, ast.Constant) and value.value is None):
            return []
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            return [
                option
                for element in value.elts
                for option in (walk(element.value) if isinstance(element, ast.Starred) else [(one(element), [])])
            ]
        if isinstance(value, ast.Dict):
            return [(one(key), []) for key in value.keys if key is not None]
        if isinstance(value, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return [(one(value.elt), [])]
        if isinstance(value, ast.DictComp):
            return [(one(value.key), [])]
        if isinstance(value, ast.BoolOp):
            return [option for part in value.values for option in walk(part)]
        if isinstance(value, ast.IfExp):
            atoms = _test_atoms(value.test)
            return under(_resolve_atoms(module, function, atoms, bound, False), walk(value.body)) + under(
                _resolve_atoms(module, function, atoms, bound, True), walk(value.orelse)
            )
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            return walk(value.left) + walk(value.right)
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in {"list", "sorted", "tuple"}
            and len(value.args) == 1
        ):
            return walk(value.args[0])
        if isinstance(value, ast.Name):
            if bound and value.id in bound:
                bound_module, bound_function, argument = bound[value.id]
                return _option_pairs(bound_module, bound_function, argument, None, seen)
            key = (id(function), value.id)
            if key in seen:
                return []
            seen.add(key)
            sources = _option_sources(function, value.id)
            # A name reused for several lists (one per stage) only counts from where it was last
            # started afresh before this use.
            earlier = [source for source in sources if source[2].lineno <= value.lineno]
            fresh = [
                index
                for index, (_kind, source, where) in enumerate(earlier)
                if isinstance(where, (ast.Assign, ast.AnnAssign))
                and not any(isinstance(part, ast.Name) and part.id == value.id for part in ast.walk(source))
            ]
            if fresh:
                sources = earlier[fresh[-1] :]
            is_parameter, default = module.parameter_default(function, value.id)
            if sources or default is not None:
                return walk(default) + [
                    option
                    for kind, source, where in sources
                    for option in under(
                        _conditions(module, function, where, bound),
                        [(one(source), [])] if kind == "one" else walk(source),
                    )
                ]
            if not is_parameter and value.id in module.constants:
                return walk(module.constants[value.id])
            return [("{" + value.id + "}", [])]
        return [("{" + ast.unparse(value) + "}", [])]

    return walk(node)


def _possible_options(
    module: _Module, function: ast.AST, node: Optional[ast.AST], bound: Optional["_Bound"] = None
) -> Tuple[Optional[List[str]], Dict[str, List[Dict[str, Any]]]]:
    """Every option a prompt might offer, following lists built up in code.

    Returns the fullest set the operator could see, plus the setting conditions on
    the options that are not always there. Parts that cannot be read stay as ``{expression}``.
    """
    if node is None:
        return None, {}
    conditions: Dict[str, List[Dict[str, Any]]] = {}
    seen_options: Dict[str, None] = {}
    for option, own in _option_pairs(module, function, node, bound, set()):
        if option not in seen_options:
            seen_options[option] = None
            if own:
                conditions[option] = own
        elif not own:
            conditions.pop(option, None)
    return list(seen_options), conditions


def _set_options(screen: Dict[str, Any], found: Tuple[Optional[List[str]], Dict[str, List[Dict[str, Any]]]]) -> None:
    screen["options"] = found[0]
    screen.pop("option_conditions", None)
    if found[1]:
        screen["option_conditions"] = found[1]


class _FunctionScan:
    """Screens, stages, transitions and calls found in one function."""

    def __init__(self, loader: _Loader, module: _Module, function: ast.AST) -> None:
        self.loader, self.module, self.function = loader, module, function
        self.name = module.qualnames[id(function)]
        self.stage_variable = _stage_variable(function)
        self.screens: List[Dict[str, Any]] = []
        self.stage_lines: Dict[str, int] = {}
        self.stage_ends: Dict[str, int] = {}
        self.transitions: List[Tuple[Optional[str], str, int, str, Optional[str]]] = []
        self.calls: List[Tuple[Optional[str], _Module, str, ast.Call]] = []
        self.text_nodes: Dict[str, Optional[ast.AST]] = {}
        self.option_nodes: Dict[str, Optional[ast.AST]] = {}
        self.call_nodes: Dict[str, ast.Call] = {}
        # ``while stage != "done":`` names a stage that ends the loop rather than a branch.
        self.terminal_stages = {
            node.test.comparators[0].value
            for node in _own_nodes(function)
            if isinstance(node, ast.While)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.ops[0], ast.NotEq)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == self.stage_variable
            and isinstance(node.test.comparators[0], ast.Constant)
        }
        # What each local holds an answer from: a prompt's reply, or the result of a called flow.
        self.answers: Dict[str, str] = {}
        for node in _own_nodes(function):
            name = _assigned_name(node)
            value = node.value.value if name and isinstance(node.value, ast.Await) else None
            if isinstance(value, ast.Call):
                if _prompt_kind(value):
                    self.answers[name] = "prompt"
                else:
                    target = loader.callee(module, value)
                    if target and loader.interactive(*target):
                        self.answers[name] = "flow"
        # A reply tidied into another variable (``action = reply.strip().lower()``) is still the reply.
        for _ in range(3):
            for node in _own_nodes(function):
                name = _assigned_name(node)
                if name and name not in self.answers and isinstance(node.value, ast.expr):
                    source = self._unwrapped(node.value)
                    if (
                        source is not node.value
                        and isinstance(source, ast.Name)
                        and self.answers.get(source.id) == "prompt"
                    ):
                        self.answers[name] = "prompt"
        for child in ast.iter_child_nodes(function):
            self._visit(child, None, 0)

    @staticmethod
    def _unwrapped(expression: ast.AST) -> ast.AST:
        """An expression with tidying removed: ``str(x)``, ``x.strip().lower()``, ``x or ""``, ``helper(x)``."""
        while True:
            if (
                isinstance(expression, ast.Call)
                and isinstance(expression.func, ast.Name)
                and len(expression.args) == 1
                and not expression.keywords
            ):
                expression = expression.args[0]
            elif (
                isinstance(expression, ast.Call)
                and isinstance(expression.func, ast.Attribute)
                and expression.func.attr in {"lower", "upper", "strip", "casefold"}
                and not expression.args
            ):
                expression = expression.func.value
            elif isinstance(expression, ast.BoolOp) and isinstance(expression.op, ast.Or):
                expression = expression.values[0]
            else:
                return expression

    def _answer(self, expression: ast.AST) -> Optional[Tuple[str, Optional[str]]]:
        """``("prompt", None)`` or ``("flow", key)`` when an expression reads the operator's answer."""
        expression = self._unwrapped(expression)
        if isinstance(expression, ast.Name) and self.answers.get(expression.id) == "prompt":
            return "prompt", None
        key = None
        if isinstance(expression, ast.Subscript):
            holder, key = expression.value, expression.slice
        elif (
            isinstance(expression, ast.Call)
            and isinstance(expression.func, ast.Attribute)
            and expression.func.attr == "get"
            and expression.args
        ):
            holder, key = expression.func.value, expression.args[0]
        if isinstance(key, ast.Constant) and isinstance(holder, ast.Name) and self.answers.get(holder.id) == "flow":
            return "flow", key.value
        return None

    def _trigger(self, node: ast.AST) -> Optional[str]:
        """The button or option that leads to ``node``: "back", "continue" or an option's text."""
        parents = self.module.parents(self.function)
        child = node
        while id(child) in parents:
            parent = parents[id(child)]
            if isinstance(parent, ast.If) and child is not parent.test:
                found = self._test_trigger(parent.test)
                if found:
                    # In the ``else`` of "was it Back?", the answer was anything but Back.
                    return found if any(child is statement for statement in parent.body) else f"not:{found}"
            child = parent
        return None

    def _test_trigger(self, test: ast.AST) -> Optional[str]:
        if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
            return self._test_trigger(test.values[0])
        parts = test.values if isinstance(test, ast.BoolOp) else [test]
        checks = []
        for part in parts:
            if isinstance(part, ast.Compare) and len(part.ops) == 1:
                answer = self._answer(part.left)
                if answer:
                    checks.append((answer, part.ops[0], part.comparators[0]))

        def text(value: ast.AST) -> Optional[str]:
            if isinstance(value, (ast.Tuple, ast.List, ast.Set)) and value.elts:
                value = value.elts[0]
            found = _option_text(self.module, self.function, value)
            return None if found.startswith("{") else found

        for (kind, key), op, value in checks:
            if kind == "prompt" and isinstance(op, (ast.Eq, ast.In)):
                return text(value)
            if key == "option" and isinstance(op, ast.Eq):
                return text(value)
        for (kind, key), op, value in checks:
            if key == "status" and isinstance(value, ast.Constant):
                # Shared flows report "cancel" when the operator backs out.
                if (isinstance(op, ast.Eq) and value.value == "cancel") or (
                    isinstance(op, ast.NotEq) and value.value == "ok"
                ):
                    return "back"
                if isinstance(op, ast.Eq) and value.value == "ok":
                    return "continue"
        return None

    def _visit(self, node: ast.AST, stage: Optional[str], loops: int) -> None:
        if isinstance(node, _SCOPES):
            return
        if isinstance(node, ast.If) and self.stage_variable:
            match = _stage_test(node.test)
            if match and match[0] == self.stage_variable:
                self.stage_lines.setdefault(match[1], node.lineno)
                self.stage_ends[match[1]] = max(self.stage_ends.get(match[1], 0), node.body[-1].end_lineno)
                for child in node.body:
                    self._visit(child, match[1], 0)
                for child in node.orelse:
                    self._visit(child, stage, loops)
                return
        if stage is not None:
            if isinstance(node, ast.Return) or (isinstance(node, ast.Break) and loops == 0):
                self.transitions.append((stage, "<exit>", node.lineno, "exit", self._trigger(node)))
        if self.stage_variable and _assigned_name(node) == self.stage_variable:
            for target in self._stage_targets(node.value):
                self.transitions.append((stage, target, node.lineno, "transition", self._trigger(node)))
        if isinstance(node, ast.Call):
            self._call(node, stage)
        if isinstance(node, _LOOPS):
            for field, value in ast.iter_fields(node):
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        self._visit(child, stage, loops + 1 if field == "body" else loops)
            return
        for child in ast.iter_child_nodes(node):
            self._visit(child, stage, loops)

    def _stage_targets(self, value: ast.AST) -> List[str]:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return [value.value]
        if isinstance(value, ast.IfExp):
            return self._stage_targets(value.body) + self._stage_targets(value.orelse)
        return ["?"]

    def _call(self, call: ast.Call, stage: Optional[str]) -> None:
        kind = _prompt_kind(call)
        if not kind:
            target = self.loader.callee(self.module, call)
            if target and self.loader.interactive(*target):
                self.calls.append((stage, target[0], target[1], call))
            return
        text_node = call.args[0] if call.args else _keyword(call, "prompt")
        screen: Dict[str, Any] = {
            "id": f"{self.name}:{call.lineno}",
            "kind": kind,
            "function": self.name,
            "stage": stage,
            "line": call.lineno,
            "text": _describe_text(self.module, self.function, text_node),
        }
        if kind == "input":
            input_type = _keyword(call, "type")
            if input_type is None:
                screen["input_type"] = "input"
            elif isinstance(input_type, ast.Constant):
                screen["input_type"] = input_type.value
            else:
                screen["input_type"] = "{" + ast.unparse(input_type) + "}"
            self.option_nodes[screen["id"]] = _keyword(call, "options")
            _set_options(screen, _possible_options(self.module, self.function, self.option_nodes[screen["id"]]))
        elif kind == "alert":
            severity = _keyword(call, "severity")
            screen["severity"] = (
                severity.value
                if isinstance(severity, ast.Constant)
                else "error"
                if severity is None
                else "{" + ast.unparse(severity) + "}"
            )
        self.text_nodes[screen["id"]] = text_node
        self.call_nodes[screen["id"]] = call
        conditions = _conditions(self.module, self.function, call)
        if conditions:
            screen["conditions"] = conditions
        self.screens.append(screen)


def _text_parts(text: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A screen's text together with the wordings it may fall back to."""
    return [text] + list(text.get("variants") or ([text["fallback"]] if "fallback" in text else []))


# What a caller passed for a parameter: the argument and the function it was written in.
_Bound = Dict[str, Tuple[_Module, ast.AST, ast.AST]]


def _bind_arguments(callee: ast.AST, call: ast.Call, module: _Module, function: ast.AST, outer: _Bound) -> _Bound:
    def resolve(node: ast.AST) -> Tuple[_Module, ast.AST, ast.AST]:
        if isinstance(node, ast.Name) and node.id in outer:
            return outer[node.id]
        return module, function, node

    bound: _Bound = {}
    parameters = [argument.arg for argument in callee.args.posonlyargs + callee.args.args]
    for parameter, argument in zip(parameters, call.args):
        if not isinstance(argument, ast.Starred):
            bound[parameter] = resolve(argument)
    for keyword in call.keywords:
        if keyword.arg is not None:
            bound[keyword.arg] = resolve(keyword.value)
    if any(keyword.arg is None for keyword in call.keywords):
        # ``**kwargs`` hands on whatever this function was itself given.
        for name, value in outer.items():
            bound.setdefault(name, value)
    return bound


def _called_screens(
    loader: _Loader,
    module: _Module,
    function: ast.AST,
    call: ast.Call,
    target: Tuple[_Module, str],
    outer: Optional[_Bound] = None,
    active: Tuple[Tuple[Path, str], ...] = (),
) -> List[Tuple[Dict[str, Any], _Module]]:
    """The screens shown inside a called function, in order, each with the module its text lives in.

    Text the caller passes in (``prompt="Enter SKU"``) replaces the called function's default.
    """
    target_module, target_name = target
    key = (target_module.path, target_name)
    if key in active or len(active) >= 4:
        return []
    callee = target_module.functions[target_name]
    scan = loader.scan(target_module, target_name)
    bound = _bind_arguments(callee, call, module, function, outer or {})

    found: List[Tuple[int, Dict[str, Any], _Module]] = []
    for screen in scan.screens:
        shown = copy.deepcopy(screen)
        text_node = scan.text_nodes.get(screen["id"])
        text_module = target_module
        if isinstance(text_node, ast.Name) and text_node.id in bound:
            text_module, text_function, argument = bound[text_node.id]
            shown["text"] = _describe_text(text_module, text_function, argument)
        if screen["id"] in scan.option_nodes:
            _set_options(shown, _possible_options(target_module, callee, scan.option_nodes[screen["id"]], bound))
        conditions = _conditions(target_module, callee, scan.call_nodes[screen["id"]], bound)
        if conditions is None:
            continue
        shown.pop("conditions", None)
        if conditions:
            shown["conditions"] = conditions
        shown["origin"] = {"file": target_module.location, "function": target_name}
        found.append((screen["line"], shown, text_module))
    for _stage, inner_module, inner_name, inner_call in scan.calls:
        around = _conditions(target_module, callee, inner_call, bound)
        if around is None:
            continue
        for shown, text_module in _called_screens(
            loader, target_module, callee, inner_call, (inner_module, inner_name), bound, active + (key,)
        ):
            if around:
                shown["conditions"] = around + shown.get("conditions", [])
            found.append((inner_call.lineno, shown, text_module))
    found.sort(key=lambda item: item[0])
    return [(shown, text_module) for _line, shown, text_module in found]


def extract_flow(path: Path, loader: Optional[_Loader] = None) -> Dict[str, Any]:
    """Screens, nodes and edges for one handset source file."""
    loader = loader or _Loader()
    module = loader.module(Path(path))
    if module is None:
        raise ValueError(f"Cannot parse handset source: {path}")

    nodes: Dict[str, Dict[str, Any]] = {}
    edges: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    screens: List[Dict[str, Any]] = []

    def add_edge(source: str, target: str, kind: str, line: int, trigger: Optional[str] = None) -> None:
        edge = edges.setdefault(
            (source, target, kind), {"from": source, "to": target, "kind": kind, "lines": [], "triggers": []}
        )
        if line not in edge["lines"]:
            edge["lines"].append(line)
        if trigger and trigger not in edge["triggers"]:
            edge["triggers"].append(trigger)

    scans = [
        loader.scan(module, name)
        for name, function in sorted(module.functions.items(), key=lambda item: item[1].lineno)
        if loader.interactive(module, name)
    ]
    local_ids = {scan.function.name: scan.name for scan in scans}
    scans_by_id = {scan.name: scan for scan in scans}
    own_screens = sum(len(scan.screens) for scan in scans)
    order: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    callers: Dict[str, List[Tuple[str, bool]]] = defaultdict(list)

    for scan in scans:
        screens.extend(scan.screens)
        nodes[scan.name] = {
            "id": scan.name,
            "kind": "function",
            "label": scan.name,
            "line": scan.function.lineno,
            "end_line": scan.function.end_lineno,
            "stage_variable": scan.stage_variable,
            "screens": [],
        }

        def node_id(stage: Optional[str], scan: _FunctionScan = scan) -> str:
            return scan.name if stage is None else f"{scan.name}/{stage}"

        def stage_node(stage: str, scan: _FunctionScan = scan) -> str:
            identifier = node_id(stage)
            if identifier not in nodes:
                ends = stage == "<exit>" or (stage in scan.terminal_stages and stage not in scan.stage_lines)
                kind = "exit" if ends else "unknown" if stage == "?" else "stage"
                nodes[identifier] = {
                    "id": identifier,
                    "kind": kind,
                    "label": stage.strip("<>"),
                    "function": scan.name,
                    "line": scan.stage_lines.get(stage),
                    "end_line": scan.stage_ends.get(stage),
                    "screens": [],
                }
                if kind == "stage" and stage not in scan.stage_lines:
                    nodes[identifier]["missing_branch"] = True
            return identifier

        for stage in scan.stage_lines:
            stage_node(stage)
        for screen in scan.screens:
            owner = stage_node(screen["stage"]) if screen["stage"] else scan.name
            order[owner].append((screen["line"], screen["id"]))

        first_branch = min(scan.stage_lines.values(), default=0)
        for source, target, line, kind, trigger in scan.transitions:
            if source is None:
                kind = "entry" if line < first_branch else "transition"
            add_edge(node_id(source), stage_node(target), kind, line, trigger)
        for source, target_module, target_name, call in scan.calls:
            line = call.lineno
            if target_module is module:
                target = local_ids.get(target_name, target_name)
            else:
                target = f"{target_module.location}:{target_name}"
                nodes.setdefault(
                    target,
                    {
                        "id": target,
                        "kind": "external",
                        "label": f"{target_module.path.stem}.{target_name}",
                        "file": target_module.location,
                        "line": target_module.functions[target_name].lineno,
                        "end_line": target_module.functions[target_name].end_lineno,
                        "screens": [],
                    },
                )
            if source is not None:
                stage_node(source)
            add_edge(node_id(source), target, "call", line)

            # A stage that calls a shared flow or a helper shows that flow's screens as its own.
            callers[target].append((node_id(source), source is not None))
            if target_module is module and source is None:
                continue
            around = _conditions(module, scan.function, call) or []
            for index, (shown, text_module) in enumerate(
                _called_screens(loader, module, scan.function, call, (target_module, target_name))
            ):
                if around:
                    shown["conditions"] = around + shown.get("conditions", [])
                shown["id"] = f"{node_id(source)}@{line}.{index}"
                shown["stage"] = source
                shown["origin"]["call_line"] = line
                if text_module is not module:
                    # The span of text written in another file is a place in that file.
                    for text in _text_parts(shown["text"]):
                        if "span" in text:
                            text["file"] = text_module.location
                screens.append(shown)
                order[node_id(source)].append((line, shown["id"]))

    for identifier, entries in order.items():
        nodes[identifier]["screens"] = [screen_id for _line, screen_id in sorted(entries, key=lambda entry: entry[0])]
    # A called node is folded away once every caller shows its screens: shared flows always,
    # helpers when only stages (or other folded helpers) call them. A helper with stages of
    # its own keeps its place in the diagram.
    folded = {identifier for identifier in callers if nodes[identifier]["kind"] == "external"}
    while True:
        more = {
            identifier
            for identifier, calls in callers.items()
            if identifier not in folded
            and not scans_by_id[identifier].stage_variable
            and all(from_stage or caller in folded for caller, from_stage in calls)
        }
        if not more:
            break
        folded |= more
    for identifier in folded:
        nodes[identifier]["folded"] = True

    reached = {edge["to"] for edge in edges.values() if edge["kind"] != "call"}
    for node in nodes.values():
        if node["kind"] == "stage" and node["id"] not in reached:
            node["unreachable"] = True

    kinds: Dict[str, int] = defaultdict(int)
    for screen in (screen for screen in screens if "origin" not in screen):
        kinds[screen["text"]["kind"]] += 1
    setting_variables: Dict[str, Dict[str, Any]] = {}
    for scan in scans:
        setting_variables.update(module.setting_variables(scan.function))
    title = next(
        (screen["text"]["text"] for screen in screens if screen["kind"] == "title" and "text" in screen["text"]), None
    )
    return {
        "script_location": module.location,
        "title": title,
        "setting_variables": setting_variables,
        "name": str(_literal_assignment(module.tree, "__name__") or module.path.stem),
        "style": "stages" if any(node["kind"] == "stage" for node in nodes.values()) else "functions",
        "screens": screens,
        "nodes": list(nodes.values()),
        "edges": sorted(edges.values(), key=lambda edge: edge["lines"][0]),
        "summary": {
            "screens": own_screens,
            "editable": sum(1 for screen in screens if "origin" not in screen and "span" in screen["text"]),
            "text_kinds": dict(sorted(kinds.items())),
            "stages": sum(1 for node in nodes.values() if node["kind"] == "stage"),
            "functions": sum(1 for node in nodes.values() if node["kind"] == "function"),
            "shared_flows": sum(1 for node in nodes.values() if node["kind"] == "external"),
        },
    }


_SETTING_PLACEHOLDER = re.compile(r"\{(\w+)(?:\.(lower|upper|title)\(\))?\}")


def apply_settings(flow: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
    """Narrow a flow to what one app shows, given that app's setting values.

    Screens, options and wordings that depend on a setting are kept or dropped, and
    settings used as text are filled in as a ``preview``. Returns a new flow.
    """
    flow = copy.deepcopy(flow)
    used: Dict[str, Any] = {}

    def value_of(key: str, default: Any) -> Any:
        used[key] = settings.get(key, default)
        return used[key]

    def holds(conditions: Optional[List[Dict[str, Any]]]) -> bool:
        return all(
            condition_holds(condition["op"], condition["value"], value_of(condition["setting"], condition["default"]))
            for condition in conditions or []
        )

    def fill(text: str) -> str:
        def replace(match: "re.Match[str]") -> str:
            variable = flow["setting_variables"].get(match.group(1))
            if not variable:
                return match.group(0)
            value = value_of(variable["key"], variable["default"])
            if "blank" in variable and not str(value or "").strip():
                value = variable["blank"]
            value = str(value)
            return getattr(value, match.group(2))() if match.group(2) else value

        return _SETTING_PLACEHOLDER.sub(replace, text)

    kept = []
    for screen in flow["screens"]:
        if not holds(screen.get("conditions")):
            continue
        if isinstance(screen.get("options"), list):
            conditions = screen.get("option_conditions", {})
            screen["options"] = [fill(option) for option in screen["options"] if holds(conditions.get(option))]
        text = screen["text"]
        if "variants" in text:
            text["variants"] = [variant for variant in text["variants"] if holds(variant.get("conditions"))]
            if text.get("complete") and len(text["variants"]) == 1:
                text = screen["text"] = text["variants"][0]
            elif text["variants"]:
                text["fallback"] = text["variants"][0]
            else:
                text.pop("fallback", None)
        for part in _text_parts(text):
            if "text" in part and fill(part["text"]) != part["text"]:
                part["preview"] = fill(part["text"])
        kept.append(screen)

    shown = {screen["id"] for screen in kept}
    flow["screens"] = kept
    for node in flow["nodes"]:
        node["screens"] = [identifier for identifier in node["screens"] if identifier in shown]
    for edge in flow["edges"]:
        edge["triggers"] = [fill(trigger) for trigger in edge.get("triggers", [])]
    if flow.get("title"):
        flow["title"] = fill(flow["title"])
    flow["settings_applied"] = used
    return flow


def discover_flows(processes_dir: Path = PROCESSES_DIR, manifest_path: Path = MANIFEST_PATH) -> List[Dict[str, Any]]:
    """The flow of every process the catalog would install."""
    excludes = [str(pattern) for pattern in _load_manifest(manifest_path).get("exclude", [])]
    loader = _Loader()
    flows = []
    for script_path in sorted(Path(processes_dir).rglob("*.py")):
        script_location = script_path.relative_to(processes_dir).as_posix()
        if _matches_exclude(script_location, excludes):
            continue
        module = loader.module(script_path)
        if module is None or not _has_start_function(module.tree):
            continue
        flows.append(extract_flow(script_path, loader))
    return flows


def resolve_script(script: str) -> Path:
    """A script named relative to the process directory, the handset source, or the cwd."""
    for base in (PROCESSES_DIR, SOURCE_ROOT, Path.cwd()):
        candidate = (base / script).resolve()
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"No handset source file found for '{script}'")


def to_mermaid(flow: Dict[str, Any], *, text_width: int = 42) -> str:
    """A Mermaid flowchart of one extracted flow, for reading without a GUI."""
    screens = {screen["id"]: screen for screen in flow["screens"]}
    names = {node["id"]: f"n{index}" for index, node in enumerate(flow["nodes"])}

    def clean(value: str) -> str:
        value = " ".join(str(value).split())
        value = value if len(value) <= text_width else value[: text_width - 1] + "…"
        return value.replace('"', "#quot;")

    lines = ["flowchart TD"]
    for node in flow["nodes"]:
        label = clean(node["label"])
        prompts = [screens[identifier] for identifier in node["screens"] if screens[identifier]["kind"] == "input"]
        for screen in prompts[:3]:
            text = screen["text"]
            label += "<br/>" + clean(text.get("text") or "{" + text.get("source", "") + "}")
        if len(prompts) > 3:
            label += f"<br/>+{len(prompts) - 3} more"
        open_shape, close_shape = {
            "function": ("([", "])"),
            "external": ("[[", "]]"),
            "exit": ("((", "))"),
            "unknown": ("{{", "}}"),
        }.get(node["kind"], ("[", "]"))
        lines.append(f'    {names[node["id"]]}{open_shape}"{label}"{close_shape}')
    for edge in flow["edges"]:
        arrow = "-.->" if edge["kind"] == "call" else "-->"
        lines.append(f'    {names[edge["from"]]} {arrow} {names[edge["to"]]}')
    return "\n".join(lines)


class TextEditError(ValueError):
    """An edit that cannot be applied safely; the message is for the person editing."""


def _quote(text: str, quote: str) -> str:
    if any(ord(char) < 32 and char not in "\n\r\t" for char in text):
        raise TextEditError("Text contains a control character that cannot be saved.")
    text = text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    if len(quote) == 1:
        return text.replace(quote, "\\" + quote)
    return text.replace('"', '\\"')


def _split_template(text: str, placeholders: List[str]) -> List[Tuple[bool, str]]:
    """``text`` as ``(is_value, content)`` parts, where every value is one of ``placeholders``."""
    remaining = list(placeholders)
    parts: List[Tuple[bool, str]] = []
    position = 0
    while position < len(text):
        match = next(
            (
                name
                for name in sorted(set(remaining), key=len, reverse=True)
                if text.startswith("{" + name + "}", position)
            ),
            None,
        )
        if match is None:
            if parts and not parts[-1][0]:
                parts[-1] = (False, parts[-1][1] + text[position])
            else:
                parts.append((False, text[position]))
            position += 1
        else:
            remaining.remove(match)
            parts.append((True, match))
            position += len(match) + 2
    if remaining:
        missing = ", ".join("{" + name + "}" for name in remaining)
        raise TextEditError(f"Keep every runtime value in the text. Missing: {missing}")
    return parts


def _render_text(kind: str, text: str, placeholders: List[str]) -> str:
    """Python source for the edited string, checked to mean exactly ``text``."""
    if kind == "literal":
        return '"' + _quote(text, '"') + '"'
    parts = _split_template(text, placeholders)
    for quote in ('"', "'", '"""'):
        body = "".join(
            "{" + content + "}" if is_value else _quote(content, quote).replace("{", "{{").replace("}", "}}")
            for is_value, content in parts
        )
        source = f"f{quote}{body}{quote}"
        try:
            node = ast.parse(source, mode="eval").body
        except SyntaxError:
            continue
        if not isinstance(node, ast.JoinedStr):
            continue
        values = [_placeholder(value) for value in node.values if isinstance(value, ast.FormattedValue)]
        literal = "".join(str(value.value) for value in node.values if isinstance(value, ast.Constant))
        if values == [content for is_value, content in parts if is_value] and literal == "".join(
            content for is_value, content in parts if not is_value
        ):
            return source
    raise TextEditError("This text has runtime values that cannot be rewritten safely. Edit the script instead.")


class _MaskText(ast.NodeTransformer):
    """Replaces the string that starts at one position, so two trees can be compared around it."""

    def __init__(self, line: int, col: int) -> None:
        self.line, self.col, self.count = line, col, 0

    def generic_visit(self, node: ast.AST) -> ast.AST:
        if _is_text(node) and (node.lineno, node.col_offset) == (self.line, self.col):
            self.count += 1
            return ast.Constant(value="<edited text>")
        return super().generic_visit(node)


def _masked(source: bytes, line: int, col: int) -> Optional[str]:
    mask = _MaskText(line, col)
    dumped = ast.dump(mask.visit(ast.parse(source)))
    return dumped if mask.count == 1 else None


def _editable_texts(flow: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    for screen in flow["screens"]:
        for text in _text_parts(screen["text"]):
            if "span" in text and "file" not in text:
                yield text


def replace_text(
    path: Path,
    span: Dict[str, int],
    expected_text: str,
    new_text: str,
    before_write: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """Rewrite one screen's text in a script and return the script's new flow.

    Only the string at ``span`` changes. The edit is refused unless the file
    still holds ``expected_text`` there and the rewritten script is otherwise
    the same program. ``before_write`` runs once the edit is known to be safe,
    just before the file is replaced.
    """
    path = Path(path)
    if not new_text.strip():
        raise TextEditError("Text cannot be blank.")
    target = next(
        (
            text
            for text in _editable_texts(extract_flow(path))
            if text["span"] == span and text["text"] == expected_text
        ),
        None,
    )
    if target is None:
        raise TextEditError("The script has changed since this screen was loaded. Reload and try again.")
    if new_text == expected_text:
        return extract_flow(path)

    replacement = _render_text(target["kind"], new_text, target.get("placeholders", []))
    original = path.read_bytes()
    lines = original.split(b"\n")
    start = sum(len(line) + 1 for line in lines[: span["line"] - 1]) + span["col"]
    end = sum(len(line) + 1 for line in lines[: span["end_line"] - 1]) + span["end_col"]
    updated = original[:start] + replacement.encode("utf-8") + original[end:]

    try:
        before, after = _masked(original, span["line"], span["col"]), _masked(updated, span["line"], span["col"])
    except SyntaxError:
        before = after = None
    if before is None or before != after:
        raise TextEditError("This text cannot be rewritten safely. Edit the script instead.")

    if before_write:
        before_write()
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(updated)
        os.chmod(temporary, os.stat(path).st_mode & 0o777)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise

    flow = extract_flow(path)
    if not any(
        text["text"] == new_text and text["span"]["line"] == span["line"] and text["span"]["col"] == span["col"]
        for text in _editable_texts(flow)
    ):
        path.write_bytes(original)
        raise TextEditError("The saved text did not read back as written, so the change was undone.")
    return flow
