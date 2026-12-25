"""Full pallet picking, faked at the client and HTTP boundary."""
import unittest
from unittest.mock import patch

from Handset.Processes.Picking import full_pallet_picking
from runtime_config import API_BASE_URL

WORK = {
    "task_header": {"id": 12, "status": "RELEASED"},
    "task_detail": {
        "id": 5, "product_id": "MUG", "planned_quantity": "96", "actual_quantity": "0",
        "effective_from_location_id": "B01C01", "effective_from_container_id": "LP1",
    },
}  # fmt: skip


class Response:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    async def json(self):
        return self.payload

    async def text(self):
        return str(self.payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


class Session:
    """Hands out the queued work, then 404. Claims fail with the queued statuses first."""

    def __init__(self, work, claims=()):
        self.work, self.claims, self.calls = list(work), list(claims), []

    def request(self, method, url, headers=None, params=None, json=None):
        path = url.removeprefix(API_BASE_URL)
        self.calls.append((method, path, params or json))
        if path == "/tasks/next":
            return Response(200, {"data": self.work.pop(0)}) if self.work else Response(404, {"message": "None"})
        if path == "/tasks/claim" and self.claims:
            return Response(self.claims.pop(0), {"message": "Task was taken"})
        if path.startswith("/products/"):
            return Response(200, {"data": {"description": "Blue mug"}})
        return Response(200, {"data": {}})

    def get(self, url, headers=None):
        location = url.rsplit("/", 1)[1]
        return Response(200, {"data": {"id": location.upper()}})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def posts(self, path):
        return [payload for method, called, payload in self.calls if method == "POST" and called == path]


class Client:
    handset_token = "TOKEN"

    def __init__(self, answers):
        self.answers, self.prompts, self.alerts = list(answers), [], []

    async def title(self, _text):
        pass

    async def refresh_desktop_ui(self):
        pass

    async def alert(self, message, **_):
        self.alerts.append(message)

    async def handset_input(self, prompt, **_):
        self.prompts.append(prompt)
        return self.answers.pop(0)


class Config:
    def __init__(self, **values):
        self.values = values

    async def get(self, key, default=None, **_):
        return self.values.get(key, default)


class FullPalletPickingTest(unittest.IsolatedAsyncioTestCase):
    async def pick(self, session, answers, **settings):
        client = Client(answers)
        with patch.object(full_pallet_picking, "handset_session", return_value=session):
            result = await full_pallet_picking.start(client, {"id": 7}, Config(**settings))
        self.assertEqual(client.answers, [])
        return result, client

    async def test_pallet_moves_whole_to_the_marshalling_lane(self):
        session = Session([WORK])
        result, client = await self.pick(
            session, ["b01c01", "LP9", "lp1", "DOCK-1", "marshal-1"], staging_location_id="MARSHAL-1"
        )
        self.assertEqual(result, {"status": "ok", "outputs": {"pallets": 1}})
        self.assertEqual(session.calls[0][2]["filter[task_subtype]"], ["FULL_PALLET"])
        self.assertEqual(session.posts("/task-details/5/complete"), [{
            "user_id": 7, "actual_qty": "96", "expected_actual_quantity": "0", "from_location_id": "B01C01",
            "to_location_id": "MARSHAL-1", "to_container_id": "LP1",
        }])  # fmt: skip
        self.assertIn("Wrong pallet. Expected LP1", client.alerts)
        self.assertIn("Incorrect location scanned. Expected MARSHAL-1.", client.alerts)
        self.assertEqual(session.posts("/tasks/release"), [])

    async def test_without_a_configured_lane_the_scanned_one_is_used(self):
        session = Session([WORK])
        await self.pick(session, ["B01C01", "LP1", "marshal-2"])
        self.assertEqual(session.posts("/task-details/5/complete")[0]["to_location_id"], "MARSHAL-2")

    async def test_back_steps_back_and_then_releases_the_task(self):
        session = Session([WORK])
        result, _ = await self.pick(session, ["B01C01", "LP1", "back", "back", "back"])
        self.assertEqual(result["status"], "cancel")
        self.assertEqual(
            session.posts("/tasks/release"), [{"task_ids": [12], "status": "RELEASED", "clear": ["user_id"]}]
        )
        self.assertEqual(session.posts("/task-details/5/complete"), [])

    async def test_unfinished_pallet_is_resumed_without_claiming_it_again(self):
        work = {**WORK, "task_header": {"id": 12, "status": "IN_PROGRESS"}}
        session = Session([work])
        await self.pick(session, ["B01C01", "LP1", "MARSHAL-1"])
        self.assertEqual(session.posts("/tasks/claim"), [])

    async def test_pallet_taken_by_someone_else_is_skipped(self):
        session = Session([WORK, WORK], claims=[409])
        result, _ = await self.pick(session, ["B01C01", "LP1", "MARSHAL-1"])
        self.assertEqual(result["outputs"], {"pallets": 1})
        self.assertEqual(len(session.posts("/tasks/claim")), 2)

    async def test_no_work(self):
        result, client = await self.pick(Session([]), [])
        self.assertEqual(result["status"], "cancel")
        self.assertEqual(client.alerts, ["No full pallets to pick"])


if __name__ == "__main__":
    unittest.main()
