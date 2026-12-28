"""Declarative page conditions, mirrored by gui/src/lib/pageConditions.ts."""
import math
import re


class _AnyField:
    """The fields of a record: its row may hold more than its page lists, so names are not checked."""

    def __contains__(self, name):
        return isinstance(name, str) and bool(name.strip())


ANY_FIELD = _AnyField()


def _empty(value):
    return value is None or isinstance(value, str) and not value.strip()


def _scalar(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (str, int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    return None


def matches_condition(rule, context, depth=0):
    if not isinstance(rule, dict) or depth > 5:
        return False
    if 'all' in rule:
        return isinstance(rule['all'], list) and bool(rule['all']) and all(matches_condition(r, context, depth + 1) for r in rule['all'])
    if 'any' in rule:
        return isinstance(rule['any'], list) and any(matches_condition(r, context, depth + 1) for r in rule['any'])
    if 'not' in rule:
        return not matches_condition(rule['not'], context, depth + 1)
    actual = (context.get(rule.get('source')) or {}).get(rule.get('field'))
    op, value = rule.get('op'), rule.get('value')
    if op == 'empty':
        return _empty(actual)
    if op == 'not_empty':
        return not _empty(actual)
    if _empty(actual):
        return False
    def equal(other):
        return _scalar(actual) is not None and _scalar(other) is not None and _scalar(actual) == _scalar(other)
    if op == 'eq':
        return equal(value)
    if op == 'ne':
        return not equal(value)
    if op in ('in', 'not_in'):
        return isinstance(value, list) and (any(equal(v) for v in value) if op == 'in' else not any(equal(v) for v in value))
    def number(v):
        if isinstance(v, bool) or not isinstance(v, (int, float, str)) or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', str(v).strip()):
            raise ValueError()
        n = float(v)
        if not math.isfinite(n):
            raise ValueError()
        return n
    try:
        a, b = number(actual), number(value)
        return {'gt': a > b, 'gte': a >= b, 'lt': a < b, 'lte': a <= b}.get(op, False)
    except (ValueError, OverflowError):
        return False


def uses_record(value):
    """True for settings that need a record: a condition on it, or a value from it."""
    if isinstance(value, dict):
        if value.get('type') == 'record_field' or value.get('source') == 'record' and 'op' in value:
            return True
        return any(uses_record(item) for item in value.values())
    return isinstance(value, list) and any(uses_record(item) for item in value)


def behavior_state(config, context):
    # Opened on its own, a section page has no record, so what depends on one is hidden.
    missing_record = context.get('record') is None and uses_record(config)
    return {
        'visible': not missing_record and ('visible_when' not in config or matches_condition(config['visible_when'], context)),
        'required': bool(config.get('required')) or ('required_when' in config and matches_condition(config['required_when'], context)),
        'disabled': bool(config.get('readOnly')) or ('disabled_when' in config and matches_condition(config['disabled_when'], context)),
    }


def validate_behavior(config, sources, path):
    errors = []
    nodes = 0
    def check(rule, depth=0):
        nonlocal nodes
        nodes += 1
        if depth > 5 or nodes > 100:
            errors.append(f'{path}: conditions exceed depth 5 or 100 nodes')
            return
        if not isinstance(rule, dict):
            errors.append(f'{path}: condition must be an object')
            return
        groups = set(rule) & {'all', 'any', 'not'}
        if groups:
            if len(rule) != 1:
                errors.append(f'{path}: use exactly one condition group')
                return
            key = next(iter(groups))
            children = [rule[key]] if key == 'not' else rule[key]
            if not isinstance(children, list) or not children or len(children) > 100:
                errors.append(f'{path}: condition groups need 1–100 rules')
                return
            for child in children:
                check(child, depth + 1)
            return
        if set(rule) - {'source', 'field', 'op', 'value'}:
            errors.append(f'{path}: unknown condition properties')
        source, field, op = rule.get('source'), rule.get('field'), rule.get('op')
        if not isinstance(source, str) or source not in sources or not isinstance(field, str) or field not in sources.get(source, set()):
            errors.append(f'{path}: unknown condition reference {source}.{field}')
        if op not in ('eq', 'ne', 'in', 'not_in', 'gt', 'gte', 'lt', 'lte', 'empty', 'not_empty'):
            errors.append(f'{path}: unknown condition operator')
        elif op in ('empty', 'not_empty'):
            if 'value' in rule:
                errors.append(f'{path}: empty checks do not take a value')
        else:
            value = rule.get('value')
            values = value if op in ('in', 'not_in') else [value]
            if 'value' not in rule or not isinstance(values, list) or not values or len(values) > 100 or any(v is None or not isinstance(v, (str, int, float, bool)) for v in values):
                errors.append(f'{path}: comparisons need scalar values (use empty for missing values)')
            elif op in ('gt', 'gte', 'lt', 'lte') and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                errors.append(f'{path}: numeric comparison requires a finite number')
    for key in ('visible_when', 'required_when', 'disabled_when'):
        if key in config:
            check(config[key])
    if 'disabled_reason' in config and (not isinstance(config['disabled_reason'], str) or not config['disabled_reason'].strip()):
        errors.append(f'{path}: disabled_reason must be non-empty text')
    elif 'disabled_reason' in config:
        from Web.page_system.config_validator import ConfigValidator
        errors.extend(ConfigValidator._validate_message_template(config['disabled_reason'], f'{path}: disabled_reason'))
    return errors
