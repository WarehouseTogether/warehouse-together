"""Report aggregation regressions on isolated PostgreSQL tables."""
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.schema import CreateSchema, DropSchema

PAGES = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages/replenishment'
pytestmark = pytest.mark.skipif(os.environ.get('PAGE_POSTGRES_TESTS') != '1', reason='requires local PostgreSQL')


def query(name):
    return text(json.loads((PAGES / (name + '.json')).read_text())['elements']['table']['sql'])


@pytest.fixture
def report_db():
    from Web.config import SQLALCHEMY_DATABASE_URI
    engine = create_engine(os.environ.get('PAGE_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI))
    schema = 'report_test_' + uuid4().hex
    with engine.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        with engine.connect() as conn:
            conn.execute(text(f'SET search_path TO "{schema}"'))
            conn.execute(text('''
                CREATE TABLE products(id text PRIMARY KEY, description text);
                CREATE TABLE inventory(id integer, product_id text, location_id text, owner_id text, quantity integer);
                CREATE TABLE orderlines(product_id text, order_id text, ordered_quantity integer, fulfilment_quantity integer);
                CREATE TABLE orders(id text PRIMARY KEY, status text, cancelled_at timestamptz);
                CREATE TABLE locations(id text, location_type_id text);
                CREATE TABLE location_types(id text, pick_from boolean);
                CREATE TABLE replenishment_trigger_levels(location_id text, item_id text, owner_id text, min integer, max integer);
                CREATE TABLE task_header(id integer, task_type text, status text);
                CREATE TABLE task_detail(product_id text, to_location_id text, allocation_id integer, task_header_id integer, status text, planned_quantity numeric, actual_quantity numeric);
                CREATE TABLE allocations(id integer, inventory_id integer, status text, quantity numeric);
                INSERT INTO products VALUES ('SKU','Product');
                INSERT INTO location_types VALUES ('RESERVE',false),('FACE',true);
                INSERT INTO locations VALUES ('RESERVE','RESERVE'),('FACE','FACE');
            '''))
            yield conn
            conn.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def test_multiple_receipt_layers_and_order_lines_are_each_counted_once(report_db):
    report_db.execute(text('''
        INSERT INTO inventory VALUES (1,'SKU','RESERVE','OWNER',5),(2,'SKU','RESERVE','OWNER',5);
        INSERT INTO orders VALUES ('A','NEW',NULL),('B','NEW',NULL);
        INSERT INTO orderlines VALUES ('SKU','A',3,3),('SKU','B',3,3);
    '''))
    row = report_db.execute(query('products_without_pickface')).one()
    assert (row.total_inventory, row.total_ordered, row.unfulfilled_quantity) == (10,6,6)


def test_another_owners_stock_and_replenishments_do_not_cover_shortage(report_db):
    report_db.execute(text('''
        INSERT INTO replenishment_trigger_levels VALUES ('FACE','SKU','OWNER-A',5,10);
        INSERT INTO inventory VALUES (1,'SKU','FACE','OWNER-B',10),(2,'SKU','RESERVE','OWNER-B',7),(3,'SKU','RESERVE','OWNER-A',6);
        INSERT INTO allocations VALUES (1,2,'ALLOCATED',7),(2,3,'ALLOCATED',6);
        INSERT INTO task_header VALUES (1,'REPLENISHMENT','IN_PROGRESS');
        INSERT INTO task_detail VALUES ('SKU','FACE',1,1,'PLANNED',7,0),('SKU','FACE',2,1,'PARTIAL',10,4);
    '''))
    row = report_db.execute(query('below_min_max')).one()
    assert (row.owner_id, row.total_quantity, row.replenishments_in_progress) == ('OWNER-A',0,6)
    report_db.execute(text("UPDATE task_detail SET status='SHORT' WHERE allocation_id=2"))
    assert report_db.execute(query('below_min_max')).one().replenishments_in_progress == 0
