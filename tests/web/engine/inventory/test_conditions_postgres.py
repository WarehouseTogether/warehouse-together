"""Condition lifecycle using real stock locks and the production audit functions.

Run with STOCK_POSTGRES_TESTS=1. All tables/functions live in a disposable schema.
"""

import importlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import event, func, text
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.schema import CreateTable

from Web import audit
from Web.database import db
from Web.engine.inventory import conditions, service
from Web.engine.shipping import service as shipping
from Web.models import ConditionCode, Inventory, InventoryTransactionLog, LocationTypes, Orderlines, ReasonCode
from tests.web.engine.test_stock_regressions_postgres import stock_db, reserve

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


class AuditedSession(Session):
    change_type = audit.AuditSession.change_type
    change_source = audit.AuditSession.change_source
    reason_code = audit.AuditSession.reason_code
    _set_action_value = audit.AuditSession._set_action_value


event.listen(AuditedSession, 'before_flush', audit._push_audit_context)
event.listen(AuditedSession, 'after_transaction_end', audit._clear_audit_action)


@pytest.fixture
def condition_db(stock_db, monkeypatch):
    bind = stock_db.get_bind()
    schema = bind.get_execution_options()['schema_translate_map']['wms']
    stock_db.remove()
    legacy = importlib.import_module('Web.alembic.versions.20260405_120001_inventory_audit_context_refactor')
    from deployment.engine_setup.core import _load_inventory_audit_sql

    functions, wrappers = _load_inventory_audit_sql()

    # Migrations use public function names; keep their DDL isolated too.
    @event.listens_for(bind, 'before_cursor_execute', retval=True)
    def isolate_audit_functions(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace('public.inventory_', schema + '.inventory_'), parameters

    with bind.begin() as connection:
        for model in (ReasonCode, InventoryTransactionLog):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        legacy._create_audit_context_function(connection)
        for sql in [*functions.values(), *wrappers.values()]:
            connection.execute(text(sql.replace('public.', schema + '.')))
        for action in ('insert', 'update', 'delete'):
            connection.execute(
                text(
                    f'CREATE TRIGGER inventory_txlog_{action} AFTER {action.upper()} ON wms.inventory '
                    f'FOR EACH ROW EXECUTE FUNCTION {schema}.inventory_txlog_{action}_fn()'
                )
            )
    sessions = scoped_session(sessionmaker(bind=bind, class_=AuditedSession))
    monkeypatch.setattr(db, 'session', sessions)
    monkeypatch.setattr(audit, '_table_exists', lambda *_args: True)
    sessions.add(ReasonCode(code='DAMAGE', description='Damage discovered', active=True))
    row = sessions.query(Inventory).one()
    row.quantity = 100
    line = sessions.get(Orderlines, 'OL')
    line.ordered_quantity = line.fulfilment_quantity = 100
    sessions.commit()
    try:
        yield sessions
    finally:
        sessions.remove()


def change(session, **overrides):
    payload = dict(
        condition_code='DAMAGED',
        quantity=3,
        expected_condition_code='GOOD',
        reason_code='DAMAGE',
        request_id='damage-1',
    )
    payload.update(overrides)
    inventory_id = payload.pop('inventory_id', None) or session.query(Inventory.id).order_by(Inventory.id).first()[0]
    return conditions.change_condition(inventory_id, **payload)


@pytest.mark.parametrize('quantity,event_types', [(100, ['UPDATE']), (3, ['INSERT', 'UPDATE'])])
def test_application_condition_changes_write_one_audit_entry_per_row(condition_db, quantity, event_types):
    session = condition_db
    before_id = session.query(func.max(InventoryTransactionLog.id)).scalar()
    inventory_id = session.query(Inventory.id).scalar()
    result = change(session, quantity=quantity)
    entries = session.query(InventoryTransactionLog).filter(InventoryTransactionLog.id > before_id).all()
    assert sorted(entry.event_type for entry in entries) == event_types
    assert {entry.change_type for entry in entries} == {'CONDITION_CHANGE'}
    assert len({entry.transaction_id for entry in entries}) == 1
    assert len({entry.request_id for entry in entries}) == 1
    assert sum(entry.quantity_change for entry in entries) == 0
    # The entire log is checked, so another writer cannot hide a duplicate
    # under a different change type or request identifier.
    assert change(session, inventory_id=inventory_id, quantity=quantity) == result
    assert session.query(InventoryTransactionLog).filter(InventoryTransactionLog.id > before_id).count() == len(
        event_types
    )


@pytest.mark.parametrize('action', [None, 'MOVE'])
def test_direct_sql_condition_change_is_classified_once_without_application_hooks(condition_db, action):
    bind = condition_db.get_bind()
    condition_db.remove()
    with bind.begin() as connection:
        before_id = connection.execute(text('SELECT max(id) FROM wms.inventory_transaction_log')).scalar()
        # No ORM flush or audit context is needed. A mistaken caller label
        # must not hide the fact that the condition changed.
        connection.execute(text("SELECT set_config('wms.audit_actor', '{}', true)"))
        connection.execute(
            text("SELECT set_config('wms.audit_action', :action, true)"),
            {'action': json.dumps({'change_type': action}) if action else '{}'},
        )
        connection.execute(text("UPDATE wms.inventory SET condition_code='DAMAGED'"))
        entries = (
            connection.execute(text('SELECT * FROM wms.inventory_transaction_log WHERE id > :id'), {'id': before_id})
            .mappings()
            .all()
        )
        assert len(entries) == 1
        entry = entries[0]
        assert entry['event_type'] == 'UPDATE' and entry['change_type'] == 'CONDITION_CHANGE'
        assert entry['old_row']['condition_code'] == 'GOOD'
        assert entry['new_row']['condition_code'] == 'DAMAGED'
        assert entry['quantity_change'] == 0
        assert entry['db_username'] == connection.execute(text('SELECT session_user')).scalar()


def test_direct_sql_quantity_change_and_rollback_keep_existing_audit_behaviour(condition_db):
    bind = condition_db.get_bind()
    condition_db.remove()
    with bind.connect() as connection:
        transaction = connection.begin()
        before_id = connection.execute(text('SELECT max(id) FROM wms.inventory_transaction_log')).scalar()
        connection.execute(text("SELECT set_config('wms.audit_action', '{\"change_type\":\"ADJUSTMENT\"}', true)"))
        connection.execute(text('UPDATE wms.inventory SET quantity=99'))
        entry = (
            connection.execute(text('SELECT * FROM wms.inventory_transaction_log WHERE id > :id'), {'id': before_id})
            .mappings()
            .one()
        )
        assert entry['change_type'] == 'ADJUSTMENT' and entry['quantity_change'] == -1
        connection.execute(text("UPDATE wms.inventory SET condition_code='DAMAGED'"))
        assert (
            connection.execute(
                text(
                    "SELECT count(*) FROM wms.inventory_transaction_log WHERE id>:id AND change_type='CONDITION_CHANGE'"
                ),
                {'id': before_id},
            ).scalar()
            == 1
        )
        transaction.rollback()
        assert connection.execute(text('SELECT condition_code FROM wms.inventory')).scalar() == 'GOOD'
        assert connection.execute(text('SELECT quantity FROM wms.inventory')).scalar() == 100
        assert connection.execute(text('SELECT max(id) FROM wms.inventory_transaction_log')).scalar() == before_id


def test_audit_migration_and_catalog_sync_share_the_existing_trigger(condition_db):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from deployment.engine_setup.core import _load_inventory_audit_sql
    from Web.models import AutomationFunctions

    migration = importlib.import_module(
        'Web.alembic.versions.20260926_120001_classify_condition_changes_in_inventory_audit'
    )
    previous = importlib.import_module('Web.alembic.versions.20260405_150001_fix_inventory_audit_function_resolution')
    bind = condition_db.get_bind()
    condition_db.remove()
    with bind.begin() as connection:
        connection.execute(CreateTable(AutomationFunctions.__table__, include_foreign_key_constraints=[]))
        connection.execute(
            AutomationFunctions.__table__.insert().values(
                function_name='inventory_update_log',
                sql=previous.CANONICAL_FUNCTION_SQL['inventory_update_log'],
            )
        )
        connection.execute(text(previous.CANONICAL_FUNCTION_SQL['inventory_update_log']))

        def trigger_ids():
            return (
                connection.execute(
                    text(
                        "SELECT oid FROM pg_trigger WHERE tgrelid='wms.inventory'::regclass AND NOT tgisinternal ORDER BY oid"
                    )
                )
                .scalars()
                .all()
            )

        before_triggers = trigger_ids()
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert len(before_triggers) == 3 and trigger_ids() == before_triggers
        current_sql = migration.CANONICAL_FUNCTION_SQL['inventory_update_log']
        assert connection.execute(text('SELECT sql FROM engine.automation_functions')).scalar() == current_sql
        functions, wrappers = _load_inventory_audit_sql()
        latest = importlib.import_module('Web.alembic.versions.20261108_120001_add_serial_tracking')
        assert functions['inventory_update_log'] == latest.CANONICAL_FUNCTION_SQL['inventory_update_log']
        assert len(functions) == len(wrappers) == 3
        # Catalog resync must preserve condition classification in the latest audit function.
        connection.execute(text(functions['inventory_update_log']))
        connection.execute(text("UPDATE wms.inventory SET condition_code='DAMAGED'"))
        history_count = connection.execute(text('SELECT count(*) FROM wms.inventory_transaction_log')).scalar()
        assert (
            connection.execute(
                text('SELECT change_type FROM wms.inventory_transaction_log ORDER BY id DESC LIMIT 1')
            ).scalar()
            == 'CONDITION_CHANGE'
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        assert (
            connection.execute(text('SELECT sql FROM engine.automation_functions')).scalar()
            == previous.CANONICAL_FUNCTION_SQL['inventory_update_log']
        )
        assert connection.execute(text('SELECT count(*) FROM wms.inventory_transaction_log')).scalar() == history_count
        assert trigger_ids() == before_triggers


def test_partial_change_preserves_identity_and_audit_and_replays_after_removal(condition_db):
    session = condition_db
    before = session.query(Inventory).one()
    source_id = before.id
    original = {
        key: getattr(before, key)
        for key in (
            'product_id',
            'owner_id',
            'location_id',
            'container_id',
            'lot_id',
            'receipt_id',
            'expiry_date',
            'creation_date',
            'last_moved',
        )
    }
    result = change(session)
    assert result['quantity'] == 3 and result['remaining_quantity'] == 97
    damaged = session.get(Inventory, result['inventory_id'])
    assert {key: getattr(damaged, key) for key in original} == original
    assert session.get(Inventory, source_id).quantity == 97
    assert damaged.quantity == 3 and damaged.condition_code == 'DAMAGED'
    logs = session.query(InventoryTransactionLog).filter_by(change_type='CONDITION_CHANGE').all()
    assert len(logs) == 2 and len({row.transaction_id for row in logs}) == 1
    assert sum(row.quantity_change for row in logs) == 0
    assert all(row.reason_code == 'DAMAGE' for row in logs)
    assert change(session, inventory_id=source_id) == result
    assert session.query(Inventory).count() == 2
    with pytest.raises(ValueError, match='different condition-change data'):
        change(session, inventory_id=source_id, quantity=4)
    session.delete(session.get(Inventory, result['inventory_id']))
    session.delete(session.get(Inventory, source_id))
    session.commit()
    assert change(session, inventory_id=source_id) == result


def test_damaged_layers_survive_movement_and_do_not_merge_with_good(condition_db):
    session = condition_db
    result = change(session)
    session.get(LocationTypes, 'BIN').merge_inventory_entries = True
    session.commit()
    service.merge_inventory_records('SOURCE')
    assert session.query(Inventory).count() == 2
    service.move_loose(
        'SOURCE', 'SKU', 'DEST', 2, owner_id='OWNER', from_container='TOTE', inventory_id=result['inventory_id']
    )
    assert session.query(Inventory.quantity).filter_by(location_id='DEST', condition_code='DAMAGED').scalar() == 2
    assert session.query(func.sum(Inventory.quantity)).scalar() == 100


def test_reserved_whole_line_can_be_blocked_but_cannot_be_picked_or_shipped(condition_db):
    session = condition_db
    reserve(session, 100)
    shipping.add_lines_from_containers('SHIP', container_ids=['TOTE'])
    result = change(session, quantity=100)
    from Web.models import Allocations

    allocation_id = session.query(Allocations.id).scalar()
    with pytest.raises(ValueError, match='blocked condition'):
        service.move_allocated(allocation_id, 100, 'DEST', auto_commit=False)
    session.rollback()
    with pytest.raises(ValueError, match='blocked condition'):
        shipping.ship_outbound_shipment('SHIP')
    session.rollback()
    allocator = importlib.import_module('Web.engine.allocation.allocate_orders')
    _, available = allocator._get_locked_inventory_available_quantity(result['inventory_id'], 'SKU', 'OWNER')
    assert available == 0
    assert session.query(Inventory.quantity).scalar() == 100


def test_partial_change_cannot_consume_reserved_quantity(condition_db):
    session = condition_db
    reserve(session, 99)
    with pytest.raises(ValueError, match='reserved stock'):
        change(session)
    assert session.query(Inventory.quantity).scalar() == 100
    assert session.query(InventoryTransactionLog).filter_by(change_type='CONDITION_CHANGE').count() == 0


def test_inactive_condition_keeps_restriction_and_can_be_released(condition_db):
    session = condition_db
    result = change(session)
    session.get(ConditionCode, 'DAMAGED').active = False
    session.commit()
    assert not conditions.is_fulfillable(session, session.get(Inventory, result['inventory_id']))
    with pytest.raises(ValueError, match='inactive'):
        change(session, request_id='another')
    change(
        session,
        inventory_id=result['inventory_id'],
        expected_condition_code='DAMAGED',
        condition_code='GOOD',
        quantity=3,
        request_id='release',
    )
    assert session.get(Inventory, result['inventory_id']).condition_code == 'GOOD'


def test_condition_release_does_not_release_location_hold(condition_db):
    from Web.models import LocationLocks, Locations

    session = condition_db
    reserve(session, 10)
    result = change(session, quantity=100)
    hold = LocationLocks(
        reason_code='DAMAGE', comment='Independent location hold', in_lock=False, out_lock=True, status='ACTIVE'
    )
    session.add(hold)
    session.flush()
    session.get(Locations, 'SOURCE').location_lock_id = hold.id
    session.commit()
    change(
        session,
        inventory_id=result['inventory_id'],
        expected_condition_code='DAMAGED',
        condition_code='GOOD',
        quantity=100,
        request_id='release',
    )
    allocator = importlib.import_module('Web.engine.allocation.allocate_orders')
    _, available = allocator._get_locked_inventory_available_quantity(result['inventory_id'], 'SKU', 'OWNER')
    assert available == 0
    shipping.add_lines_from_containers('SHIP', container_ids=['TOTE'], strict=False)
    with pytest.raises(ValueError, match='OUT lock'):
        shipping.ship_outbound_shipment('SHIP')


@pytest.mark.parametrize('subject', ['lot', 'container'])
def test_partial_change_rejects_reverse_lock_contention(condition_db, subject):
    from Web.models import Containers, InventoryLots

    session = condition_db
    lot = InventoryLots(product_id='SKU', owner_id='OWNER', lot_code='BATCH')
    session.add(lot)
    session.flush()
    row = session.query(Inventory).one()
    row.lot_id = lot.id
    session.commit()
    model, identity = (InventoryLots, lot.id) if subject == 'lot' else (Containers, 'TOTE')
    with Session(bind=session.get_bind()) as editor:
        editor.query(model).filter_by(id=identity).with_for_update().one()
        # An inspection already holds the stock row; reverse locks must fail
        # promptly rather than deadlock against another stock writer.
        session.execute(text("SET LOCAL lock_timeout = '2s'"))
        session.query(Inventory).with_for_update().one()
        with pytest.raises(ValueError, match='being changed'):
            change(session, auto_commit=False)
        editor.rollback()
    assert session.query(Inventory).count() == 1
    assert session.query(Inventory.quantity).scalar() == 100
    assert session.query(InventoryTransactionLog).filter_by(change_type='CONDITION_CHANGE').count() == 0


def test_concurrent_retry_splits_once(condition_db):
    session = condition_db
    inventory_id = session.query(Inventory.id).scalar()
    session.remove()

    def run():
        try:
            return change(session, inventory_id=inventory_id)
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run), pool.submit(run)]
        results = [future.result(timeout=15) for future in futures]
    assert results[0] == results[1]
    assert session.query(Inventory).count() == 2
    assert session.query(func.sum(Inventory.quantity)).scalar() == 100


def test_count_keys_separate_conditions_and_old_clients_fail_safely(condition_db):
    from Web.engine.counts import service as counts

    session = condition_db
    change(session)
    keys = counts._build_expected_quantity_by_key('SOURCE')
    assert sorted((key[7], qty) for key, qty in keys.items()) == [('DAMAGED', 3), ('GOOD', 97)]
    with pytest.raises(counts.CountSubmissionValidationError, match='condition_code'):
        counts.submit_location_count(
            location_id='SOURCE',
            counted_by_user_id=1,
            create_task_if_missing=False,
            lines=[dict(product_id='SKU', owner_id='OWNER', counted_quantity=100)],
        )


def test_condition_api_requires_authorization_and_returns_split_result(condition_db, monkeypatch):
    from flask import Flask, g
    from flask_smorest import Api
    from Web.api import auth_utils, inventory

    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Conditions', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    Api(app).register_blueprint(inventory.blp)
    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', lambda: True)
    stock_id = condition_db.query(Inventory.id).scalar()
    authorized = [False]

    @app.before_request
    def integration_actor():
        if authorized[0]:
            g.api_key_name = 'condition-test'

    client = app.test_client()
    payload = {
        'condition_change': dict(
            condition_code='DAMAGED',
            quantity=3,
            expected_condition_code='GOOD',
            reason_code='DAMAGE',
            request_id='api-1',
        )
    }
    assert client.patch(f'/api/inventory/{stock_id}', json=payload).status_code == 403
    authorized[0] = True
    monkeypatch.setattr(
        inventory,
        '_load_inventory_rows_by_ids',
        lambda ids: [dict(id=ids[0], condition_code=condition_db.get(Inventory, ids[0]).condition_code)],
    )
    response = client.patch(f'/api/inventory/{stock_id}', json=payload)
    assert response.status_code == 200, response.json
    assert response.json['data']['condition_code'] == 'DAMAGED'
    assert response.json['condition_change']['remaining_quantity'] == 97


def test_damaged_receipt_keeps_explicit_condition(condition_db):
    from Web.engine.receiving.service import receive

    receipt = receive('OTHER', 4, 'DEST', owner_id='OWNER', condition_code='DAMAGED')
    assert receipt.received_attributes['condition_code'] == 'DAMAGED'
    assert condition_db.query(Inventory).filter_by(receipt_id=receipt.id).one().condition_code == 'DAMAGED'


def test_count_reconciles_only_the_damaged_layer(condition_db):
    from Web.engine.counts import service as counts
    from Web.models import CountResult, CountSubmission, GlobalSettings, Locations, ReasonCodeType, ReasonCodeTypeLink

    session = condition_db
    change(session)
    with session.get_bind().begin() as connection:
        for model in (CountResult, CountSubmission, ReasonCodeType, ReasonCodeTypeLink):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    session.add_all(
        [
            LocationTypes(id='SUSPENSE', allow_negative_inventory=True),
            Locations(id='SUSPENSE', location_type_id='SUSPENSE'),
            GlobalSettings(key=service.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value='SUSPENSE'),
            ReasonCodeType(code='ADJUSTMENT_NEGATIVE', description='Negative adjustment'),
            ReasonCodeTypeLink(reason_code='DAMAGE', type_code='ADJUSTMENT_NEGATIVE'),
        ]
    )
    session.commit()
    lines = [
        dict(
            product_id='SKU',
            owner_id='OWNER',
            container_id='TOTE',
            expiry_date='2027-01-01',
            condition_code=code,
            counted_quantity=qty,
        )
        for code, qty in [('GOOD', 97), ('DAMAGED', 2)]
    ]
    result = counts.submit_location_count(
        location_id='SOURCE',
        counted_by_user_id=1,
        count_mode='COUNT',
        reason_code='DAMAGE',
        create_task_if_missing=False,
        lines=lines,
    )
    assert result['summary']['posted_lines'] == 1
    assert session.get(CountSubmission, result['submission_id']) is not None
    assert session.query(Inventory.quantity).filter_by(condition_code='GOOD', location_id='SOURCE').scalar() == 97
    assert session.query(Inventory.quantity).filter_by(condition_code='DAMAGED', location_id='SOURCE').scalar() == 2
    assert session.query(Inventory.quantity).filter_by(condition_code='DAMAGED', location_id='SUSPENSE').scalar() == 1


def test_inspection_can_apply_condition_and_continue_with_updated_snapshot(condition_db):
    from Web.engine.inspection import service as inspection
    from Web.engine.inspection.definition import validate_profile
    from Web.models import Inspections, InspectionResults

    session = condition_db
    with session.get_bind().begin() as connection:
        for model in (Inspections, InspectionResults):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    profile = validate_profile(
        {
            'id': 'DAMAGE',
            'name': 'Damage',
            'steps': [
                {
                    'step_code': 'block',
                    'step_type': 'ACTION',
                    'label': 'Block stock',
                    'configuration': {'action': 'SET_CONDITION', 'condition_code': 'DAMAGED', 'reason_code': 'DAMAGE'},
                },
                {
                    'step_code': 'outcome',
                    'step_type': 'ACTION',
                    'label': 'Record outcome',
                    'configuration': {'action': 'SET_OUTCOME', 'outcome': 'DAMAGED'},
                },
            ],
        }
    )
    stock = session.query(Inventory).one()
    entry = Inspections(
        inspection_profile_id='DAMAGE',
        context='QC',
        product_id=stock.product_id,
        owner_id=stock.owner_id,
        inventory_id=stock.id,
        quantity=stock.quantity,
        subject_snapshot=inspection.stock_snapshot(stock),
        profile_snapshot=profile,
        request_key='inspection',
    )
    session.add(entry)
    session.flush()
    for step in profile['steps']:
        session.add(
            InspectionResults(
                inspection_id=entry.id,
                step_code=step['step_code'],
                step_type=step['step_type'],
                sequence=step['sequence'],
                result={},
            )
        )
    session.commit()
    payload = dict(step_code='block', revision=0, request_key='block-1')
    result = inspection.submit(entry.id, payload)
    session.commit()
    assert result['subject']['condition_code'] == 'DAMAGED'
    assert result['subject']['original']['condition_code'] == 'GOOD'
    assert inspection.submit(entry.id, payload)['revision'] == result['revision']
    result = inspection.submit(
        entry.id, dict(step_code='outcome', revision=result['revision'], request_key='outcome-1')
    )
    result = inspection.submit(
        entry.id, dict(step_code='__finish__', revision=result['revision'], request_key='finish')
    )
    session.commit()
    assert result['status'] == 'COMPLETED'


@pytest.mark.parametrize('data_kind', ['stock', 'configuration'])
def test_migration_backfill_configuration_guards_and_safe_downgrade(condition_db, data_kind):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy.exc import DBAPIError
    from Web.models import CountResult

    session = condition_db
    bind = session.get_bind()
    session.remove()
    migration = importlib.import_module('Web.alembic.versions.20260925_120001_add_stock_conditions')
    with bind.begin() as connection:
        connection.execute(CreateTable(CountResult.__table__, include_foreign_key_constraints=[]))
        for table, column in [
            ('inventory', 'condition_code'),
            ('count_results', 'condition_code'),
            ('outbound_shipment_lines', 'condition_code_snapshot'),
        ]:
            connection.execute(text(f'ALTER TABLE wms.{table} DROP COLUMN {column}'))
        connection.execute(text('DROP TABLE wms.condition_codes'))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert connection.execute(text("SELECT condition_code FROM wms.inventory")).scalar() == 'GOOD'
    for sql in [
        "UPDATE wms.condition_codes SET allocatable=true WHERE code='DAMAGED'",
        "UPDATE wms.condition_codes SET active=false WHERE code='GOOD'",
        "DELETE FROM wms.condition_codes WHERE code='DAMAGED'",
    ]:
        with pytest.raises(DBAPIError):
            with bind.begin() as connection:
                connection.execute(text(sql))
    if data_kind == 'stock':
        change(session)
    else:
        session.add(ConditionCode(code='REVIEW', description='Awaiting review', allocatable=False))
        session.commit()
    session.remove()
    with pytest.raises(DBAPIError, match='rollback would lose'):
        with bind.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()


def test_fresh_metadata_install_seeds_and_protects_condition_codes(condition_db):
    from sqlalchemy.exc import DBAPIError

    bind = condition_db.get_bind()
    condition_db.remove()
    with bind.begin() as connection:
        connection.execute(text('DROP TABLE wms.condition_codes'))
        ConditionCode.__table__.create(connection)
        assert connection.execute(text('SELECT count(*) FROM wms.condition_codes')).scalar() == 2
    with pytest.raises(DBAPIError, match='cannot be changed'):
        with bind.begin() as connection:
            connection.execute(text("UPDATE wms.condition_codes SET allocatable=false WHERE code='GOOD'"))


def test_catalog_queries_and_form_request_preserve_exact_quantity(condition_db):
    from Web.api.inventory import ConditionChangeSchema
    from Web.page_system.config_validator import ConfigValidator
    from marshmallow import ValidationError

    session = condition_db
    change(session)
    session.get(LocationTypes, 'BIN').pick_from = True
    session.flush()
    root = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog/pages'
    schema = session.get_bind().get_execution_options()['schema_translate_map']['wms']
    session.execute(text(f'SET LOCAL search_path TO {schema}, public'))
    for name, folder in [
        ('stock_conditions', 'inventory'),
        ('inventory_conditions', 'inventory'),
        ('inventory_by_location', 'inventory'),
        ('inventory_by_product', 'inventory'),
        ('itl', 'inventory'),
        ('condition_codes', 'condition-codes'),
    ]:
        config = json.loads((root / folder / f'{name}.json').read_text())
        assert ConfigValidator.validate_config(config, 'Table')[0]
        params = {key: value.get('default') for key, value in config.get('parameters', {}).items()}
        rows = session.execute(text(config['elements']['table']['sql']), params).mappings().all()
        assert rows
        if name == 'inventory_conditions':
            assert sorted((r['condition_code'], r['available_quantity']) for r in rows) == [
                ('DAMAGED', 0),
                ('GOOD', 97),
            ]
            for code, expected in [('GOOD', [97]), ('DAMAGED', [3]), ('UNKNOWN', [])]:
                filtered = session.execute(text(config['elements']['table']['sql']),
                                           dict(params, condition_code=code)).mappings().all()
                assert [r['quantity'] for r in filtered] == expected
                assert all(r['condition_code'] == code for r in filtered)
        if name == 'stock_conditions':
            totals = {r['code']: r for r in rows}
            assert totals['GOOD']['quantity'] == 97
            assert totals['GOOD']['available_quantity'] == 97
            assert totals['DAMAGED']['quantity'] == 3
            assert totals['DAMAGED']['available_quantity'] == 0
            assert all(r['stock_lines'] == r['products'] == 1 for r in rows)
            link = config['elements']['table']['columns']['code']['link']
            assert link['link_page'] == 'inventory_conditions'
            assert link['parameters']['condition_code']['value'] == 'code'
            session.add(ConditionCode(code='AWAITING_INSPECTION', description='Awaiting inspection',
                                      active=True, allocatable=False))
            session.flush()
            empty = next(r for r in session.execute(text(config['elements']['table']['sql'])).mappings()
                         if r['code'] == 'AWAITING_INSPECTION')
            assert empty['quantity'] == empty['stock_lines'] == empty['available_quantity'] == 0
    config = json.loads((root / 'inventory/inventory_change_condition.json').read_text())
    valid, errors = ConfigValidator.validate_config(config, 'Form')
    assert valid, errors
    row = session.query(Inventory).filter_by(condition_code='GOOD').one()
    values = dict(session.execute(text(config['load_sql']), {'inventory_id': row.id}).mappings().one())
    values.update(condition_code='DAMAGED', reason_code='DAMAGE', quantity=2.5)
    request = session.execute(text(config['form_structure'][-1]['action']['sql']), values).mappings().one()
    # The form must not round a fractional quantity before API validation.
    with pytest.raises(ValidationError):
        ConditionChangeSchema().load(request['condition_change'])
