"""Independent printing checks for numeric routing and template authorization."""
import os

import pytest

from Web.printing.models import PrintJob
from tests.web.api.test_printing_consolidation_postgres import client
from tests.web.engine.test_stock_regressions_postgres import stock_db
from tests.web.api.test_operational_authorization import operational_app, submit
from tests.web.api.test_builtin_group_authorization import group_app, restricted_printable


@pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')
@pytest.mark.parametrize('field', ['printer_id', 'copies', 'priority'])
@pytest.mark.parametrize('value', [1.5, True])
def test_print_job_rejects_truncating_numbers_before_queueing(client, stock_db, field, value):
    response = client.post('/api/print-jobs', json={'printer_id': 1, 'raw_content': 'label', field: value})
    assert response.status_code == 422, response.json
    assert stock_db.query(PrintJob).count() == 0


@pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')
def test_print_job_accepts_whole_numeric_form_values(client, stock_db):
    response = client.post('/api/print-jobs', json={
        'printer_id': '1', 'raw_content': 'label', 'copies': '2', 'priority': '5',
    })
    assert response.status_code == 201, response.json
    job = stock_db.query(PrintJob).one()
    assert (job.printer_id, job.copies, job.priority) == (1, 2, 5)


@pytest.mark.parametrize('role', ['admin', 'superuser', 'stock_control', 'operative', 'no_roles'])
@pytest.mark.parametrize('handset', [False, True])
def test_print_jobs_enforce_real_template_access(group_app, monkeypatch, role, handset):
    render, queue = restricted_printable(monkeypatch)
    queue.return_value.to_dict = lambda: {'id': 1, 'status': 'queued', 'copies': 1}
    payload = {'printer_code': 'LABEL', 'page_name': 'QC label'}
    response = submit(group_app, '/api/print-jobs', payload, role, handset=handset)
    allowed = role in {'admin', 'superuser', 'stock_control'}
    assert response.status_code == (201 if allowed else 403), response.json
    assert render.call_count == int(allowed)
    assert queue.call_count == int(allowed)


def test_numeric_validation_runs_before_render(group_app, monkeypatch):
    render, queue = restricted_printable(monkeypatch)
    payload = {'printer_code': 'LABEL', 'copies': 1.5, 'page_name': 'QC label'}
    response = submit(group_app, '/api/print-jobs', payload, 'admin')
    assert response.status_code == 422, response.json
    render.assert_not_called()
    queue.assert_not_called()
