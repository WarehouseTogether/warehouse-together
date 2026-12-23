"""Serial counts: FULL products, and products with serial lines here, are counted by serial."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Stock import location_count


class _Client:
    """Answers are text, or ``(text, is_option)`` for a menu choice versus a scan."""

    handset_token = "token"

    def __init__(self, responses=()):
        self.responses = list(responses)
        self.prompts = []
        self.alerts = []
        self.last_input_was_option = None

    async def handset_input(self, prompt, type="input", options=None, **kwargs):
        self.prompts.append(prompt)
        answer = self.responses.pop(0)
        if isinstance(answer, tuple):
            answer, self.last_input_was_option = answer
        else:
            self.last_input_was_option = None
        return answer

    async def alert(self, message, **kwargs):
        self.alerts.append(str(message))


class _Response:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self.payload


class _InventorySession:
    def __init__(self, rows):
        self.rows = rows
        self.params = []

    def get(self, url, params=None, headers=None):
        assert url.endswith("/inventory"), url
        self.params.append(params)
        return _Response({"data": self.rows, "meta": {"page": {"total_pages": 1}}})


async def _capture(mode, responses, *, rows=(), counted=None, unlabelled_qty=0):
    client = _Client(responses)
    session = _InventorySession(list(rows))
    product = {"id": "SKU-1", "description": "Scanner", "serial_capture": mode}
    with patch.object(location_count, "scan_product", AsyncMock(return_value={
        "status": "ok", "outputs": {"product": product, "product_id": "SKU-1"},
    })), patch.object(location_count.inventory_adjustment, "_resolve_owner", AsyncMock(return_value={
        "status": "ok", "owner_id": "OWN",
    })), patch.object(location_count.inventory_adjustment, "_capture_traceability", AsyncMock(return_value={
        "status": "ok", "outputs": {"condition_code": "GOOD"},
    })), patch.object(location_count, "enter_product_qty", AsyncMock(return_value={
        "status": "ok", "outputs": {"base_qty": unlabelled_qty},
    })) as quantity:
        lines = await location_count._capture_line(
            client, session=session, headers={}, location_id="A-01", use_container=False,
            default_owner_id=None, always_prompt_owner=False, allow_create_container_if_missing=False,
            counted_serials=counted,
        )
    return lines, client, session, quantity


class CaptureLineSerialTest(unittest.IsolatedAsyncioTestCase):
    async def test_full_product_scans_serials_then_unlabelled_quantity(self):
        lines, client, session, quantity = await _capture(
            "FULL", ["S1", "s1", "S2", "Done"], unlabelled_qty=1,
        )

        self.assertEqual([(l.get("serial_number"), l["counted_quantity"], l.get("unlabelled")) for l in lines], [
            ("S1", 1, None), ("S2", 1, None), (None, 1, True),
        ])
        self.assertTrue(all(l["owner_id"] == "OWN" and l["product_id"] == "SKU-1" for l in lines))
        self.assertIn("Serial s1 has already been scanned.", client.alerts)
        self.assertEqual(quantity.await_args.kwargs["prompt"], "Enter Unlabelled Quantity")
        # Expected stock is read for the shortfall check, scoped like the count line.
        self.assertEqual(session.params[0]["filter[has_container]"], "false")
        self.assertEqual(session.params[0]["filter[owner_id]"], "OWN")
        self.assertEqual(session.params[0]["filter[condition_code]"], "GOOD")

    async def test_empty_full_count_still_counts_the_product(self):
        lines, *_ = await _capture("FULL", ["Done"])
        self.assertEqual(lines, [{
            "product_id": "SKU-1", "owner_id": "OWN", "container_id": None, "receipt_id": None,
            "lot_code": None, "expiry_date": None, "condition_code": "GOOD", "counted_quantity": 0,
            "unlabelled": True,
        }])

    async def test_serial_lines_in_the_location_switch_other_modes_to_serial_counts(self):
        lines, _, session, _ = await _capture(
            "OUT", ["SN-9", "Done"], rows=[{"id": 1, "serial_number": None}, {"id": 2, "serial_number": "SN-9"}],
            unlabelled_qty=4,
        )
        self.assertEqual(session.params[0]["filter[location_id]"], "A-01")
        self.assertEqual([l.get("serial_number") for l in lines], ["SN-9", None])
        self.assertEqual(lines[1]["counted_quantity"], 4)

    async def test_products_without_serial_lines_count_by_quantity(self):
        lines, client, _, quantity = await _capture("IN_OUT", [], rows=[{"id": 1, "serial_number": None}], unlabelled_qty=7)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["counted_quantity"], 7)
        self.assertNotIn("unlabelled", lines[0])
        self.assertEqual(quantity.await_args.kwargs["prompt"], "Enter Counted Quantity")
        self.assertEqual(client.prompts, [])

    async def test_serials_counted_earlier_in_the_location_are_rejected(self):
        lines, client, *_ = await _capture("FULL", ["S1", "S2", "Done"], counted=lambda product_id: ["s1"])
        self.assertEqual([l.get("serial_number") for l in lines], ["S2", None])
        self.assertIn("Serial S1 has already been scanned.", client.alerts)

    async def test_back_during_serial_scan_abandons_the_line(self):
        lines, *_ = await _capture("FULL", ["S1", "back"])
        self.assertIsNone(lines)


class SerialCountMergeAndSummaryTest(unittest.TestCase):
    def test_each_serial_is_its_own_line_and_unlabelled_quantities_merge(self):
        rows = {}
        base = {"product_id": "SKU-1", "owner_id": "OWN", "condition_code": "GOOD"}
        for line in (
            {**base, "serial_number": "S1", "counted_quantity": 1},
            {**base, "serial_number": "S2", "counted_quantity": 1},
            {**base, "counted_quantity": 2, "unlabelled": True},
            {**base, "counted_quantity": 1, "unlabelled": True},
        ):
            location_count._merge_count_line(rows, line)
        self.assertEqual(len(rows), 3)
        self.assertEqual(sorted(location_count._counted_serials(rows, "SKU-1")), ["S1", "S2"])
        quantity = next(line for line in rows.values() if not line.get("serial_number"))
        self.assertEqual((quantity["counted_quantity"], quantity["unlabelled"]), (3, True))

    def test_summary_reports_serial_resolutions(self):
        text = location_count._summary_text("A-01", {
            "posted": False, "count_mode": "COUNT_CHECK",
            "summary": {"total_lines": 4, "matched_lines": 1, "variance_lines": 3},
            "results": [
                {"serial_number": "S1", "serial_resolution": "MATCHED"},
                {"serial_number": "S2", "serial_resolution": "MISPLACED", "from_location_id": "B-02"},
                {"serial_number": "S3", "serial_resolution": "MISSING"},
                {"serial_number": None, "serial_resolution": None},
            ],
        })
        self.assertIn("Serials: 1 matched, 1 misplaced, 1 missing", text)
        self.assertIn("Misplaced: S2 from B-02", text)
        plain = location_count._summary_text("A-01", {"summary": {}, "results": [{"serial_number": None}]})
        self.assertNotIn("Serials:", plain)


class _SubmitHarness:
    def _lines(self):
        rows = {}
        base = {"product_id": "SKU-1", "owner_id": "OWN", "condition_code": "GOOD"}
        for line in (
            {**base, "serial_number": "S1", "counted_quantity": 1},
            {**base, "serial_number": "BAD", "counted_quantity": 1},
            {**base, "counted_quantity": 0, "unlabelled": True},
        ):
            location_count._merge_count_line(rows, line)
        return rows

    async def _submit(self, rows, responses, effect):
        client = _Client(responses)
        submit = AsyncMock(side_effect=effect)
        with patch.object(location_count, "_submit_location_count", submit):
            result = await location_count._submit_with_serial_recovery(
                client, None, {}, rows, task_header_id=None, location_id="A-01",
                count_mode="COUNT_CHECK", reason_code=None,
            )
        return result, submit, client


class SubmitSerialRecoveryTest(_SubmitHarness, unittest.IsolatedAsyncioTestCase):
    async def test_rejected_serial_is_rescanned_and_resubmitted(self):
        rows = self._lines()
        result, submit, client = await self._submit(
            rows, ["S3"], [ValueError("lines[1]: Serial BAD is in packed carton C1 at A-01"), {"summary": {}}],
        )
        self.assertEqual(result, {"summary": {}})
        serials = [line.get("serial_number") for line in submit.await_args.args[2]["lines"]]
        self.assertEqual(serials, ["S1", "S3", None])
        self.assertEqual(sorted(location_count._counted_serials(rows, "SKU-1")), ["S1", "S3"])

    async def test_back_keeps_the_captured_lines(self):
        rows = self._lines()
        result, _, _ = await self._submit(rows, ["back"], [ValueError("Serial BAD is not expected here")])
        self.assertIsNone(result)
        self.assertEqual(len(rows), 3)

    async def test_other_errors_propagate(self):
        with self.assertRaisesRegex(ValueError, "locked"):
            await self._submit(self._lines(), [], [ValueError("Location A-01 is locked")])


if __name__ == "__main__":
    unittest.main()


from Handset.Common.Flows._api import ApiError


class StructuredCountErrorTest(_SubmitHarness, unittest.IsolatedAsyncioTestCase):
    def _rejection(self, index):
        return ApiError("Serial problem", status=422, payload={"message": "Serial problem", "errors": {
            "serial_numbers": [{"index": index, "serial": None, "message": "Serial problem"}],
        }})

    async def test_line_index_maps_to_that_lines_serial(self):
        rows = self._lines()
        result, submit, _ = await self._submit(rows, ["S5"], [self._rejection(0), {"summary": {}}])
        serials = [line.get("serial_number") for line in submit.await_args.args[2]["lines"]]
        self.assertEqual(serials, ["S5", "BAD", None])

    async def test_entry_on_a_quantity_line_keeps_the_lines_for_the_operator(self):
        rows = self._lines()
        result, submit, client = await self._submit(rows, [], [self._rejection(2)])
        self.assertIsNone(result)
        self.assertEqual(client.alerts, ["Serial problem"])
        self.assertEqual(len(rows), 3)


def _stock(serials=0, loose=0):
    return [{"id": i, "quantity": 1, "serial_number": f"E{i}"} for i in range(serials)] + (
        [{"id": 99, "quantity": loose, "serial_number": None}] if loose else []
    )


class SerialCountShortfallTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_scans_with_expected_serials_asks_before_counting_them_missing(self):
        lines, client, *_ = await _capture("FULL", ["Done", "Continue"], rows=_stock(serials=3))
        self.assertIn("No serials scanned — 3 expected serials will be counted missing. Continue?", client.prompts)
        self.assertEqual(lines[-1]["unlabelled"], True)

    async def test_back_from_the_confirmation_resumes_scanning_with_the_scans_kept(self):
        lines, client, *_ = await _capture(
            "FULL", ["S1", "Done", "back", "S2", "Done"], rows=_stock(serials=2), unlabelled_qty=0,
        )
        self.assertTrue(any(p.startswith("Counted 1 serial(s) + 0 unlabelled = 1") for p in client.prompts))
        self.assertTrue(any("Expected 2 here: 1 short" in p for p in client.prompts))
        self.assertEqual([l.get("serial_number") for l in lines], ["S1", "S2", None])

    async def test_shortfall_counts_unlabelled_units(self):
        lines, client, *_ = await _capture(
            "FULL", ["S1", "Done", "Continue"], rows=_stock(serials=2, loose=3), unlabelled_qty=2,
        )
        self.assertTrue(any("= 3\nExpected 5 here: 2 short" in p for p in client.prompts))
        self.assertEqual(len(lines), 2)

    async def test_complete_count_needs_no_confirmation(self):
        lines, client, *_ = await _capture(
            "FULL", ["S1", "S2", "Done"], rows=_stock(serials=2, loose=1), unlabelled_qty=1,
        )
        self.assertFalse(any("Continue?" in p for p in client.prompts))

    async def test_nothing_expected_needs_no_confirmation(self):
        lines, client, *_ = await _capture("FULL", ["Done"])
        self.assertFalse(any("Continue?" in p for p in client.prompts))


class SerialCountPromptTest(unittest.IsolatedAsyncioTestCase):
    async def test_undo_removes_the_last_scan(self):
        lines, *_ = await _capture("FULL", ["S1", "WRONG", ("Undo last", True), "S2", ("Done", True)])
        self.assertEqual([l.get("serial_number") for l in lines], ["S1", "S2", None])

    async def test_scanned_serials_that_read_like_commands_stay_serials(self):
        lines, *_ = await _capture(
            "FULL", [("DONE", False), ("back", False), ("Undo last", False), ("Done", True)],
        )
        self.assertEqual([l.get("serial_number") for l in lines], ["DONE", "back", "Undo last", None])


class StructuredCountReenterTest(_SubmitHarness, unittest.IsolatedAsyncioTestCase):
    async def test_whole_request_entry_keeps_the_lines(self):
        rows = self._lines()
        error = ApiError("Count the serials again", status=422, payload={"errors": {"serial_numbers": [
            {"index": None, "serial": None, "message": "Count the serials again"},
        ]}})
        result, submit, client = await self._submit(rows, [], [error])
        self.assertIsNone(result)
        self.assertEqual(client.alerts, ["Count the serials again"])
        self.assertEqual(len(rows), 3)
