import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

from Web.models import Containers, Inventory, Locations
from Web.page_system.rendering.helpers import page_operations
from Web.page_system.routes.forms import routes as form_routes


class _Query:
    def __init__(self, row):
        self.row = row

    def with_for_update(self):
        return self

    def filter(self, *_args):
        return self

    def first(self):
        return self.row


def _session(inventory=None, location=None, container=None):
    def query(model):
        if model is Inventory:
            return _Query(inventory)
        if model is Locations:
            return _Query(location)
        if model is Containers:
            return _Query(container)
        raise AssertionError(f"Unexpected query model: {model}")

    return SimpleNamespace(query=query)


def _loose_params(**overrides):
    params = {
        "inventory_id": 41,
        "expected_product_id": "SKU-1",
        "expected_owner_id": "OWNER-1",
        "expected_location_id": "RECV-1",
        "expected_receipt_id": "REC-1",
        "expected_lot_id": "7",
        "expected_quantity": 10,
        "expected_available_quantity": 7,
        "quantity_to_move": 2,
        "to_location_id": "B-01",
    }
    params.update(overrides)
    return params


def _loose_source(**overrides):
    values = {
        "id": 41,
        "product_id": "SKU-1",
        "owner_id": "OWNER-1",
        "location_id": "RECV-1",
        "container_id": None,
        "receipt_id": "REC-1",
        "lot_id": 7,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class PageOperationsTest(unittest.TestCase):
    def test_form_action_runtime_executes_configured_operation_with_mapped_inputs(self):
        app = Flask(__name__)
        config = {
            "type": "form",
            "parameters": {"inventory_id": {"type": "bigint"}},
            "form_structure": [
                {"type": "number", "name": "quantity", "label": "Quantity", "required": True},
                {
                    "type": "button",
                    "id": "confirm",
                    "action": {
                        "type": "operation",
                        "operation": "inventory.move_loose_layer",
                        "input": {
                            "inventory_id": {"type": "url_param", "value": "inventory_id"},
                            "quantity_to_move": {"type": "form_field", "value": "quantity"},
                        },
                        "on_success": {"message": "Moved"},
                    },
                },
            ],
        }
        context = {
            "page_name": "complete_putaway",
            "page_obj": SimpleNamespace(type="NewForm"),
            "cfg": config,
            "page_type": "form",
            "form_structure": config["form_structure"],
        }

        with app.test_request_context(
            "/gui/page/complete_putaway/actions/confirm/execute?inventory_id=41",
            method="POST",
            json={"form_data": {"quantity": 2}},
        ), patch.object(
            form_routes, "_load_page_action_context", return_value=(context, None, None)
        ), patch.object(
            page_operations, "execute_page_operation", return_value={"moved_quantity": 2}
        ) as execute:
            response = form_routes._execute_page_button_action("complete_putaway", "confirm")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["result"], {"moved_quantity": 2})
        execute.assert_called_once_with(
            "inventory.move_loose_layer",
            {"inventory_id": "41", "quantity": 2, "quantity_to_move": 2},
            page_name="complete_putaway",
            button_id="confirm",
            request_key=None,
            payload={"payload": {"form_data": {"quantity": 2}}, "params": {"inventory_id": "41"}},
        )

    def test_loose_operation_reuses_exact_service_with_page_audit_source(self):
        source = _loose_source()
        location = SimpleNamespace(id="RECV-1", location_type_id="RECV")
        with patch.object(page_operations.db, "session", _session(source, location)), patch.object(
            page_operations,
            "move_loose",
            return_value={"moved_inventory_ids": [42], "moved_quantity": 2},
        ) as move:
            result = page_operations.execute_page_operation(
                "inventory.move_loose_layer",
                _loose_params(),
                page_name="complete_putaway",
                button_id="confirm",
            )

        move.assert_called_once_with(
            from_location_id="RECV-1",
            product_id="SKU-1",
            owner_id="OWNER-1",
            from_container=None,
            to_container=None,
            to_location_id="B-01",
            quantity_to_move=2,
            inventory_id=41,
            expected_quantity=10,
            expected_available_quantity=7,
            expected_receipt_id="REC-1",
            expected_lot_id="7",
            change_source="page.complete_putaway.confirm",
        )
        self.assertEqual(result["source_location_id"], "RECV-1")

    def test_loose_operation_rejects_same_location_before_movement(self):
        location = SimpleNamespace(id="RECV-1", location_type_id="RECV")
        with patch.object(page_operations.db, "session", _session(_loose_source(), location)), patch.object(
            page_operations, "move_loose"
        ) as move:
            with self.assertRaisesRegex(ValueError, "different from the current location"):
                page_operations.execute_page_operation(
                    "inventory.move_loose_layer",
                    _loose_params(to_location_id="RECV-1"),
                    page_name="complete_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

    def test_loose_operation_rejects_containerized_wrong_mode_selection(self):
        with patch.object(
            page_operations.db, "session", _session(_loose_source(container_id="LPN-1"))
        ), patch.object(page_operations, "move_loose") as move:
            with self.assertRaisesRegex(ValueError, "use Put Away Container"):
                page_operations.execute_page_operation(
                    "inventory.move_loose_layer",
                    _loose_params(),
                    page_name="complete_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

    def test_loose_operation_rejects_stale_identity_and_non_receiving_stock(self):
        with patch.object(
            page_operations.db,
            "session",
            _session(_loose_source(location_id="RECV-2")),
        ), patch.object(page_operations, "move_loose") as move:
            with self.assertRaisesRegex(ValueError, "identity changed"):
                page_operations.execute_page_operation(
                    "inventory.move_loose_layer",
                    _loose_params(),
                    page_name="complete_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

        non_recv = SimpleNamespace(id="BIN-1", location_type_id="PICK")
        with patch.object(
            page_operations.db,
            "session",
            _session(_loose_source(location_id="BIN-1"), non_recv),
        ), patch.object(page_operations, "move_loose") as move:
            with self.assertRaisesRegex(ValueError, "receiving location"):
                page_operations.execute_page_operation(
                    "inventory.move_loose_layer",
                    _loose_params(expected_location_id="BIN-1"),
                    page_name="complete_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

    def test_loose_operation_rejects_fractional_quantity(self):
        with self.assertRaisesRegex(ValueError, "whole number"):
            page_operations.execute_page_operation(
                "inventory.move_loose_layer",
                _loose_params(quantity_to_move="2.5"),
                page_name="complete_putaway",
                button_id="confirm",
            )

    def test_container_operation_passes_snapshot_policy_and_page_audit_source(self):
        location = SimpleNamespace(id="RECV-1", location_type_id="RECV")
        container = SimpleNamespace(id="ROOT-1", parent_container_id=None)
        with patch.object(
            page_operations.db,
            "session",
            _session(location=location, container=container),
        ), patch.object(
            page_operations,
            "move_container",
            return_value={"moved_inventory_ids": [11, 12], "moved_quantity": 15},
        ) as move:
            result = page_operations.execute_page_operation(
                "inventory.move_container",
                {
                    "container_id": "ROOT-1",
                    "expected_source_location_id": "RECV-1",
                    "expected_inventory_ids": "11,12",
                    "expected_total_quantity": 15,
                    "to_location_id": "B-01",
                    "allocation_policy": "disallow_if_container_contains_allocated_stock",
                },
                page_name="complete_container_putaway",
                button_id="confirm",
            )

        move.assert_called_once_with(
            container_id="ROOT-1",
            to_location_id="B-01",
            allocation_policy="disallow_if_container_contains_allocated_stock",
            change_source="page.complete_container_putaway.confirm",
            expected_source_location_id="RECV-1",
            expected_inventory_ids="11,12",
            expected_total_quantity=15,
        )
        self.assertEqual(result["moved_quantity"], 15)

    def test_container_operation_rejects_non_receiving_source_and_policy_override(self):
        non_recv = SimpleNamespace(id="BIN-1", location_type_id="PICK")
        container = SimpleNamespace(id="ROOT-1", parent_container_id=None)
        base = {
            "container_id": "ROOT-1",
            "expected_source_location_id": "BIN-1",
            "expected_inventory_ids": "11,12",
            "expected_total_quantity": 15,
            "to_location_id": "B-01",
            "allocation_policy": "disallow_if_container_contains_allocated_stock",
        }
        with patch.object(
            page_operations.db,
            "session",
            _session(location=non_recv, container=container),
        ), patch.object(
            page_operations, "move_container"
        ) as move:
            with self.assertRaisesRegex(ValueError, "receiving location"):
                page_operations.execute_page_operation(
                    "inventory.move_container",
                    base,
                    page_name="complete_container_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

        recv = SimpleNamespace(id="RECV-1", location_type_id="RECV")
        base.update(expected_source_location_id="RECV-1", allocation_policy="allow_all_stock_moves")
        with patch.object(
            page_operations.db,
            "session",
            _session(location=recv, container=container),
        ), patch.object(
            page_operations, "move_container"
        ) as move:
            with self.assertRaisesRegex(ValueError, "strict allocation policy"):
                page_operations.execute_page_operation(
                    "inventory.move_container",
                    base,
                    page_name="complete_container_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

    def test_container_operation_rejects_child_container_direct_selection(self):
        child = SimpleNamespace(id="CHILD-1", parent_container_id="ROOT-1")
        with patch.object(
            page_operations.db,
            "session",
            _session(container=child),
        ), patch.object(page_operations, "move_container") as move:
            with self.assertRaisesRegex(ValueError, "root container"):
                page_operations.execute_page_operation(
                    "inventory.move_container",
                    {
                        "container_id": "CHILD-1",
                        "expected_source_location_id": "RECV-1",
                        "expected_inventory_ids": "12",
                        "expected_total_quantity": 10,
                        "to_location_id": "B-01",
                        "allocation_policy": "disallow_if_container_contains_allocated_stock",
                    },
                    page_name="complete_container_putaway",
                    button_id="confirm",
                )
        move.assert_not_called()

    def test_unknown_operation_is_not_imported_or_executed(self):
        with self.assertRaisesRegex(ValueError, "Unsupported page operation"):
            page_operations.execute_page_operation("os.system", {}, page_name="page", button_id="button")


if __name__ == "__main__":
    unittest.main()
