"""Receipt-scoped drilldowns and related master-data navigation regressions.

The inventory query runs in a private in-memory database, never the local WMS.
"""
import json
import sqlite3
from pathlib import Path

import pytest

PAGES = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog/pages'


def config(folder, name):
    return json.loads((PAGES / folder / (name + '.json')).read_text())


@pytest.fixture
def inventory_query():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    connection.executescript('''
        CREATE TABLE inventory(id integer, product_id text, location_id text,
                               container_id text, receipt_id text, quantity integer,
                               condition_code text NOT NULL DEFAULT 'GOOD', serial_number text);
        CREATE TABLE products(id text, description text);
        CREATE TABLE allocations(inventory_id integer, status text, quantity integer, allocation_type text);
        INSERT INTO products VALUES ('SKU','Existing product');
        INSERT INTO inventory(id,product_id,location_id,container_id,receipt_id,quantity) VALUES
            (1,'SKU','BIN',NULL,'split',8),
            (2,'SKU','PACK','TOTE-A','split',1),
            (3,'SKU','SHIP','TOTE-B','split',1),
            (4,'SKU','BIN',NULL,'other',4),
            (5,'SKU','BIN',NULL,'loose',3),
            (6,'SKU','PACK','TOTE-C','single',2);
        INSERT INTO allocations(inventory_id,status,quantity) VALUES (1,'ALLOCATED',2),(1,'ALLOCATED',1),(1,'CANCELLED',6);
        INSERT INTO inventory(id,product_id,location_id,container_id,receipt_id,quantity,condition_code) VALUES
            (7,'SKU','BIN',NULL,'condition-split',3,'GOOD'),
            (8,'SKU','BIN',NULL,'condition-split',2,'DAMAGED');
        INSERT INTO allocations(inventory_id,status,quantity) VALUES (7,'ALLOCATED',2),(8,'ALLOCATED',1);
        INSERT INTO inventory(id,product_id,location_id,container_id,receipt_id,quantity,serial_number) VALUES
            (9,'SKU','DESPATCH','CARTON-1','serials',1,'SN-1'),
            (10,'SKU','DESPATCH','CARTON-1','serials',1,'SN-2');
    ''')
    c = config('inventory', 'inventory_by_location')
    defaults = {k: v.get('default') for k, v in c['parameters'].items()}

    def query(**parameters):
        return connection.execute(c['elements']['table']['sql'], {**defaults, **parameters}).fetchall()

    yield query
    connection.close()


def test_receipt_drilldown_keeps_split_loose_stock_and_counts_allocations_once(inventory_query):
    rows = inventory_query(receipt_id='split')
    assert len(rows) == 3
    assert sum(r['total_quantity'] for r in rows) == 10
    assert {r['container'] for r in rows} == {None, 'TOTE-A', 'TOTE-B'}
    assert sum(r['allocated_quantity'] for r in rows) == 3
    assert {r['condition_code'] for r in rows} == {'GOOD'}


def test_serial_lines_group_with_their_stock_and_show_a_serial_count(inventory_query):
    # One row per product, location and container, however many serial lines:
    # a FULL product with thousands of units stays a few rows.
    rows = inventory_query(receipt_id='serials')
    assert [(r['container'], r['total_quantity'], r['serial_count']) for r in rows] == [('CARTON-1', 2, 2)]
    assert all(r['serial_count'] == 0 for r in inventory_query(receipt_id='split'))


@pytest.mark.parametrize('page,parameters', [
    ('inventory_by_location', {'product_id': 'product_id', 'location_id': 'location_id', 'container': 'container'}),
    ('inventory_by_product', {'product_id': 'product_id'}),
])
def test_serial_count_links_to_the_serial_drilldown(page, parameters):
    link = config('inventory', page)['elements']['table']['columns']['serial_count']['link']
    assert link['link_page'] == 'inventory_serials'
    target = config('inventory', 'inventory_serials')['parameters']
    assert link['parameters'] == {k: {'mapping-type': 'column', 'value': v} for k, v in parameters.items()}
    assert set(link['parameters']) <= set(target)


def test_serial_drilldown_lists_serial_lines_of_one_product_and_place():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    connection.executescript('''
        CREATE TABLE inventory(id integer, product_id text, location_id text, container_id text, receipt_id text,
                               quantity integer, condition_code text, serial_number text, expiry_date text,
                               last_moved text);
        CREATE TABLE products(id text, description text);
        CREATE TABLE allocations(inventory_id integer, status text, quantity integer, allocation_type text);
        INSERT INTO products VALUES ('SKU','Serialised'),('OTHER','Other');
        INSERT INTO inventory(id,product_id,location_id,container_id,quantity,serial_number) VALUES
            (1,'SKU','BIN',NULL,1,'sn-b'),(2,'SKU','BIN',NULL,1,'SN-A'),(3,'SKU','BIN','TOTE',1,'SN-C'),
            (4,'SKU','PACK','CTN',1,'SN-D'),(5,'SKU','BIN',NULL,7,NULL),(6,'OTHER','BIN',NULL,1,'SN-E'),
            (7,'SKU',NULL,NULL,0,'SN-RETIRED');
        INSERT INTO allocations(inventory_id,status,quantity) VALUES (2,'ALLOCATED',1),(1,'CANCELLED',1);
    ''')
    page = config('inventory', 'inventory_serials')
    defaults = {k: v.get('default') for k, v in page['parameters'].items()}

    def query(**parameters):
        return connection.execute(page['elements']['table']['sql'], {**defaults, **parameters}).fetchall()

    rows = query(product_id='SKU')
    assert [r['serial_number'] for r in rows] == ['SN-A', 'sn-b', 'SN-C', 'SN-D']
    assert {r['serial_number']: r['allocated_quantity'] for r in rows}['SN-A'] == 1
    # From a grid row: loose stock (no container) and a container in one location.
    assert [r['serial_number'] for r in query(product_id='SKU', location_id='BIN', container=None)] == ['SN-A', 'sn-b']
    assert [r['serial_number'] for r in query(product_id='SKU', location_id='BIN', container='TOTE')] == ['SN-C']
    assert [r['serial_number'] for r in query(product_id='SKU', serial_number='sn-d')] == ['SN-D']
    assert query() == []
    connection.close()


def test_receipt_drilldown_keeps_conditions_separate_in_the_same_location(inventory_query):
    rows = inventory_query(receipt_id='condition-split')
    assert len(rows) == 2
    assert {
        row['condition_code']: (row['total_quantity'], row['allocated_quantity'])
        for row in rows
    } == {'GOOD': (3, 2), 'DAMAGED': (2, 1)}
    assert {row['location_id'] for row in rows} == {'BIN'}
    assert {row['container'] for row in rows} == {None}


@pytest.mark.parametrize('receipt_id', ['unknown', 'consumed', '%', 'spl%', 'spli_'])
def test_unknown_or_wildcard_receipt_never_expands_to_all_inventory(inventory_query, receipt_id):
    assert inventory_query(receipt_id=receipt_id) == []


@pytest.mark.parametrize('receipt_id,quantity,container', [('loose',3,None), ('single',2,'TOTE-C')])
def test_receipts_with_single_stock_layer(inventory_query, receipt_id, quantity, container):
    rows = inventory_query(receipt_id=receipt_id)
    assert len(rows) == 1
    assert (rows[0]['total_quantity'], rows[0]['container']) == (quantity, container)


def test_omitted_receipt_preserves_legacy_inventory_filters(inventory_query):
    assert sum(r['total_quantity'] for r in inventory_query()) == 26
    assert sum(r['total_quantity'] for r in inventory_query(Location_ID='BIN')) == 20
    assert sum(r['total_quantity'] for r in inventory_query(container='TOTE-A')) == 1
    assert inventory_query(Item_ID='unknown') == []
    assert inventory_query(receipt_id='split', container='TOTE-C') == []


@pytest.mark.parametrize('column', ['containers','receipt_id'])
def test_receipt_links_use_identifier_not_aggregated_container_text(column):
    page = config('receiving','inventory_receipt_lines')
    link = page['elements']['table']['columns'][column]['link']
    assert link['link_page'] == 'inventory_by_location'
    assert link['parameters'] == {'receipt_id': {'mapping-type':'column','value':'receipt_id'}}


@pytest.mark.parametrize('page,column,target,param,source', [
    ('replenishment_rules','product_id','view_item_details','item_id','product_id'),
    ('below_min_max','location_id','locations','location_id','location_id'),
])
def test_replenishment_links_resolve_to_correct_existing_master_page(page, column, target, param, source):
    link = config('replenishment',page)['elements']['table']['columns'][column]['link']
    assert link['link_page'] == target
    target_config = config('items' if target == 'view_item_details' else 'locations', target)
    assert param in target_config['parameters']
    assert link['parameters'][param] == {'mapping-type':'column','value':source}


def test_item_summary_counts_stock_once_across_active_and_historic_allocations():
    """Exercise the actual stock aggregate extracted from the PostgreSQL form query."""
    connection = sqlite3.connect(':memory:')
    connection.executescript('''
        CREATE TABLE inventory(id integer, product_id text, location_id text, quantity integer);
        CREATE TABLE locations(id text, location_type_id text);
        CREATE TABLE location_types(id text, pick_from boolean);
        CREATE TABLE allocations(inventory_id integer, status text, quantity integer, allocation_type text);
        INSERT INTO location_types VALUES ('FACE',1),('RESERVE',0);
        INSERT INTO locations VALUES ('PICK','FACE'),('BULK','RESERVE');
        INSERT INTO inventory VALUES (1,'SKU','PICK',96),(2,'SKU','PICK',4),(3,'SKU','BULK',10),(4,'OTHER','PICK',999);
        INSERT INTO allocations(inventory_id,status,quantity) VALUES
            (1,'ALLOCATED',8),(1,'ALLOCATED',6),(1,'CANCELLED',20),(1,'COMPLETE',3),
            (2,'ALLOCATED',1),(2,'CANCELLED',2),(4,'ALLOCATED',100);
        INSERT INTO allocations VALUES (2,'ALLOCATED',2,'SHORT_HOLD');
    ''')
    sql = config('items','view_item_details')['load_sql'].split('LEFT JOIN LATERAL (',1)[1].split(') stock ON true',1)[0]
    sql = sql.replace('i.product_id = p.id','i.product_id = :item_id')
    try:
        # 110 physical, one distinct pickface, 15 active allocations and 2 held => 93 available, 2 held.
        assert connection.execute(sql, {'item_id':'SKU'}).fetchone() == (110,1,93,2)
        assert connection.execute(sql, {'item_id':'UNKNOWN'}).fetchone() == (0,0,0,0)
    finally:
        connection.close()


SERIAL_CAPTURE_OPTIONS = [
    ('NONE', "Don't record"),
    ('IN', 'Capture on receipt'),
    ('OUT', 'Capture on packing'),
    ('IN_OUT', 'Capture on receipt and packing'),
    ('FULL', 'Track every unit in stock'),
]


def _field(page, name):
    return next(field for field in page['form_structure'] if field.get('name') == name)


def test_item_forms_show_and_save_serial_capture():
    from Web.page_system.config_validator import ConfigValidator

    edit = config('items', 'edit_item')
    field = _field(edit, 'sel_serial_capture')
    assert field['type'] == 'select' and field['autoPopulateColumn'] == 'serial_capture'
    assert [(o['value'], o['label']) for o in field['options']] == SERIAL_CAPTURE_OPTIONS
    assert 'serial_capture' in edit['load_sql']
    mapping = _field(edit, 'btn_save')['action']['request']['json_mapping']
    assert mapping['serial_capture'] == {'type': 'form_field', 'value': 'sel_serial_capture'}

    add = config('items', 'add_item')
    field = _field(add, 'sel_serial_capture')
    assert field['defaultValue'] == 'NONE'
    assert [(o['value'], o['label']) for o in field['options']] == SERIAL_CAPTURE_OPTIONS
    assert "COALESCE(NULLIF(:sel_serial_capture, ''), 'NONE')" in _field(add, 'save')['action']['sql']

    view = config('items', 'view_item_details')
    assert _field(view, 'txt_serial_capture')['autoPopulateColumn'] == 'serial_capture_label'
    for label in [label for _, label in SERIAL_CAPTURE_OPTIONS]:
        assert label.replace("'", "''") in view['load_sql']

    for page in (edit, add, view):
        valid, errors = ConfigValidator.validate_config(page, 'Form')
        assert valid, errors


def test_inventory_tables_count_serials_without_a_row_per_serial():
    from Web.page_system.config_validator import ConfigValidator

    for name in ('inventory_by_location', 'inventory_by_product', 'inventory_serials'):
        page = config('inventory', name)
        table = page['elements']['table']
        if name != 'inventory_serials':
            assert table['columns']['serial_count']['title'] == 'Serials'
            assert 'serial_number' not in table['columns']
            select, group_by = table['sql'].rsplit('GROUP BY', 1)
            assert 'COUNT(i.serial_number) AS serial_count' in select and 'serial_number' not in group_by
        valid, errors = ConfigValidator.validate_config(page, 'Table')
        assert valid, errors
