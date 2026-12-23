import json
from pathlib import Path
import pytest
from Web.page_system.conditions import matches_condition, validate_behavior
from Web.page_system.rendering.helpers.form_validator import FormValidator

CASES = json.loads((Path(__file__).parents[2] / 'fixtures/page_conditions.json').read_text())
@pytest.mark.parametrize('case', CASES, ids=lambda c: c['name'])
def test_shared_contract(case):
    assert matches_condition(case['rule'], case['context']) == case['result']

@pytest.mark.parametrize('rule', [
    {'all': []}, {'source': 'form', 'field': 'typo', 'op': 'eq', 'value': 1},
    {'source': 'form', 'field': 'x', 'op': 'script', 'value': 'anything'},
    {'source': 'form', 'field': 'x', 'op': 'gt', 'value': True},
    {'source': 'form', 'field': 'x', 'op': 'empty', 'value': ''},
    {'all': [], 'any': []},
])
def test_invalid_config_rejected(rule):
    assert validate_behavior({'visible_when': rule}, {'form': {'x'}}, 'Field x')

def test_hidden_fields_skip_validation_and_conditional_required_is_enforced():
    rule = {'source': 'form', 'field': 'locked', 'op': 'eq', 'value': True}
    fields = [{'type': 'text', 'name': 'reason', 'label': 'Reason', 'visible_when': rule, 'required_when': rule}]
    assert FormValidator(fields).validate({'locked': False}) == (True, {})
    assert FormValidator(fields).validate({'locked': True}) == (False, {'reason': 'Reason is required.'})
    assert FormValidator(fields).validate({'locked': True, 'reason': 'Damage'}) == (True, {})

def test_condition_depth_is_bounded():
    rule = {'source': 'form', 'field': 'x', 'op': 'empty'}
    for _ in range(7): rule = {'not': rule}
    assert validate_behavior({'visible_when': rule}, {'form': {'x'}}, 'Field x')

@pytest.mark.parametrize('behavior', ['disabled_when', 'visible_when'])
def test_server_rejects_unavailable_action_before_execution(monkeypatch, behavior):
    from flask import Flask
    from Web.page_system.routes.forms import routes
    from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor
    button = {'type': 'button', 'id': 'save', 'action': {'type': 'sql', 'sql': 'SELECT 1'},
              behavior: {'source': 'form', 'field': 'ready', 'op': 'eq', 'value': behavior == 'disabled_when'},
              'disabled_reason': 'Choose a direction first.'}
    cfg = {'form_structure': [button]}
    monkeypatch.setattr(routes, '_load_page_action_context', lambda _: ({'page_name': 'test', 'cfg': cfg, 'page_type': 'Form', 'form_structure': [button]}, None, None))
    def unexpected(*args, **kwargs):
        pytest.fail('Unavailable action reached the executor')
    monkeypatch.setattr(ActionExecutor, 'execute', unexpected)
    with Flask(__name__).test_request_context(json={'form_data': {'ready': True}}):
        response, code = routes._execute_page_button_action('test', 'save')
        assert code == 400
        assert response.get_json()['error'] == 'Choose a direction first.'
