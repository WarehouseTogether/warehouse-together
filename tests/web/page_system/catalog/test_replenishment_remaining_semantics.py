"""The packaged replenishment summary must count executable reserved work only.

These query tests use an isolated in-memory database and never touch local WMS data.
"""
import json
import sqlite3
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog/pages/replenishment/replenishment_rules.json'


@pytest.fixture
def report():
    db = sqlite3.connect(':memory:')
    db.create_function('GREATEST', -1, max)
    db.create_function('LEAST', -1, min)
    db.executescript('''
        CREATE TABLE replenishment_trigger_levels(id integer,location_id text,item_id text,owner_id text,min integer,max integer);
        CREATE TABLE locations(id text,zone_id text,location_type_id text);
        CREATE TABLE location_types(id text,replenish_from boolean);
        CREATE TABLE products(id text,description text);
        CREATE TABLE owners(id text,name text);
        CREATE TABLE inventory(id integer,product_id text,location_id text,owner_id text,quantity integer);
        CREATE TABLE allocations(id integer,inventory_id integer,status text,quantity integer);
        CREATE TABLE task_header(id integer,task_type text,status text);
        CREATE TABLE task_detail(id integer,task_header_id integer,allocation_id integer,product_id text,to_location_id text,status text,planned_quantity numeric,actual_quantity numeric);
        INSERT INTO replenishment_trigger_levels VALUES (1,'FACE','SKU','A',5,10);
        INSERT INTO locations VALUES ('FACE','PICK','PICK'),('BULK','RESERVE','RESERVE');
        INSERT INTO location_types VALUES ('PICK',false),('RESERVE',true);
        INSERT INTO products VALUES ('SKU','Product');
        INSERT INTO owners VALUES ('A','Owner A');
        INSERT INTO inventory VALUES (1,'SKU','BULK','A',20);
        INSERT INTO allocations VALUES (1,1,'ALLOCATED',6);
        INSERT INTO task_header VALUES (1,'REPLENISHMENT','IN_PROGRESS');
        INSERT INTO task_detail VALUES (1,1,1,'SKU','FACE','PARTIAL',10,4);
    ''')
    sql=json.loads(PAGE.read_text())['elements']['table']['sql']
    yield db, lambda: db.execute(sql).fetchone()[-1]
    db.close()


def test_partial_work_reports_reserved_remaining_quantity(report):
    db, quantity=report
    assert quantity()==6
    db.execute('UPDATE allocations SET quantity=3')
    assert quantity()==3
    db.execute('UPDATE task_detail SET actual_quantity=10')
    assert quantity()==0
    db.execute('UPDATE task_detail SET actual_quantity=12')
    assert quantity()==0


@pytest.mark.parametrize('table,status', [
    ('task_header','COMPLETE'),('task_header','CANCELLED'),('task_header','CLOSED'),('task_header',None),
    ('task_detail','COMPLETE'),('task_detail','CANCELLED'),('task_detail','SHORT'),('task_detail','CLOSED'),('task_detail',None),
    ('allocations','RELEASED'),('allocations','SHIPPED'),('allocations','COMMITTED'),('allocations',None),
])
def test_non_executable_work_does_not_cover_shortages(report,table,status):
    db,quantity=report
    db.execute(f'UPDATE {table} SET status=?',(status,))
    assert quantity()==0


def test_reopened_work_counts_only_remaining_active_reservation(report):
    db,quantity=report
    db.execute("UPDATE task_detail SET status='SHORT'")
    assert quantity()==0
    db.execute("UPDATE task_detail SET status='RELEASED'")
    db.execute("UPDATE task_header SET status='RELEASED'")
    assert quantity()==6


def test_owner_and_allocation_are_required(report):
    db,quantity=report
    db.execute("UPDATE inventory SET owner_id='B'")
    assert quantity()==0
    db.execute("UPDATE inventory SET owner_id='A'")
    db.execute('UPDATE allocations SET quantity=-1')
    assert quantity()==0
    db.execute('DELETE FROM allocations')
    assert quantity()==0
