"""The shared serial scan flow: one serial per unit, undo, and server rejections."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Common.Flows import scan_serials


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.prompts = []
        self.alerts = []
        self.handset_token = "token"

    async def handset_input(self, prompt, type="input", options=None, **fields):
        self.prompts.append((prompt, type, options))
        # ``(text, is_option)``: a menu choice versus scanned text, as the UI reports it.
        answer = self.responses.pop(0)
        if isinstance(answer, tuple):
            answer, self.last_input_was_option = answer
        else:
            self.last_input_was_option = None
        return answer

    async def alert(self, message, **fields):
        self.alerts.append(str(message))


class _Response:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _ProbeSession:
    def __init__(self, invalid):
        self.invalid = set(invalid)
        self.urls = []

    def get(self, url, headers=None):
        self.urls.append(url)
        serial = url.rsplit("/", 1)[-1]
        return _Response(422 if serial in self.invalid else 200)


class CaptureModeTest(unittest.TestCase):
    def test_modes_decide_which_processes_ask(self):
        def product(mode):
            return {"serial_capture": mode}

        self.assertEqual(scan_serials.capture_mode({}), "NONE")
        self.assertEqual(scan_serials.capture_mode(None), "NONE")
        self.assertEqual(
            [mode for mode in ("NONE", "IN", "OUT", "IN_OUT", "FULL") if scan_serials.captures_on_receipt(product(mode))],
            ["IN", "IN_OUT", "FULL"],
        )
        self.assertEqual(
            [mode for mode in ("NONE", "IN", "OUT", "IN_OUT", "FULL") if scan_serials.captures_on_pack(product(mode))],
            ["OUT", "IN_OUT", "FULL"],
        )
        self.assertEqual(
            [mode for mode in ("NONE", "IN", "OUT", "in_out", "FULL") if scan_serials.captures_on_adjustment(product(mode))],
            ["in_out", "FULL"],
        )


class ScanSerialsTest(unittest.IsolatedAsyncioTestCase):
    async def test_prompts_once_per_unit_and_sends_scans_raw(self):
        gs1 = "]d2010950110153000321SN-1\x1d10LOT"
        client = _FakeClient([gs1, " sn-2 "])

        result = await scan_serials.run(client, quantity=2, product_id="SKU-1", action="received")

        self.assertEqual(result, {"status": "ok", "outputs": {"serial_numbers": [gs1, "sn-2"]}})
        self.assertTrue(client.prompts[0][0].startswith("Scan serial 1 of 2 received\nSKU-1"))
        self.assertTrue(client.prompts[1][0].startswith("Scan serial 2 of 2"))
        self.assertEqual(client.prompts[0][2], ["back"])
        self.assertEqual(client.prompts[1][2], ["back", scan_serials.UNDO_OPTION])

    def test_display_serial_reads_the_gs1_serial_and_leaves_plain_scans(self):
        show = scan_serials.display_serial
        self.assertEqual(show("]d2010950110153000321SN-1\x1d10LOT"), "SN-1")
        self.assertEqual(show("(01)09501101530003(21)SN-2(10)LOT"), "SN-2")
        self.assertEqual(show("010950110153000321SN-3\x1d17271231"), "SN-3")
        self.assertEqual(show("]C1010950110153000310LOT\x1d21SN-4"), "SN-4")
        # Plain scans, non-GS1 symbologies, GS1 without (21) and unreadable GS1 show as read.
        for raw in ("SN-5", "]A0SN-6", "(01)09501101530003", "]d2XX", "(21"):
            self.assertEqual(show(raw), raw)

    async def test_last_and_rescan_prompts_show_the_parsed_gs1_serial(self):
        gs1 = "]d2010950110153000321SN-1\x1d10LOT"
        client = _FakeClient([gs1, "sn-2"])
        result = await scan_serials.run(client, quantity=2, product_id="SKU-1", action="received")
        # Sent raw; shown parsed.
        self.assertEqual(result["outputs"]["serial_numbers"], [gs1, "sn-2"])
        self.assertIn("Last: SN-1", client.prompts[1][0])
        self.assertNotIn(gs1, client.prompts[1][0])

        client = _FakeClient(["S9"])
        await scan_serials.rescan(client, ["(01)09501101530003(21)S1", "S2"], [0], product_id="SKU-1")
        self.assertIn("Was: S1", client.prompts[0][0])
        self.assertNotIn("(21)", client.prompts[0][0])

    async def test_rejects_a_repeat_scan_case_insensitively(self):
        client = _FakeClient(["ab1", "AB1", "", "ab2"])

        result = await scan_serials.run(client, quantity=2)

        self.assertEqual(result["outputs"]["serial_numbers"], ["ab1", "ab2"])
        self.assertEqual(client.alerts, ["Serial AB1 has already been scanned.", "Serial number cannot be blank."])

    async def test_undo_removes_the_last_scan(self):
        client = _FakeClient(["S1", "WRONG", scan_serials.UNDO_OPTION, "S2", "S3"])

        result = await scan_serials.run(client, quantity=3)

        self.assertEqual(result["outputs"]["serial_numbers"], ["S1", "S2", "S3"])
        self.assertIn("Removed: WRONG", client.prompts[3][0])
        self.assertTrue(client.prompts[3][0].startswith("Scan serial 2 of 3"))

    async def test_back_returns_the_scans_so_far(self):
        client = _FakeClient(["S1", "back"])

        result = await scan_serials.run(client, quantity=3)

        self.assertEqual(result, {"status": "cancel", "outputs": {"serial_numbers": ["S1"]}})

    async def test_kept_scans_resume_or_review(self):
        resumed = _FakeClient(["S3"])
        result = await scan_serials.run(resumed, quantity=3, initial=["S1", "S2"])
        self.assertEqual(result["outputs"]["serial_numbers"], ["S1", "S2", "S3"])
        self.assertTrue(resumed.prompts[0][0].startswith("Scan serial 3 of 3"))

        kept = _FakeClient([scan_serials.KEEP_OPTION])
        result = await scan_serials.run(kept, quantity=2, initial=["S1", "S2", "S3"])
        self.assertEqual(result, {"status": "ok", "outputs": {"serial_numbers": ["S1", "S2"]}})
        self.assertEqual(kept.prompts[0][1], "select")

        rescanned = _FakeClient([scan_serials.RESCAN_ALL_OPTION, "T1"])
        result = await scan_serials.run(rescanned, quantity=1, initial=["S1"])
        self.assertEqual(result["outputs"]["serial_numbers"], ["T1"])

    async def test_zero_quantity_needs_no_scan(self):
        client = _FakeClient()
        self.assertEqual((await scan_serials.run(client, quantity=0))["outputs"]["serial_numbers"], [])
        self.assertEqual(client.prompts, [])


class SerialErrorTest(unittest.IsolatedAsyncioTestCase):
    def test_finds_the_scans_a_message_names(self):
        serials = ["sn-1", "]C1(01)09501101530003(21)SN-2", "SN-3"]
        self.assertEqual(
            scan_serials.serials_named_in_error("Serial SN-1 is already on hand for product SKU-1", serials), [0],
        )
        # A GS1 scan is sent whole; the server names the serial it read.
        self.assertEqual(scan_serials.serials_named_in_error("Serial SN-2 is not on hand", serials), [1])
        self.assertEqual(
            scan_serials.serials_named_in_error("Serials not pre-advised on line L1: SN-3, sn-1", serials), [0, 2],
        )
        self.assertEqual(
            scan_serials.serials_named_in_error("Serial number is longer than 50 characters", ["NUMBER"]), [],
        )
        # A name inside an ordinary scan is not a match; only a GS1 scan can contain it.
        self.assertEqual(scan_serials.serials_named_in_error("Serial ON is bad", ["TOO-LONG"]), [])
        self.assertEqual(scan_serials.serials_named_in_error("Serial S-1 is bad", ["0109501101530003 21S-1\x1d10L"]), [0])

    async def test_rescans_the_named_serial_only(self):
        client = _FakeClient(["S9"])

        resolved = await scan_serials.resolve_serial_error(
            client,
            "Serial S2 is already on hand for product SKU-1",
            [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2", "S3"]}],
        )

        self.assertEqual(resolved, {"status": "ok", "serial_numbers": [["S1", "S9", "S3"]]})
        self.assertEqual(client.alerts[0], "Serial S2 is already on hand for product SKU-1")
        self.assertTrue(client.prompts[0][0].startswith("Rescan serial 2 of 3"))

    async def test_rescan_rejects_another_units_serial(self):
        client = _FakeClient(["s1", "S4"])

        resolved = await scan_serials.resolve_serial_error(
            client, "Serial S2 is allocated", [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2"]}],
        )

        self.assertEqual(resolved["serial_numbers"], [["S1", "S4"]])
        self.assertIn("Serial s1 has already been scanned.", client.alerts)

    async def test_asks_the_server_which_scan_it_cannot_read(self):
        client = _FakeClient(["GOOD-2"])
        session = _ProbeSession(invalid={"TOO-LONG"})

        resolved = await scan_serials.resolve_serial_error(
            client,
            "Serial number is longer than 50 characters; scan the serial on its own",
            [{"product_id": "SKU 1", "serial_numbers": ["GOOD-1", "TOO-LONG"]}],
            session=session,
            headers={},
        )

        self.assertEqual(resolved["serial_numbers"], [["GOOD-1", "GOOD-2"]])
        self.assertTrue(session.urls[0].endswith("/serials/SKU%201/GOOD-1"))

    async def test_repeated_serial_rescans_the_later_scan(self):
        client = _FakeClient(["B-2"])

        resolved = await scan_serials.resolve_serial_error(
            client,
            "Serial B-1 appears more than once in this request",
            [
                {"product_id": "SKU-1", "serial_numbers": ["B-1"]},
                {"product_id": "SKU-1", "serial_numbers": ["b-1"]},
            ],
        )

        self.assertEqual(resolved["serial_numbers"], [["B-1"], ["B-2"]])

    async def test_other_errors_are_left_to_the_caller(self):
        client = _FakeClient()
        groups = [{"product_id": "SKU-1", "serial_numbers": ["S1"]}]

        self.assertEqual(
            (await scan_serials.resolve_serial_error(client, "Location is locked", groups))["status"], "unhandled",
        )
        self.assertEqual(
            (await scan_serials.resolve_serial_error(client, "Serial S1 is bad", [{"serial_numbers": []}]))["status"],
            "unhandled",
        )
        with patch.object(scan_serials, "find_invalid_serials", AsyncMock(return_value=[])):
            result = await scan_serials.resolve_serial_error(
                client, "Scan one serial per unit: expected 2, got 1", groups,
            )
        self.assertEqual(result["status"], "unhandled")
        self.assertEqual(client.alerts, [])

    async def test_back_during_rescan_cancels(self):
        client = _FakeClient(["back"])

        resolved = await scan_serials.resolve_serial_error(
            client, "Serial S1 is already on hand", [{"product_id": "SKU-1", "serial_numbers": ["S1"]}],
        )

        self.assertEqual(resolved, {"status": "cancel"})


if __name__ == "__main__":
    unittest.main()


from Handset.Common.Flows._api import ApiError, response_error, response_failure


def _rejection(message, entries, status=422, **errors):
    payload = {"code": status, "message": message, "errors": {**errors, "serial_numbers": entries}}
    return ApiError(message, status=status, payload=payload)


class _JsonResponse:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    async def json(self):
        return self.payload

    async def text(self):
        return str(self.payload)


class StructuredSerialErrorTest(unittest.IsolatedAsyncioTestCase):
    async def test_api_error_keeps_the_entries_and_the_plain_message(self):
        response = _JsonResponse(422, {
            "message": "Validation failed",
            "errors": {
                "receipt": "Serial S2 is already on hand for product SKU-1",
                "serial_numbers": [{"index": 1, "serial": "S2", "message": "Serial S2 is already on hand for product SKU-1"}],
            },
        })
        error = await response_failure(response)
        self.assertEqual(str(error), "Serial S2 is already on hand for product SKU-1")
        self.assertEqual(error.status, 422)
        self.assertEqual(error.serial_errors[0]["index"], 1)
        self.assertIsInstance(error, ValueError)
        self.assertIsInstance(error, RuntimeError)
        plain = await response_failure(_JsonResponse(400, {"message": "Location is locked"}))
        self.assertIsNone(plain.serial_errors)
        self.assertEqual(await response_error(_JsonResponse(400, {"message": "Location is locked"})), "Location is locked")

    async def test_index_picks_the_scan_even_when_the_message_names_another(self):
        client = _FakeClient(["S9"])
        error = _rejection("Serial S1 conflicts", [{"index": 2, "serial": "S3", "message": "Serial S3 is allocated"}])

        resolved = await scan_serials.resolve_serial_error(
            client, error, [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2", "S3"]}],
        )

        self.assertEqual(resolved["serial_numbers"], [["S1", "S2", "S9"]])
        self.assertTrue(client.prompts[0][0].startswith("Rescan serial 3 of 3"))

    async def test_structured_entries_skip_the_lookup_probe(self):
        client = _FakeClient(["OK-2"])
        error = _rejection(
            "Serial number is longer than 50 characters; scan the serial on its own",
            [{"index": 1, "serial": "X" * 60, "message": "too long"}],
        )
        with patch.object(scan_serials, "find_invalid_serials", AsyncMock()) as probe:
            resolved = await scan_serials.resolve_serial_error(
                client, error, [{"product_id": "SKU-1", "serial_numbers": ["OK-1", "X" * 60]}],
            )
        probe.assert_not_awaited()
        self.assertEqual(resolved["serial_numbers"], [["OK-1", "OK-2"]])

    async def test_line_entries_find_their_group(self):
        client = _FakeClient(["B-9"])
        error = _rejection("Serial B-2 is already on hand", [
            {"index": 1, "serial": "B-2", "shipment_line_id": "L2", "message": "Serial B-2 is already on hand"},
        ])
        groups = [
            {"product_id": "SKU-1", "serial_numbers": ["A-1", "A-2"], "match": {"shipment_line_id": "L1"}},
            {"product_id": "SKU-2", "serial_numbers": ["B-1", "B-2"], "match": {"shipment_line_id": "L2"}},
        ]

        resolved = await scan_serials.resolve_serial_error(client, error, groups)

        self.assertEqual(resolved["serial_numbers"], [["A-1", "A-2"], ["B-1", "B-9"]])

    async def test_entry_without_index_falls_back_to_its_serial(self):
        client = _FakeClient(["N2"])
        error = _rejection("Serial s2 is bad", [{"index": None, "serial": "s2", "message": "bad"}])
        resolved = await scan_serials.resolve_serial_error(
            client, error, [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2"]}],
        )
        self.assertEqual(resolved["serial_numbers"], [["S1", "N2"]])

    async def test_whole_request_entries_ask_to_scan_again(self):
        client = _FakeClient()
        error = _rejection(
            "Scan one serial per unit: expected 3, got 2",
            [{"index": None, "serial": None, "message": "Scan one serial per unit: expected 3, got 2"}],
        )
        resolved = await scan_serials.resolve_serial_error(
            client, error, [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2"]}],
        )
        self.assertEqual(resolved, {"status": "reenter", "groups": [0]})
        self.assertEqual(client.alerts, ["Scan one serial per unit: expected 3, got 2"])
        self.assertEqual(client.prompts, [])

    async def test_whole_request_entry_for_one_line_reenters_only_that_line(self):
        error = _rejection("Line L2 needs serials", [
            {"index": None, "serial": None, "shipment_line_id": "L2", "message": "Line L2 needs serials"},
        ])
        groups = [
            {"serial_numbers": ["A-1"], "match": {"shipment_line_id": "L1"}},
            {"serial_numbers": ["B-1"], "match": {"shipment_line_id": "L2"}},
        ]
        resolved = await scan_serials.resolve_serial_error(_FakeClient(), error, groups)
        self.assertEqual(resolved, {"status": "reenter", "groups": [1]})

    async def test_response_without_the_field_uses_the_message(self):
        client = _FakeClient(["S9"])
        error = ApiError("Serial S2 is already on hand", status=422, payload={"message": "Serial S2 is already on hand"})
        resolved = await scan_serials.resolve_serial_error(
            client, error, [{"product_id": "SKU-1", "serial_numbers": ["S1", "S2"]}],
        )
        self.assertEqual(resolved["serial_numbers"], [["S1", "S9"]])

    async def test_empty_entries_are_left_to_the_caller(self):
        error = _rejection("Odd", [])
        resolved = await scan_serials.resolve_serial_error(
            _FakeClient(), error, [{"product_id": "SKU-1", "serial_numbers": ["S1"]}],
        )
        self.assertEqual(resolved["status"], "unhandled")


class CommandCollisionTest(unittest.IsolatedAsyncioTestCase):
    async def test_scanned_text_that_reads_like_a_command_is_a_serial(self):
        client = _FakeClient([("back", False), ("Undo last", False), ("DONE", False)])
        result = await scan_serials.run(client, quantity=3)
        self.assertEqual(result["outputs"]["serial_numbers"], ["back", "Undo last", "DONE"])

    async def test_menu_choices_are_commands(self):
        client = _FakeClient([("S1", False), ("Undo last", True), ("S2", False), ("back", True)])
        result = await scan_serials.run(client, quantity=3)
        self.assertEqual(result, {"status": "cancel", "outputs": {"serial_numbers": ["S2"]}})

    async def test_count_scan_keeps_command_like_serials(self):
        client = _FakeClient([("Done", False), ("done", False), ("Done", True)])
        result = await scan_serials.run_until_done(client)
        # The second is a repeat of the first, case-insensitively.
        self.assertEqual(result["outputs"]["serial_numbers"], ["Done"])
        self.assertIn("Serial done has already been scanned.", client.alerts)

    async def test_count_scan_resumes_from_kept_scans(self):
        client = _FakeClient([("S2", False), ("Done", True)])
        result = await scan_serials.run_until_done(client, initial=["S1"])
        self.assertEqual(result["outputs"]["serial_numbers"], ["S1", "S2"])
        self.assertTrue(client.prompts[0][0].startswith("Scan serial 2"))

    async def test_rescan_accepts_a_serial_named_back(self):
        client = _FakeClient([("back", False)])
        self.assertEqual(await scan_serials.rescan(client, ["S1"], [0]), ["back"])
        client = _FakeClient([("back", True)])
        self.assertIsNone(await scan_serials.rescan(client, ["S1"], [0]))

    async def test_ui_without_the_flag_falls_back_to_the_text(self):
        client = _FakeClient(["S1", "back"])
        result = await scan_serials.run(client, quantity=2)
        self.assertEqual(result["status"], "cancel")


class OptionFlagTest(unittest.TestCase):
    def test_client_records_whether_the_answer_was_a_menu_choice(self):
        import asyncio
        from ClientManager import ClientManager

        async def answer(data):
            client = ClientManager("sid", sio=None)
            client.pending_request = {"request_id": "r1"}
            client.future = asyncio.get_running_loop().create_future()
            client.accept_response({"input": "back", "request_id": "r1", **data})
            return client.last_input_was_option

        self.assertIs(asyncio.run(answer({"option": True})), True)
        self.assertIs(asyncio.run(answer({"option": False})), False)
        self.assertIsNone(asyncio.run(answer({})))
        self.assertIsNone(asyncio.run(answer({"option": "yes"})))
