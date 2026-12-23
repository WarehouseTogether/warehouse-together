"""Shipped forms work with ORM autocomplete disabled."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]


def test_every_shipped_lookup_field_uses_a_seeded_named_source():
    sources = {row['code'] for row in json.loads((ROOT / 'deployment/engine_setup/manifest.json').read_text())['lookup_sources']}
    for path in (ROOT / 'Web/page_system/catalog/pages').rglob('*.json'):
        for field in json.loads(path.read_text()).get('form_structure', []):
            if field.get('type') not in {'autocomplete', 'model_select'}:
                continue
            assert field.get('lookup_source') in sources, (path.name, field.get('name'))
            assert 'model_name' not in field, (path.name, field.get('name'))


def test_new_sources_preserve_existing_field_values_and_do_not_hide_historical_records():
    sources = {row['code']: row for row in json.loads((ROOT / 'deployment/engine_setup/manifest.json').read_text())['lookup_sources']}
    for code in ('journeys', 'inspection_profiles', 'inspection_types'):
        sql = sources[code]['sql_query']
        assert 'SELECT id AS value' in sql
        assert ':value IS NOT NULL' in sql
        assert 'active' not in sql.lower()
