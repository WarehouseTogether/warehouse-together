"""Regression coverage for zero-valued maintenance fields and UOM loading."""
import json
import logging
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor
from Web.page_system.rendering.helpers.form_data_loader import DataLoader
from Web.page_system.rendering.helpers.form_validator import FormValidator

PAGES = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages'


def config(path):
    return json.loads((PAGES / path).read_text())


@pytest.mark.parametrize('value', [0, 0.0, '0', Decimal('0'), '0.1', 0.1])
def test_loaded_numeric_values_survive_action_parameter_cast(value):
    executor = ActionExecutor({}, [{'name': 'num_min', 'type': 'number'}], logging.getLogger(__name__))
    params = executor.build_sql_params({}, {'num_min': value})
    assert params['num_min'] == Decimal(str(value))
    assert isinstance(params['num_min'], Decimal)


@pytest.mark.parametrize('value', ['', None])
def test_empty_numeric_values_remain_null(value):
    executor = ActionExecutor({}, [{'name': 'num_min', 'type': 'number'}], logging.getLogger(__name__))
    assert executor.build_sql_params({}, {'num_min': value})['num_min'] is None


def test_edit_uom_loads_selected_record_including_inactive_flag():
    page = config('items/edit_uom.json')
    result = MagicMock()
    result.fetchone.return_value = ('EA', 'Each', False)
    result.keys.return_value = ['code', 'name', 'active']
    with patch('Web.page_system.rendering.helpers.form_data_loader.db') as database:
        database.session.execute.return_value = result
        values, _ = DataLoader(page['load_sql'], page['form_structure'], logging.getLogger(__name__)).load({'code': 'EA'})
    assert values == {'code': 'EA', 'name': 'Each', 'active': False}


@pytest.mark.parametrize('value', [-2, 0, '0', '0.0000001', 'NaN', 'Infinity'])
def test_product_uom_rejects_nonpositive_or_unrepresentable_factor(value):
    page = config('items/add_item_uom.json')
    valid, errors = FormValidator(page['form_structure']).validate(
        {'product_id': 'SKU', 'uom_code': 'CASE', 'conversion_factor': value}
    )
    assert not valid
    assert 'conversion_factor' in errors


@pytest.mark.parametrize('value', ['0.000001', '0.5', 1, 12])
def test_product_uom_accepts_positive_factor(value):
    page = config('items/add_item_uom.json')
    valid, errors = FormValidator(page['form_structure']).validate(
        {'product_id': 'SKU', 'uom_code': 'CASE', 'conversion_factor': value}
    )
    assert valid, errors
