import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.inventory.service import (
    ACTIVE_ALLOCATION_STATUSES,
    CONTAINER_MOVE_ALLOCATION_POLICIES,
    DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
    _group_rows_for_adjustment,
    _normalize_reconciliation_mode,
    _validate_adjustment_snapshot,
    _validate_adjustment_receipt_requirement,
    _validate_negative_rows_can_move_to_location,
    _validate_reconciliation_location,
)


def _make_row(*, row_id: int, receipt_id: str, creation_date: datetime, expiry_date=None):
    return SimpleNamespace(
        id=row_id,
        product_id="PROD-001",
        owner_id="OWNER-1",
        location_id="LOC-001",
        container_id=None,
        receipt_id=receipt_id,
        lot_id=501,
        expiry_date=expiry_date,
        creation_date=creation_date,
    )


class InventoryAdjustmentHelpersTest(unittest.TestCase):
    def setUp(self):
        condition_patch = patch("Web.engine.inventory.conditions.validate_condition", side_effect=lambda _session, code, **kw: code)
        condition_patch.start()
        self.addCleanup(condition_patch.stop)

    def test_allocated_and_committed_are_the_reserving_allocation_statuses(self):
        self.assertEqual(set(ACTIVE_ALLOCATION_STATUSES), {"ALLOCATED", "COMMITTED"})

    def test_container_moves_have_one_strict_allocation_policy(self):
        self.assertEqual(
            CONTAINER_MOVE_ALLOCATION_POLICIES,
            {"allow_all_stock_moves", "disallow_if_container_contains_allocated_stock"},
        )
        self.assertEqual(
            DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
            "disallow_if_container_contains_allocated_stock",
        )

    def test_adjustment_snapshot_accepts_the_current_exact_row(self):
        entries = [{"rows": [SimpleNamespace(id=11, quantity=-4)]}]

        _validate_adjustment_snapshot(
            entries,
            inventory_id=11,
            expected_quantity=-4,
        )

    def test_adjustment_snapshot_rejects_a_stale_quantity(self):
        entries = [{"rows": [SimpleNamespace(id=11, quantity=2)]}]

        with self.assertRaisesRegex(ValueError, "quantity changed"):
            _validate_adjustment_snapshot(
                entries,
                inventory_id=11,
                expected_quantity=3,
            )

    def test_adjustment_snapshot_requires_an_exact_inventory_row(self):
        with self.assertRaisesRegex(ValueError, "inventory_id is required"):
            _validate_adjustment_snapshot(
                [],
                inventory_id=None,
                expected_quantity=3,
            )

    def test_container_snapshot_rejects_stale_location_membership_and_quantity(self):
        from Web.engine.inventory.service import _validate_container_move_snapshot

        rows = [
            SimpleNamespace(id=11, location_id="RECV-1", quantity=5),
            SimpleNamespace(id=12, location_id="RECV-1", quantity=10),
        ]
        _validate_container_move_snapshot(
            rows,
            expected_source_location_id="RECV-1",
            expected_inventory_ids="12,11",
            expected_total_quantity=15,
        )

        checks = (
            ({"expected_source_location_id": "RECV-2"}, "location changed"),
            ({"expected_inventory_ids": "11,13"}, "contents changed"),
            ({"expected_total_quantity": 14}, "quantity changed"),
        )
        for kwargs, message in checks:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, message):
                _validate_container_move_snapshot(rows, **kwargs)

    def test_descendant_collection_locks_root_and_children(self):
        from Web.engine.inventory.service import _collect_descendant_container_ids

        calls = []

        class FakeQuery:
            def __init__(self):
                self.locked = False

            def with_for_update(self):
                self.locked = True
                calls.append("lock")
                return self

            def filter(self, *_args):
                return self

            def order_by(self, *_args):
                return self

            def all(self):
                self.assert_locked()
                return []

            def assert_locked(self):
                if not self.locked:
                    raise AssertionError("container hierarchy query was not locked")

        session = SimpleNamespace(query=lambda *_args: FakeQuery())
        self.assertEqual(_collect_descendant_container_ids(session, "ROOT-1"), [])
        self.assertEqual(calls, ["lock", "lock"])

    def test_container_move_does_not_commit_when_merge_fails(self):
        from Web.engine.inventory import service
        from Web.models import Inventory, LocationTypes

        destination = SimpleNamespace(id="DEST-01", location_type_id="PICK")
        destination_type = SimpleNamespace(id="PICK", explode_container=False)
        row = SimpleNamespace(id=11, location_id="SOURCE-01", container_id="LPN-1", quantity=5)
        calls = {"commit": 0, "rollback": 0}

        class FakeQuery:
            def __init__(self, result):
                self.result = result

            def with_for_update(self):
                return self

            def filter(self, *_args, **_kwargs):
                return self

            def order_by(self, *_args):
                return self

            def first(self):
                return self.result

            def all(self):
                return self.result

        def query(model):
            if model is LocationTypes:
                return FakeQuery(destination_type)
            if model is Inventory:
                return FakeQuery([row])
            raise AssertionError(f"Unexpected model query: {model}")

        session = SimpleNamespace(
            query=query,
            commit=lambda: calls.__setitem__("commit", calls["commit"] + 1),
            rollback=lambda: calls.__setitem__("rollback", calls["rollback"] + 1),
        )

        with patch.object(service.db, "session", session), patch.object(
            service,
            "_get_location",
            return_value=destination,
        ), patch.object(
            service,
            "_collect_descendant_container_ids",
            return_value=[],
        ), patch.object(
            service,
            "_revalidate_locked_container_hierarchy",
        ), patch.object(
            service,
            "_lock_move_locations",
            return_value={"DEST-01": destination},
        ), patch.object(
            service,
            "_normalize_container_move_policy",
            return_value=service.CONTAINER_MOVE_POLICY_ALLOW_ALL,
        ), patch.object(
            service,
            "_get_active_allocation_status_counts",
            return_value={"ALLOCATED": 0},
        ), patch.object(
            service,
            "_validate_negative_rows_can_move_to_location",
        ), patch.object(
            service,
            "_validate_destination_owner_scope",
        ), patch.object(
            service,
            "assert_location_allows_out",
        ), patch.object(
            service,
            "assert_location_allows_in",
        ), patch.object(
            service,
            "_upsert_container",
        ), patch.object(
            service,
            "set_inventory_audit_action",
        ), patch.object(
            service,
            "merge_inventory_records",
            side_effect=RuntimeError("merge failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "merge failed"):
                service.move_container("LPN-1", "DEST-01")

        self.assertEqual(calls["commit"], 0)
        self.assertEqual(calls["rollback"], 1)

    def test_normalize_reconciliation_mode_accepts_supported_values(self):
        self.assertEqual(_normalize_reconciliation_mode("direct"), "DIRECT")
        self.assertEqual(_normalize_reconciliation_mode("SUSPEND"), "SUSPEND")

    def test_normalize_reconciliation_mode_requires_value(self):
        with self.assertRaisesRegex(ValueError, "reconciliation_mode is required"):
            _normalize_reconciliation_mode(None)

    def test_configured_suspense_location_error_is_setting_specific(self):
        from Web.engine.inventory.service import _validate_configured_suspense_location

        session = SimpleNamespace(
            query=lambda *_args, **_kwargs: SimpleNamespace(
                filter=lambda *_filter_args, **_filter_kwargs: SimpleNamespace(
                    scalar=lambda: None
                )
            )
        )

        with self.assertRaisesRegex(
            ValueError,
            "Configured inventory_adjustment_suspense_location_id 'BAD-LOC' was not found",
        ):
            _validate_configured_suspense_location(session, "BAD-LOC")

    def test_validate_reconciliation_location_requires_negative_inventory_support(self):
        class FakeQuery:
            def __init__(self, scalar_result=None, first_result=None):
                self._scalar_result = scalar_result
                self._first_result = first_result

            def filter(self, *_args, **_kwargs):
                return self

            def first(self):
                return self._first_result

            def scalar(self):
                return self._scalar_result

        location = SimpleNamespace(id="SUSP-01", location_type_id="SUSPENSE")
        location_type = SimpleNamespace(id="SUSPENSE", allow_negative_inventory=False)
        calls = {"count": 0}

        def fake_query(*_args, **_kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                return FakeQuery(first_result=SimpleNamespace(value="SUSP-01"))
            if calls["count"] == 2:
                return FakeQuery(scalar_result="SUSP-01")
            if calls["count"] == 3:
                return FakeQuery(first_result=location)
            return FakeQuery(first_result=location_type)

        session = SimpleNamespace(query=fake_query)

        with self.assertRaisesRegex(
            ValueError,
            "Configured inventory_adjustment_suspense_location_id 'SUSP-01' does not allow negative inventory",
        ):
            _validate_reconciliation_location(session)

    def test_receipt_tracked_products_require_receipt_id(self):
        product = SimpleNamespace(receipt_tracked=True)
        with self.assertRaisesRegex(ValueError, "receipt_id is required for this product"):
            _validate_adjustment_receipt_requirement(product, receipt_id=None)

    def test_negative_rows_cannot_move_to_non_negative_destination(self):
        class FakeQuery:
            def __init__(self, first_result=None):
                self._first_result = first_result

            def filter(self, *_args, **_kwargs):
                return self

            def first(self):
                return self._first_result

        location = SimpleNamespace(id="BIN-01", location_type_id="BIN")
        location_type = SimpleNamespace(id="BIN", allow_negative_inventory=False)
        calls = {"count": 0}

        def fake_query(*_args, **_kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                return FakeQuery(first_result=location)
            return FakeQuery(first_result=location_type)

        session = SimpleNamespace(query=fake_query)
        rows = [SimpleNamespace(quantity=-1)]

        with self.assertRaisesRegex(ValueError, "Destination location BIN-01 does not allow negative inventory"):
            _validate_negative_rows_can_move_to_location(session, rows, to_location_id="BIN-01")

    def test_group_rows_strict_rejects_multiple_receipt_groups(self):
        rows = [
            _make_row(
                row_id=1,
                receipt_id="REC-001",
                creation_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
            ),
            _make_row(
                row_id=2,
                receipt_id="REC-002",
                creation_date=datetime(2026, 4, 2, tzinfo=timezone.utc),
            ),
        ]

        with self.assertRaises(ValueError):
            _group_rows_for_adjustment(rows, "STRICT")

    def test_group_rows_fifo_prefers_oldest_group(self):
        rows = [
            _make_row(
                row_id=2,
                receipt_id="REC-002",
                creation_date=datetime(2026, 4, 2, tzinfo=timezone.utc),
            ),
            _make_row(
                row_id=1,
                receipt_id="REC-001",
                creation_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
            ),
        ]

        entries, effective_mode = _group_rows_for_adjustment(rows, "FIFO")

        self.assertEqual(effective_mode, "FIFO")
        self.assertEqual(entries[0]["first_row"].receipt_id, "REC-001")

    def test_group_rows_fefo_falls_back_to_fifo_without_expiry(self):
        rows = [
            _make_row(
                row_id=2,
                receipt_id="REC-002",
                creation_date=datetime(2026, 4, 2, tzinfo=timezone.utc),
            ),
            _make_row(
                row_id=1,
                receipt_id="REC-001",
                creation_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
            ),
        ]

        entries, effective_mode = _group_rows_for_adjustment(rows, "FEFO")

        self.assertEqual(effective_mode, "FIFO")
        self.assertEqual(entries[0]["first_row"].receipt_id, "REC-001")

    def test_group_rows_fefo_prefers_earliest_expiry(self):
        rows = [
            _make_row(
                row_id=1,
                receipt_id="REC-001",
                creation_date=datetime(2026, 4, 2, tzinfo=timezone.utc),
                expiry_date=date(2026, 7, 1),
            ),
            _make_row(
                row_id=2,
                receipt_id="REC-002",
                creation_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
                expiry_date=date(2026, 6, 1),
            ),
        ]

        entries, effective_mode = _group_rows_for_adjustment(rows, "FEFO")

        self.assertEqual(effective_mode, "FEFO")
        self.assertEqual(entries[0]["first_row"].receipt_id, "REC-002")

    def test_merge_inventory_records_can_flush_without_commit(self):
        from Web.engine.inventory.service import merge_inventory_records

        class FakeQuery:
            def __init__(self, first_result=None, all_result=None):
                self._first_result = first_result
                self._all_result = all_result or []

            def filter(self, *_args, **_kwargs):
                return self

            def all(self):
                return self._all_result

            def first(self):
                return self._first_result

        location = SimpleNamespace(id="BIN-01", location_type_id="BIN")
        location_type = SimpleNamespace(id="BIN", merge_inventory_entries=False)
        calls = {"count": 0, "flush": 0, "commit": 0}

        def fake_query(*_args, **_kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                return FakeQuery(first_result=location)
            if calls["count"] == 2:
                return FakeQuery(first_result=location_type)
            return FakeQuery(all_result=[])

        session = SimpleNamespace(
            query=fake_query,
            flush=lambda: calls.__setitem__("flush", calls["flush"] + 1),
            commit=lambda: calls.__setitem__("commit", calls["commit"] + 1),
            rollback=lambda: None,
        )

        with patch("Web.engine.inventory.service.db.session", session):
            merge_inventory_records("BIN-01", auto_commit=False)

        self.assertEqual(calls["commit"], 0)
        self.assertEqual(calls["flush"], 0)

    def test_adjust_inventory_can_run_without_internal_commit(self):
        from Web.engine.inventory.service import adjust_inventory

        session = SimpleNamespace(
            commit=lambda: self.fail("commit should not be called when auto_commit is false"),
            flush=lambda: None,
            rollback=lambda: self.fail("rollback should not be called for a successful adjustment"),
        )
        product = SimpleNamespace(id="PROD-001", client_id="CLIENT-1", lot_tracked=False, expiry_tracked=False, receipt_tracked=False)
        owner = SimpleNamespace(id="OWNER-1")

        with patch("Web.engine.inventory.service._lock_move_locations"), patch("Web.engine.inventory.service.db.session", session), patch(
            "Web.engine.inventory.service._get_product",
            return_value=product,
        ), patch(
            "Web.engine.inventory.service.resolve_owner",
            return_value=owner,
        ), patch(
            "Web.engine.inventory.service.ensure_product_owner_alignment",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_active_reason_code",
            return_value="CYCLE_COUNT",
        ), patch(
            "Web.engine.inventory.service._validate_adjustment_traceability_inputs",
            return_value=(None, None),
        ), patch(
            "Web.engine.inventory.service._validate_receipt_reference",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_adjustment_receipt_requirement",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._select_adjustment_groups",
            return_value=([{"rows": [SimpleNamespace(id=11, quantity=5, last_moved=None)]}], "STRICT"),
        ), patch(
            "Web.engine.inventory.service._lock_reducible_allocations",
            return_value=[],
        ), patch(
            "Web.engine.inventory.service._free_stock_for_reduction",
            return_value={"released_short_hold_ids": [], "reallocated_allocation_ids": [], "requeued_orderline_ids": []},
        ), patch(
            "Web.engine.inventory.service._apply_negative_adjustment_to_group_entries",
            return_value={"affected_inventory_ids": [11], "adjusted_quantity": 2},
        ), patch(
            "Web.engine.inventory.service.set_inventory_audit_action",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service.assert_location_allows_out",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service.merge_inventory_records",
            return_value=None,
        ):
            result = adjust_inventory(
                product_id="PROD-001",
                location_id="A-01-01",
                owner_id="OWNER-1",
                quantity_change=-2,
                reason_code="CYCLE_COUNT",
                reconciliation_mode="DIRECT",
                auto_commit=False,
            )

        self.assertEqual(result["adjusted_quantity"], 2)
        self.assertEqual(result["source_inventory_ids"], [11])

    def test_adjust_inventory_blocks_positive_changes_into_in_locked_location(self):
        from Web.engine.inventory.service import adjust_inventory

        session = SimpleNamespace(commit=lambda: None, flush=lambda: None, rollback=lambda: None)
        product = SimpleNamespace(id="PROD-001", client_id="CLIENT-1", lot_tracked=False, expiry_tracked=False, receipt_tracked=False)
        owner = SimpleNamespace(id="OWNER-1")

        with patch("Web.engine.inventory.service._lock_move_locations"), patch("Web.engine.inventory.service.db.session", session), patch(
            "Web.engine.inventory.service._get_product",
            return_value=product,
        ), patch(
            "Web.engine.inventory.service.resolve_owner",
            return_value=owner,
        ), patch(
            "Web.engine.inventory.service.ensure_product_owner_alignment",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_active_reason_code",
            return_value="COUNT_GAIN",
        ), patch(
            "Web.engine.inventory.service._validate_adjustment_traceability_inputs",
            return_value=(None, None),
        ), patch(
            "Web.engine.inventory.service._validate_receipt_reference",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_adjustment_receipt_requirement",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service.assert_location_allows_in",
            side_effect=ValueError("Location BIN-01 is IN locked"),
        ):
            with self.assertRaisesRegex(ValueError, "IN locked"):
                adjust_inventory(
                    product_id="PROD-001",
                    location_id="BIN-01",
                    owner_id="OWNER-1",
                    quantity_change=5,
                    reason_code="COUNT_GAIN",
                    reconciliation_mode="DIRECT",
                    auto_commit=False,
                )

    def test_adjust_inventory_uses_explicit_reason_code_type_when_provided(self):
        from Web.engine.inventory.service import adjust_inventory

        session = SimpleNamespace(
            commit=lambda: None,
            flush=lambda: None,
            rollback=lambda: None,
        )
        product = SimpleNamespace(id="PROD-001", client_id="CLIENT-1", lot_tracked=False, expiry_tracked=False, receipt_tracked=False)
        owner = SimpleNamespace(id="OWNER-1")

        with patch("Web.engine.inventory.service._lock_move_locations"), patch("Web.engine.inventory.service.db.session", session), patch(
            "Web.engine.inventory.service._get_product",
            return_value=product,
        ), patch(
            "Web.engine.inventory.service.resolve_owner",
            return_value=owner,
        ), patch(
            "Web.engine.inventory.service.ensure_product_owner_alignment",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_active_reason_code",
            return_value="COUNT_GAIN",
        ) as validate_reason_code_mock, patch(
            "Web.engine.inventory.service._validate_adjustment_traceability_inputs",
            return_value=(None, None),
        ), patch(
            "Web.engine.inventory.service._validate_receipt_reference",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._validate_adjustment_receipt_requirement",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service._select_adjustment_groups",
            return_value=([], "STRICT"),
        ), patch(
            "Web.engine.inventory.service._apply_positive_adjustment",
            return_value={"affected_inventory_ids": [99], "adjusted_quantity": 5},
        ), patch(
            "Web.engine.inventory.service.assert_location_allows_in",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service.merge_inventory_records",
            return_value=None,
        ), patch(
            "Web.engine.inventory.service.set_inventory_audit_action",
            return_value=None,
        ):
            adjust_inventory(
                product_id="PROD-001",
                location_id="BIN-01",
                owner_id="OWNER-1",
                quantity_change=5,
                reason_code="COUNT_GAIN",
                reason_code_type="GUI_CREATED_TYPE",
                reconciliation_mode="DIRECT",
                auto_commit=False,
            )

        validate_reason_code_mock.assert_called_once_with(
            session,
            "COUNT_GAIN",
            type_code="GUI_CREATED_TYPE",
        )


if __name__ == "__main__":
    unittest.main()
