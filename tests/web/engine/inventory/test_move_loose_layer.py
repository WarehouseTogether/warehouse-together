import unittest
from types import SimpleNamespace
from unittest.mock import patch

from Web.engine.inventory import service
from Web.models import Inventory


class _InventoryQuery:
    def __init__(self, selected_row, unrelated_row):
        self.selected_row = selected_row
        self.unrelated_row = unrelated_row
        self.filters = []

    def with_for_update(self):
        return self

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def order_by(self, *_args):
        return self

    def all(self):
        has_exact_id_filter = any("inventory.id" in str(criterion) for criterion in self.filters)
        return [self.selected_row] if has_exact_id_filter else [self.selected_row, self.unrelated_row]


class MoveLooseLayerTest(unittest.TestCase):
    def _session(self, selected_row, unrelated_row):
        query = _InventoryQuery(selected_row, unrelated_row)
        calls = {"commit": 0, "rollback": 0, "flush": 0}

        def query_model(model):
            self.assertIs(model, Inventory)
            return query

        session = SimpleNamespace(
            query=query_model,
            commit=lambda: calls.__setitem__("commit", calls["commit"] + 1),
            rollback=lambda: calls.__setitem__("rollback", calls["rollback"] + 1),
            flush=lambda: calls.__setitem__("flush", calls["flush"] + 1),
        )
        return session, query, calls

    def test_exact_layer_partial_move_moves_two_of_ten_and_preserves_other_identity(self):
        selected = SimpleNamespace(
            id=11,
            product_id="SKU-1",
            owner_id="OWNER-1",
            location_id="RECV-1",
            container_id="LPN-1",
            receipt_id="REC-1",
            lot_id=101,
            expiry_date=None,
            creation_date=None,
            quantity=10,
        )
        unrelated = SimpleNamespace(
            id=12,
            product_id="SKU-1",
            owner_id="OWNER-2",
            location_id="RECV-1",
            container_id="LPN-2",
            receipt_id="REC-2",
            lot_id=102,
            expiry_date=None,
            creation_date=None,
            quantity=30,
        )
        destination = SimpleNamespace(id="B-01", location_type_id="BIN")
        moved_rows = []
        session, query, calls = self._session(selected, unrelated)

        def split(_session, row, quantity, location_id, container_id):
            row.quantity -= quantity
            moved = SimpleNamespace(
                id=21,
                product_id=row.product_id,
                owner_id=row.owner_id,
                location_id=location_id,
                container_id=container_id,
                receipt_id=row.receipt_id,
                lot_id=row.lot_id,
                expiry_date=row.expiry_date,
                quantity=quantity,
            )
            moved_rows.append(moved)
            return moved

        with patch.object(service, "_lock_container_contents", return_value={}), patch.object(service.db, "session", session), patch.object(
            service, "_lock_move_locations", return_value={"B-01": destination}
        ), patch.object(service, "assert_location_allows_out"), patch.object(
            service, "assert_location_allows_in"
        ), patch.object(service, "_validate_destination_owner_scope"), patch.object(
            service, "_sum_active_allocations", return_value=0
        ), patch.object(service, "_create_split_from_row", side_effect=split), patch.object(
            service, "_explode_if_required"
        ), patch.object(service, "merge_inventory_records"), patch.object(
            service, "set_inventory_audit_action"
        ) as audit:
            result = service.move_loose(
                "RECV-1",
                "SKU-1",
                "B-01",
                2,
                owner_id="OWNER-1",
                from_container="LPN-1",
                to_container=None,
                inventory_id=11,
                expected_quantity=10,
                expected_available_quantity=10,
                change_source="page.complete_putaway.confirm",
            )

        self.assertTrue(any("inventory.id" in str(criterion) for criterion in query.filters))
        self.assertEqual(result["moved_quantity"], 2)
        self.assertEqual(selected.quantity, 8)
        self.assertEqual(unrelated.quantity, 30)
        self.assertEqual(len(moved_rows), 1)
        self.assertEqual(moved_rows[0].quantity, 2)
        self.assertEqual(moved_rows[0].owner_id, "OWNER-1")
        self.assertEqual(moved_rows[0].receipt_id, "REC-1")
        self.assertEqual(moved_rows[0].lot_id, 101)
        self.assertIsNone(moved_rows[0].container_id)
        self.assertEqual(calls["commit"], 1)
        self.assertEqual(calls["rollback"], 0)
        audit.assert_called_once_with(
            session,
            change_type="MOVE",
            change_source="page.complete_putaway.confirm",
            reason_code=None,
        )

    def test_fractional_quantity_is_rejected_before_inventory_queries(self):
        session = SimpleNamespace()
        with patch.object(service.db, "session", session), patch.object(
            service, "set_inventory_audit_action"
        ), self.assertRaisesRegex(ValueError, "whole number"):
            service.move_loose("RECV-1", "SKU-1", "B-01", 2.5)

    def test_stale_layer_quantity_is_an_atomic_no_op(self):
        selected = SimpleNamespace(
            id=11,
            product_id="SKU-1",
            owner_id="OWNER-1",
            location_id="RECV-1",
            container_id=None,
            quantity=9,
            creation_date=None,
        )
        unrelated = SimpleNamespace(id=12, quantity=30)
        destination = SimpleNamespace(id="B-01", location_type_id="BIN")
        session, _query, calls = self._session(selected, unrelated)

        with patch.object(service.db, "session", session), patch.object(
            service, "_lock_move_locations", return_value={"B-01": destination}
        ), patch.object(service, "assert_location_allows_out"), patch.object(
            service, "assert_location_allows_in"
        ), patch.object(service, "_sum_active_allocations", return_value=0), patch.object(
            service, "set_inventory_audit_action"
        ), patch.object(service, "_create_split_from_row") as split:
            with self.assertRaisesRegex(ValueError, "changed after the page was loaded"):
                service.move_loose(
                    "RECV-1",
                    "SKU-1",
                    "B-01",
                    2,
                    owner_id="OWNER-1",
                    inventory_id=11,
                    expected_quantity=10,
                    expected_available_quantity=10,
                )

        split.assert_not_called()
        self.assertEqual(selected.quantity, 9)
        self.assertEqual(unrelated.quantity, 30)
        self.assertEqual(calls["commit"], 0)

    def test_invalid_destination_is_an_atomic_no_op(self):
        selected = SimpleNamespace(
            id=11,
            product_id="SKU-1",
            owner_id="OWNER-1",
            location_id="RECV-1",
            container_id=None,
            quantity=10,
            creation_date=None,
        )
        unrelated = SimpleNamespace(id=12, quantity=30)
        session, _query, calls = self._session(selected, unrelated)

        with patch.object(service.db, "session", session), patch.object(
            service,
            "_lock_move_locations",
            side_effect=ValueError("Location BAD not found"),
        ), patch.object(service, "set_inventory_audit_action"), patch.object(
            service, "_create_split_from_row"
        ) as split:
            with self.assertRaisesRegex(ValueError, "Location BAD not found"):
                service.move_loose(
                    "RECV-1",
                    "SKU-1",
                    "BAD",
                    2,
                    owner_id="OWNER-1",
                    inventory_id=11,
                    expected_quantity=10,
                    expected_available_quantity=10,
                )

        split.assert_not_called()
        self.assertEqual(selected.quantity, 10)
        self.assertEqual(unrelated.quantity, 30)
        self.assertEqual(calls["commit"], 0)

    def test_source_and_destination_locks_block_before_inventory_changes(self):
        for blocked_direction in ("source", "destination"):
            with self.subTest(blocked_direction=blocked_direction):
                selected = SimpleNamespace(
                    id=11,
                    product_id="SKU-1",
                    owner_id="OWNER-1",
                    location_id="RECV-1",
                    container_id=None,
                    quantity=10,
                    creation_date=None,
                )
                unrelated = SimpleNamespace(id=12, quantity=30)
                destination = SimpleNamespace(id="B-01", location_type_id="BIN")
                session, _query, calls = self._session(selected, unrelated)
                outbound_error = ValueError("Source location is locked") if blocked_direction == "source" else None
                inbound_error = ValueError("Destination location is locked") if blocked_direction == "destination" else None

                with patch.object(service.db, "session", session), patch.object(
                    service, "_lock_move_locations", return_value={"B-01": destination}
                ), patch.object(
                    service,
                    "assert_location_allows_out",
                    side_effect=outbound_error,
                ), patch.object(
                    service,
                    "assert_location_allows_in",
                    side_effect=inbound_error,
                ), patch.object(service, "set_inventory_audit_action"), patch.object(
                    service, "_create_split_from_row"
                ) as split:
                    with self.assertRaisesRegex(ValueError, "location is locked"):
                        service.move_loose(
                            "RECV-1",
                            "SKU-1",
                            "B-01",
                            2,
                            owner_id="OWNER-1",
                            inventory_id=11,
                            expected_quantity=10,
                            expected_available_quantity=10,
                        )

                split.assert_not_called()
                self.assertEqual(selected.quantity, 10)
                self.assertEqual(unrelated.quantity, 30)
                self.assertEqual(calls["commit"], 0)


if __name__ == "__main__":
    unittest.main()
