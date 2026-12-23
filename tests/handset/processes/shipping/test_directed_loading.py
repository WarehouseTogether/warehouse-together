import json
import unittest
from unittest.mock import patch

from Handset.Processes.Shipping import directed_loading
from runtime_config import API_BASE_URL


JOURNEY_PROMPT = "Scan journey barcode or enter journey"
LOADING_OPTIONS = ["unload", "change journey", "done"]
HEADERS = {"Accept": "application/json", "Content-Type": "application/json", "X-Handset-Token": "TOKEN"}

RELEASED = {
    "id": "J-1",
    "reference": "R-100",
    "status": "RELEASED",
    "dock_assignment_status": "CONFIRMED",
    "dock_location_id": "DOCK-1",
    "vehicle_reference": "VAN-9",
    "version": 3,
}
CONFIRM_TEXT = "R-100 [J-1] (RELEASED)\nDock: DOCK-1\nVehicle: VAN-9\nStart loading?"

LOADING = {
    "id": "J-1",
    "reference": "R-100",
    "status": "LOADING",
    "dock_location_id": "DOCK-1",
    "version": 4,
    "next_delivery_sequence": 2,
    "loaded_container_count": 1,
    "planned_container_count": 7,
    "shipments": [
        {"delivery_sequence": 1, "planned_containers": [{"id": "Z-1", "loaded": False}]},
        {
            "delivery_sequence": 2,
            "planned_containers": [
                {"id": "A", "loaded": False},
                {"id": "B", "loaded": False},
                {"id": "X", "loaded": True},
                {"id": "C", "loaded": False},
            ],
        },
        {"delivery_sequence": 2, "planned_containers": [{"id": "D", "loaded": False}, {"id": 5, "loaded": False}]},
    ],
}
LOADING_TEXT = (
    "R-100 [J-1] (LOADING)\nDock: DOCK-1\nNext delivery sequence: 2\nExpected: A, B, C, D (+1)\n"
    "Loaded: 1/7\nScan root container"
)

# After a load: the next group, nothing expected from it, no dock and no counts.
LOADED = {"id": "J-1", "reference": "R-100", "status": "LOADING", "version": 5, "next_delivery_sequence": None}
LOADED_TEXT = (
    "R-100 [J-1] (LOADING)\nDock: unassigned\nNext delivery sequence: complete\nExpected: none\n"
    "Loaded: 0/0\nScan root container"
)

UNLOADED = {**RELEASED, "version": 6}
UNLOADED_CONFIRM_TEXT = CONFIRM_TEXT

CLOSED = {
    "id": "J-1",
    "reference": "R-100",
    "status": "LOADED",
    "loaded_container_count": 6,
    "left_off_container_ids": ["Z-1"],
}


def ask(prompt, options, type="input"):
    return ("input", prompt, {"type": type, "options": options})


def error(message):
    return ("alert", message, {})


def info(message):
    return ("alert", message, {"severity": "info"})


def get(path, params=None):
    return ("GET", path, params)


def post(path, payload):
    return ("POST", path, payload)


REFRESH = ("refresh",)
TITLE = ("title", "Directed Loading")
SCAN_JOURNEY = ask(JOURNEY_PROMPT, ["back"])
CONFIRM = ask(CONFIRM_TEXT, ["back", "confirm"], type="buttons")
SCAN_LOADING = ask(LOADING_TEXT, LOADING_OPTIONS)
SCAN_LOADED = ask(LOADED_TEXT, LOADING_OPTIONS)
UNLOAD_CONTAINER = ask("Scan loaded root container", ["back"])
UNLOAD_DESTINATION = ask("Scan unload destination", ["back"])
UNLOAD_REASON = ask("Enter unload reason code or skip", ["skip", "back"])
CANCEL = {"status": "cancel", "outputs": {}}


def start_loading(version=3):
    return post("/journeys/J-1/transitions", {"action": "START_LOADING", "expected_version": version})


def load(container_id, strict=False, override=False):
    return post("/journeys/J-1/container-movements", {
        "action": "LOAD",
        "container_id": container_id,
        "strict_selection": strict,
        "allow_sequence_override": override,
        "source": "handset.directed_loading.load",
    })


def unload(container_id, destination, reason_code):
    return post("/journeys/J-1/container-movements", {
        "action": "UNLOAD",
        "container_id": container_id,
        "to_location_id": destination,
        "reason_code": reason_code,
        "source": "handset.directed_loading.unload",
    })


def close(version=4, allow_left_offs=False):
    return post("/journeys/J-1/transitions", {
        "action": "CLOSE_LOADING",
        "allow_left_offs": allow_left_offs,
        "expected_version": version,
    })


class _FakeClient:
    handset_token = "TOKEN"

    def __init__(self, answers):
        self.answers = list(answers)
        self.events = []

    async def title(self, text):
        self.events.append(("title", text))

    async def handset_input(self, prompt, **kwargs):
        self.events.append(("input", prompt, kwargs))
        if not self.answers:
            raise AssertionError(f"No answer scripted for prompt: {prompt!r}")
        return self.answers.pop(0)

    async def alert(self, message, **kwargs):
        self.events.append(("alert", message, kwargs))

    async def refresh_desktop_ui(self):
        self.events.append(("refresh",))


class _FakeConfig:
    def __init__(self, values=None):
        self.values = values or {}
        self.keys = []

    async def get(self, key, default=None, **_details):
        self.keys.append(key)
        return self.values.get(key, default)


class _FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return json.dumps(self._payload)


class _FakeSession:
    """Answers each request with the next scripted ``(status, payload)`` and logs it with the prompts."""

    def __init__(self, events, responses):
        self.events = events
        self.responses = list(responses)
        self.headers = []

    def _respond(self, event, headers):
        self.events.append(event)
        self.headers.append(headers)
        if not self.responses:
            raise AssertionError(f"No response scripted for {event!r}")
        return _FakeResponse(*self.responses.pop(0))

    def get(self, url, headers=None, params=None):
        return self._respond(("GET", url[len(API_BASE_URL):], params), headers)

    def post(self, url, headers=None, json=None):
        return self._respond(("POST", url[len(API_BASE_URL):], json), headers)


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


def ok(data):
    return 200, {"data": data}


class DirectedLoadingTest(unittest.IsolatedAsyncioTestCase):
    async def run_process(self, answers, responses=(), settings=None):
        client = _FakeClient(answers)
        config = _FakeConfig(settings)
        session = _FakeSession(client.events, responses)
        with patch.object(directed_loading, "handset_session", lambda: _SessionContext(session)):
            result = await directed_loading.start(client, {}, config)
        self.assertEqual(client.answers, [], "every scripted answer is used")
        self.assertEqual(session.responses, [], "every scripted response is used")
        self.assertTrue(all(headers == HEADERS for headers in session.headers))
        self.config = config
        return result, client.events

    async def test_back_at_first_prompt_cancels(self):
        result, events = await self.run_process(["back"])

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [TITLE, SCAN_JOURNEY])
        self.assertEqual(self.config.keys, [
            "strict_container_selection", "allow_left_offs", "allow_sequence_override", "allow_reference_lookup",
        ])

    async def test_back_is_matched_without_case_or_spaces(self):
        result, events = await self.run_process([" BACK "])

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [TITLE, SCAN_JOURNEY])

    async def test_blank_journey_is_rejected_without_a_request(self):
        result, events = await self.run_process(["  ", "back"])

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [TITLE, SCAN_JOURNEY, error("Journey id cannot be blank"), SCAN_JOURNEY])

    async def test_unknown_journey_falls_back_to_reference_lookup(self):
        result, events = await self.run_process(
            ["nope", "back"],
            [(404, {"message": "Not found"}), ok([{"reference": "OTHER", "id": "J-9"}])],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/nope"),
            get("/journeys", {"filter[reference]": "nope", "page[size]": 25}),
            error("Journey 'nope' not found"),
            SCAN_JOURNEY,
        ])

    async def test_reference_lookup_error_is_shown(self):
        result, events = await self.run_process(
            ["R-100", "back"],
            [(404, {"message": "Not found"}), (500, {"message": "Database unavailable"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/R-100"),
            get("/journeys", {"filter[reference]": "R-100", "page[size]": 25}),
            error("Database unavailable"),
            SCAN_JOURNEY,
        ])

    async def test_reference_lookup_can_be_switched_off(self):
        result, events = await self.run_process(
            ["R-100", "back"],
            [(404, {"message": "Journey missing"})],
            settings={"allow_reference_lookup": False},
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [TITLE, SCAN_JOURNEY, get("/journeys/R-100"), error("Journey missing"), SCAN_JOURNEY])

    async def test_journey_found_by_reference_starts_loading_from_that_row(self):
        result, events = await self.run_process(
            [" r-100 ", "change journey", "back"],
            [(404, {"message": "Not found"}), ok([{"reference": "R-1"}, LOADING])],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/r-100"),
            get("/journeys", {"filter[reference]": "r-100", "page[size]": 25}),
            SCAN_LOADING,
            SCAN_JOURNEY,
        ])

    async def test_journey_in_wrong_status_is_rejected(self):
        result, events = await self.run_process(
            ["J-1", "J-1", "back"],
            [ok({**RELEASED, "status": "planned"}), ok({**RELEASED, "status": None})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            error("Journey must be RELEASED or LOADING (status=PLANNED)"),
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            error("Journey must be RELEASED or LOADING (status=UNKNOWN)"),
            SCAN_JOURNEY,
        ])

    async def test_journey_without_confirmed_dock_is_rejected(self):
        result, events = await self.run_process(
            ["J-1", "back"],
            [ok({**RELEASED, "dock_assignment_status": "PROPOSED"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE, SCAN_JOURNEY, get("/journeys/J-1"), error("Journey requires a confirmed dock"), SCAN_JOURNEY,
        ])

    async def test_back_at_start_confirmation_returns_to_journey_scan(self):
        result, events = await self.run_process(
            ["J-1", " Back", "back"],
            [ok({**RELEASED, "status": " released ", "dock_assignment_status": "confirmed", "vehicle_reference": ""})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            ask(
                "R-100 [J-1] (released)\nDock: DOCK-1\nVehicle: not recorded\nStart loading?",
                ["back", "confirm"],
                type="buttons",
            ),
            SCAN_JOURNEY,
        ])

    async def test_confirming_start_moves_to_loading(self):
        result, events = await self.run_process(
            ["J-1", "confirm", "change journey", "back"],
            [ok(RELEASED), ok(LOADING)],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE, SCAN_JOURNEY, get("/journeys/J-1"), CONFIRM, start_loading(), SCAN_LOADING, SCAN_JOURNEY,
        ])

    async def test_start_loading_error_is_shown_and_returns_to_journey_scan(self):
        result, events = await self.run_process(
            ["J-1", "confirm", "back"],
            [ok(RELEASED), (409, {"message": "Journey changed"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE, SCAN_JOURNEY, get("/journeys/J-1"), CONFIRM, start_loading(), error("Journey changed"), SCAN_JOURNEY,
        ])

    async def test_start_loading_error_reading_back_is_not_shown(self):
        # Characterises the original: a server error reading "back" is treated like the Back button.
        result, events = await self.run_process(
            ["J-1", "confirm", "back"],
            [ok(RELEASED), (409, {"message": "back"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [TITLE, SCAN_JOURNEY, get("/journeys/J-1"), CONFIRM, start_loading(), SCAN_JOURNEY])

    async def test_journey_already_loading_skips_confirmation(self):
        result, events = await self.run_process(
            ["J-1", "Change Journey", "back"],
            [ok({**LOADING, "status": "loading"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            ask(LOADING_TEXT.replace("(LOADING)", "(loading)"), LOADING_OPTIONS),
            SCAN_JOURNEY,
        ])

    async def test_loading_a_container(self):
        result, events = await self.run_process(
            ["J-1", " C-1 ", "change journey", "back"],
            [ok(LOADING), ok({"status": "LOADED", "snapshot": LOADED})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            load("C-1"),
            REFRESH,
            info("Container C-1 loaded\nDock: None"),
            SCAN_LOADED,
            SCAN_JOURNEY,
        ])

    async def test_load_without_snapshot_keeps_the_journey(self):
        result, events = await self.run_process(
            ["J-1", "C-1", "change journey", "back"],
            [ok(LOADING), ok({"status": "LOADED"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            load("C-1"),
            REFRESH,
            info("Container C-1 loaded\nDock: DOCK-1"),
            SCAN_LOADING,
            SCAN_JOURNEY,
        ])

    async def test_load_settings_are_sent(self):
        result, events = await self.run_process(
            ["J-1", "C-1", "change journey", "back"],
            [ok(LOADING), ok({"status": "LOADED", "snapshot": LOADING})],
            settings={"strict_container_selection": 1, "allow_sequence_override": "yes"},
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events[4], load("C-1", strict=True, override=True))

    async def test_blank_container_scan_is_rejected(self):
        result, events = await self.run_process(["J-1", "   ", "change journey", "back"], [ok(LOADING)])

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            error("Container id cannot be blank"),
            SCAN_LOADING,
            SCAN_JOURNEY,
        ])

    async def test_load_error_is_shown_with_the_container(self):
        result, events = await self.run_process(
            ["J-1", "C-9", "change journey", "back"],
            [ok(LOADING), (400, {"message": "Wrong delivery sequence"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            load("C-9"),
            error("C-9: Wrong delivery sequence"),
            SCAN_LOADING,
            SCAN_JOURNEY,
        ])

    async def test_container_already_loaded(self):
        result, events = await self.run_process(
            ["J-1", "C-1", "change journey", "back"],
            [ok(LOADING), ok({"status": "ALREADY_LOADED", "snapshot": LOADED})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            load("C-1"),
            REFRESH,
            info("Container C-1 is already loaded"),
            SCAN_LOADED,
            SCAN_JOURNEY,
        ])

    async def test_back_at_each_unload_prompt_returns_to_loading(self):
        for answers, prompts in (
            (["back"], [UNLOAD_CONTAINER]),
            (["C-1", "BACK"], [UNLOAD_CONTAINER, UNLOAD_DESTINATION]),
            (["C-1", "STAGE-1", " back "], [UNLOAD_CONTAINER, UNLOAD_DESTINATION, UNLOAD_REASON]),
        ):
            with self.subTest(answers=answers):
                result, events = await self.run_process(
                    ["J-1", "unload", *answers, "change journey", "back"], [ok(LOADING)]
                )

                self.assertEqual(result, CANCEL)
                self.assertEqual(events, [
                    TITLE, SCAN_JOURNEY, get("/journeys/J-1"), SCAN_LOADING, *prompts, SCAN_LOADING, SCAN_JOURNEY,
                ])

    async def test_back_from_unload_of_released_journey_returns_to_journey_scan(self):
        # Characterises the original: the "is it released?" check follows every way out of unloading.
        result, events = await self.run_process(
            ["J-1", "confirm", "unload", "back", "back"],
            [ok(RELEASED), ok({**RELEASED, "version": 4})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            CONFIRM,
            start_loading(),
            ask(
                "R-100 [J-1] (RELEASED)\nDock: DOCK-1\nNext delivery sequence: complete\nExpected: none\n"
                "Loaded: 0/0\nScan root container",
                LOADING_OPTIONS,
            ),
            UNLOAD_CONTAINER,
            SCAN_JOURNEY,
        ])

    async def test_partial_unload_keeps_loading_controls_available(self):
        result, events = await self.run_process(
            ["J-1", "Unload", " C-1 ", " STAGE-1 ", "Skip", "change journey", "back"],
            [ok(LOADING), ok({"snapshot": LOADED})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            UNLOAD_CONTAINER,
            UNLOAD_DESTINATION,
            UNLOAD_REASON,
            unload("C-1", "STAGE-1", None),
            REFRESH,
            info("Container C-1 unloaded"),
            SCAN_LOADED,
            SCAN_JOURNEY,
        ])

    async def test_unload_with_reason_and_no_snapshot_keeps_the_journey(self):
        result, events = await self.run_process(
            ["J-1", "unload", "C-1", "STAGE-1", " DMG ", "change journey", "back"],
            [ok(LOADING), ok({})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events[7:], [
            unload("C-1", "STAGE-1", "DMG"), REFRESH, info("Container C-1 unloaded"), SCAN_LOADING, SCAN_JOURNEY,
        ])

    async def test_last_unload_returns_to_selection_and_requires_start_confirmation(self):
        result, events = await self.run_process(
            ["J-1", "unload", "C-1", "STAGE-1", "skip", "J-1", "back", "back"],
            [ok(LOADING), ok({"snapshot": UNLOADED}), ok(UNLOADED)],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            UNLOAD_CONTAINER,
            UNLOAD_DESTINATION,
            UNLOAD_REASON,
            unload("C-1", "STAGE-1", None),
            REFRESH,
            info("Container C-1 unloaded"),
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            ask(UNLOADED_CONFIRM_TEXT, ["back", "confirm"], type="buttons"),
            SCAN_JOURNEY,
        ])

    async def test_unload_error_is_shown_and_loading_continues(self):
        result, events = await self.run_process(
            ["J-1", "unload", "C-1", "STAGE-1", "skip", "change journey", "back"],
            [ok(LOADING), (400, {"message": "Container is not loaded"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events[7:], [
            unload("C-1", "STAGE-1", None), error("Container is not loaded"), SCAN_LOADING, SCAN_JOURNEY,
        ])

    async def test_closing_the_journey(self):
        result, events = await self.run_process(["J-1", " Done "], [ok(LOADING), ok(CLOSED)])

        self.assertEqual(result, {
            "status": "ok",
            "outputs": {
                "journey_id": "J-1",
                "reference": "R-100",
                "loaded_container_count": 6,
                "left_off_container_ids": ["Z-1"],
            },
        })
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            close(),
            REFRESH,
            info("Loading closed\nR-100 [J-1] (LOADED)\nLeft off: 1"),
        ])

    async def test_closing_with_left_offs_allowed_and_none_left(self):
        result, events = await self.run_process(
            ["J-1", "done"],
            [ok(LOADING), ok({"id": "J-1", "status": "LOADED"})],
            settings={"allow_left_offs": True},
        )

        self.assertEqual(result, {
            "status": "ok",
            "outputs": {
                "journey_id": "J-1",
                "reference": None,
                "loaded_container_count": None,
                "left_off_container_ids": [],
            },
        })
        self.assertEqual(events[4:], [
            close(allow_left_offs=True), REFRESH, info("Loading closed\n(no reference) [J-1] (LOADED)\nLeft off: 0"),
        ])

    async def test_close_error_is_shown_and_loading_continues(self):
        result, events = await self.run_process(
            ["J-1", "done", "change journey", "back"],
            [ok(LOADING), (409, {"message": "Planned containers remain"})],
        )

        self.assertEqual(result, CANCEL)
        self.assertEqual(events, [
            TITLE,
            SCAN_JOURNEY,
            get("/journeys/J-1"),
            SCAN_LOADING,
            close(),
            error("Planned containers remain"),
            SCAN_LOADING,
            SCAN_JOURNEY,
        ])
