"""Manufacturing screens reuse the existing form/table and request contract."""

import json
from pathlib import Path

from Web.page_system.catalog.core import config_hash
from Web.page_system.config_validator import ConfigValidator

ROOT = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog'


def test_production_pages_validate_and_link_to_registered_pages():
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    registered = {p['name'] for f in manifest['folders'] for p in f.get('pages', [])}
    folder = next(f for f in manifest['folders'] if f['name'] == 'Manufacturing')
    assert len(folder['pages']) == 13

    def links(value):
        if isinstance(value, dict):
            if 'link_page' in value:
                assert value['link_page'] in registered
            if 'navigate' in value:
                assert value['navigate']['page'] in registered
            for child in value.values():
                links(child)
        elif isinstance(value, list):
            for child in value:
                links(child)

    for page in folder['pages']:
        config = json.loads((ROOT / page['config']).read_text())
        assert config_hash(config) == page['hash']
        valid, errors = ConfigValidator.validate_config(config, page_type=page['type'])
        assert valid, errors
        assert set(page['roles']) <= {'shift_manager', 'stock_control', 'superuser'}
        links(config)
        for field in config.get('form_structure', []):
            if field.get('type') == 'button':
                action = field['action']
                assert action['type'] in {'request', 'navigate'}
                assert 'sql' not in action


def test_completion_form_retains_request_identity_and_uses_shared_api():
    config = json.loads((ROOT / 'pages/manufacturing/work_order_complete.json').read_text())
    fields = {field['name']: field for field in config['form_structure']}
    assert fields['request_id']['type'] == 'hidden'
    assert fields['expected_version']['type'] == 'hidden'
    request = fields['complete']['action']['request']
    assert request['url'] == '/api/work-orders/{order_id}/completions'
    assert request['json_mapping']['request_id'] == {'type': 'form_field', 'value': 'request_id'}
    assert 'gen_random_uuid()' in config['load_sql']
