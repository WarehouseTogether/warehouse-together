import tempfile
import unittest
from pathlib import Path

from Scheduler.discovery import discover_task_settings, reconcile_job_settings


class ReconcileJobSettingsTest(unittest.TestCase):
    def test_adds_new_settings(self):
        reconciled, summary = reconcile_job_settings(
            existing_settings={},
            discovered_settings={
                "batch_size": {
                    "type": "Integer",
                    "description": "Batch size",
                    "default": 100,
                    "value": 100,
                }
            },
        )

        self.assertEqual(
            reconciled,
            {
                "batch_size": {
                    "type": "Integer",
                    "description": "Batch size",
                    "default": 100,
                    "value": 100,
                }
            },
        )
        self.assertEqual(summary, {"added": 1, "updated": 0, "removed": 0, "changed": True})

    def test_preserves_existing_value_while_refreshing_metadata(self):
        reconciled, summary = reconcile_job_settings(
            existing_settings={
                "batch_size": {
                    "type": "String",
                    "description": "Old description",
                    "default": "50",
                    "value": 250,
                }
            },
            discovered_settings={
                "batch_size": {
                    "type": "Integer",
                    "description": "New description",
                    "default": 100,
                    "value": 100,
                }
            },
        )

        self.assertEqual(
            reconciled,
            {
                "batch_size": {
                    "type": "Integer",
                    "description": "New description",
                    "default": 100,
                    "value": 250,
                }
            },
        )
        self.assertEqual(summary, {"added": 0, "updated": 1, "removed": 0, "changed": True})

    def test_removes_settings_missing_from_script(self):
        reconciled, summary = reconcile_job_settings(
            existing_settings={
                "obsolete_setting": {
                    "type": "String",
                    "description": "Old",
                    "default": "x",
                    "value": "custom",
                }
            },
            discovered_settings={},
        )

        self.assertEqual(reconciled, {})
        self.assertEqual(summary, {"added": 0, "updated": 0, "removed": 1, "changed": True})


class DiscoverTaskSettingsTest(unittest.TestCase):
    def test_discovers_literal_options(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            task_path = Path(tmp_dir) / "task.py"
            task_path.write_text(
                "\n".join([
                    "def run(config):",
                    "    config.get(",
                    "        'destination_strategy',",
                    "        default='TOP_UP_FIRST',",
                    "        type='String',",
                    "        options=['TOP_UP_FIRST', 'EMPTY_FIRST'],",
                    "        description='Destination strategy',",
                    "    )",
                ]),
                encoding="utf-8",
            )

            settings = discover_task_settings(Path(tmp_dir))

        self.assertEqual(
            settings["task.py"]["destination_strategy"],
            {
                "type": "String",
                "description": "Destination strategy",
                "default": "TOP_UP_FIRST",
                "options": ["TOP_UP_FIRST", "EMPTY_FIRST"],
                "value": "TOP_UP_FIRST",
            },
        )


if __name__ == "__main__":
    unittest.main()
