"""Exercise shipped production lookup SQL and unbounded record reachability."""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CATALOG = ROOT / 'Web/page_system/catalog/pages/manufacturing'
SOURCES = {source['code']: source for source in json.loads((ROOT / 'deployment/engine_setup/manifest.json').read_text())['lookup_sources']}


def search(db, source, term='', value=None):
    # SQLite runs these read-only predicates in the fast catalog suite. Only
    # PostgreSQL's ILIKE and text-cast spelling need adapting.
    sql = SOURCES[source]['sql_query'].replace(' ILIKE ', ' LIKE ').replace('id::text', 'CAST(id AS text)')
    return db.execute(sql + ' LIMIT 8', dict(value=value, term=term, term_like=f'%{term}%', term_prefix=f'{term}%')).fetchall()


def test_production_sources_search_after_the_old_option_cutoff_and_preserve_eligibility():
    db = sqlite3.connect(':memory:')
    db.execute("ATTACH DATABASE ':memory:' AS wms")
    db.execute('CREATE TABLE wms.boms (id INTEGER, code TEXT, revision INTEGER, product_id TEXT, status TEXT)')
    db.executemany('INSERT INTO wms.boms VALUES (?,?,?,?,?)', [(n, f'BOM-{n:04}', 1, f'PRODUCT-{n}', 'RELEASED') for n in range(1, 1241)])
    db.executemany('INSERT INTO wms.boms VALUES (?,?,?,?,?)', [(1241, 'DRAFT-RECIPE', 2, 'PRODUCT-1240', 'DRAFT'), (1242, 'OLD-RECIPE', 1, 'PRODUCT-1240', 'RETIRED')])
    assert search(db, 'boms_released', 'BOM-1240') == [(1240, 'BOM-1240 / revision 1 / PRODUCT-1240 (RELEASED)')]
    assert [row[0] for row in search(db, 'boms_released', 'PRODUCT-1240')] == [1240]
    assert search(db, 'boms_released', 'DRAFT-RECIPE') == []
    # Existing work orders retain a readable recipe even after that recipe retires.
    assert search(db, 'boms_released', value=1242)[0][1].endswith('(RETIRED)')
    db.execute('CREATE TABLE wms.locations (id TEXT)')
    db.executemany('INSERT INTO wms.locations VALUES (?)', [(f'LOCATION-{n:04}',) for n in range(1, 1241)])
    assert search(db, 'locations', 'LOCATION-1240') == [('LOCATION-1240', 'LOCATION-1240')]
    db.execute('CREATE TABLE wms.owners (id TEXT, name TEXT, active BOOLEAN)')
    db.executemany('INSERT INTO wms.owners VALUES (?,?,?)', [('A', 'Active owner', True), ('I', 'Inactive historical owner', False)])
    # Production previously selected all owners. Keep that eligibility contract;
    # active-only forms continue to use the separate owners_active source.
    assert [row[0] for row in search(db, 'owners', 'owner')] == ['A', 'I']
    db.close()


def test_production_fields_use_searchable_sources_and_keep_existing_action_mappings():
    expected = {'bom_id': 'boms_released', 'owner_id': 'owners', 'location_id': 'locations', 'product_id': 'products'}
    for name in ('work_order_create', 'work_order_edit', 'bom_create', 'bom_line_add'):
        config = json.loads((CATALOG / f'{name}.json').read_text())
        for field in config['form_structure']:
            if field.get('name') not in expected or field.get('type') == 'hidden':
                continue
            assert field['type'] == 'autocomplete'
            assert field['lookup_source'] == expected[field['name']]
            assert field['lookup_source'] in SOURCES
            assert not any(key.startswith('model_select_') for key in field)
