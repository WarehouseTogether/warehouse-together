"""Barcode form validation and transactional primary selection regressions.

BARCODE_POSTGRES_TESTS=1 enables SQL checks using a unique temporary schema in
configured PostgreSQL. The schema is removed after every test.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.schema import CreateSchema, DropSchema

from Web.page_system.rendering.helpers.form_validator import FormValidator

PAGE_PATH = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages/items/frm_add_barcode.json'


def page_config():
    return json.loads(PAGE_PATH.read_text())


@pytest.mark.parametrize('value', ['', None, ' \t\r\n '])
def test_form_rejects_blank_barcode(value):
    valid, errors = FormValidator(page_config()['form_structure']).validate({
        'txt_product_id': 'SKU', 'txt_product_description': 'Product', 'text_1771670528616': value,
    })
    assert not valid
    assert 'text_1771670528616' in errors


def test_form_accepts_nonblank_barcode():
    valid, errors = FormValidator(page_config()['form_structure']).validate({
        'txt_product_id': 'SKU', 'txt_product_description': 'Product', 'text_1771670528616': '0123456789',
    })
    assert valid, errors


# Page writes now use the product barcode resource; keep the same regressions
# against real API transactions instead of testing removed page SQL.
from tests.web.api.test_ingestion_postgres import ingestion_app


@pytest.fixture
def barcode_client(request):
    if not (os.environ.get('BARCODE_POSTGRES_TESTS') == '1' or os.environ.get('API_INTEGRATION_POSTGRES_TESTS') == '1'):
        pytest.skip('requires isolated PostgreSQL')
    return request.getfixturevalue('ingestion_app').test_client()


def save(client, barcode, primary=False, product='SKU'):
    return client.post(f'/api/products/{product}/barcodes', json={'barcode': barcode, 'is_primary': primary})


def barcodes(client, product='SKU'):
    return [(r['barcode'], r['is_primary']) for r in client.get(f'/api/products/{product}/barcodes').json['data']]


@pytest.mark.parametrize('value', ['', None, ' \t\r\n '])
def test_api_rejects_blank_even_if_form_validation_is_bypassed(barcode_client, value):
    assert save(barcode_client, value).status_code == 422
    assert barcodes(barcode_client) == []


def test_new_primary_replaces_previous_flags_only_for_same_product(barcode_client):
    assert save(barcode_client, 'OTHER-PRIMARY', True, 'OTHER-SKU').status_code == 201
    for barcode, primary in [('A', True), ('B', True), ('C', False)]:
        assert save(barcode_client, barcode, primary).status_code == 201
    assert barcodes(barcode_client) == [('A', False), ('B', True), ('C', False)]
    assert barcodes(barcode_client, 'OTHER-SKU') == [('OTHER-PRIMARY', True)]


def test_failed_duplicate_save_preserves_previous_primary(barcode_client):
    assert save(barcode_client, 'A', True).status_code == 201
    assert save(barcode_client, 'A', True).status_code == 409
    assert barcodes(barcode_client) == [('A', True)]


def test_trims_edges_and_rejects_new_sku_barcode_ambiguity(barcode_client):
    assert save(barcode_client, ' \tOTHER-SKU\r\n ', True).status_code == 409
    assert save(barcode_client, ' \t12345\r\n ', True).status_code == 201
    assert barcodes(barcode_client) == [('12345', True)]


def test_concurrent_primary_saves_leave_exactly_one_primary(barcode_client, ingestion_app):
    barrier = Barrier(2)
    def worker(code):
        barrier.wait(timeout=10)
        return save(ingestion_app.test_client(), code, True).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(worker, ['A', 'B'])) == [201, 201]
    rows = barcodes(barcode_client)
    assert len(rows) == 2 and sum(primary for _, primary in rows) == 1
