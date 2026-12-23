from datetime import date
import json
from pathlib import Path

import pytest

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.form_validator import FormValidator
from Web.page_system.rendering.helpers.button_actions import resolve_button_action

CASES = json.loads((Path(__file__).parents[2] / 'fixtures/page_system/form_validation.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['name'])
def test_shared_form_validation_contract(case):
    valid, errors = FormValidator(case['structure'], today=date(2026, 9, 6)).validate(case['values'])
    assert errors == case['errors']
    assert valid == (not errors)


def form(*fields):
    return {'form_layout': {'mode': 'grid'}, 'form_structure': list(fields), 'parameters': {}}


@pytest.mark.parametrize(
    'config,expected',
    [
        ({'form_structure': []}, 'form_layout.mode'),
        (form({'type': 'text', 'name': 'sku', 'required': 'false'}), 'required must be boolean'),
        (form({'type': 'date', 'name': 'due', 'min': 'tomorrow'}), 'valid date boundary'),
        (form({'type': 'number', 'name': 'qty', 'min': 5, 'max': 1}), 'min exceeds max'),
        (form({'type': 'text', 'name': 'sku', 'pattern': '['}), 'regular expression'),
        (form({'type': 'button', 'id': 'save', 'action_sql': 'SELECT 1'}), 'belongs inside action'),
        (form({'type': 'button', 'id': 'save', 'action': {'type': 'python'}}), 'unsupported action.type'),
        (form({'type': 'button', 'id': 'save', 'action': {'type': 'request'}}), 'request must be an object'),
        (
            form(
                {
                    'type': 'button',
                    'id': 'save',
                    'action': {
                        'type': 'sql',
                        'sql': 'SELECT 1',
                        'input': {'id': {'type': 'form_field', 'value': 'missing'}},
                    },
                }
            ),
            'unknown form field',
        ),
        (form({'type': 'text', 'name': 'sku', 'layout': {'md': {'span': 6}}}), 'span exceeds grid'),
        (form({'type': 'text', 'name': 'sku'}, {'type': 'text', 'name': 'sku'}), 'Duplicate field name'),
        (
            form(
                {'type': 'button', 'id': 'save', 'action': {'type': 'sql', 'sql': 'SELECT 1'}},
                {'type': 'button', 'id': 'save', 'action': {'type': 'sql', 'sql': 'SELECT 2'}},
            ),
            'Duplicate button id',
        ),
        (form({'name': 'sku'}), "missing 'type'"),
    ],
)
def test_invalid_publication_is_actionable(config, expected):
    valid, errors = ConfigValidator.validate_config(config)
    assert not valid
    assert any(expected in error for error in errors), errors


def test_old_flat_actions_are_not_adapted_at_runtime():
    assert (
        resolve_button_action(form({'type': 'button', 'id': 'save', 'action_sql': 'SELECT 1'}), 'Form', 'save') is None
    )


def test_request_action_and_navigation_are_supported():
    config = form(
        {
            'type': 'button',
            'id': 'save',
            'action': {'type': 'request', 'request': {'method': 'PATCH', 'url': '/api/outbound-shipments/{id}'}},
        }
    )
    assert ConfigValidator.validate_config(config) == (True, [])
    assert resolve_button_action(config, 'Form', 'save').action['request']['method'] == 'PATCH'


def test_configuration_route_rejects_before_version_write(monkeypatch):
    from flask import Flask
    from Web.page_system.routes.configuration import config as routes
    from types import SimpleNamespace
    from unittest.mock import Mock

    app = Flask(__name__)
    monkeypatch.setattr(routes, 'get_page_by_name', lambda _: SimpleNamespace(id=1, type="Form"))
    monkeypatch.setattr(routes, '_require_admin_for_page_edit', lambda _: None)
    versions = Mock()
    monkeypatch.setattr(routes, 'PageVersions', versions)
    with app.test_request_context(
        '/gui/page/example/save-config', method='POST', json=form({'type': 'date', 'name': 'due', 'min': 'not-a-date'})
    ):
        response, status = routes.gui_save_page_config.__wrapped__('example')
    assert status == 400
    assert response.json['validation_errors']
    versions.query.filter_by.assert_not_called()


def test_publication_checks_the_page_metadata_type():
    valid, errors = ConfigValidator.validate_config({"header": {"title": "Broken"}}, page_type="Form")
    assert not valid
    assert "Form pages require form_structure" in errors
    assert not ConfigValidator.validate_config({})[0]


@pytest.mark.parametrize('mapping', [[], {'FAILED': {'label': '', 'severity': 'danger'}}, {'FAILED': {'label': 'Failed', 'severity': 'purple'}}, {'FAILED': 'red'}])
def test_invalid_status_mapping_cannot_be_published(mapping):
    valid, errors = ConfigValidator.validate_config({'elements': {'table': {'columns': {'status': {'display_type': 'status', 'status_values': mapping}}}}})
    assert not valid
    assert any('status' in error for error in errors)


def test_status_mapping_can_be_published():
    assert ConfigValidator.validate_config({'elements': {'table': {'columns': {'status': {'display_type': 'status', 'status_values': {'FAILED': {'label': 'Failed', 'severity': 'danger'}}}}}}}) == (True, [])
