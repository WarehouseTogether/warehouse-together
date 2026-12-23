"""Public operation contracts retain validation and compatibility adapters."""

from unittest.mock import Mock

from flask import Flask, g
from flask_smorest import Api
import pytest

from Web.api import auth_utils, containers, counts, inventory, move
from Web.engine.inventory import conditions


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Inventory operations', API_VERSION='1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    for module in (containers, counts, inventory, move):
        api.register_blueprint(module.blp)

    def authenticate():
        g.api_key_name = 'test-integration'
        g.audit_actor = {}
        return True

    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticate)
    return app.test_client()


def test_loose_move_passes_exact_layer_and_stale_guards(client, monkeypatch):
    operation = Mock()
    monkeypatch.setattr(move, 'engine_move_loose', operation)
    payload = dict(from_location_id='A', to_location_id='B', item_code='SKU', quantity_to_move=2,
                   inventory_id=7, expected_quantity=9, expected_available_quantity=3,
                   expected_receipt_id='REC', expected_lot_id='2')
    assert client.post('/api/move/move-loose', json=payload).status_code == 200
    assert operation.call_args.kwargs['inventory_id'] == 7
    assert operation.call_args.kwargs['expected_receipt_id'] == 'REC'
    assert operation.call_args.kwargs['expected_available_quantity'] == 3
    del payload['inventory_id']
    assert client.post('/api/move/move-loose', json=payload).status_code == 422
    assert operation.call_count == 1


def test_canonical_movement_defaults_atomic(client, monkeypatch):
    result = {'moved': 1, 'results': [{'container_id': 'C'}], 'errors': []}
    operation = Mock(return_value=result)
    monkeypatch.setattr(containers, 'move_containers', operation)
    payload = {'container_ids': ['C'], 'to_location_id': 'B'}
    response = client.post('/api/containers/movements', json=payload)
    assert response.status_code == 200 and response.json['data'] == result
    assert operation.call_args.kwargs['mode'] == 'atomic'
    payload['container_ids'] = ['C', 'C']
    assert client.post('/api/containers/movements', json=payload).status_code == 422
    assert operation.call_count == 1


def test_best_effort_reports_partial_failure(client, monkeypatch):
    result = {'moved': 1, 'results': [{'container_id': 'C'}], 'errors': [{'container_id': 'D'}]}
    monkeypatch.setattr(containers, 'move_containers', Mock(return_value=result))
    response = client.post('/api/containers/movements', json={
        'container_ids': ['C', 'D'], 'to_location_id': 'B', 'mode': 'best_effort',
        'allocation_policy': 'disallow_if_container_contains_allocated_stock',
    })
    assert response.status_code == 207 and response.json['data']['errors'] == [{'container_id': 'D'}]


def test_packing_completion_uses_same_atomic_replay_service_as_legacy_payload(client, monkeypatch):
    operation = Mock(return_value={'id': 'C'})
    monkeypatch.setattr(containers, 'close_carton', operation)
    payload = {'source_container_id': 'SOURCE', 'destination_id': 'DEST',
               'moves': [{'allocation_id': 1, 'quantity': 3}]}
    assert client.post('/api/containers/C/packing-completion', json={**payload, 'type_id': 'BOX'}).status_code == 200
    canonical_call = operation.call_args
    assert client.post('/api/containers', json={'id': 'C', 'type_id': 'BOX', 'close_carton': payload}).status_code == 201
    assert operation.call_args == canonical_call
    assert client.post('/api/containers/C/packing-completion', json={**payload, 'moves': []}).status_code == 422
    assert operation.call_count == 2


def test_condition_command_and_patch_adapter_share_replay_service(client, monkeypatch):
    operation = Mock(return_value={'inventory_id': 2, 'source_inventory_id': 1})
    monkeypatch.setattr(conditions, 'change_condition', operation)
    monkeypatch.setattr(inventory, '_load_inventory_rows_by_ids', Mock(return_value=[]))
    payload = {'condition_code': 'DAMAGED', 'quantity': 2, 'expected_condition_code': 'GOOD',
               'reason_code': 'DAMAGE', 'request_id': 'fixed-retry-id'}
    command = client.post('/api/inventory/1/condition-changes', json=payload)
    legacy = client.patch('/api/inventory/1', json={'condition_change': payload})
    assert command.status_code == legacy.status_code == 200
    assert command.json == legacy.json
    assert operation.call_args_list[0] == operation.call_args_list[1]


@pytest.fixture
def replay_store(monkeypatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from Web.database import db

    # Use the actual request writer with an isolated, in-memory replay table.
    engine = create_engine("sqlite://", execution_options={"schema_translate_map": {"engine": None}})
    with Session(engine) as session:
        session.execute(text("""CREATE TABLE api_requests (
            actor TEXT, operation TEXT, request_key TEXT, payload_hash TEXT,
            response JSON, status_code INTEGER, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (actor, operation, request_key))"""))
        monkeypatch.setattr(db, "session", session)
        yield session


@pytest.mark.parametrize("module,command,path,body", [
    (move, "engine_move_loose", "/api/move/move-loose",
     dict(from_location_id="A", to_location_id="B", item_code="SKU", quantity_to_move=2)),
    (move, "engine_move_bin", "/api/move/bin-to-bin", dict(from_bin_id="A", to_bin_id="B")),
    (inventory, "adjust_inventory", "/api/inventory/adjust",
     dict(product_id="SKU", location_id="A", owner_id="OWNER", quantity_change=2,
          reason_code="FOUND", reconciliation_mode="DIRECT")),
    (counts, "submit_location_count", "/api/counts/location/submit",
     dict(location_id="A", lines=[], count_mode="COUNT", reason_code="COUNT",
          confirm_empty=True, stock_revision="a" * 64, counted_by_user_id=1)),
])
def test_keyed_stock_command_replays_once(client, monkeypatch, replay_store, module, command, path, body):
    operation = Mock(return_value={"moved_quantity": 2, "submission_id": "count-1"})
    monkeypatch.setattr(module, command, operation)
    headers = {"Idempotency-Key": "same-command"}
    first = client.post(path, json=body, headers=headers)
    assert first.status_code == 200, first.json
    assert client.post(path, json=body, headers=headers).json == first.json
    changed = {**body, next(iter(body)): "DIFFERENT"}
    assert client.post(path, json=changed, headers=headers).status_code == 409
    assert operation.call_count == 1
    assert operation.call_args.kwargs["auto_commit"] is False
    if command == "engine_move_loose":
        assert operation.call_args.kwargs["merge_after_move"] is True
