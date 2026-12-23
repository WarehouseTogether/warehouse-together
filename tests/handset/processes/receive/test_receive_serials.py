"""Receiving asks for one serial per unit for IN, IN_OUT and FULL products."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Receive import BlindReceive, receive_asn, receive_delivery, receive_purchase_order


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.prompts = []
        self.alerts = []
        self.handset_token = "token"
        self.refresh_desktop_ui = AsyncMock()
        self.title = AsyncMock()

    async def handset_input(self, prompt, type="input", options=None, **fields):
        self.prompts.append(prompt)
        answer = self.responses.pop(0)
        if isinstance(answer, tuple):
            answer, self.last_input_was_option = answer
        else:
            self.last_input_was_option = None
        return answer

    async def alert(self, message, **fields):
        self.alerts.append(str(message))


class _Config:
    def __init__(self, **values):
        self.values = values

    async def get(self, name, default=None, **kwargs):
        return self.values.get(name, default)


def _product(mode):
    return {"id": "SKU-1", "description": "Scanner", "serial_capture": mode}


class _BlindReceiveHarness:
    async def _run(self, mode, responses, submit_effect):
        client = _FakeClient(responses)
        submit = AsyncMock(side_effect=submit_effect)
        product = _product(mode)
        with (
            patch.object(BlindReceive, "validate_location", AsyncMock(return_value={"id": "INB"})),
            patch.object(BlindReceive, "scan_product", AsyncMock(side_effect=[
                {"status": "ok", "outputs": {"product_id": "SKU-1", "product": product}},
                {"status": "cancel", "outputs": {}},
            ])),
            patch.object(BlindReceive, "resolve_owner", AsyncMock(return_value={
                "status": "ok", "outputs": {"owner_id": "OWN", "prompted": False},
            })),
            patch.object(BlindReceive, "capture_receipt_attributes", AsyncMock(return_value={
                "status": "ok", "outputs": {"product": product},
            })),
            patch.object(BlindReceive, "enter_product_qty", AsyncMock(return_value={
                "status": "ok", "outputs": {"base_qty": 2, "product": product},
            })),
            patch.object(BlindReceive, "submit_receipt", submit),
        ):
            await BlindReceive.start(
                client, {"id": 7}, _Config(default_receiving_location="INB", capture_lpn=False),
            )
        return client, submit


class BlindReceiveSerialTest(_BlindReceiveHarness, unittest.IsolatedAsyncioTestCase):
    async def test_in_mode_scans_one_serial_per_unit_after_quantity(self):
        client, submit = await self._run("IN", ["S1", "S2"], [{"data": [{"id": "R1"}]}])

        payload = submit.await_args.args[1]
        self.assertEqual(payload["serial_numbers"], ["S1", "S2"])
        self.assertEqual(payload["quantity"], 2)
        self.assertTrue(client.prompts[0].startswith("Scan serial 1 of 2 received"))
        self.assertIn("Success: Receipt recorded", client.alerts)

    async def test_mode_without_receipt_capture_sends_no_serials(self):
        for mode in ("NONE", "OUT"):
            client, submit = await self._run(mode, [], [{"data": [{"id": "R1"}]}])
            self.assertNotIn("serial_numbers", submit.await_args.args[1])
            self.assertEqual(client.prompts, [])

    async def test_rejected_serial_is_rescanned_and_receipt_resubmitted(self):
        client, submit = await self._run(
            "IN_OUT",
            ["S1", "S2", "S3"],
            [ValueError("Serial S2 is already on hand for product SKU-1"), {"data": [{"id": "R1"}]}],
        )

        self.assertEqual(submit.await_count, 2)
        self.assertEqual(submit.await_args_list[0].args[1]["serial_numbers"], ["S1", "S2"])
        self.assertEqual(submit.await_args_list[1].args[1]["serial_numbers"], ["S1", "S3"])
        self.assertTrue(client.prompts[2].startswith("Rescan serial 2 of 2"))
        self.assertEqual(client.alerts[0], "Serial S2 is already on hand for product SKU-1")

    async def test_other_failures_return_to_quantity_and_keep_the_scans(self):
        # Location error -> back to quantity (same 2) -> keep the scans -> retry succeeds.
        client, submit = await self._run(
            "FULL",
            ["S1", "S2", "Keep serials"],
            [ValueError("Location INB does not allow stock in"), {"data": [{"id": "R1"}]}],
        )

        self.assertEqual(submit.await_count, 2)
        self.assertEqual(submit.await_args_list[1].args[1]["serial_numbers"], ["S1", "S2"])
        self.assertEqual(client.alerts[0], "Location INB does not allow stock in")


class ReceiptPayloadTest(unittest.IsolatedAsyncioTestCase):
    async def test_line_receipts_send_serials(self):
        for module, args in (
            (receive_delivery, ("SKU-1", 1, "LINE", "INB", None, "token")),
            (receive_purchase_order, ("SKU-1", 1, "LINE", "INB", None, "token")),
        ):
            with patch.object(module, "submit_receipt", AsyncMock(return_value={"data": []})) as submit:
                await module.post_receipt(*args, user_id=1, serial_numbers=["S1"])
            self.assertEqual(submit.await_args.args[1]["serial_numbers"], ["S1"])
            with patch.object(module, "submit_receipt", AsyncMock(return_value={"data": []})) as submit:
                await module.post_receipt(*args, user_id=1)
            self.assertNotIn("serial_numbers", submit.await_args.args[1])


class ReceiveASNSerialTest(unittest.IsolatedAsyncioTestCase):
    def _lines(self):
        return [
            {"id": "L1", "product_id": "SKU-1", "product": _product("IN"), "remaining_quantity": 2,
             "expected_attributes": {"serial_numbers": ["S1", "S2"]}},
            {"id": "L2", "product_id": "SKU-2", "product": {"id": "SKU-2", "serial_capture": "NONE"},
             "remaining_quantity": 3},
        ]

    async def test_serial_lines_scan_per_unit_and_pre_advice_is_accepted(self):
        client = _FakeClient(["S1", "s2"])
        with patch.object(receive_asn, "capture_receipt_attributes", AsyncMock(return_value={"status": "ok", "outputs": {}})):
            payloads = await receive_asn._prepare_line_payloads(
                client, None, self._lines(),
                use_pre_advised_attributes=True,
                confirm_pre_advised_attributes=False,
                allow_attribute_override=False,
            )

        self.assertEqual(payloads[0]["serial_numbers"], ["S1", "s2"])
        self.assertNotIn("serial_numbers", payloads[1])

    async def test_back_during_serial_scan_abandons_the_container(self):
        client = _FakeClient(["back"])
        with patch.object(receive_asn, "capture_receipt_attributes", AsyncMock(return_value={"status": "ok", "outputs": {}})):
            payloads = await receive_asn._prepare_line_payloads(
                client, None, self._lines(),
                use_pre_advised_attributes=True,
                confirm_pre_advised_attributes=False,
                allow_attribute_override=False,
            )
        self.assertIsNone(payloads)

    async def test_unexpected_serial_is_rescanned_on_its_line(self):
        client = _FakeClient(["S2"])
        payload = {"lines": [
            {"shipment_line_id": "L1", "quantity": 2, "serial_numbers": ["S1", "X9"]},
            {"shipment_line_id": "L2", "quantity": 3},
        ]}
        submit = AsyncMock(side_effect=[ValueError("Serials not pre-advised on line L1: X9"), {"data": []}])
        with patch.object(receive_asn, "submit_receipt", submit):
            result = await receive_asn._submit_with_serial_recovery(client, {"id": 1}, payload, self._lines())

        self.assertEqual(result, {"data": []})
        self.assertEqual(submit.await_args.args[1]["lines"][0]["serial_numbers"], ["S1", "S2"])
        self.assertNotIn("serial_numbers", submit.await_args.args[1]["lines"][1])

    async def test_other_errors_propagate(self):
        client = _FakeClient()
        payload = {"lines": [{"shipment_line_id": "L1", "quantity": 2, "serial_numbers": ["S1", "S2"]}]}
        with patch.object(receive_asn, "submit_receipt", AsyncMock(side_effect=ValueError("Receipt confirmation was not received."))), \
             patch.object(receive_asn.scan_serials, "find_invalid_serials", AsyncMock(return_value=[])):
            with self.assertRaisesRegex(ValueError, "confirmation"):
                await receive_asn._submit_with_serial_recovery(client, {"id": 1}, payload, self._lines())


if __name__ == "__main__":
    unittest.main()


from Handset.Common.Flows._api import ApiError


def _rejection(message, entries):
    return ApiError(message, status=422, payload={"message": "Validation failed", "errors": {
        "receipt": message, "serial_numbers": entries,
    }})


class StructuredReceiptErrorTest(_BlindReceiveHarness, unittest.IsolatedAsyncioTestCase):
    async def test_indexed_entry_rescans_that_unit(self):
        client, submit = await self._run("IN", ["S1", "S2", "S7"], [
            _rejection("Serial S1 is already on hand for product SKU-1", [
                {"index": 0, "serial": "S1", "message": "Serial S1 is already on hand for product SKU-1"},
            ]),
            {"data": [{"id": "R1"}]},
        ])
        self.assertEqual(submit.await_args_list[1].args[1]["serial_numbers"], ["S7", "S2"])

    async def test_whole_request_entry_scans_every_serial_again(self):
        client, submit = await self._run("IN", ["S1", "S2", "T1", "T2"], [
            _rejection("Scan one serial per unit: expected 2, got 2", [
                {"index": None, "serial": None, "message": "Scan one serial per unit: expected 2, got 2"},
            ]),
            {"data": [{"id": "R1"}]},
        ])
        self.assertEqual(submit.await_args_list[1].args[1]["serial_numbers"], ["T1", "T2"])
        self.assertTrue(client.prompts[2].startswith("Scan serial 1 of 2"))


class StructuredASNErrorTest(unittest.IsolatedAsyncioTestCase):
    def _lines(self):
        return [
            {"id": "L1", "product_id": "SKU-1", "product": _product("IN"), "remaining_quantity": 1},
            {"id": "L2", "product_id": "SKU-1", "product": _product("IN"), "remaining_quantity": 1},
        ]

    async def _submit(self, responses, effect):
        client = _FakeClient(responses)
        payload = {"lines": [
            {"shipment_line_id": "L1", "quantity": 1, "serial_numbers": ["A"]},
            {"shipment_line_id": "L2", "quantity": 1, "serial_numbers": ["B"]},
        ]}
        submit = AsyncMock(side_effect=effect)
        with patch.object(receive_asn, "submit_receipt", submit):
            result = await receive_asn._submit_with_serial_recovery(client, {"id": 1}, payload, self._lines())
        return result, submit

    async def test_entry_names_its_line_and_index_within_it(self):
        result, submit = await self._submit(["C"], [
            _rejection("Serial B is already on hand", [
                {"index": 0, "serial": "B", "shipment_line_id": "L2", "message": "Serial B is already on hand"},
            ]),
            {"data": []},
        ])
        self.assertEqual([line["serial_numbers"] for line in submit.await_args.args[1]["lines"]], [["A"], ["C"]])

    async def test_whole_line_entry_rescans_that_line_only(self):
        result, submit = await self._submit(["D"], [
            _rejection("Line L1 serials rejected", [
                {"index": None, "serial": None, "shipment_line_id": "L1", "message": "Line L1 serials rejected"},
            ]),
            {"data": []},
        ])
        self.assertEqual([line["serial_numbers"] for line in submit.await_args.args[1]["lines"]], [["D"], ["B"]])


class ReceiptSerialPromptTest(_BlindReceiveHarness, unittest.IsolatedAsyncioTestCase):
    async def test_undo_last_removes_the_previous_scan(self):
        client, submit = await self._run("IN", ["S1", ("Undo last", True), "S2", "S3"], [{"data": [{"id": "R1"}]}])
        self.assertEqual(submit.await_args.args[1]["serial_numbers"], ["S2", "S3"])
        self.assertIn("Removed: S1", client.prompts[2])

    async def test_back_returns_to_quantity_and_keeps_the_scans(self):
        client, submit = await self._run("IN_OUT", ["S1", ("back", True), "S2"], [{"data": [{"id": "R1"}]}])
        self.assertEqual(submit.await_args.args[1]["serial_numbers"], ["S1", "S2"])
        self.assertTrue(client.prompts[2].startswith("Scan serial 2 of 2"))

    async def test_scanned_serials_that_read_like_commands_are_received(self):
        client, submit = await self._run(
            "IN", [("back", False), ("Undo last", False)], [{"data": [{"id": "R1"}]}],
        )
        self.assertEqual(submit.await_args.args[1]["serial_numbers"], ["back", "Undo last"])
