import json
from pathlib import Path

import pytest

from Web.page_system.catalog.core import config_hash, validate_catalog
from Web.page_system.operations import build_initial_page_config, canonicalize_page_type

CATALOG = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog'


def test_warehouse_page_creation_uses_the_existing_table_contract():
    assert canonicalize_page_type('Warehouse 3D') == 'warehouse_3d'
    config = build_initial_page_config('Warehouse 3D', 'My Warehouse')
    assert config['header']['title'] == 'My Warehouse'
    assert config['warehouse_3d']['source_page'] == 'warehouse_3d_locations'


def test_source_and_edit_permissions_cover_every_viewer_role():
    manifest = validate_catalog()
    pages = {p['name']: p for f in manifest['folders'] for p in f['pages']}
    for child in ('warehouse_3d_locations', 'edit_location_geometry'):
        assert set(pages['warehouse_3d']['roles']) <= set(pages[child]['roles'])
    assert pages['warehouse_3d']['visible_on_menu']
    assert not pages['warehouse_3d_locations']['visible_on_menu']


@pytest.mark.parametrize('fault', ['source_type', 'source_roles', 'missing_source'])
def test_invalid_warehouse_source_is_rejected(tmp_path, fault):
    manifest = json.loads((CATALOG / 'manifest.json').read_text())
    folder = next(f for f in manifest['folders'] if f['name'] == 'Locations')
    folder['pages'] = [p for p in folder['pages'] if p['name'] in ('warehouse_3d', 'warehouse_3d_locations', 'edit_location_geometry')]
    manifest['folders'] = [folder]
    source = next(p for p in folder['pages'] if p['name'] == 'warehouse_3d_locations')
    for page in folder['pages']:
        config = json.loads((CATALOG / page['config']).read_text())
        if page is source and fault == 'source_type':
            page['type'] = config['type'] = 'Form'
        if page['name'] == 'warehouse_3d' and fault == 'missing_source':
            config['warehouse_3d']['source_page'] = 'missing'
        page['hash'] = config_hash(config)
        target = tmp_path / page['config']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(config))
    if fault == 'source_roles':
        source['roles'] = ['admin']
    path = tmp_path / 'manifest.json'
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='source_page'):
        validate_catalog(path)
