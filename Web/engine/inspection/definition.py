"""Pure validation/evaluation shared by preview and persisted execution."""

from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re


def code(value, label='Code'):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', value):
        raise ValueError(f'{label} must contain 1–100 letters, numbers, underscores or hyphens')
    return value


def answer_value(config, value):
    kind = config['answer_type']
    if value is None or value == '':
        if config.get('required', True):
            raise ValueError('An answer is required')
        return None
    if kind == 'boolean':
        if not isinstance(value, bool):
            raise ValueError('Choose Yes or No')
    elif kind == 'number':
        if isinstance(value, bool):
            raise ValueError('Enter a number')
        try:
            number = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError('Enter a number') from exc
        if not number.is_finite():
            raise ValueError('Enter a finite number')
        for key, invalid in [('min', lambda n, v: n < v), ('max', lambda n, v: n > v)]:
            if config.get(key) is not None and invalid(number, Decimal(str(config[key]))):
                raise ValueError(f"Answer must respect {key} {config[key]}")
        return str(number)
    elif kind == 'choice':
        if value not in config['options']:
            raise ValueError('Select one of the configured options')
    elif not isinstance(value, str) or len(value) > 10000:
        raise ValueError('Enter text of at most 10,000 characters')
    return value


def validate_condition(condition, previous, depth=0):
    if condition is None:
        return
    if not isinstance(condition, dict) or depth > 5:
        raise ValueError('Invalid step condition')
    if 'all' in condition or 'any' in condition:
        key = 'all' if 'all' in condition else 'any'
        children = condition[key]
        if set(condition) != {key} or not isinstance(children, list) or not 1 <= len(children) <= 20:
            raise ValueError('Condition groups require 1–20 comparisons')
        for child in children:
            validate_condition(child, previous, depth + 1)
        return
    if set(condition) != {'step', 'op', 'value'} or condition['step'] not in previous:
        raise ValueError('Conditions must reference an earlier question')
    cfg = previous[condition['step']]
    op = condition['op']
    if op not in ('eq', 'ne', 'gt', 'gte', 'lt', 'lte'):
        raise ValueError('Unsupported comparison')
    if op not in ('eq', 'ne') and cfg['answer_type'] != 'number':
        raise ValueError('Ordered comparisons require a numeric question')
    answer_value({**cfg, 'required': True, 'min': None, 'max': None}, condition['value'])


def matches(condition, answers, configs):
    if condition is None:
        return True
    if 'all' in condition:
        return all(matches(c, answers, configs) for c in condition['all'])
    if 'any' in condition:
        return any(matches(c, answers, configs) for c in condition['any'])
    key = condition['step']
    # A skipped or unanswered question never implicitly satisfies a negative test.
    if key not in answers or answers[key] is None:
        return False
    left, right = answers[key], condition['value']
    if configs[key]['answer_type'] == 'number':
        left, right = Decimal(str(left)), Decimal(str(right))
    op = condition['op']
    if op == 'eq':
        return left == right
    if op == 'ne':
        return left != right
    if op == 'gt':
        return left > right
    if op == 'gte':
        return left >= right
    if op == 'lt':
        return left < right
    return left <= right


def validate_profile(payload):
    if not isinstance(payload, dict):
        raise ValueError('A profile object is required')
    profile = deepcopy(payload)
    code(profile.get('id'), 'Profile code')
    if not isinstance(profile.get('name'), str) or not 1 <= len(profile['name'].strip()) <= 255:
        raise ValueError('Profile name is required (maximum 255 characters)')
    if not isinstance(profile.get('active', True), bool):
        raise ValueError('Active must be true or false')
    steps = profile.get('steps')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError('A profile needs 1–100 steps')
    codes, previous, outcomes = set(), {}, 0
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError('Invalid step')
        step_code = code(step.get('step_code'), 'Step code')
        if step_code in codes:
            raise ValueError(f'Duplicate step code: {step_code}')
        codes.add(step_code)
        step['sequence'] = (index + 1) * 10
        if not isinstance(step.get('label'), str) or not step['label'].strip():
            raise ValueError(f'{step_code}: a label is required')
        cfg = step.get('configuration', {})
        if not isinstance(cfg, dict):
            raise ValueError('Step configuration must be an object')
        step['configuration'] = cfg
        validate_condition(step.get('run_when'), previous)
        kind = step.get('step_type')
        if kind == 'QUESTION':
            if cfg.get('answer_type') not in ('boolean', 'choice', 'number', 'text'):
                raise ValueError(f'{step_code}: select an answer type')
            if not isinstance(cfg.get('required', True), bool):
                raise ValueError('Required must be true or false')
            if cfg['answer_type'] == 'choice':
                options = cfg.get('options')
                if (
                    not isinstance(options, list)
                    or not options
                    or any(not isinstance(x, str) or not x.strip() for x in options)
                    or len(set(options)) != len(options)
                ):
                    raise ValueError('Choice options must be distinct nonempty text values')
            for bound in ('min', 'max'):
                if cfg.get(bound) is not None:
                    answer_value({'answer_type': 'number'}, cfg[bound])
            if (
                cfg.get('min') is not None
                and cfg.get('max') is not None
                and Decimal(str(cfg['min'])) > Decimal(str(cfg['max']))
            ):
                raise ValueError('Minimum cannot exceed maximum')
            previous[step_code] = cfg
        elif kind == 'ACTION':
            if cfg.get('action') == 'SET_OUTCOME':
                code(cfg.get('outcome'), 'Outcome')
                outcomes += 1
            elif cfg.get('action') == 'MOVE_STOCK':
                if not isinstance(cfg.get('location_id'), str) or not cfg['location_id'].strip():
                    raise ValueError('A destination location is required')
            elif cfg.get('action') == 'SET_CONDITION':
                if not isinstance(cfg.get('condition_code'), str) or not re.fullmatch(r'[A-Z0-9_]{1,30}', cfg['condition_code']):
                    raise ValueError('SET_CONDITION requires a valid condition_code')
                if not isinstance(cfg.get('reason_code'), str) or not cfg['reason_code'].strip():
                    raise ValueError('SET_CONDITION requires a reason_code')
            else:
                raise ValueError('Supported actions are SET_OUTCOME, MOVE_STOCK and SET_CONDITION')
        elif kind != 'INFORMATION':
            raise ValueError('Unsupported step type')
    if not outcomes:
        raise ValueError('At least one SET_OUTCOME step is required')
    unconditional_outcomes = [
        step for step in steps
        if step['step_type'] == 'ACTION'
        and step['configuration']['action'] == 'SET_OUTCOME'
        and step.get('run_when') is None
    ]
    if len(unconditional_outcomes) > 1:
        raise ValueError('More than one unconditional outcome applies; add mutually exclusive conditions')
    return profile


def evaluate(steps, results):
    answers, configs, outcome, current, skipped = {}, {}, None, None, []
    for step in steps:
        key, cfg = step['step_code'], step['configuration']
        if step['step_type'] == 'QUESTION':
            configs[key] = cfg
        saved = results.get(key)
        if not matches(step.get('run_when'), answers, configs):
            skipped.append(key)
            continue
        if saved is None:
            current = step
            break
        if step['step_type'] == 'QUESTION':
            answers[key] = saved.get('answer')
        if step['step_type'] == 'ACTION' and cfg['action'] == 'SET_OUTCOME':
            if outcome is not None:
                raise ValueError('More than one outcome applies; correct the profile and restart the inspection')
            outcome = cfg['outcome']
    return {
        'current_step': current,
        'outcome': outcome,
        'skipped': skipped,
        'complete': current is None and outcome is not None,
    }
