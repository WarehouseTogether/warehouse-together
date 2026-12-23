"""Operational routes must authorize the actual principal before changing stock.

Only authentication tables exist in this database. Domain functions are stopped
at a sentinel, so these tests cannot create orders, move stock or dispatch work.
"""
import re
from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask
from flask_smorest import Api
import pytest
from werkzeug.exceptions import ImATeapot

from Web.api import (
    auth_utils, allocations, containers, counts, inbound_orders,
    inbound_shipments, inventory, journeys, lifecycle, outbound_shipments,
    replenishments, tasks, waves, locations, equipment,
)
from Web.database import db
from Web.engine.allocation import requests as allocation_requests
from Web.models import (
    APIKey, User, Role, RolesUsers, HandsetProcesses, HandsetProcessInstalls,
    HandsetProcessInstallRoles,
)


MODULES = (
    allocations, containers, counts, inbound_orders, inbound_shipments,
    inventory, journeys, lifecycle, outbound_shipments,
    replenishments, tasks, waves, locations, equipment,
)
ROLES = ("viewer", "shipper", "receiver", "picker", "packer", "replenisher",
         "inventory_controller", "supervisor", "admin", "custom_operator",
         "superuser", "operative", "stock_control")


@pytest.fixture
def operational_app(monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY="operational-test-only", API_TITLE="Permissions",
        API_VERSION="v1", OPENAPI_VERSION="3.0.2", SQLALCHEMY_DATABASE_URI="sqlite://",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    api = Api(app)
    for module in MODULES:
        api.register_blueprint(module.blp)
    monkeypatch.setattr(auth_utils, "current_user", SimpleNamespace(is_authenticated=False))
    with app.app_context():
        with db.engine.begin() as connection:
            connection.connection.driver_connection.create_function("set_config", 3, lambda name, value, local: value)
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS engine")
            db.metadata.create_all(connection, tables=[
                Role.__table__, User.__table__, RolesUsers.__table__, APIKey.__table__,
                HandsetProcesses.__table__, HandsetProcessInstalls.__table__,
                HandsetProcessInstallRoles.__table__,
            ])
        for index, name in enumerate((*ROLES, "no_roles"), 1):
            db.session.add(User(
                id=index, email=f"{name}@example.test", password="unused", active=True,
                fs_uniquifier=f"operational-{index}", handset_token=f"token-{name}",
                roles=[] if name == "no_roles" else [Role(id=index, name=name)],
            ))
        db.session.commit()
        yield app
        db.session.remove()
        db.engine.dispose()


def submit(app, path, payload, role=None, *, method="POST", handset=False, headers=None):
    client = app.test_client()
    headers = dict(headers or {})
    if role:
        if handset:
            headers["X-Handset-Token"] = f"token-{role}"
        else:
            with client.session_transaction() as session:
                session["_user_id"] = str((*ROLES, "no_roles").index(role) + 1)
    return client.open(path, method=method, json=payload, headers=headers)


def install_process(script, *, install_active=True, process_active=True):
    role = db.session.query(Role).filter_by(name="custom_operator").one()
    db.session.add(HandsetProcessInstalls(
        id=1, display_name="Authorized process", active=install_active,
        process=HandsetProcesses(id=1, name="Operation", script_location=script, active=process_active),
        roles=[role],
    ))
    db.session.commit()


@pytest.mark.parametrize("role", [None, "no_roles", "viewer"])
@pytest.mark.parametrize("handset", [False, True])
def test_all_mutation_routes_deny_before_domain_or_payload_processing(operational_app, role, handset):
    checked = []
    for rule in operational_app.url_map.iter_rules():
        if rule.endpoint.startswith(("locations.", "equipment.")) and not (
            rule.rule.startswith("/api/location-locks")
            or rule.rule.endswith(("/log-on", "/log-off"))
        ):
            continue  # Master-data maintenance is outside this operation policy.
        if rule.rule == "/api/lifecycle/config/validate":
            continue  # Read-only preview, not a mutation.
        for method in rule.methods & {"POST", "PUT", "PATCH", "DELETE"}:
            path = re.sub(r"<int:[^>]+>", "1", rule.rule)
            path = re.sub(r"<[^>]+>", "REVIEW-SYNTHETIC", path)
            response = submit(operational_app, path, {}, role, method=method, handset=handset)
            assert response.status_code == (401 if role is None else 403), (method, path, response.get_json())
            checked.append((method, path))
    assert len(checked) >= 40  # Ensure the complete registered mutation surface was exercised.


# Valid requests stop at the domain service so the role/process boundary is
# exercised independently of operational data and inventory side effects.
OPERATIONS = {
    "create_shipment": (outbound_shipments, "create_outbound_shipment", "/api/outbound-shipments", {"reference": "S"}, "shipper", "Shipping/create_outbound_shipment.py"),
    "add_shipment_lines": (outbound_shipments, "add_lines_from_containers", "/api/outbound-shipments/S/lines", {"container_ids": ["C"]}, "shipper", "Shipping/add_containers_to_shipment.py"),
    "ship": (outbound_shipments, "ship_outbound_shipment", "/api/outbound-shipments/S/ship", {}, "shipper", "Shipping/ship_outbound_shipment.py"),
    "plan_journey": (journeys, "create_journey", "/api/journeys", {"reference": "J"}, "shipper", None),
    "load": (journeys, "load_journey_container", "/api/journeys/J/container-movements", {"action": "LOAD", "container_id": "C"}, "shipper", "Shipping/directed_loading.py"),
    "unload": (journeys, "unload_journey_container", "/api/journeys/J/container-movements", {"action": "UNLOAD", "container_id": "C", "to_location_id": "DOCK"}, "shipper", "Shipping/directed_loading.py"),
    "open_loading": (journeys, "transition_journey", "/api/journeys/J/transitions", {"action": "START_LOADING"}, "shipper", "Shipping/directed_loading.py"),
    "close_loading": (journeys, "transition_journey", "/api/journeys/J/transitions", {"action": "CLOSE_LOADING"}, "shipper", "Shipping/directed_loading.py"),
    "dispatch": (journeys, "transition_journey", "/api/journeys/J/transitions", {"action": "DISPATCH"}, "shipper", None),
    "allocate": (allocation_requests, "execute_queue", "/api/allocations/executions", {}, "inventory_controller", None),
    "replenish": (replenishments, "generate_min_max_replenishments", "/api/replenishments/generate-min-max", {}, "inventory_controller", None),
    "count": (counts, "submit_location_count", "/api/counts/location/submit", {"location_id": "BIN", "counted_by_user_id": 1, "lines": []}, "inventory_controller", "Stock/location_count.py"),
    "adjust": (inventory, "adjust_inventory", "/api/inventory/adjust", {"product_id": "SKU", "location_id": "BIN", "owner_id": "OWNER", "quantity_change": -1, "reason_code": "DAMAGE", "reconciliation_mode": "DIRECT"}, "inventory_controller", "Stock/inventory_adjustment.py"),
    "bulk_move": (containers, "move_containers", "/api/containers/movements", {"container_ids": ["C"], "to_location_id": "BIN"}, "inventory_controller", "Move/move_lp.py"),
    "lock": (locations, "apply_location_lock", "/api/location-locks", {"location_ids": ["BIN"], "in_lock": False, "out_lock": True, "reason_code": "DAMAGE", "comment": "Recall"}, "inventory_controller", None),
    "unlock": (locations, "unlock_locations", "/api/location-locks/release", {"location_ids": ["BIN"]}, "inventory_controller", None),
}


def exercise_operation(app, monkeypatch, operation, role, *, handset=False, headers=None):
    module, function, path, payload, _, _ = OPERATIONS[operation]
    engine = Mock(side_effect=ValueError("authorized operation reached"))
    monkeypatch.setattr(module, function, engine)
    monkeypatch.setattr(containers, "assert_container_not_loaded_on_journey", Mock())
    response = submit(app, path, payload, role, handset=handset, headers=headers)
    return response, engine


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("handset", [False, True])
@pytest.mark.parametrize("access", ["own_role", "supervisor", "admin", "viewer"])
def test_domain_operations_require_the_correct_role(operational_app, monkeypatch, operation, handset, access):
    role = OPERATIONS[operation][4] if access == "own_role" else access
    response, engine = exercise_operation(operational_app, monkeypatch, operation, role, handset=handset)
    if role == "viewer":
        assert response.status_code == 403
        engine.assert_not_called()
    else:
        assert response.status_code not in {401, 403}, response.get_json()
        engine.assert_called_once()


@pytest.mark.parametrize("operation", [key for key, value in OPERATIONS.items() if value[5]])
@pytest.mark.parametrize("install_active,process_active", [(True, True), (False, True), (True, False)])
def test_custom_handset_groups_retain_only_active_assigned_operations(operational_app, monkeypatch, operation, install_active, process_active):
    install_process(OPERATIONS[operation][5], install_active=install_active, process_active=process_active)
    response, engine = exercise_operation(operational_app, monkeypatch, operation, "custom_operator", handset=True)
    if install_active and process_active:
        assert response.status_code not in {401, 403}, response.get_json()
        engine.assert_called_once()
    else:
        assert response.status_code == 403
        engine.assert_not_called()


@pytest.mark.parametrize("operation", ["ship", "dispatch", "plan_journey", "adjust", "allocate"])
def test_loading_assignment_does_not_grant_shipping_or_unrelated_stock_permissions(operational_app, monkeypatch, operation):
    install_process("Shipping/directed_loading.py")
    response, engine = exercise_operation(operational_app, monkeypatch, operation, "custom_operator", handset=True)
    assert response.status_code == 403
    engine.assert_not_called()


@pytest.mark.parametrize("operation", OPERATIONS)
def test_integration_keys_work_but_cannot_override_a_logged_in_viewer(operational_app, monkeypatch, operation):
    db.session.add(APIKey(name="integration", key_hash=auth_utils.pbkdf2_sha256.hash("test-key"), is_active=True))
    db.session.commit()
    headers = {"X-API-Key": "test-key"}
    denied, denied_engine = exercise_operation(operational_app, monkeypatch, operation, "viewer", headers=headers)
    assert denied.status_code == 403
    denied_engine.assert_not_called()
    allowed, allowed_engine = exercise_operation(operational_app, monkeypatch, operation, None, headers=headers)
    assert allowed.status_code not in {401, 403}, allowed.get_json()
    allowed_engine.assert_called_once()


@pytest.mark.parametrize("task_type", ["COUNT", "REPLENISHMENT", "MOVE"])
def test_picker_cannot_claim_other_operational_task_types(operational_app, monkeypatch, task_type):
    task = SimpleNamespace(task_type=task_type, id=1, status="RELEASED", user_id=None)
    query = Mock()
    query.filter.return_value.with_for_update.return_value.all.return_value = [task]
    monkeypatch.setattr(tasks, "TaskHeader", SimpleNamespace(query=query, id=tasks.TaskHeader.id))
    guard = Mock()
    monkeypatch.setattr(tasks, "assert_task_wave_released", guard)
    response = submit(operational_app, "/api/tasks/claim", {"task_ids": [1]}, "picker")
    assert response.status_code == 403, response.get_json()
    guard.assert_not_called()
    assert task.status == "RELEASED"


def test_receiver_cannot_create_return_authorizations(operational_app, monkeypatch):
    create = Mock()
    monkeypatch.setattr(inbound_orders, "create_order_with_lines", create)
    response = submit(operational_app, "/api/inbound-orders", {"id": "RMA", "owner_id": "OWNER", "type": "CUSTOMER_RETURN"}, "receiver")
    assert response.status_code == 403, response.get_json()
    create.assert_not_called()


def test_purchase_order_close_assignment_cannot_edit_owner(operational_app):
    install_process("Receive/close_purchase_order.py")
    response = submit(operational_app, "/api/inbound-orders/PO", {"owner_id": "OTHER"}, "custom_operator", method="PATCH", handset=True)
    assert response.status_code == 403


def test_picker_cannot_release_wave(operational_app, monkeypatch):
    update = Mock()
    monkeypatch.setattr(waves, "change_status", update)
    response = submit(operational_app, "/api/waves/1/status", {"status": "RELEASED"}, "picker", method="PATCH")
    assert response.status_code == 403
    update.assert_not_called()


def test_trolley_assignment_does_not_grant_pick_execution(operational_app, monkeypatch):
    install_process("Picking/trolley_scan_and_link_containers.py")
    complete = Mock()
    monkeypatch.setattr(tasks, "complete_pick_steps_batch", complete)
    response = submit(operational_app, "/api/task-details/complete-batch", {}, "custom_operator", handset=True)
    assert response.status_code == 403
    complete.assert_not_called()


@pytest.mark.parametrize("handset", [False, True])
@pytest.mark.parametrize("action", ["log-on", "log-off"])
def test_equipment_operator_cannot_impersonate_another_user(operational_app, monkeypatch, action, handset):
    query = Mock()
    monkeypatch.setattr(equipment, "Equipment", SimpleNamespace(query=query))
    response = submit(operational_app, f"/api/equipment/TROLLEY/{action}", {"user_id": 2}, "picker", handset=handset)
    assert response.status_code == 403
    query.with_for_update.assert_not_called()


@pytest.mark.parametrize("action", ["log-on", "log-off"])
@pytest.mark.parametrize("actor", ["picker", "supervisor", "custom_operator", "integration"])
def test_authorized_equipment_users_and_explicit_supervisor_assignment(operational_app, monkeypatch, action, actor):
    if actor == "custom_operator":
        install_process("Utilities/Change_Equipment.py")
    if actor == "integration":
        db.session.add(APIKey(name="integration", key_hash=auth_utils.pbkdf2_sha256.hash("test-key"), is_active=True))
        db.session.commit()
    target_id = ROLES.index("picker") + 1 if actor in {"supervisor", "integration"} else ROLES.index(actor) + 1
    equipment_row = SimpleNamespace(
        id="TROLLEY", active=True,
        current_user_id=target_id if action == "log-off" else None,
    )
    query = Mock()
    query.with_for_update.return_value.get.return_value = equipment_row
    monkeypatch.setattr(equipment, "Equipment", SimpleNamespace(query=query))
    response = submit(
        operational_app, f"/api/equipment/TROLLEY/{action}", {"user_id": target_id},
        None if actor == "integration" else actor, handset=actor == "custom_operator",
        headers={"X-API-Key": "test-key"} if actor == "integration" else None,
    )
    assert response.status_code == 200, response.get_json()
    assert equipment_row.current_user_id == (target_id if action == "log-on" else None)


def test_equipment_logoff_without_user_id_does_not_release_another_operators_equipment(operational_app, monkeypatch):
    equipment_row = SimpleNamespace(id="TROLLEY", active=True, current_user_id=2)
    query = Mock()
    query.with_for_update.return_value.get.return_value = equipment_row
    monkeypatch.setattr(equipment, "Equipment", SimpleNamespace(query=query))
    response = submit(operational_app, "/api/equipment/TROLLEY/log-off", {}, "picker")
    assert response.status_code == 409
    assert equipment_row.current_user_id == 2


def test_container_picking_assignment_includes_its_composed_trolley_prerequisites(operational_app, monkeypatch):
    # Container_Picking calls trolley setup directly. This operator has only
    # that parent process, without picker/utility/trolley-helper assignments.
    install_process("Picking/Container_Picking.py")
    user_id = ROLES.index("custom_operator") + 1
    trolley = SimpleNamespace(id="TROLLEY", active=True, current_user_id=None)
    equipment_query = Mock()
    equipment_query.with_for_update.return_value.get.return_value = trolley
    monkeypatch.setattr(equipment, "Equipment", SimpleNamespace(query=equipment_query))
    response = submit(
        operational_app, "/api/equipment/TROLLEY/log-on", {"user_id": user_id},
        "custom_operator", handset=True,
    )
    assert response.status_code == 200, response.get_json()
    assert trolley.current_user_id == user_id

    # Stop at the first container-domain query after authorization/parsing.
    container_query = Mock()
    container_query.get.side_effect = ImATeapot("container creation reached")
    monkeypatch.setattr(containers, "Containers", SimpleNamespace(query=container_query))
    response = submit(
        operational_app, "/api/containers", {"id": "NEW-TOTE"},
        "custom_operator", handset=True,
    )
    assert response.status_code == 418, response.get_json()
    container_query.get.assert_called_once_with("NEW-TOTE")


@pytest.mark.parametrize("task_types", [
    ("PICK",), ("REPLENISHMENT",), ("MOVE",),
    ("PICK", "REPLENISHMENT"), ("PICK", "MOVE"),
])
@pytest.mark.parametrize("role", ["picker", "supervisor"])
def test_batch_completion_authorizes_every_locked_task_type_before_mutation(operational_app, monkeypatch, task_types, role):
    headers = [SimpleNamespace(id=index, task_type=kind) for index, kind in enumerate(task_types, 1)]
    details = [SimpleNamespace(id=index, task_header_id=index) for index in range(1, len(headers) + 1)]

    def locked_query(rows):
        query = Mock()
        for method in ("filter", "join", "distinct", "order_by", "with_for_update", "populate_existing"):
            getattr(query, method).return_value = query
        query.all.return_value = rows
        return query

    detail_query = locked_query(details)
    header_query = locked_query(headers)
    original_query = db.session.query

    def query(model, *args, **kwargs):
        if model is tasks.TaskDetail:
            return detail_query
        if model is tasks.TaskHeader:
            return header_query
        return original_query(model, *args, **kwargs)

    monkeypatch.setattr(db.session, "query", query)
    lock = Mock()
    monkeypatch.setattr(tasks, "lock_pick_commitments", lock)
    complete = Mock(return_value={"status": "completed"})
    monkeypatch.setattr(tasks, "complete_pick_steps_batch", complete)
    response = submit(
        operational_app, "/api/task-details/complete-batch",
        {"task_detail_ids": [detail.id for detail in details], "user_id": ROLES.index(role) + 1, "actual_qty": 1},
        role, handset=True,
    )
    permitted = role == "supervisor" or all(kind == "PICK" for kind in task_types)
    assert response.status_code == (200 if permitted else 403), response.get_json()
    assert complete.call_count == int(permitted)
    assert lock.call_count == int(permitted)
    assert detail_query.with_for_update.call_count == int(permitted)
    assert header_query.with_for_update.call_count == int(permitted)
    assert header_query.populate_existing.call_count == int(permitted)
