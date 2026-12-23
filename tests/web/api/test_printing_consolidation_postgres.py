"""Print jobs use the same validation and queue for every consumer."""
import base64
import os
from types import SimpleNamespace

from flask import Flask, g
from flask_smorest import Api
import pytest
from sqlalchemy.schema import CreateTable

from Web.api import auth_utils, printing
from Web.engine.printing import service
from Web.printing.models import PrintJob, Printer
from Web.printing import routes as legacy
from tests.web.engine.test_stock_regressions_postgres import stock_db

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')


@pytest.fixture
def client(stock_db, monkeypatch):
    with stock_db.get_bind().begin() as connection:
        for model in (Printer, PrintJob):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    stock_db.add_all([
        Printer(id=1, code='LABEL', name='Label printer', kind='label', connection_type='network', driver='zpl'),
        Printer(id=2, code='DOC', name='Document printer', kind='document', connection_type='network', driver='pdf'),
        Printer(id=3, code='INACTIVE', name='Inactive printer', kind='label', connection_type='network', driver='zpl', is_active=False),
    ])
    stock_db.commit()
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Printing regression', API_VERSION='1', OPENAPI_VERSION='3.0.2')
    Api(app).register_blueprint(printing.blp)

    def authenticate():
        g.api_key_name = 'print-test'
        return True

    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticate)
    app.teardown_request(lambda _exc: stock_db.remove())
    return app.test_client()


def test_raw_and_binary_jobs_preserve_bytes_and_status_is_readable(client, stock_db):
    response = client.post('/api/print-jobs', json={'printer_code': 'LABEL', 'raw_content': '^XA^FDé^FS^XZ', 'copies': 2})
    assert response.status_code == 201, response.json
    job_id = response.json['data']['id']
    assert stock_db.get(PrintJob, job_id).raw_content == '^XA^FDé^FS^XZ'.encode()
    assert response.json['data']['requested_by'] == 'api_key:print-test'
    binary = b'%PDF-\xff\x00'
    response = client.post('/api/print-jobs', json={
        'printer_id': 2, 'raw_content_base64': base64.b64encode(binary).decode(), 'content_type': 'application/pdf',
    })
    assert response.status_code == 201, response.json
    assert stock_db.get(PrintJob, response.json['data']['id']).raw_content == binary
    job = stock_db.get(PrintJob, job_id)
    job.status = 'completed'
    stock_db.commit()
    detail = client.get(f'/api/print-jobs/{job_id}')
    assert detail.json['data']['status'] == 'completed'
    assert 'raw_content' not in detail.json['data']
    listing = client.get('/api/print-jobs?filter[printer_id]=1&filter[status]=completed&page[size]=1')
    assert listing.json['meta']['page']['total'] == 1
    assert listing.json['data'][0]['id'] == job_id


@pytest.mark.parametrize('extra', [
    {'raw_content': 'x', 'page_name': 'label'}, {'raw_content': 'x', 'raw_content_base64': 'eA=='},
    {'raw_content_base64': 'bad%%'}, {'raw_content_base64': ''}, {'raw_content': 'x', 'copies': 0},
    {'raw_content': 'x', 'printer_code': 'LABEL'}, {'raw_content': 'x', 'job_type': 'template'},
])
def test_invalid_jobs_do_not_enqueue(client, stock_db, extra):
    result = client.post('/api/print-jobs', json={'printer_id': 1, **extra})
    assert result.status_code == 422, result.json
    assert stock_db.query(PrintJob).count() == 0


def test_unknown_and_inactive_printers_do_not_enqueue(client, stock_db):
    assert client.post('/api/print-jobs', json={'printer_id': 999, 'raw_content': 'x'}).status_code == 404
    assert client.post('/api/print-jobs', json={'printer_id': 3, 'raw_content': 'x'}).status_code == 422
    assert stock_db.query(PrintJob).count() == 0
    assert client.get('/api/print-jobs/999').status_code == 404


def test_template_job_renders_and_queues(client, stock_db, monkeypatch):
    page = SimpleNamespace(id=1, name='label', alias='Label', type='label')
    monkeypatch.setattr(service, 'get_live_printable_page', lambda _name: (page, None, {
        'type': 'label', 'parameters': {'code': {'type': 'string'}}, 'label': {'template_zpl': '^XA^FD{{ params.code }}^FS^XZ'},
    }))
    response = client.post('/api/print-jobs', json={'printer_code': 'LABEL', 'page_name': 'label', 'params': {'code': 'LP1'}})
    assert response.status_code == 201, response.json
    job = stock_db.get(PrintJob, response.json['data']['id'])
    assert job.raw_content == b'^XA^FDLP1^FS^XZ'
    assert job.job_metadata['page_name'] == 'label'
    assert client.post('/api/print-jobs', json={'printer_id': 2, 'page_name': 'label'}).status_code == 422


def test_legacy_raw_adapter_preserves_envelope_and_validates_printer(client, stock_db):
    with client.application.test_request_context('/api/printing/jobs', method='POST', json={'printer_id': 1, 'raw_content': 'raw'}):
        response, status = legacy.create_print_job.__wrapped__()
        assert status == 201
        assert set(response.json) == {'id', 'status', 'message'}
    assert stock_db.query(PrintJob).one().raw_content == b'raw'
    with client.application.test_request_context('/api/printing/jobs', method='POST', json={'printer_id': 3, 'raw_content': 'raw'}):
        _response, status = legacy.create_print_job.__wrapped__()
        assert status == 400
    assert stock_db.query(PrintJob).count() == 1


def test_printer_collections_share_selection_and_legacy_shape(client, stock_db):
    canonical = client.get('/api/printers?filter[kind]=label').json['data']
    with client.application.test_request_context('/api/printing/printers?kind=label'):
        old = legacy.list_printers.__wrapped__().json['printers']
    assert [row['id'] for row in old] == [row['id'] for row in canonical] == [1]
    assert client.get('/api/printers/2').json['data']['code'] == 'DOC'
    assert client.get('/api/printers/999').status_code == 404


def test_replacement_is_single_use_and_late_worker_cannot_change_original(client, stock_db, monkeypatch):
    from datetime import datetime, timedelta
    from Web.admin import operations, security
    from Web.printing import auth

    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(operations.operations_bp)
    app.register_blueprint(legacy.printing_bp)
    user = SimpleNamespace(id=9, is_authenticated=True, has_role=lambda role: role == "admin")
    monkeypatch.setattr(security, "current_user", user)
    monkeypatch.setattr(operations, "current_user", user)
    monkeypatch.setattr(auth, "_is_admin_session", lambda: True)
    api = app.test_client()
    job = PrintJob(printer_id=1, status="processing", started_at=datetime.utcnow(), raw_content=b"test", copies=2)
    stock_db.add(job)
    stock_db.commit()
    url = f"/gui/admin/operations/prints/{job.id}"
    worker_url = f"/api/printing/jobs/{job.id}"
    payload = {"action": "replace", "checked": True, "status": "processing"}
    assert api.post(url, json=payload).status_code == 409
    job.started_at -= timedelta(minutes=15)
    stock_db.commit()
    assert api.post(url, json={**payload, "checked": False}).status_code == 400
    response = api.post(url, json=payload)
    assert response.status_code == 200, response.json
    assert api.post(url, json=payload).status_code == 409
    assert api.patch(worker_url, json={"status": "failed"}).status_code == 409
    assert api.patch(worker_url, json={"status": "completed", "expected_status": "processing"}).status_code == 409
    assert job.status == "cancelled"
    replacement = stock_db.query(PrintJob).filter_by(status="queued").one()
    assert str(replacement.id) == response.json["replacement"]
    assert replacement.raw_content == b"test" and replacement.copies == 2
    assert job.job_metadata["resolution"]["by"] == "9"
