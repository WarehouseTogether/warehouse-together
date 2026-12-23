"""Architectural API regressions against isolated PostgreSQL stock schemas."""

import os
from datetime import datetime, timezone

from flask import Flask, g
from flask_smorest import Api
import pytest
from sqlalchemy.schema import CreateTable

from Web.api import auth_utils, counts, inventory, inspections, move, containers
from Web.models import (
    APIRequest, Containers, Inventory, InventoryTransactionLog, CountSubmission,
    InspectionProfiles, InspectionTypes, ProductInspectionProfiles, Inspections,
)
from tests.web.engine.test_stock_regressions_postgres import stock_db, reserve
from tests.web.engine.test_stock_controls_postgres import controls_db

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')


@pytest.fixture
def client(controls_db, monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Operations regression', API_VERSION='1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    for module in (counts, inventory, inspections, move, containers):
        api.register_blueprint(module.blp)
    with controls_db.get_bind().begin() as connection:
        for model in (APIRequest, InventoryTransactionLog, InspectionProfiles, InspectionTypes, ProductInspectionProfiles, Inspections):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))

    def authenticate():
        g.api_key_name = 'test-integration'
        g.audit_actor = {}
        return True

    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticate)
    app.teardown_request(lambda _exc: controls_db.remove())
    return app.test_client()


def test_atomic_batch_rolls_back_prior_container_but_best_effort_keeps_success(client, controls_db):
    payload = {'container_ids': ['TOTE', 'MISSING'], 'to_location_id': 'DEST'}
    response = client.post('/api/containers/movements', json=payload)
    assert response.status_code == 400, response.json
    assert controls_db.query(Inventory).one().location_id == 'SOURCE'
    response = client.post('/api/containers/movements', json={**payload, 'mode': 'best_effort'})
    assert response.status_code == 207, response.json
    assert response.json['data']['moved'] == 1
    assert response.json['data']['errors'][0]['container_id'] == 'MISSING'
    assert controls_db.query(Inventory).one().location_id == 'DEST'


def test_batch_rejects_hierarchy_overlap_without_committing(client, controls_db):
    controls_db.add(Containers(id='CHILD', parent_container_id='TOTE'))
    controls_db.query(Inventory).one().container_id = 'CHILD'
    controls_db.commit()
    response = client.post('/api/containers/movements', json={
        'container_ids': ['TOTE', 'CHILD'], 'to_location_id': 'DEST',
    })
    assert response.status_code == 400, response.json
    assert controls_db.query(Inventory).one().location_id == 'SOURCE'


def test_batch_allocation_policy_and_loose_stale_state_preserve_stock(client, controls_db):
    inventory_id = reserve(controls_db, 4)
    response = client.post('/api/containers/movements', json={
        'container_ids': ['TOTE'], 'to_location_id': 'DEST',
        'allocation_policy': 'disallow_if_container_contains_allocated_stock',
    })
    assert response.status_code == 400
    payload = {'from_location_id': 'SOURCE', 'to_location_id': 'DEST', 'item_code': 'SKU',
               'quantity_to_move': 2, 'inventory_id': inventory_id, 'from_container': 'TOTE',
               'owner_id': 'OWNER', 'expected_quantity': 10, 'expected_available_quantity': 7}
    assert client.post('/api/move/move-loose', json=payload).status_code == 400
    assert controls_db.query(Inventory).one().quantity == 10
    payload['expected_available_quantity'] = 6
    assert client.post('/api/move/move-loose', json=payload).status_code == 200
    assert controls_db.query(Inventory).filter_by(location_id='DEST').one().quantity == 2


def test_transaction_collection_matches_both_sides_and_paginates(client, controls_db):
    controls_db.add_all([
        InventoryTransactionLog(transaction_id=1, event_type='UPDATE', inventory_id=10, from_location_id='SOURCE',
            to_location_id='DEST', from_product_id='SKU', to_product_id='SKU', from_quantity=7, to_quantity=7,
            old_row={'owner_id': 'OWNER'}, new_row={'owner_id': 'OWNER'}),
        InventoryTransactionLog(transaction_id=2, event_type='DELETE', inventory_id=11, from_location_id='DEST',
            from_product_id='SKU', from_quantity=2, old_row={'owner_id': 'OWNER'}),
        InventoryTransactionLog(transaction_id=3, event_type='INSERT', inventory_id=12, to_location_id='DEST',
            to_quantity=3, new_row={'owner_id': 'FOREIGN'}),
    ])
    controls_db.commit()
    response = client.get('/api/inventory/transactions?filter[owner_id]=OWNER&filter[location_id]=DEST&page[size]=1')
    assert response.status_code == 200, response.json
    assert response.json['meta']['page']['total'] == 2
    assert response.json['data'][0]['event_type'] == 'DELETE'
    assert response.json['data'][0]['quantity_change'] == -2
    transaction_id = response.json['data'][0]['id']
    assert client.get(f'/api/inventory/transactions/{transaction_id}').json['data']['id'] == transaction_id
    assert client.get('/api/inventory/transactions?page[size]=0').status_code == 422


def test_empty_count_is_persisted_and_readable_without_inventing_results(client, controls_db):
    response = client.post('/api/counts/location/submit', json={
        'location_id': 'DEST', 'count_mode': 'COUNT_CHECK', 'counted_by_user_id': 1, 'lines': [],
    })
    assert response.status_code == 200, response.json
    submission_id = response.json['data']['submission_id']
    assert controls_db.get(CountSubmission, submission_id).posted is False
    saved = client.get(f'/api/counts/submissions/{submission_id}')
    assert saved.json['data'] == response.json['data']
    listing = client.get('/api/counts/submissions?filter[location_id]=DEST')
    assert listing.json['meta']['page']['total'] == 1
    assert listing.json['data'][0]['submission_id'] == submission_id
    assert client.get('/api/counts/results').json['data'] == []


def test_inspection_collection_filters_and_independent_configuration_reads(client, controls_db):
    controls_db.add(InspectionTypes(id='QC', name='Quality', active=True))
    controls_db.add(InspectionProfiles(id='BASIC', name='Basic', active=True))
    controls_db.add_all([
        Inspections(inspection_profile_id='BASIC', context='QC', status='PENDING', product_id='SKU', owner_id='OWNER',
                    receipt_id='REC', inventory_id=1, quantity=2, subject_snapshot={}, profile_snapshot={}, request_key='one'),
        Inspections(inspection_profile_id='BASIC', context='QC', status='CANCELLED', product_id='OTHER', owner_id='FOREIGN',
                    receipt_id='OTHER', inventory_id=None, quantity=1, subject_snapshot={}, profile_snapshot={}, request_key='two'),
    ])
    controls_db.commit()
    result = client.get('/api/inspections?filter[receipt_id]=REC&filter[status]=PENDING')
    assert result.status_code == 200, result.json
    assert result.json['meta']['page']['total'] == 1
    assert result.json['data'][0]['product_id'] == 'SKU'
    assert client.get('/api/inspections/receipt/REC').json['data'] == [
        {'id': result.json['data'][0]['id'], 'status': 'PENDING'},
    ]
    assert client.get('/api/inspections/types?filter[active]=true').json['data'][0]['id'] == 'QC'
    assert client.get('/api/inspections/assignments').json['data'] == []


def test_stale_count_rejected_before_posting(client, controls_db):
    revision = client.get("/api/counts/location/revision?location_id=SOURCE").json["data"]["stock_revision"]
    controls_db.query(Inventory).one().quantity = 8
    controls_db.commit()
    response = client.post("/api/counts/location/submit", json={
        "location_id": "SOURCE", "count_mode": "COUNT", "reason_code": "COUNT",
        "stock_revision": revision, "counted_by_user_id": 1,
        "lines": [{"product_id": "SKU", "owner_id": "OWNER", "counted_quantity": 10}],
    })
    assert response.status_code == 409, response.json
    assert controls_db.query(Inventory).one().quantity == 8
    assert controls_db.query(CountSubmission).count() == 0


def test_loose_move_retry_only_moves_once(client, controls_db):
    headers = {"Idempotency-Key": "move-once"}
    body = dict(from_location_id="SOURCE", to_location_id="DEST", from_container="TOTE",
                item_code="SKU", owner_id="OWNER", quantity_to_move=2)
    for _ in range(2):
        response = client.post("/api/move/move-loose", json=body, headers=headers)
        assert response.status_code == 200, response.json
    body["quantity_to_move"] = 3
    assert client.post("/api/move/move-loose", json=body, headers=headers).status_code == 409
    assert controls_db.query(Inventory).filter_by(location_id="DEST").one().quantity == 2


def test_atomic_container_move_replays_without_moving_again(client, controls_db):
    url = "/api/containers/movements"
    data = {"container_ids": ["TOTE"], "to_location_id": "DEST"}
    headers = {"Idempotency-Key": "container-1"}
    first = client.post(url, json=data, headers=headers)
    assert first.status_code == 200, first.json
    assert client.post(url, json={**data, "to_location_id": "SOURCE"}).status_code == 200
    assert client.post(url, json=data, headers=headers).json == first.json
    assert controls_db.query(Inventory).one().location_id == "SOURCE"
    assert client.post(url, json={**data, "to_location_id": "SOURCE"}, headers=headers).status_code == 409
    assert client.post(url, json={**data, "mode": "best_effort"}, headers={"Idempotency-Key":"new"}).status_code == 400


def test_read_only_integrity_counts_real_discrepancies(client, controls_db):
    from Web.engine.inventory.integrity import integrity_report
    assert not any(check["count"] for check in integrity_report())
    key = reserve(controls_db, 12)
    checks = integrity_report()
    assert checks[0]["examples"] == [{"id": str(key), "actual": "12", "expected": "10"}]
    assert controls_db.get(Inventory, key).quantity == 10
    assert not controls_db.dirty


def test_trace_follows_dispatch_snapshots_after_stock_leaves(client, controls_db, monkeypatch):
    from types import SimpleNamespace
    from Web.admin import operations, security
    from Web.models import OutboundShipmentLines

    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(operations.operations_bp)
    monkeypatch.setattr(security, "current_user", SimpleNamespace(is_authenticated=True, has_role=lambda role: True))
    controls_db.add(InventoryTransactionLog(transaction_id=32, inventory_id=101, event_type="DELETE",
                                            from_quantity=1, from_receipt_id="R", serial_number="ABC"))
    controls_db.add(OutboundShipmentLines(id="S1", outbound_shipment_id="SHIP", allocation_id=2, orderline_id="OL",
                                          quantity=1, status="SHIPPED", owner_id_snapshot="OWNER",
                                          source_inventory_id_snapshot=101, serial_number_snapshot="ABC",
                                          receipt_id_snapshot="R", order_id_snapshot="O1"))
    controls_db.commit()
    for kind, value in (("serial", "abc"), ("inventory", "101"), ("receipt", "R"), ("shipment", "SHIP"), ("order", "O1")):
        result = app.test_client().get("/gui/admin/operations/trace", query_string={"kind": kind, "value": value})
        assert result.status_code == 200
        assert result.json["rows"][0]["transaction_id"] == "32"
        assert result.json["shipments"][0]["outbound_shipment_id"] == "SHIP"
        assert "old_row" not in result.json["rows"][0]
