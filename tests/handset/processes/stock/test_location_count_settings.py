"""The supplied Location Count app offers exactly the settings its script reads."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Handset.Processes.Stock import location_count

MANIFEST = Path(__file__).resolve().parents[4] / "deployment/engine_setup/manifest.json"


def supplied_settings():
    installs = json.loads(MANIFEST.read_text(encoding="utf-8"))["handset_process_installs"]
    (install,) = [row for row in installs if row["script_location"] == "Stock/location_count.py"]
    return install["settings"]


async def run_count(values):
    """Start a count that stops at its first step, and return what it read and which tasks it asked for."""
    read = {}

    async def get(key, default=None, **details):
        details["sort_order"] = details.pop("order")
        read[key] = {"default": default, **details}
        return values.get(key, default)

    client = SimpleNamespace(handset_token="isolated-test", title=AsyncMock(), alert=AsyncMock())
    with patch.object(location_count, "scan_location", AsyncMock(return_value={"status": "cancel"})), patch.object(
        location_count, "_fetch_next_count_task", AsyncMock(return_value=None)
    ) as fetch:
        await location_count.start(client, {"id": 7}, SimpleNamespace(get=get))
    return read, [call.args[3] for call in fetch.await_args_list]


class LocationCountSettingsTest(unittest.IsolatedAsyncioTestCase):
    async def test_supplied_settings_are_the_ones_the_script_reads(self):
        read, _ = await run_count({})
        supplied = {
            key: {name: value for name, value in entry.items() if name != "value"}
            for key, entry in supplied_settings().items()
        }
        self.assertEqual(supplied, read)

    async def test_supplied_app_checks_only_and_runs_ad_hoc(self):
        values = {key: entry["value"] for key, entry in supplied_settings().items()}
        self.assertEqual(values["count_mode"], "COUNT_CHECK")
        self.assertEqual((await run_count(values))[1], [])

    async def test_defaults_do_not_depend_on_other_settings(self):
        # A default that is only known when the script runs cannot be listed for administrators.
        check, _ = await run_count({"count_mode": "COUNT_CHECK"})
        commit, _ = await run_count({"count_mode": "COUNT", "reason_code": "COUNT"})
        self.assertEqual(check, commit)
        self.assertEqual(check["task_subtype"]["default"], "")

    async def test_blank_task_subtype_follows_count_mode(self):
        queue = {"work_mode": "task_queue", "reason_code": "COUNT"}
        for mode in ("COUNT_CHECK", "COUNT"):
            for blank in ({}, {"task_subtype": ""}, {"task_subtype": None}):
                self.assertEqual((await run_count({**queue, "count_mode": mode, **blank}))[1], [mode])
        special = {**queue, "count_mode": "COUNT", "task_subtype": "CYCLE_COUNT"}
        self.assertEqual((await run_count(special))[1], ["CYCLE_COUNT"])

    async def test_queued_count_is_submitted_in_its_own_mode(self):
        task = {
            "task_header": {"id": 42, "status": "IN_PROGRESS", "user_id": 7},
            "task_detail": {"from_location_id": "A"},
        }
        scanned = {"status": "ok", "outputs": {"location_id": "A"}}
        for mode in ("COUNT_CHECK", "COUNT"):
            values = {"work_mode": "task_queue", "count_mode": mode, "reason_code": "COUNT"}
            config = SimpleNamespace(get=AsyncMock(side_effect=lambda key, default=None, **_: values.get(key, default)))
            client = SimpleNamespace(
                handset_token="isolated-test",
                title=AsyncMock(),
                alert=AsyncMock(),
                handset_input=AsyncMock(side_effect=["Finish", "Submit"]),
                refresh_desktop_ui=AsyncMock(),
            )
            submit = AsyncMock(return_value={"summary": {}, "count_mode": mode, "posted": mode == "COUNT"})
            with patch.multiple(
                location_count,
                _fetch_next_count_task=AsyncMock(return_value=task),
                scan_location=AsyncMock(return_value=scanned),
                _stock_revision=AsyncMock(return_value="a" * 64),
                _uncounted_stock=AsyncMock(return_value=[]),
                _submit_location_count=submit,
            ):
                await location_count.start(client, {"id": 7}, config)
                self.assertEqual(location_count._fetch_next_count_task.await_args.args[3], mode)
            payload = submit.await_args.args[2]
            self.assertEqual((payload["task_header_id"], payload["count_mode"]), (42, mode))
