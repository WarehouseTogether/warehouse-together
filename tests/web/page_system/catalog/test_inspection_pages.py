import json
from pathlib import Path
from Web.page_system.catalog.core import config_hash, SUPPORTED_CATALOG_PAGE_TYPES
from Web.page_system.operations import build_initial_page_config


def test_qc_pages_are_registered_and_use_existing_table_links():
    root = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog'
    manifest = json.loads((root / 'manifest.json').read_text())
    folder = next(f for f in manifest['folders'] if f['name'] == 'QC')
    names = {p['name'] for p in folder['pages']}
    assert names == {'qc_queue', 'qc_in_progress', 'qc_history', 'inspect_stock'}
    for page in folder['pages']:
        config = json.loads((root / page['config']).read_text())
        assert config_hash(config) == page['hash']
        assert page['type'].lower() in SUPPORTED_CATALOG_PAGE_TYPES
        assert set(page['roles']) == {'shift_manager', 'stock_control', 'superuser'}
        if page['type'] == 'Table':
            assert config['elements']['table']['buttons']['inspect']['link']['link_page'] == 'inspect_stock'
        else:
            assert not page['visible_on_menu']
    assert build_initial_page_config('inspection', 'Inspect')['inspection']['default_type'] == 'QC'


def test_inspection_setup_uses_standard_pages_and_resolvable_links():
    from Web.page_system.config_validator import ConfigValidator

    root = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog'
    manifest = json.loads((root / 'manifest.json').read_text())
    folder = next(f for f in manifest['folders'] if f['name'] == 'Inspections')
    assert folder['parent'] == 'Configuration'
    names = {p['name'] for p in folder['pages']}
    assert {'inspection_configuration', 'inspection_steps', 'inspection_types', 'inspection_assignments'} <= names

    def check_links(value):
        if isinstance(value, dict):
            if 'link_page' in value:
                assert value['link_page'] in names
            if 'navigate' in value:
                assert value['navigate']['page'] in names
            for child in value.values():
                check_links(child)
        elif isinstance(value, list):
            for child in value:
                check_links(child)

    for page in folder['pages']:
        config = json.loads((root / page['config']).read_text())
        assert page['type'] in ('Table', 'Form')
        assert page['roles'] == ['superuser']
        assert config_hash(config) == page['hash']
        valid, errors = ConfigValidator.validate_config(config, page_type=page['type'])
        assert valid, errors
        check_links(config)
