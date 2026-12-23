"""Inspection UAT variants in the existing disposable-schema harness."""
import os
import pytest
from sqlalchemy.schema import CreateTable
from Web.engine.inspection import service
from Web.models import (Inventory, Inspections, InspectionTypes, InspectionProfiles,
                        InspectionProfileSteps, InspectionResults, ProductInspectionProfiles)
from tests.web.engine.test_stock_regressions_postgres import stock_db
from tests.web.engine.inspection.test_definition import profile

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas')
_real_start = service.start


@pytest.fixture
def inspection_db(stock_db, monkeypatch):
    with stock_db.get_bind().begin() as connection:
        for model in (InspectionTypes, InspectionProfiles, InspectionProfileSteps,
                      ProductInspectionProfiles, Inspections, InspectionResults):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    monkeypatch.setattr(service, 'start', _real_start)
    service.save_profile(profile())
    stock_db.add(InspectionTypes(id='RETURN', name='Returns', active=True, default_inspection_profile_id='RETURN'))
    stock_db.flush()
    return stock_db


def test_inactive_assignment_blocks_new_work_without_creating_progress(inspection_db):
    session = inspection_db
    stock = session.query(Inventory).one()
    session.get(InspectionProfiles, 'RETURN').active = False
    session.flush()
    with pytest.raises(ValueError, match='inactive'):
        service.start(stock.id, 'RETURN', 'new-start')
    assert session.query(Inspections).count() == 0
    assert stock.quantity == 10


def test_resume_uses_saved_snapshot_after_current_assignment_disabled(inspection_db):
    session = inspection_db
    stock = session.query(Inventory).one()
    state = service.start(stock.id, 'RETURN', 'original')
    session.get(InspectionProfiles, 'RETURN').active = False
    session.flush()
    resumed = service.start(stock.id, 'RETURN', 'retry')
    assert resumed['id'] == state['id']
    assert resumed['current_step']['label'] == 'Damaged?'
    payload = {'step_code': 'damage', 'revision': 0, 'request_key': 'answer', 'answer': False}
    result = service.submit(state['id'], payload)
    assert result['current_step']['step_code'] == 'good'
    assert service.submit(state['id'], payload)['revision'] == result['revision']
    assert stock.quantity == 10


def test_legacy_conflicting_snapshot_cannot_finish_or_record_second_outcome(inspection_db):
    session = inspection_db
    stock = session.query(Inventory).one()
    state = service.start(stock.id, 'RETURN', 'original')
    inspection = session.get(Inspections, state['id'])
    conflicting = {'id': 'LEGACY', 'steps': [
        {'step_code': name, 'step_type': 'ACTION', 'sequence': index,
         'label': name, 'configuration': {'action': 'SET_OUTCOME', 'outcome': name}}
        for index, name in enumerate(('PASS', 'FAIL'), start=1)]}
    inspection.profile_snapshot = conflicting
    inspection.status, inspection.outcome, inspection.revision = 'IN_PROGRESS', 'PASS', 1
    session.query(InspectionResults).filter_by(inspection_id=inspection.id).delete(synchronize_session=False)
    session.add_all([
        InspectionResults(inspection_id=inspection.id, step_code='PASS', sequence=1, step_type='ACTION', status='COMPLETED', completed_at=service.now(), result={'outcome': 'PASS'}),
        InspectionResults(inspection_id=inspection.id, step_code='FAIL', sequence=2, step_type='ACTION', status='PENDING'),
    ])
    session.flush()
    with pytest.raises(ValueError, match='Complete all applicable steps'):
        service.submit(inspection.id, {'step_code': '__finish__', 'revision': 1, 'request_key': 'finish'})
    with pytest.raises(ValueError, match='More than one outcome'):
        service.submit(inspection.id, {'step_code': 'FAIL', 'revision': 1, 'request_key': 'second-outcome'})
    assert inspection.status == 'IN_PROGRESS'
    assert inspection.revision == 1
    assert inspection.outcome == 'PASS'
    assert stock.quantity == 10
