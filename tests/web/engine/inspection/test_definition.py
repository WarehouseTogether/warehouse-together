import pytest
from Web.engine.inspection.definition import validate_profile, evaluate, answer_value


def profile():
    return {
        'id': 'RETURN',
        'name': 'Returns',
        'steps': [
            {
                'step_code': 'damage',
                'step_type': 'QUESTION',
                'label': 'Damaged?',
                'configuration': {'answer_type': 'boolean'},
            },
            {
                'step_code': 'bad',
                'step_type': 'ACTION',
                'label': 'Quarantine',
                'configuration': {'action': 'SET_OUTCOME', 'outcome': 'QUARANTINE'},
                'run_when': {'step': 'damage', 'op': 'eq', 'value': True},
            },
            {
                'step_code': 'good',
                'step_type': 'ACTION',
                'label': 'Accept',
                'configuration': {'action': 'SET_OUTCOME', 'outcome': 'ACCEPT'},
                'run_when': {'step': 'damage', 'op': 'eq', 'value': False},
            },
        ],
    }


@pytest.mark.parametrize(
    'damaged,outcome,key,skipped', [(True, 'QUARANTINE', 'bad', 'good'), (False, 'ACCEPT', 'good', 'bad')]
)
def test_branch_progress(damaged, outcome, key, skipped):
    steps = validate_profile(profile())['steps']
    assert evaluate(steps, {})['current_step']['step_code'] == 'damage'
    results = {'damage': {'answer': damaged}}
    assert evaluate(steps, results)['current_step']['step_code'] == key
    results[key] = {}
    progress = evaluate(steps, results)
    assert progress['complete'] and progress['outcome'] == outcome
    assert skipped in progress['skipped']


def test_forward_reference_and_unknown_action_rejected():
    p = profile()
    p['steps'][0]['run_when'] = {'step': 'future', 'op': 'eq', 'value': True}
    with pytest.raises(ValueError, match='earlier'):
        validate_profile(p)
    p = profile()
    p['steps'][1]['configuration']['action'] = 'SET_CONDITION'
    with pytest.raises(ValueError, match='condition_code'):
        validate_profile(p)


@pytest.mark.parametrize('value', ['NaN', 'Infinity', True, 'x'])
def test_invalid_measurements(value):
    with pytest.raises(ValueError):
        answer_value({'answer_type': 'number'}, value)


def test_zero_false_optional_and_precision():
    assert answer_value({'answer_type': 'boolean'}, False) is False
    assert answer_value({'answer_type': 'number'}, 0) == '0'
    assert answer_value({'answer_type': 'number'}, '0.12345678901234567890') == '0.12345678901234567890'
    assert answer_value({'answer_type': 'text', 'required': False}, '') is None


def test_skipped_question_never_matches_not_equal():
    p = profile()
    p['steps'][2]['run_when']['op'] = 'ne'
    steps = validate_profile(p)['steps']
    assert not evaluate(steps, {'damage': {'answer': None}})['complete']


def test_conflicting_outcomes_rejected():
    p = profile()
    for step in p['steps'][1:]:
        step.pop('run_when')
    with pytest.raises(ValueError, match='More than one'):
        evaluate(validate_profile(p)['steps'], {'damage': {'answer': True}, 'bad': {}, 'good': {}})


def test_validation_rejects_conflicting_unconditional_outcomes_before_start():
    p = profile()
    p['active'] = True
    for step in p['steps'][1:]:
        step.pop('run_when')
    with pytest.raises(ValueError, match='unconditional outcome'):
        validate_profile(p)


def test_single_unconditional_outcome_remains_valid():
    p = profile()
    p['steps'] = [p['steps'][1]]
    p['steps'][0].pop('run_when')
    assert validate_profile(p)['steps'][0]['configuration']['outcome'] == 'QUARANTINE'


def test_receipt_hold_is_blocked_and_preserves_damage(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from Web.engine.inspection import service
    from Web.database import db
    session = Mock()
    monkeypatch.setattr(db, "session", session)
    hold = SimpleNamespace(active=True, allocatable=False)
    session.get.return_value = hold
    stock = SimpleNamespace(condition_code="GOOD")
    service._hold_receipt(stock)
    assert stock.condition_code == service.RECEIPT_HOLD
    stock.condition_code = "DAMAGED"
    session.query.return_value.filter_by.return_value.populate_existing.return_value.first.return_value = hold
    service._hold_receipt(stock)
    assert stock.condition_code == "DAMAGED"
    stock.condition_code = "GOOD"
    hold.allocatable = True
    with pytest.raises(ValueError, match="non-allocatable"):
        service._hold_receipt(stock)
