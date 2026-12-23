import asyncio
import unittest
from unittest.mock import AsyncMock

from ClientManager import ClientManager


class ClientManagerAlertTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sio = AsyncMock()
        self.client = ClientManager("test-session", self.sio)
        self.pending = None

    async def asyncTearDown(self):
        if self.pending and not self.pending.done():
            self.pending.cancel()
            await asyncio.gather(self.pending, return_exceptions=True)

    async def show_alert(self, text, **fields):
        self.pending = asyncio.create_task(self.client.alert(text, **fields))
        await asyncio.sleep(0)
        self.sio.emit.assert_awaited()
        return self.sio.emit.call_args.args[1]

    async def test_alert_explicitly_sends_error_severity_and_waits_for_acknowledgement(self):
        payload = await self.show_alert("Purchase Order Not Found")
        self.assertEqual(
            payload,
            {
                "title": "Purchase Order Not Found",
                "type": "alert",
                "severity": "error",
                "request_id": payload["request_id"],
            },
        )
        self.assertFalse(self.pending.done())
        self.client.future.set_result("")
        self.assertEqual(await self.pending, "")

    async def test_informational_alert_preserves_text_and_label_on_reconnection(self):
        payload = await self.show_alert(
            "Printed label for PALLET-123",
            severity="info",
            prompt_label="Print complete",
        )
        self.assertEqual(payload["severity"], "info")
        self.assertEqual(payload["prompt_label"], "Print complete")
        await self.client.handle_reconnection()
        self.sio.emit.assert_awaited_with("input_request", payload, room="test-session")

    async def test_error_diagnostics_survive_reconnection(self):
        payload = await self.show_alert("Database error: Item not found\nQuery content: select item")
        self.assertEqual(payload["severity"], "error")
        self.assertIn("details", payload)
        await self.client.handle_reconnection()
        self.sio.emit.assert_awaited_with("input_request", payload, room="test-session")

    async def test_next_request_clears_alert_metadata_and_keeps_custom_labels(self):
        await self.show_alert("Item not found")
        self.client.future.set_result("")
        await self.pending
        self.pending = asyncio.create_task(
            self.client.handset_input(
                "Scan another item",
                prompt_label="Item",
                input_label="Scan barcode",
            )
        )
        await asyncio.sleep(0)
        payload = self.sio.emit.call_args.args[1]
        self.assertNotIn("severity", payload)
        self.assertNotIn("details", payload)
        self.assertEqual(payload["prompt_label"], "Item")
        self.assertEqual(payload["input_label"], "Scan barcode")
        await self.client.handle_reconnection()
        self.sio.emit.assert_awaited_with("input_request", payload, room="test-session")

    async def test_rejects_unknown_severity_before_emitting(self):
        with self.assertRaises(ValueError):
            await self.client.alert("Message", severity="unexpected")
        self.sio.emit.assert_not_awaited()

    async def test_concurrent_prompt_is_rejected_without_disturbing_original(self):
        payload = await self.show_alert("Original")
        with self.assertRaisesRegex(RuntimeError, "Only one handset prompt"):
            await self.client.handset_input("Competing")
        self.assertEqual(self.client.pending_request, payload)
        self.assertFalse(self.pending.done())

    async def test_empty_prompt_and_header_survive_reconnect(self):
        await self.client.title("Receive")
        payload = await self.show_alert("")
        self.sio.emit.reset_mock()
        await self.client.handle_reconnection()
        self.sio.emit.assert_any_await("title", {"title": "Receive"}, room="test-session")
        self.sio.emit.assert_awaited_with("input_request", payload, room="test-session")
