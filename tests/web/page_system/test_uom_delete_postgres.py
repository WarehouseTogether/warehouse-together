"""Exercise UOM delete SQL and its user-facing errors in an isolated schema."""
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from Web.page_system.routes.forms.routes import _classify_submit_error

pytestmark = pytest.mark.skipif(
    os.environ.get('PAGE_POSTGRES_TESTS') != '1', reason='requires local PostgreSQL'
)
PAGE = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages/items/uom_master.json'


@pytest.fixture
def connection():
    from Web.config import SQLALCHEMY_DATABASE_URI

    engine = create_engine(os.environ.get('PAGE_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI))
    schema = 'uom_test_' + uuid4().hex
    with engine.connect() as conn:
        transaction = conn.begin()
        conn.execute(text(f'CREATE SCHEMA {schema}'))
        conn.execute(text(f'''CREATE TABLE {schema}.uoms (code text PRIMARY KEY);
            CREATE TABLE {schema}.products (
                base_uom_code text, default_uom text,
                default_inbound_uom text, default_pick_uom text);
            CREATE TABLE {schema}.product_uoms (uom_code text);
            CREATE TABLE {schema}.other_references (
                uom_code text REFERENCES {schema}.uoms(code));
            INSERT INTO {schema}.uoms VALUES ('TEST');'''))
        try:
            yield conn, schema
        finally:
            transaction.rollback()
    engine.dispose()


def delete_sql(schema):
    config = json.loads(PAGE.read_text())
    sql = config['elements']['table']['buttons']['btn_delete_uom']['action']['sql']
    return text(sql.replace('wms.', schema + '.'))


@pytest.mark.parametrize('reference', [
    'base_uom_code', 'default_uom', 'default_inbound_uom', 'default_pick_uom',
    'conversion', 'other', 'missing',
])
def test_blocked_delete_returns_clear_error_and_preserves_uom(connection, reference):
    conn, schema = connection
    if reference == 'conversion':
        conn.execute(text(f"INSERT INTO {schema}.product_uoms VALUES ('TEST')"))
    elif reference == 'other':
        conn.execute(text(f"INSERT INTO {schema}.other_references VALUES ('TEST')"))
    elif reference != 'missing':
        conn.execute(text(f"INSERT INTO {schema}.products ({reference}) VALUES ('TEST')"))
    code = 'MISSING' if reference == 'missing' else 'TEST'
    with conn.begin_nested() as savepoint:
        with pytest.raises(DBAPIError) as raised:
            conn.execute(delete_sql(schema), {'code': code})
        status, payload, _, _ = _classify_submit_error(raised.value, [])
        assert status == 400
        assert payload['code'] == 'action_validation_failed'
        assert payload['error'].startswith(f'UOM {code} ')
        assert 'CONTEXT' not in payload['error']
        if reference == 'missing':
            assert 'was not found' in payload['error']
        else:
            assert 'cannot be deleted because it is used by' in payload['error']
            assert ('other records' if reference == 'other' else 'one or more items') in payload['error']
        savepoint.rollback()
    assert conn.execute(text(f"SELECT code FROM {schema}.uoms")).scalar_one() == 'TEST'


def test_unused_uom_can_be_deleted(connection):
    conn, schema = connection
    conn.execute(delete_sql(schema), {'code': 'TEST'})
    assert conn.execute(text(f'SELECT count(*) FROM {schema}.uoms')).scalar_one() == 0
