import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.counts import service as count_service


class ResolveCountModeTest(unittest.TestCase):
    def test_explicit_count_mode_wins(self):
        self.assertEqual(
            count_service.resolve_count_mode(count_mode="COUNT", post_adjustments=False),
            "COUNT",
        )
        self.assertEqual(
            count_service.resolve_count_mode(count_mode="COUNT_CHECK", post_adjustments=True),
            "COUNT_CHECK",
        )

    def test_task_subtype_and_legacy_post_adjustments(self):
        self.assertEqual(
            count_service.resolve_count_mode(task_subtype="COUNT_CHECK"),
            "COUNT_CHECK",
        )
        self.assertEqual(
            count_service.resolve_count_mode(task_subtype="LOCATION_SCAN"),
            "COUNT",
        )
        self.assertEqual(
            count_service.resolve_count_mode(post_adjustments=True),
            "COUNT",
        )
        self.assertEqual(
            count_service.resolve_count_mode(post_adjustments=False),
            "COUNT_CHECK",
        )


class SubmitLocationCountModeTest(unittest.TestCase):
    def test_count_check_with_variance_raises_follow_up_without_posting(self):
        header = SimpleNamespace(
            id=11,
            task_type="COUNT",
            task_subtype="COUNT_CHECK",
            status="IN_PROGRESS",
            user_id=7,
            priority=40,
            details=[SimpleNamespace(from_location_id="A-01", to_location_id=None, status="IN_PROGRESS", actual_quantity=None)],
            assigned_at=None,
        )
        result_rows = [
            {
                "submission_id": "sub",
                "task_header_id": 11,
                "location_id": "A-01",
                "product_id": "P1",
                "owner_id": "O1",
                "container_id": None,
                "receipt_id": None,
                "lot_code": None,
                "expiry_date": None,
            "condition_code": "GOOD",
                "counted_quantity": 1,
                "expected_quantity": 4,
                "variance_quantity": -3,
                "counted_by_user_id": 7,
                "counted_at": datetime.now(timezone.utc),
            }
        ]

        session = MagicMock()
        session.query.return_value.filter.return_value.scalar.return_value = "A-01"

        with patch.object(count_service, "db") as db_mock, patch.object(
            count_service, "_normalize_submitted_lines", return_value=({}, [])
        ), patch.object(
            count_service, "_build_expected_quantity_by_key", return_value={}
        ), patch.object(
            count_service, "_build_result_rows", return_value=result_rows
        ), patch.object(
            count_service, "_load_task_header_for_count", return_value=header
        ), patch.object(
            count_service, "adjust_inventory"
        ) as adjust_mock, patch.object(
            count_service, "ensure_committing_location_count_task", return_value={
                "count_task_header_id": 99,
                "count_task_created": True,
            }
        ) as ensure_mock, patch.object(
            count_service, "_complete_count_task"
        ) as complete_mock, patch.object(
            count_service, "_persist_count_results", return_value=result_rows
        ):
            db_mock.session = session
            payload = count_service.submit_location_count(
                location_id="A-01",
                lines=[],
                counted_by_user_id=7,
                task_header_id=11,
                count_mode="COUNT_CHECK",
            )

        adjust_mock.assert_not_called()
        ensure_mock.assert_called_once()
        complete_mock.assert_called_once()
        self.assertFalse(payload["posted"])
        self.assertEqual(payload["count_mode"], "COUNT_CHECK")
        self.assertEqual(payload["follow_up_count_task_header_id"], 99)
        self.assertTrue(payload["follow_up_count_task_created"])

    def test_committing_count_posts_with_suspend(self):
        header = SimpleNamespace(
            id=12,
            task_type="COUNT",
            task_subtype="COUNT",
            status="IN_PROGRESS",
            user_id=7,
            priority=40,
            details=[SimpleNamespace(from_location_id="A-01", to_location_id=None, status="IN_PROGRESS", actual_quantity=None)],
            assigned_at=None,
        )
        result_rows = [
            {
                "submission_id": "sub",
                "task_header_id": 12,
                "location_id": "A-01",
                "product_id": "P1",
                "owner_id": "O1",
                "container_id": None,
                "receipt_id": None,
                "lot_code": None,
                "expiry_date": None,
            "condition_code": "GOOD",
                "counted_quantity": 5,
                "expected_quantity": 2,
                "variance_quantity": 3,
                "counted_by_user_id": 7,
                "counted_at": datetime.now(timezone.utc),
            }
        ]

        session = MagicMock()
        session.query.return_value.filter.return_value.scalar.return_value = "A-01"

        with patch.object(count_service, "db") as db_mock, patch.object(
            count_service, "_normalize_submitted_lines", return_value=({}, [])
        ), patch.object(
            count_service, "_build_expected_quantity_by_key", return_value={}
        ), patch.object(
            count_service, "_build_result_rows", return_value=result_rows
        ), patch.object(
            count_service, "_load_task_header_for_count", return_value=header
        ), patch.object(
            count_service, "adjust_inventory"
        ) as adjust_mock, patch.object(
            count_service, "ensure_committing_location_count_task"
        ) as ensure_mock, patch.object(
            count_service, "_complete_count_task"
        ), patch.object(
            count_service, "_persist_count_results", return_value=result_rows
        ):
            db_mock.session = session
            payload = count_service.submit_location_count(
                location_id="A-01",
                lines=[],
                confirm_empty=True,
                counted_by_user_id=7,
                task_header_id=12,
                count_mode="COUNT",
                reason_code="CYCLE_COUNT_VARIANCE",
            )

        adjust_mock.assert_called_once()
        kwargs = adjust_mock.call_args.kwargs
        self.assertEqual(kwargs["quantity_change"], 3)
        self.assertEqual(kwargs["reconciliation_mode"], "SUSPEND")
        ensure_mock.assert_not_called()
        self.assertTrue(payload["posted"])
        self.assertEqual(payload["count_mode"], "COUNT")

if __name__ == "__main__":
    unittest.main()


def test_count_rechecks_stock_before_posting():
    import pytest
    with patch.object(count_service, "db"), patch.object(count_service, "_full_products_for_count", return_value=set()), \
            patch.object(count_service, "location_revision", return_value="new") as revision, \
            patch.object(count_service, "release_location_short_holds") as release:
        args = dict(location_id="BIN", counted_by_user_id=1, count_mode="COUNT", reason_code="COUNT", lines=[])
        with pytest.raises(count_service.CountSubmissionValidationError, match="empty"):
            count_service.submit_location_count(**args)
        with pytest.raises(count_service.CountSubmissionConflictError, match="recount"):
            count_service.submit_location_count(**args, confirm_empty=True, stock_revision="old")
        revision.assert_called_once_with("BIN", lock=True)
        release.assert_not_called()
