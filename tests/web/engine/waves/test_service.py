import unittest
from types import SimpleNamespace
from unittest.mock import patch

from Web.engine.waves import service as wave_service


class WaveRemoveOrderHelpersTest(unittest.TestCase):
    def test_normalize_order_ids_dedupes_and_stringifies(self):
        result = wave_service.normalize_order_ids([101, "101", " 202 ", None, ""])
        self.assertEqual(result, ["101", "202"])

    def test_normalize_order_ids_empty_input(self):
        self.assertEqual(wave_service.normalize_order_ids([]), [])

    @patch.object(wave_service, "wave_has_terminal_order", return_value=False)
    @patch.object(wave_service, "compute_wave_readiness")
    def test_wave_release_requires_pick_task_for_every_line(self, compute_signals, _terminal_order):
        compute_signals.return_value = {
            "has_orders": True,
            "all_orderlines_allocated": True,
            "clustering_requested": False,
            "all_orderlines_have_pick_task": False,
        }
        wave = SimpleNamespace(id=10, status="CLUSTERED", cancelled_at=None, released_at=None, closed_at=None)

        error = wave_service.wave_release_error(wave)

        self.assertIn("need pick tasks", error)

    @patch.object(wave_service, "wave_has_terminal_order", return_value=False)
    @patch.object(wave_service, "compute_wave_readiness")
    def test_wave_release_accepts_fully_clustered_wave(self, compute_signals, _terminal_order):
        compute_signals.return_value = {
            "has_orders": True,
            "all_orderlines_allocated": True,
            "clustering_requested": False,
            "all_orderlines_have_pick_task": True,
        }
        wave = SimpleNamespace(id=10, status="READY", cancelled_at=None, released_at=None, closed_at=None)

        self.assertIsNone(wave_service.wave_release_error(wave))

    @patch.object(wave_service, "wave_has_terminal_order", return_value=True)
    def test_wave_release_rejects_terminal_order(self, _terminal_order):
        wave = SimpleNamespace(id=10, status="READY", cancelled_at=None, released_at=None, closed_at=None)

        self.assertIn("cancelled", wave_service.wave_release_error(wave))


if __name__ == "__main__":
    unittest.main()
