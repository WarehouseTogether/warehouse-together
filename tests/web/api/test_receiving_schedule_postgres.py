"""Receiving reactivation conflicts through authenticated real API handlers.

Enable RECEIVING_POSTGRES_TESTS=1; all records live in a disposable schema.
"""
import os
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import create_engine, text
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.api import auth_utils, inbound_shipments
from Web.database import db
from Web.models import InboundShipments, InboundShipmentLine, ReceivingSlots, Clients, User, Role, RolesUsers

pytestmark = pytest.mark.skipif(os.environ.get('RECEIVING_POSTGRES_TESTS') != '1', reason='requires PostgreSQL')


@pytest.fixture
def schedule_app(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    url = os.environ.get('RECEIVING_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI)
    schema = 'schedule_test_' + uuid4().hex
    engine = create_engine(url)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='schedule-test-only', API_TITLE='Scheduling',
                      API_VERSION='v1', OPENAPI_VERSION='3.0.2', SQLALCHEMY_DATABASE_URI=url,
                      SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {'schema_translate_map': {None: schema, 'wms': schema, 'engine': schema}}})
    app.config['TEST_SCHEMA'] = schema
    db.init_app(app)
    Api(app).register_blueprint(inbound_shipments.blp)
    monkeypatch.setattr(auth_utils, 'current_user', SimpleNamespace(is_authenticated=False))
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with app.app_context():
            with db.engine.begin() as connection:
                for model in (InboundShipments, InboundShipmentLine, ReceivingSlots, Clients, User, Role, RolesUsers):
                    connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
            db.session.add(User(id=1, email='receiver@example.test', password='unused', active=True,
                                fs_uniquifier='schedule-user', handset_token='schedule-token',
                                roles=[Role(id=1, name='receiver')]))
            db.session.add(Clients(id='CLIENT', name='Client', active=True))
            db.session.add(ReceivingSlots(id='DOOR', name='Door', active=True))
            start = datetime(2026, 9, 25, 10, tzinfo=timezone.utc)
            db.session.add_all([InboundShipments(id=key, reference=key, client_id='CLIENT', type='Delivery',
                status='CANCELLED', receiving_slot_id='DOOR', planned_start_at=start,
                planned_end_at=start + timedelta(hours=1)) for key in ('A','B')])
            db.session.commit()
            yield app
            db.session.remove()
            db.engine.dispose()
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def patch(app, shipment, payload):
    return app.test_client().patch('/api/inbound-shipments/' + shipment, json=payload,
                                   headers={'X-Handset-Token': 'schedule-token'})


def test_status_only_reactivation_rejects_conflict_atomically(schedule_app):
    app = schedule_app
    assert patch(app, 'B', {'status':'OPEN'}).status_code == 200
    response = patch(app, 'A', {'status':'OPEN', 'reference':'SHOULD-NOT-SAVE'})
    assert response.status_code == 409
    assert 'already booked by B' in response.json['message']
    db.session.expire_all()
    row = db.session.get(InboundShipments, 'A')
    assert row.status == 'CANCELLED' and row.reference == 'A'
    assert patch(app, 'B', {'status':'CANCELLED'}).status_code == 200
    assert patch(app, 'A', {'status':'OPEN'}).status_code == 200


def test_adjacent_bookings_and_cancelled_schedule_edits_remain_valid(schedule_app):
    app = schedule_app
    assert patch(app, 'A', {'status':'OPEN'}).status_code == 200
    # A cancelled booking does not consume capacity even if its slot is submitted.
    assert patch(app, 'B', {'receiving_slot_id':'DOOR'}).status_code == 200
    assert patch(app, 'B', {'status':'OPEN', 'planned_start_at':'2026-09-25T11:00:00+00:00',
                          'planned_end_at':'2026-09-25T12:00:00+00:00'}).status_code == 200


def test_concurrent_reactivation_only_allows_one_booking(schedule_app, monkeypatch):
    app = schedule_app
    barrier = Barrier(2)
    original = inbound_shipments.validate_booking
    def synchronized(**kwargs):
        barrier.wait(timeout=5)
        return original(**kwargs)
    monkeypatch.setattr(inbound_shipments, 'validate_booking', synchronized)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda key: patch(app,key,{'status':'OPEN'}).status_code, ('A','B')))
    assert sorted(codes) == [200,409]
    db.session.expire_all()
    assert db.session.query(InboundShipments).filter_by(status='OPEN').count() == 1


@pytest.mark.parametrize('kind', ['create', 'link'])
def test_page_booking_and_api_reactivation_share_slot_lock(schedule_app, kind):
    app = schedule_app
    if kind == 'link':
        row = db.session.get(InboundShipments, 'B')
        row.status = 'OPEN'
        row.receiving_slot_id = None
        row.planned_start_at = row.planned_end_at = None
        db.session.commit()
    name = 'add_scheduled_inbound_shipment' if kind == 'create' else 'schedule_existing_inbound_shipment'
    path = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages/receiving' / (name + '.json')
    config = json.loads(path.read_text())
    action = (next(f for f in config['form_structure'] if f.get('type') == 'button')['action']
              if kind == 'create' else config['elements']['table']['buttons']['btn_link_to_slot']['action'])
    sql = action.get('sql', '').replace('wms.', '"' + app.config['TEST_SCHEMA'] + '".')
    params = {'id':'B', 'txt_id':'C', 'txt_reference':'C', 'client_id':'CLIENT', 'sel_type':'Delivery',
              'txt_status':'OPEN', 'planned_start_at':'2026-09-25T10:00:00+00:00',
              'planned_end_at':'2026-09-25T11:00:00+00:00', 'receiving_slot_id':'DOOR', 'indicative_quantity':'3'}
    start = Barrier(2)
    def reactivate():
        start.wait(timeout=5)
        return patch(app, 'A', {'status':'OPEN'}).status_code
    def book():
        with app.app_context():
            start.wait(timeout=5)
            try:
                if kind == 'create':
                    response = app.test_client().post('/api/inbound-shipments', json={
                        'id':'C', 'reference':'C', 'client_id':'CLIENT', 'type':'Delivery',
                        'status':'OPEN', 'planned_start_at':params['planned_start_at'],
                        'planned_end_at':params['planned_end_at'], 'receiving_slot_id':'DOOR',
                        'indicative_quantity':3,
                    }, headers={'X-Handset-Token':'schedule-token'})
                    return 200 if response.status_code == 201 else response.status_code
                db.session.execute(text(sql),params)
                db.session.commit()
                return 200
            except Exception as exc:
                db.session.rollback()
                assert 'already booked by' in str(exc), str(exc)
                return 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(reactivate)
        second = pool.submit(book)
        assert sorted([first.result(timeout=10),second.result(timeout=10)]) == [200,409]
    db.session.expire_all()
    assert db.session.query(InboundShipments).filter_by(status='OPEN',receiving_slot_id='DOOR').count() == 1
