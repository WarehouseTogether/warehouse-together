import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.counts.service import (
    CountSubmissionValidationError,
    _build_result_rows,
    _count_key,
    _normalize_submitted_lines,
)


class CountServiceHelpersTest(unittest.TestCase):
    def test_normalize_submitted_lines_rejects_duplicate_selectors(self):
        with self.assertRaisesRegex(CountSubmissionValidationError, "Duplicate count line"):
            _normalize_submitted_lines(
                location_id="A-01-01",
                lines=[
                    {
                        "product_id": "PROD-001",
                        "owner_id": "OWNER-1",
                        "counted_quantity": 2,
                    },
                    {
                        "product_id": "PROD-001",
                        "owner_id": "OWNER-1",
                        "counted_quantity": 3,
                    },
                ],
            )

    def test_build_result_rows_defaults_missing_submission_to_zero(self):
        key = _count_key(
            location_id="A-01-01",
            product_id="PROD-001",
            owner_id="OWNER-1",
            container_id=None,
            receipt_id=None,
            lot_code=None,
            expiry_date=None,
        )

        rows = _build_result_rows(
            location_id="A-01-01",
            submission_id="sub-1",
            task_header_id=None,
            counted_by_user_id=7,
            counted_at=datetime(2026, 4, 11, tzinfo=timezone.utc),
            submitted_lines_by_key={},
            ordered_submitted_keys=[],
            expected_quantity_by_key={key: 5},
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["counted_quantity"], 0)
        self.assertEqual(rows[0]["expected_quantity"], 5)
        self.assertEqual(rows[0]["variance_quantity"], -5)

    def test_build_result_rows_defaults_missing_expected_to_zero(self):
        key = _count_key(
            location_id="A-01-01",
            product_id="PROD-001",
            owner_id="OWNER-1",
            container_id=None,
            receipt_id=None,
            lot_code=None,
            expiry_date=None,
        )

        rows = _build_result_rows(
            location_id="A-01-01",
            submission_id="sub-1",
            task_header_id=11,
            counted_by_user_id=7,
            counted_at=datetime(2026, 4, 11, tzinfo=timezone.utc),
            submitted_lines_by_key={
                key: {
                    "location_id": "A-01-01",
                    "product_id": "PROD-001",
                    "owner_id": "OWNER-1",
                    "container_id": None,
                    "receipt_id": None,
                    "lot_code": None,
                    "expiry_date": None,
                    "counted_quantity": 9,
                }
            },
            ordered_submitted_keys=[key],
            expected_quantity_by_key={},
        )

        self.assertEqual(rows[0]["expected_quantity"], 0)
        self.assertEqual(rows[0]["variance_quantity"], 9)
        self.assertEqual(rows[0]["task_header_id"], 11)

    def test_build_result_rows_keeps_loose_and_container_stock_separate(self):
        loose_key = _count_key(
            location_id="A-01-01",
            product_id="PROD-001",
            owner_id="OWNER-1",
            container_id=None,
            receipt_id="REC-001",
            lot_code="LOT-001",
            expiry_date=date(2026, 6, 1),
        )
        container_key = _count_key(
            location_id="A-01-01",
            product_id="PROD-001",
            owner_id="OWNER-1",
            container_id="CONT-1",
            receipt_id="REC-001",
            lot_code="LOT-001",
            expiry_date=date(2026, 6, 1),
        )

        rows = _build_result_rows(
            location_id="A-01-01",
            submission_id="sub-1",
            task_header_id=None,
            counted_by_user_id=7,
            counted_at=datetime(2026, 4, 11, tzinfo=timezone.utc),
            submitted_lines_by_key={
                loose_key: {
                    "location_id": "A-01-01",
                    "product_id": "PROD-001",
                    "owner_id": "OWNER-1",
                    "container_id": None,
                    "receipt_id": "REC-001",
                    "lot_code": "LOT-001",
                    "expiry_date": date(2026, 6, 1),
                    "counted_quantity": 4,
                }
            },
            ordered_submitted_keys=[loose_key],
            expected_quantity_by_key={
                loose_key: 4,
                container_key: 2,
            },
        )

        self.assertEqual(len(rows), 2)
        loose_row = rows[0]
        container_row = rows[1]
        self.assertIsNone(loose_row["container_id"])
        self.assertEqual(loose_row["variance_quantity"], 0)
        self.assertEqual(container_row["container_id"], "CONT-1")
        self.assertEqual(container_row["counted_quantity"], 0)
        self.assertEqual(container_row["variance_quantity"], -2)


if __name__ == "__main__":
    unittest.main()
