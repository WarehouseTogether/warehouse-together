import sys
import unittest
from pathlib import Path


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Stock import location_count


class LocationCountHelpersTest(unittest.TestCase):
    def test_merge_count_line_accumulates_duplicate_selector(self):
        rows = {}
        location_count._merge_count_line(
            rows,
            {
                "product_id": "PROD-001",
                "owner_id": "OWNER-1",
                "container_id": None,
                "receipt_id": None,
                "lot_code": None,
                "expiry_date": None,
                "counted_quantity": 2,
            },
        )
        location_count._merge_count_line(
            rows,
            {
                "product_id": "PROD-001",
                "owner_id": "OWNER-1",
                "container_id": None,
                "receipt_id": None,
                "lot_code": None,
                "expiry_date": None,
                "counted_quantity": 3,
            },
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(next(iter(rows.values()))["counted_quantity"], 5)

    def test_summary_text_reports_variances_and_posting(self):
        text = location_count._summary_text(
            "A-01-01",
            {
                "posted": True,
                "count_mode": "COUNT",
                "summary": {
                    "total_lines": 4,
                    "matched_lines": 2,
                    "variance_lines": 2,
                },
            },
        )

        self.assertIn("A-01-01", text)
        self.assertIn("Mode: COUNT", text)
        self.assertIn("Lines: 4", text)
        self.assertIn("Variances: 2", text)
        self.assertIn("Adjustments posted", text)

    def test_summary_text_includes_follow_up_count_task(self):
        text = location_count._summary_text(
            "B-02",
            {
                "posted": False,
                "count_mode": "COUNT_CHECK",
                "follow_up_count_task_header_id": 55,
                "follow_up_count_task_created": True,
                "summary": {"total_lines": 1, "matched_lines": 0, "variance_lines": 1},
            },
        )
        self.assertIn("Follow-up COUNT task 55", text)
        self.assertIn("created", text)


if __name__ == "__main__":
    unittest.main()
