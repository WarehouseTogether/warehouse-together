import sys
import unittest
from pathlib import Path
from unittest.mock import patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Picking import trolley_scan_and_link_containers as trolley_setup


class TrolleyPickingTaskSelectionTest(unittest.TestCase):
    def test_same_user_handles_api_string_and_runtime_integer(self):
        self.assertTrue(trolley_setup.same_user("7", 7))
        self.assertFalse(trolley_setup.same_user("8", 7))

    def test_bulk_pick_tasks_are_skipped_for_container_assignment(self):
        tasks = [
            {"id": 1, "task_subtype": "BULK_PICK"},
            {"id": 2, "task_subtype": None},
        ]

        selected = trolley_setup.select_assignable_task(tasks, ["BULK_PICK"])

        self.assertEqual(selected["id"], 2)

    def test_only_reserved_tasks_returns_no_work(self):
        tasks = [{"id": 1, "task_subtype": "BULK_PICK"}]

        self.assertIsNone(trolley_setup.select_assignable_task(tasks, ["BULK_PICK"]))


class TrolleyPickingPaginationTest(unittest.IsolatedAsyncioTestCase):
    async def test_search_continues_past_page_of_reserved_tasks(self):
        class Response:
            status = 200

            def __init__(self, payload):
                self.payload = payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def json(self):
                return self.payload

            async def text(self):
                return ""

        class Session:
            def __init__(self):
                self.pages_requested = []

            def get(self, _url, *, params, headers):
                self.pages_requested.append(int(params["page[number]"]))
                if params["page[number]"] == "1":
                    return Response({
                        "data": [{"id": 1, "task_subtype": "BULK_PICK"}],
                        "meta": {"page": {"next_page": 2}},
                    })
                return Response({
                    "data": [{"id": 2, "task_subtype": None}],
                    "meta": {"page": {"next_page": None}},
                })

        session = Session()
        task, error = await trolley_setup.find_assignable_task(
            session,
            {},
            {"filter[status]": "RELEASED"},
            ["BULK_PICK"],
        )

        self.assertIsNone(error)
        self.assertEqual(task["id"], 2)
        self.assertEqual(session.pages_requested, [1, 2])


class _Response:
    def __init__(self, status=200, payload=None, text=""):
        self.status = status
        self.payload = payload if payload is not None else {"data": {}}
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self):
        return self.payload

    async def text(self):
        return self._text


class _Config:
    async def get(self, _key, *, default=None, **_kwargs):
        return default


class _Client:
    handset_token = "token"

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.alerts = []
        self.prompts = []
        self.prompt_kwargs = []

    async def title(self, _value):
        return None

    async def alert(self, message, **request_fields):
        self.alerts.append(message)

    async def refresh_desktop_ui(self):
        return None

    async def handset_input(self, prompt, **kwargs):
        self.prompts.append(prompt)
        self.prompt_kwargs.append(kwargs)
        if not self.responses:
            raise AssertionError(f"Unexpected handset prompt: {prompt}")
        return self.responses.pop(0)


class _NoWorkSession:
    def __init__(self):
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def get(self, url, *, params=None, headers=None):
        del headers
        self.requests.append((url, params))
        return _Response(payload={"data": {"items": []}})


class _CompleteWithoutExtraScreenSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def get(self, url, *, params=None, headers=None):
        del headers
        params = params or {}
        if url.endswith("/tasks") and "filter[equipment_id]" not in params:
            return _Response(payload={"data": {"items": [{"id": 1, "task_type": "PICK"}]}})
        if url.endswith("/equipment/TROLLEY-1"):
            return _Response(
                payload={
                    "data": {
                        "id": "TROLLEY-1",
                        "equipment_type_id": "TROLLEY",
                        "current_user_id": None,
                        "location_id": "TROLLEY-LOC",
                    }
                }
            )
        if url.endswith("/tasks"):
            return _Response(payload={"data": {"items": []}})
        if url.endswith("/inventory"):
            return _Response(payload={"data": {"items": []}})
        raise AssertionError(f"Unexpected GET {url} {params}")

    def post(self, url, *, json=None, headers=None):
        del json, headers
        if url.endswith("/equipment/TROLLEY-1/log-on"):
            return _Response()
        raise AssertionError(f"Unexpected POST {url}")


class TrolleyPickingEmptyStateTest(unittest.IsolatedAsyncioTestCase):
    async def test_released_work_is_found_with_real_query_list_parsing(self):
        from flask import Flask, request
        from webargs.flaskparser import FlaskParser
        from yarl import URL
        from Web.api.schemas import TaskHeaderPaginationParameters

        app = Flask(__name__)

        class FilteredTaskSession(_NoWorkSession):
            def get(self, url, *, params=None, headers=None):
                # Match aiohttp's query encoding and the task API's actual parser.
                query = URL(url).with_query(params).raw_query_string
                with app.test_request_context('/tasks?' + query):
                    filters = FlaskParser().parse(
                        TaskHeaderPaginationParameters(), request, location='query'
                    )
                eligible = (
                    'RELEASED' in filters['status']
                    and 'PICK' in filters['task_type']
                )
                return _Response(payload={'data': [
                    {'id': 2467, 'task_type': 'PICK', 'status': 'RELEASED',
                     'task_subtype': None}
                ] if eligible else []})

        client = _Client(['back'])
        with patch.object(trolley_setup.aiohttp, 'ClientSession', return_value=FilteredTaskSession()):
            await trolley_setup.run(client, {'id': 7}, _Config())

        self.assertEqual(client.prompts, ['Scan a trolley to start'])

    async def test_no_work_offers_retry_and_exit_without_prompting_for_a_trolley(self):
        client = _Client(["Try Again", "Exit"])
        session = _NoWorkSession()

        with patch.object(trolley_setup.aiohttp, "ClientSession", return_value=session):
            result = await trolley_setup.run(client, {"id": 7}, _Config())

        self.assertEqual(result["status"], "cancel")
        self.assertEqual(result["reason"], "no_work")
        self.assertEqual(
            client.prompts,
            [
                "No picking work is currently available",
                "No picking work is currently available",
            ],
        )
        self.assertEqual(
            [kwargs["options"] for kwargs in client.prompt_kwargs],
            [["Try Again", "Scan Trolley", "Exit"], ["Try Again", "Scan Trolley", "Exit"]],
        )
        self.assertEqual(client.alerts, [])
        self.assertEqual(len(session.requests), 2)
        self.assertEqual(
            session.requests[0][1]["filter[status]"],
            ["RELEASED", "ASSIGNED", "IN_PROGRESS"],
        )

    async def test_completing_trolley_setup_has_no_assignment_complete_screen(self):
        client = _Client(["TROLLEY-1", "Complete (No More Totes)"])
        session = _CompleteWithoutExtraScreenSession()

        with patch.object(trolley_setup.aiohttp, "ClientSession", return_value=session):
            result = await trolley_setup.run(client, {"id": 7}, _Config())

        self.assertEqual(result, {"status": "ok", "outputs": {"equipment_id": "TROLLEY-1", "pending_staging_container_ids": []}})
        self.assertEqual(
            client.prompts,
            [
                "Scan a trolley to start",
                "Scan Totes For Trolley TROLLEY-1\n0 Tasks Assigned So Far",
            ],
        )


if __name__ == "__main__":
    unittest.main()
