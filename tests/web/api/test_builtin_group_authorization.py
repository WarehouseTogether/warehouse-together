"""Exercise the four release groups through real session and handset auth."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.web.api.test_operational_authorization import (
    operational_app, submit, exercise_operation, install_process,
)
from Web.api import (
    allocation_templates_engine, client_owner, containers, equipment, inspections,
    lifecycle, locations, printing, production, products, tasks,
)
from Web.database import db
from Web.engine.printing import service as printing_service
from Web.models import APIKey, HandsetProcessInstalls, Role, User
from Web.api.auth_utils import pbkdf2_sha256


GROUPS = ('admin', 'superuser', 'operative', 'stock_control')


@pytest.fixture
def group_app(operational_app):
    for blueprint in (
        products.blp, client_owner.blp, inspections.blp, printing.blp,
        production.boms_blp, production.work_orders_blp, allocation_templates_engine.blp,
    ):
        operational_app.register_blueprint(blueprint)
    return operational_app


@pytest.mark.parametrize('role', GROUPS)
@pytest.mark.parametrize('handset', [False, True])
@pytest.mark.parametrize('operation', ['ship', 'load', 'bulk_move', 'count', 'adjust', 'lock', 'unlock'])
def test_daily_and_stock_control_boundaries(group_app, monkeypatch, role, handset, operation):
    response, mutate = exercise_operation(group_app, monkeypatch, operation, role, handset=handset)
    permitted = role != 'operative' or operation in {'ship', 'load', 'bulk_move'}
    if permitted:
        assert response.status_code not in {401, 403}, response.json
        mutate.assert_called_once()
    else:
        assert response.status_code == 403
        mutate.assert_not_called()


SETUP_EDITS = (
    (products, 'UOM', '/api/uoms/EA', 'name', 'New name'),
    (client_owner, 'Clients', '/api/clients/CLIENT', 'name', 'New name'),
    (client_owner, 'Owners', '/api/owners/OWNER', 'name', 'New name'),
    (locations, 'Locations', '/api/locations/BIN', 'sort_sequence', 20),
    (locations, 'LocationTypes', '/api/location-types/BIN', 'name', 'New name'),
    (equipment, 'EquipmentTypes', '/api/equipment-types/TROLLEY', 'name', 'New name'),
    (containers, 'ContainerTypes', '/api/container-types/TOTE', 'name', 'New name'),
)


@pytest.mark.parametrize('role', GROUPS)
@pytest.mark.parametrize('handset', [False, True])
@pytest.mark.parametrize('module,model,path,field,value', SETUP_EDITS)
def test_setup_changes_require_superuser_or_admin_and_denial_preserves_record(
    group_app, monkeypatch, role, handset, module, model, path, field, value,
):
    record = SimpleNamespace(id='EXISTING', code='EA', name='Original', sort_sequence=10)
    before = vars(record).copy()
    query = Mock()
    query.get.return_value = record
    monkeypatch.setattr(module, model, SimpleNamespace(query=query))
    commit = Mock()
    monkeypatch.setattr(db.session, 'commit', commit)
    response = submit(group_app, path, {field: value}, role, method='PATCH', handset=handset)
    if role in {'admin', 'superuser'}:
        assert response.status_code == 200, response.json
        assert getattr(record, field) == value
        commit.assert_called_once()
    else:
        assert response.status_code == 403, response.json
        assert vars(record) == before
        query.get.assert_not_called()
        commit.assert_not_called()


@pytest.mark.parametrize('role', GROUPS)
@pytest.mark.parametrize('handset', [False, True])
@pytest.mark.parametrize('configuration', [False, True])
def test_qc_execution_and_configuration_have_distinct_boundaries(
    group_app, monkeypatch, role, handset, configuration,
):
    function = 'save_profile' if configuration else 'start'
    mutate = Mock(side_effect=ValueError('Authorized QC boundary reached'))
    monkeypatch.setattr(inspections.service, function, mutate)
    path = '/api/inspections/profiles' if configuration else '/api/inspections'
    response = submit(group_app, path, {'inventory_id': 1}, role, handset=handset)
    allowed = role in {'admin', 'superuser'} or (role == 'stock_control' and not configuration)
    assert response.status_code == (400 if allowed else 403), response.json
    if allowed:
        mutate.assert_called_once()
    else:
        mutate.assert_not_called()


@pytest.mark.parametrize('role', GROUPS)
@pytest.mark.parametrize('handset', [False, True])
def test_bom_configuration_boundary(group_app, monkeypatch, role, handset):
    mutate = Mock(side_effect=ValueError('Authorized BOM boundary reached'))
    monkeypatch.setattr(production.service, 'create_bom', mutate)
    response = submit(group_app, '/api/boms', {}, role, handset=handset)
    assert response.status_code == (400 if role in {'admin', 'superuser'} else 403), response.json
    assert mutate.call_count == (1 if role in {'admin', 'superuser'} else 0)


@pytest.mark.parametrize('role', GROUPS)
@pytest.mark.parametrize('handset', [False, True])
def test_allocation_template_setup_boundary(group_app, monkeypatch, role, handset):
    record = SimpleNamespace(description='Original')
    record.to_dict = lambda: {'id': 1, 'code': 'TEMPLATE', 'description': record.description}
    query = Mock()
    query.get.return_value = record
    monkeypatch.setattr(allocation_templates_engine, 'AllocationTemplates', SimpleNamespace(query=query))
    response = submit(group_app, '/api/engine/allocation-templates/1', {'description': 'Changed'}, role, method='PATCH', handset=handset)
    allowed = role in {'admin', 'superuser'}
    assert response.status_code == (200 if allowed else 403), response.json
    assert record.description == ('Changed' if allowed else 'Original')
    assert query.get.call_count == (1 if allowed else 0)


@pytest.mark.parametrize('role', GROUPS)
def test_system_configuration_stays_admin_only(group_app, monkeypatch, role):
    mutate = Mock(side_effect=ValueError('Authorized system boundary reached'))
    monkeypatch.setattr(lifecycle, 'reset_lifecycle_config', mutate)
    response = submit(group_app, '/api/lifecycle/config/reset', {}, role)
    assert response.status_code == (400 if role == 'admin' else 403), response.json
    assert mutate.call_count == (1 if role == 'admin' else 0)


@pytest.mark.parametrize('operation,script', [
    ('count', 'Stock/location_count.py'),
    ('adjust', 'Stock/inventory_adjustment.py'),
    ('qc', 'Inspection/inspect_stock.py'),
])
def test_old_builtin_process_assignments_do_not_elevate_operative_but_custom_grants_work(
    group_app, monkeypatch, operation, script,
):
    install_process(script)
    install = db.session.query(HandsetProcessInstalls).one()
    install.roles.append(db.session.query(Role).filter_by(name='operative').one())
    db.session.commit()
    for role in ('operative', 'custom_operator'):
        if operation == 'qc':
            mutate = Mock(side_effect=ValueError('Authorized QC boundary reached'))
            monkeypatch.setattr(inspections.service, 'start', mutate)
            response = submit(group_app, '/api/inspections', {'inventory_id': 1}, role, handset=True)
        else:
            response, mutate = exercise_operation(group_app, monkeypatch, operation, role, handset=True)
        if role == 'operative':
            assert response.status_code == 403
            mutate.assert_not_called()
        else:
            assert response.status_code not in {401, 403}, response.json
            mutate.assert_called_once()


@pytest.mark.parametrize('role', GROUPS)
def test_only_superuser_and_admin_are_task_supervisors(group_app, role):
    with group_app.test_request_context():
        from flask import g
        user = db.session.query(User).filter_by(email=f'{role}@example.test').one()
        g.audit_actor = {'user_id': user.id}
        assert tasks._task_supervisor() is (role in {'admin', 'superuser'})


@pytest.mark.parametrize('task_type', ['COUNT', 'COUNT_CHECK', 'UNKNOWN'])
def test_operative_move_permission_does_not_grant_stock_control_or_unknown_tasks(group_app, monkeypatch, task_type):
    task = SimpleNamespace(task_type=task_type, id=1, status='RELEASED', user_id=None)
    query = Mock()
    query.filter.return_value.with_for_update.return_value.all.return_value = [task]
    monkeypatch.setattr(tasks, 'TaskHeader', SimpleNamespace(query=query, id=tasks.TaskHeader.id))
    guard = Mock()
    monkeypatch.setattr(tasks, 'assert_task_wave_released', guard)
    response = submit(group_app, '/api/tasks/claim', {'task_ids': [1]}, 'operative', handset=True)
    assert response.status_code == 403, response.json
    assert (task.status, task.user_id) == ('RELEASED', None)
    guard.assert_not_called()


def restricted_printable(monkeypatch):
    page = SimpleNamespace(name='QC label', roles=[
        db.session.query(Role).filter_by(name=role).one() for role in ('stock_control', 'superuser')
    ])
    monkeypatch.setattr(printing_service, 'get_live_page_config', Mock(return_value=(page, object(), {})))
    render = Mock(return_value={'zpl': '^XA^XZ'})
    printer = SimpleNamespace(id=1, code='LABEL', name='Label')
    queue = Mock(return_value=SimpleNamespace(id=1, status='QUEUED', copies=1, printer=printer))
    monkeypatch.setattr(printing_service, 'render_label_page_to_zpl', render)
    monkeypatch.setattr(printing_service, 'resolve_printer', Mock(return_value=printer))
    monkeypatch.setattr(printing_service, 'queue_raw_print_job', queue)
    return render, queue


def test_printing_global_key_does_not_override_handset_page_denial(group_app, monkeypatch):
    db.session.add(APIKey(name='printing', key_hash=pbkdf2_sha256.hash('print-key'), is_active=True))
    db.session.commit()
    for role in ('operative', None):
        render, queue = restricted_printable(monkeypatch)
        queue.return_value.to_dict = lambda: {'id': 1, 'status': 'queued', 'copies': 1}
        response = submit(group_app, '/api/print-jobs', {'printer_code': 'LABEL', 'page_name': 'QC label'}, role, handset=True, headers={'X-API-Key': 'print-key'})
        assert response.status_code == (403 if role else 201), response.json
        assert render.call_count == (0 if role else 1)
        assert queue.call_count == (0 if role else 1)
