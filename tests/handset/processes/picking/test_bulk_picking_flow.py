"""Characterisation of the bulk picking process, faked at the client and HTTP boundary.

Each scenario is one script of everything the process does, in order: the title,
prompts (with the scripted answer), alerts, desktop refreshes and HTTP calls (with
the scripted response).
"""
import copy
import json
import unittest
from unittest.mock import patch

from Handset.Processes.Picking import bulk_picking
from runtime_config import API_BASE_URL


HEADERS = {"Accept": "application/json", "X-Handset-Token": "TOKEN"}
USER = {"id": 7}
SETTINGS = {"staging_location_id": "PACK-IN"}
CONFIG_KEYS = [
    "screen_title",
    "task_type_filter",
    "task_subtype_filter",
    "task_status_to_pick",
    "task_status_when_claimed",
    "task_status_on_exit",
    "clear_assignment_on_exit",
    "work_selection_mode",
    "valid_equipment_types",
    "require_equipment_scan",
    "enable_scan_location",
    "enable_scan_product",
    "confirm_destination_container_each_group",
    "prevent_overpick",
    "allow_short_pick",
    "require_short_reason",
    "short_pick_reasons",
    "generate_cycle_count_on_shortage",
    "accept_short_as_fulfilment",
    "staging_location_id",
    "require_staging_location_scan",
    "allow_inventory_swap",
    "refresh_desktop_ui_after_each_group",
]

CANCEL = {"status": "cancel", "outputs": {}}
DONE = {"status": "ok", "outputs": {"task_id": 12, "container_id": "BULK-1"}}


class Reply:
    """An event that is answered: a prompt with the operator's answer, or a request with its response."""

    def __init__(self, event, value):
        self.event = event
        self.value = value


def ok(data):
    return 200, {"data": data}


def ask(prompt, options, answer, type="input"):
    return Reply(("input", prompt, {"type": type, "options": options}), answer)


def get(path, params=None, response=None):
    return Reply(("GET", path, params), response if response is not None else ok({}))


def post(path, payload, response=None):
    return Reply(("POST", path, payload), response if response is not None else ok({}))


def error(message):
    return ("alert", message, {})


def info(message):
    return ("alert", message, {"severity": "info"})


TITLE = ("title", "Bulk Picking")
REFRESH = ("refresh",)

TROLLEY = {"id": "TROLLEY-1", "equipment_type_id": "TROLLEY", "current_user_id": None, "location_id": "TROLLEY-LOC"}
TASK = {"id": 12, "status": "RELEASED", "container_id": "BULK-1"}
D1 = {
    "id": 5,
    "sequence": 1,
    "status": "RELEASED",
    "product_id": "SKU-1",
    "planned_quantity": "3",
    "actual_quantity": "0",
    "from_location_id": "A-01",
    "to_location_id": "DOCK",
    "to_container_id": "BULK-1",
}
D2 = {**D1, "id": 6, "sequence": 2, "planned_quantity": "2"}
PICKED = [{**D1, "status": "COMPLETE", "actual_quantity": "3"}, {**D2, "status": "COMPLETE", "actual_quantity": "2"}]
NOTHING_PICKED = [{**D1, "status": "SHORT"}, {**D2, "status": "SHORT"}]
WIDGET = {"id": "SKU-1", "description": "Widget"}

LOCATION_TEXT = "Scan Location A-01\nWidget\nQty 5 | 2 order lines\nTo BULK-1"
PRODUCT_TEXT = "Scan Product\nWidget\nQty 5"
QUANTITY_TEXT = "Pick 5 of\nWidget\nTo BULK-1"
DESTINATION_TEXT = "Scan Destination Container\nBULK-1"
STAGING_TEXT = "Drop BULK-1 at staging\nScan PACK-IN"
REASONS = ["back", "Damaged Item", "Not Enough", "Location Empty"]
NO_WORK = info("No bulk picking work found")
COMPLETE_ALERT = info("Bulk Picking Complete")

RESUME_STATUSES = ["IN_PROGRESS", "IN PROGRESS", "ASSIGNED", "RELEASED"]


def resume_params(**filters):
    return {
        "filter[task_type]": ["PICK"],
        "filter[task_subtype]": ["BULK_PICK"],
        "filter[status]": RESUME_STATUSES,
        "sort": "-priority,creation_date",
        "page[size]": "1",
        **filters,
    }


def new_task_params(status="RELEASED", **filters):
    return {
        "filter[task_type]": ["PICK"],
        "filter[task_subtype]": ["BULK_PICK"],
        "filter[status]": status,
        "sort": "-priority,creation_date",
        "page[size]": "1",
        **filters,
    }


def current_equipment(response):
    return get("/equipment", {
        "filter[current_user_id]": 7,
        "filter[active]": "true",
        "page[size]": "50",
        "sort": "id",
    }, response)


def scan_equipment(answer):
    return ask("Scan Picking Equipment", ["back"], answer)


def equipment(equipment_id="TROLLEY-1", response=None):
    return get(f"/equipment/{equipment_id}", None, response or ok(TROLLEY))


def logon(equipment_id="TROLLEY-1"):
    return post(f"/equipment/{equipment_id}/log-on", {"user_id": 7})


def logoff(equipment_id="TROLLEY-1", response=None):
    return post(f"/equipment/{equipment_id}/log-off", {"user_id": 7}, response)


def inventory(rows, location_id="TROLLEY-LOC"):
    return get("/inventory", {"filter[location_id]": location_id, "page[size]": "500"}, ok(rows))


def claim(equipment_id="TROLLEY-1", status="IN_PROGRESS"):
    return post("/tasks/claim", {"task_ids": [12], "user_id": 7, "equipment_id": equipment_id, "set_status": status})


def release(status="RELEASED", clear=("user_id",)):
    return post("/tasks/release", {
        "task_ids": [12],
        "status": status,
        "clear": list(clear),
        "reason": "Bulk picking exited by user",
        "force": True,
    })


def details(rows):
    return get("/task-details", {"filter[task_header_id]": 12, "page[size]": "500", "sort": "sequence"}, ok(rows))


def product(product_id="SKU-1", data=WIDGET):
    return get(f"/products/{product_id}", None, ok(data))


def location(answer, text=LOCATION_TEXT):
    return ask(text, ["back"], answer)


def scan_product(answer="SKU-1", text=PRODUCT_TEXT):
    return ask(text, ["back"], answer)


def product_lookup(code="SKU-1", rows=(WIDGET,)):
    return get("/products", {"filter[code]": code, "include": "traceability", "page[number]": 1}, ok(list(rows)))


def quantity(answer, text=QUANTITY_TEXT):
    return ask(text, ["back"], answer)


def destination(answer="BULK-1", text=DESTINATION_TEXT):
    return ask(text, ["back"], answer)


def complete(response=None, **changes):
    payload = {
        "task_detail_ids": [5, 6],
        "user_id": 7,
        "actual_qty": "5",
        "from_location_id": "A-01",
        "to_location_id": "TROLLEY-LOC",
        "generate_cycle_count_on_shortage": False,
        "accept_short_as_fulfilment": False,
        "scanned_product_id": "SKU-1",
        "to_container_id": "BULK-1",
    }
    payload.update(changes)
    return post("/task-details/complete-batch", {key: value for key, value in payload.items() if value is not None},
                response)


def staging(answer="PACK-IN"):
    return ask(STAGING_TEXT, ["back"], answer)


def move_to_staging(response=None):
    return post("/containers/movements", {
        "container_ids": ["BULK-1"],
        "to_location_id": "PACK-IN",
        "mode": "atomic",
        "allocation_policy": "allow_all_stock_moves",
    }, response)


# Equipment scanned and logged on, then the next released task found and claimed.
START = [
    TITLE,
    current_equipment(ok([])),
    scan_equipment("TROLLEY-1"),
    equipment(),
    logon(),
    REFRESH,
]
FIND_TASK = [
    get("/tasks", resume_params(**{"filter[equipment_id]": "TROLLEY-1"}), ok([])),
    equipment(),
    inventory([]),
    get("/tasks", new_task_params(), ok([TASK])),
    claim(),
    REFRESH,
]
GROUP = [details([D1, D2]), product()]
# The whole of one grouped pick with every setting at its default.
PICK = [location("A-01"), scan_product(), product_lookup(), quantity("5"), destination(), complete(), REFRESH]
# All picked, dropped at staging, and the equipment logged off.
FINISH = [details(PICKED), details(PICKED), staging(), move_to_staging(), REFRESH, COMPLETE_ALERT, logoff(), REFRESH]
# Leaving early: the task is released and the equipment logged off.
LEAVE = [release(), logoff(), REFRESH]


class _FakeClient:
    handset_token = "TOKEN"

    def __init__(self, answers):
        self.answers = list(answers)
        self.events = []

    async def title(self, text):
        self.events.append(("title", text))

    async def handset_input(self, prompt, **kwargs):
        self.events.append(("input", prompt, copy.deepcopy(kwargs)))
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
        self._payload = copy.deepcopy(payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return copy.deepcopy(self._payload)

    async def text(self):
        return json.dumps(self._payload)


class _FakeSession:
    """Answers each request with the next scripted ``(status, payload)`` and logs it with the prompts."""

    def __init__(self, events, responses):
        self.events = events
        self.responses = list(responses)
        self.headers = []

    def _respond(self, method, url, headers, body):
        event = (method, url[len(API_BASE_URL):], copy.deepcopy(body))
        self.events.append(event)
        self.headers.append(headers)
        if not self.responses:
            raise AssertionError(f"No response scripted for {event!r}")
        return _FakeResponse(*self.responses.pop(0))

    def request(self, method, url, headers=None, params=None, json=None):
        return self._respond(method, url, headers, json if method == "POST" else params)

    def get(self, url, headers=None, params=None):
        return self._respond("GET", url, headers, params)

    def post(self, url, headers=None, json=None):
        return self._respond("POST", url, headers, json)


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


class BulkPickingFlowTest(unittest.IsolatedAsyncioTestCase):
    maxDiff = None

    async def run_script(self, script, settings=None, user=USER, use_defaults=True):
        values = {**(SETTINGS if use_defaults else {}), **(settings or {})}
        answers = [step.value for step in script if isinstance(step, Reply) and step.event[0] == "input"]
        responses = [step.value for step in script if isinstance(step, Reply) and step.event[0] != "input"]
        expected = [step.event if isinstance(step, Reply) else step for step in script]

        client = _FakeClient(answers)
        config = _FakeConfig(values)
        session = _FakeSession(client.events, responses)
        with patch.object(bulk_picking, "handset_session", lambda: _SessionContext(session)):
            result = await bulk_picking.start(client, user, config)
        self.assertEqual(client.events, expected)
        self.assertEqual(client.answers, [], "every scripted answer is used")
        self.assertEqual(session.responses, [], "every scripted response is used")
        self.assertTrue(all(headers == HEADERS for headers in session.headers))
        self.config = config
        return result

    # Before any work

    async def test_missing_user_stops_before_reading_settings(self):
        result = await self.run_script([TITLE, error("User ID not found")], user={})

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "User ID not found"})
        self.assertEqual(self.config.keys, [])

    async def test_missing_staging_location_stops_after_reading_settings(self):
        for staging_location_id in (None, "", "   "):
            with self.subTest(staging_location_id=staging_location_id):
                result = await self.run_script(
                    [TITLE, error("staging_location_id is required for Bulk Picking")],
                    settings={"staging_location_id": staging_location_id},
                    use_defaults=False,
                )

                self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Missing staging_location_id setting"})
                self.assertEqual(self.config.keys, CONFIG_KEYS)

    # Equipment

    async def test_full_pick_with_default_settings(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + FINISH)

        self.assertEqual(result, DONE)
        self.assertEqual(self.config.keys, CONFIG_KEYS)

    async def test_equipment_already_logged_on_is_used_without_a_scan(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([
                {"id": "CART-1", "equipment_type_id": "cart", "location_id": "CART-LOC"},
                {"id": "TROLLEY-2", "equipment_type_id": "trolley", "location_id": "T2-LOC"},
            ])),
            get("/tasks", resume_params(**{"filter[equipment_id]": "TROLLEY-2"}), ok([])),
            equipment("TROLLEY-2", ok({"location_id": "T2-LOC"})),
            inventory([], location_id="T2-LOC"),
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
            logoff("TROLLEY-2"),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_any_logged_on_equipment_is_used_when_no_types_are_listed(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok({"items": [{"id": "CART-1", "equipment_type_id": "cart", "location_id": "CART-LOC"}]})),
            get("/tasks", resume_params(**{"filter[equipment_id]": "CART-1"}), ok([])),
            equipment("CART-1", ok({"location_id": "CART-LOC"})),
            inventory([], location_id="CART-LOC"),
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
            logoff("CART-1"),
            REFRESH,
        ], settings={"valid_equipment_types": " "})

        self.assertEqual(result, CANCEL)

    async def test_back_at_equipment_scan_cancels_and_logs_off_equipment_called_back(self):
        # Characterises the original: the answer "back" is still held as the equipment id when cleaning up.
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment(" BACK "),
            logoff(" BACK "),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_failed_log_off_skips_the_final_refresh(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment("back"),
            logoff("back", (404, {"message": "Equipment not found"})),
        ])

        self.assertEqual(result, CANCEL)

    async def test_equipment_scan_errors_ask_again(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment(" GONE "),
            equipment("GONE", (404, {"message": "Missing"})),
            error("Equipment not found"),
            scan_equipment("BUSY"),
            equipment("BUSY", (409, {"message": "Locked"})),
            error("Equipment is already in use by another user"),
            scan_equipment("BROKEN"),
            equipment("BROKEN", (500, {"message": "Database unavailable"})),
            error("Database unavailable"),
            scan_equipment("CART-1"),
            equipment("CART-1", ok({**TROLLEY, "equipment_type_id": "cart"})),
            error("Invalid equipment type. Allowed: TROLLEY, CAGE"),
            scan_equipment("TAKEN"),
            equipment("TAKEN", ok({**TROLLEY, "current_user_id": 8})),
            error("Equipment is already in use by another user"),
            scan_equipment("ODD"),
            equipment("ODD", ok([TROLLEY])),
            error("Unable to use equipment: 'list' object has no attribute 'get'"),
            scan_equipment("back"),
            logoff("back"),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_log_on_rejection_is_shown(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment("TROLLEY-1"),
            equipment(),
            post("/equipment/TROLLEY-1/log-on", {"user_id": 7}, (400, {"message": "Equipment is inactive"})),
            error("Equipment is inactive"),
            scan_equipment("back"),
            logoff("back"),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_equipment_already_logged_on_to_the_picker_is_not_logged_on_again(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment("TROLLEY-1"),
            equipment(response=ok({**TROLLEY, "current_user_id": "7"})),
            REFRESH,
            *FIND_TASK[:3],
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
            logoff(),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_any_equipment_type_is_allowed_when_none_are_listed(self):
        result = await self.run_script([
            TITLE,
            current_equipment(ok([])),
            scan_equipment("CART-1"),
            equipment("CART-1", ok({**TROLLEY, "equipment_type_id": "cart"})),
            logon("CART-1"),
            REFRESH,
            get("/tasks", resume_params(**{"filter[equipment_id]": "CART-1"}), ok([])),
            equipment("CART-1", ok(TROLLEY)),
            inventory([]),
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
            logoff("CART-1"),
            REFRESH,
        ], settings={"valid_equipment_types": ""})

        self.assertEqual(result, CANCEL)

    async def test_current_equipment_lookup_error_ends_the_process(self):
        result = await self.run_script([
            TITLE,
            current_equipment((500, {"message": "Database unavailable"})),
            error("Bulk picking error: Database unavailable"),
        ])

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Database unavailable"})

    async def test_without_equipment_work_is_found_by_user(self):
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, CANCEL)

    # Finding the task

    async def test_task_filters_come_from_settings(self):
        filters = {
            "filter[task_type]": ["PICK", "REPLEN"],
            "filter[task_subtype]": ["BULK_PICK"],
            "sort": "-priority,creation_date",
            "page[size]": "1",
        }
        result = await self.run_script([
            TITLE,
            get("/tasks", {**filters, "filter[status]": RESUME_STATUSES, "filter[user_id]": 7}, ok([])),
            get("/tasks", {**filters, "filter[status]": "READY"}, ok([])),
            NO_WORK,
        ], settings={
            "require_equipment_scan": False,
            "task_type_filter": " pick, ,replen",
            "task_subtype_filter": "bulk_pick",
            "task_status_to_pick": "READY",
        })

        self.assertEqual(result, CANCEL)

    async def test_resumed_task_in_progress_is_not_claimed_again(self):
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([{**TASK, "status": "in progress"}])),
            REFRESH,
            details([]),
            details([]),
            REFRESH,
            COMPLETE_ALERT,
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, DONE)

    async def test_completed_task_on_the_equipment_resumes_at_staging(self):
        result = await self.run_script(START + [
            get("/tasks", resume_params(**{"filter[equipment_id]": "TROLLEY-1"}), ok([])),
            equipment(),
            inventory([
                {"container_id": "OTHER", "quantity": "0"},
                {"container_id": "BULK-1", "quantity": "4"},
            ]),
            get("/tasks", resume_params(**{
                "filter[equipment_id]": "TROLLEY-1",
                "filter[status]": "COMPLETE",
                "page[size]": "500",
                "sort": "-creation_date",
            }), ok([{"id": 99, "container_id": "ELSEWHERE"}, {**TASK, "status": "COMPLETE"}])),
            REFRESH,
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_completed_tasks_not_on_the_equipment_are_skipped(self):
        result = await self.run_script(START + [
            get("/tasks", resume_params(**{"filter[equipment_id]": "TROLLEY-1"}), ok([])),
            equipment(),
            inventory([{"container_id": "BULK-9", "quantity": 1}]),
            get("/tasks", resume_params(**{
                "filter[equipment_id]": "TROLLEY-1",
                "filter[status]": "COMPLETE",
                "page[size]": "500",
                "sort": "-creation_date",
            }), ok([{"id": 99, "container_id": "ELSEWHERE"}])),
            get("/tasks", new_task_params(), ok([])),
            NO_WORK,
            logoff(),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)

    async def test_work_selection_by_scan(self):
        for mode, prompt, key in (
            ("SCAN_TASK_REFERENCE", "Scan Bulk Pick Task Reference", "filter[reference]"),
            (" scan_container ", "Scan Bulk Pick Container", "filter[container_id]"),
            ("Scan_Wave", "Scan or Enter Wave ID", "filter[wave_id]"),
        ):
            with self.subTest(mode=mode):
                result = await self.run_script([
                    TITLE,
                    get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
                    ask(prompt, ["back"], " R-1 "),
                    get("/tasks", new_task_params(**{key: "R-1"}), ok([])),
                    NO_WORK,
                ], settings={"require_equipment_scan": False, "work_selection_mode": mode})

                self.assertEqual(result, CANCEL)

    async def test_back_at_work_selection_reads_as_no_work_found(self):
        for mode, prompt in (
            ("SCAN_TASK_REFERENCE", "Scan Bulk Pick Task Reference"),
            ("SCAN_CONTAINER", "Scan Bulk Pick Container"),
            ("SCAN_WAVE", "Scan or Enter Wave ID"),
        ):
            with self.subTest(mode=mode):
                result = await self.run_script([
                    TITLE,
                    get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
                    ask(prompt, ["back"], " Back"),
                    NO_WORK,
                ], settings={"require_equipment_scan": False, "work_selection_mode": mode})

                self.assertEqual(result, CANCEL)

    async def test_unknown_or_blank_mode_takes_the_next_task(self):
        for mode in ("SOMETHING", None):
            with self.subTest(mode=mode):
                result = await self.run_script([
                    TITLE,
                    get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
                    get("/tasks", new_task_params(), ok([])),
                    NO_WORK,
                ], settings={"require_equipment_scan": False, "work_selection_mode": mode})

                self.assertEqual(result, CANCEL)

    async def test_task_lookup_error_ends_the_process(self):
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), (500, {"message": "Database unavailable"})),
            error("Bulk picking error: Database unavailable"),
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Database unavailable"})

    async def test_claim_status_comes_from_the_setting(self):
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
            get("/tasks", new_task_params(), ok([TASK])),
            claim(equipment_id=None, status="ASSIGNED"),
            REFRESH,
            details([]),
            details([]),
            REFRESH,
            COMPLETE_ALERT,
        ], settings={"require_equipment_scan": False, "task_status_when_claimed": "ASSIGNED"})

        self.assertEqual(result, DONE)

    async def test_claim_rejection_ends_the_process_and_releases_the_task(self):
        result = await self.run_script(START + FIND_TASK[:4] + [
            post("/tasks/claim", claim().event[2], (409, {"message": "Task already claimed"})),
            error("Bulk picking error: Task already claimed"),
        ] + LEAVE)

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Task already claimed"})

    # Location

    async def test_back_at_location_asks_to_exit(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("back"),
            ask("Exit bulk picking?", ["No", "Yes"], "No", type="buttons"),
            *GROUP,
            location(" Back "),
            ask("Exit bulk picking?", ["No", "Yes"], "Yes", type="buttons"),
            release(),
        ] + LEAVE)

        # Characterises the original: confirming the exit releases the task, and so does the cleanup.
        self.assertEqual(result, CANCEL)

    async def test_exit_only_on_exact_yes(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("back"),
            ask("Exit bulk picking?", ["No", "Yes"], "yes", type="buttons"),
            *GROUP,
            location("back"),
            ask("Exit bulk picking?", ["No", "Yes"], "Yes", type="buttons"),
            release(),
        ] + LEAVE)

        self.assertEqual(result, CANCEL)

    async def test_exit_release_follows_the_settings(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("back"),
            ask("Exit bulk picking?", ["No", "Yes"], "Yes", type="buttons"),
            release(status="ON_HOLD", clear=()),
            release(status="ON_HOLD", clear=()),
            logoff(),
            REFRESH,
        ], settings={"task_status_on_exit": "ON_HOLD", "clear_assignment_on_exit": False})

        self.assertEqual(result, CANCEL)

    async def test_wrong_location_reloads_the_work(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("B-02"),
            error("Wrong location. Expected A-01"),
            *GROUP,
            location(" a-01 "),
            *PICK[1:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_location_confirmed_with_next_when_scan_is_off(self):
        next_location = ask(LOCATION_TEXT, ["back", "Next"], "Next", type="buttons")
        result = await self.run_script(
            START + FIND_TASK + GROUP + [next_location, *PICK[1:]] + FINISH,
            settings={"enable_scan_location": False},
        )

        self.assertEqual(result, DONE)

    async def test_back_at_location_without_scan_exits_at_once(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            ask(LOCATION_TEXT, ["back", "Next"], " BACK", type="buttons"),
            release(),
        ] + LEAVE, settings={"enable_scan_location": False})

        self.assertEqual(result, CANCEL)

    async def test_location_text_shows_lot_expiry_and_single_line(self):
        row = {
            **D1,
            "to_container_id": None,
            "effective_from_location_id": "Z-09",
            "source_lot_code": "LOT-1",
            "source_expiry_date": "2027-01-31",
            "planned_quantity": "2.50",
            "actual_quantity": "0.5",
        }
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([{**TASK, "status": "IN_PROGRESS", "container_id": None}])),
            REFRESH,
            details([row]),
            get("/products/SKU-1", None, (500, {"message": "Database unavailable"})),
            location("back", text="Scan Location Z-09\nSKU-1\nQty 2 | 1 order line\nLot LOT-1 / Exp 2027-01-31\nTo bulk container"),
            ask("Exit bulk picking?", ["No", "Yes"], "Yes", type="buttons"),
            release(),
            release(),
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, CANCEL)

    async def test_missing_destination_location_ends_the_process(self):
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([])),
            get("/tasks", new_task_params(), ok([TASK])),
            claim(equipment_id=None),
            REFRESH,
            details([{**D1, "to_location_id": None}]),
            error("No destination location found for picked work"),
            release(),
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Missing destination location"})

    async def test_groups_at_the_confirmed_location_are_picked_first(self):
        other_place = {**D1, "id": 7, "sequence": 2, "product_id": "SKU-2", "from_location_id": "B-02"}
        same_place = {**D1, "id": 8, "sequence": 3, "product_id": "SKU-3", "planned_quantity": "1"}
        result = await self.run_script(START + FIND_TASK + [
            details([D1, other_place, same_place]),
            product(),
            location("A-01", text="Scan Location A-01\nWidget\nQty 3 | 1 order line\nTo BULK-1"),
            scan_product(text="Scan Product\nWidget\nQty 3"),
            product_lookup(),
            quantity("3", text="Pick 3 of\nWidget\nTo BULK-1"),
            destination(),
            complete(task_detail_ids=[5], actual_qty="3"),
            REFRESH,
            details([other_place, same_place]),
            product("SKU-3", {"description": "Gadget"}),
            scan_product("SKU-3", text="Scan Product\nGadget\nQty 1"),
            product_lookup("SKU-3", [{"id": "SKU-3"}]),
            quantity("1", text="Pick 1 of\nGadget\nTo BULK-1"),
            destination(),
            complete(task_detail_ids=[8], actual_qty="1", scanned_product_id="SKU-3"),
            REFRESH,
            details([other_place]),
            product("SKU-2", {"description": "Gizmo"}),
            location("B-02", text="Scan Location B-02\nGizmo\nQty 3 | 1 order line\nTo BULK-1"),
            scan_product("SKU-2", text="Scan Product\nGizmo\nQty 3"),
            product_lookup("SKU-2", [{"id": "SKU-2"}]),
            quantity("3", text="Pick 3 of\nGizmo\nTo BULK-1"),
            destination(),
            complete(task_detail_ids=[7], actual_qty="3", scanned_product_id="SKU-2", from_location_id="B-02"),
            REFRESH,
        ] + FINISH)

        self.assertEqual(result, DONE)

    # Licence plate swap

    async def test_lp_is_asked_for_when_swaps_are_allowed(self):
        allocated = [{**D1, "from_container_id": "LP-A"}, {**D2, "from_container_id": "LP-A"}]
        lp_prompt = "Scan LP picked\nAllocated LP LP-A"
        for answer, picked in ((" lp-a ", None), ("", None), (" LP-B ", "LP-B")):
            with self.subTest(answer=answer):
                swap = {"picked_container_id": picked, "allow_inventory_swap": True} if picked else {}
                result = await self.run_script(START + FIND_TASK + [
                    details(allocated),
                    product(),
                    location("A-01"),
                    ask(lp_prompt, ["back"], answer),
                    *PICK[1:5],
                    complete(**swap),
                    REFRESH,
                ] + FINISH, settings={"allow_inventory_swap": True})

                self.assertEqual(result, DONE)

    async def test_back_at_lp_scan_asks_for_the_location_again(self):
        allocated = [{**D1, "effective_from_container_id": "LP-A"}, {**D2, "effective_from_container_id": "LP-A"}]
        result = await self.run_script(START + FIND_TASK + [
            details(allocated),
            product(),
            location("A-01"),
            ask("Scan LP picked\nAllocated LP LP-A", ["back"], "back"),
            details(allocated),
            product(),
            location("back"),
            ask("Exit bulk picking?", ["No", "Yes"], "Yes", type="buttons"),
            release(),
        ] + LEAVE, settings={"allow_inventory_swap": True})

        self.assertEqual(result, CANCEL)

    async def test_no_lp_prompt_without_an_allocated_lp(self):
        result = await self.run_script(
            START + FIND_TASK + GROUP + PICK + FINISH, settings={"allow_inventory_swap": True},
        )

        self.assertEqual(result, DONE)

    # Product

    async def test_back_at_product_scan_asks_for_the_location_again(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("A-01"),
            scan_product("back"),
            *GROUP,
            location("A-01"),
            *PICK[1:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_unknown_product_is_scanned_again(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("A-01"),
            scan_product("NOPE"),
            product_lookup("NOPE", []),
            error("Product not found"),
            *PICK[1:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_product_scan_can_be_switched_off(self):
        result = await self.run_script(START + FIND_TASK + GROUP + [
            location("A-01"),
            quantity("5"),
            destination(),
            complete(scanned_product_id=None),
            REFRESH,
        ] + FINISH, settings={"enable_scan_product": False})

        self.assertEqual(result, DONE)

    # Quantity

    async def test_invalid_quantities_are_asked_again(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("abc"),
            error("Invalid quantity"),
            quantity("-1"),
            error("Quantity cannot be negative"),
            quantity("1.5"),
            error("Quantity must be a whole number"),
            quantity("6"),
            error("Cannot overpick this group"),
            quantity(" 5 "),
        ] + PICK[4:] + FINISH)

        self.assertEqual(result, DONE)

    async def test_not_a_number_quantity_ends_the_process(self):
        # Characterises the original: "NaN" parses as a Decimal and then fails the first comparison.
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("NaN"),
            error("Bulk picking error: [<class 'decimal.InvalidOperation'>]"),
        ] + LEAVE)

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "[<class 'decimal.InvalidOperation'>]"})

    async def test_back_at_quantity_reloads_and_keeps_the_location(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("back"),
            *GROUP,
            *PICK[1:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_overpick_is_sent_when_allowed(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("7"),
            destination(),
            complete(actual_qty="7"),
            REFRESH,
        ] + FINISH, settings={"prevent_overpick": False})

        self.assertEqual(result, DONE)

    async def test_short_pick_can_be_refused(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("4"),
            error("Short picking is not allowed"),
            quantity("5"),
        ] + PICK[4:] + FINISH, settings={"allow_short_pick": False})

        self.assertEqual(result, DONE)

    async def test_short_pick_asks_for_a_reason(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("3"),
            ask("Select short pick reason", REASONS, "Not Enough", type="buttons"),
            destination(),
            complete(actual_qty="3", reason_code="SHORT: Not Enough"),
            REFRESH,
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_back_at_short_reason_reloads_the_work(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("0"),
            ask("Select short pick reason", REASONS, "BACK", type="buttons"),
            *GROUP,
            *PICK[1:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_short_reasons_and_shortage_flags_come_from_settings(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("0"),
            ask("Select short pick reason", ["back", "Lost", "Broken"], " Broken ", type="buttons"),
            destination(),
            complete(
                actual_qty="0",
                reason_code="SHORT:  Broken ",
                generate_cycle_count_on_shortage=True,
                accept_short_as_fulfilment=True,
            ),
            REFRESH,
            details(NOTHING_PICKED),
            details(NOTHING_PICKED),
            REFRESH,
            COMPLETE_ALERT,
            logoff(),
            REFRESH,
        ], settings={
            "short_pick_reasons": " Lost, ,Broken",
            "generate_cycle_count_on_shortage": True,
            "accept_short_as_fulfilment": True,
        })

        self.assertEqual(result, DONE)

    async def test_short_pick_without_a_reason_prompt(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("2"),
            destination(),
            complete(actual_qty="2", reason_code="SHORT_PICK"),
            REFRESH,
        ] + FINISH, settings={"require_short_reason": False})

        self.assertEqual(result, DONE)

    # Destination container

    async def test_wrong_or_back_at_destination_reloads_the_work(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:4] + [
            destination("BULK-2"),
            error("Wrong destination container"),
            *GROUP,
            *PICK[1:4],
            destination("back"),
            *GROUP,
            *PICK[1:4],
            destination(" bulk-1 "),
            *PICK[5:],
        ] + FINISH)

        self.assertEqual(result, DONE)

    async def test_destination_scan_can_be_switched_off(self):
        result = await self.run_script(
            START + FIND_TASK + GROUP + PICK[:4] + PICK[5:] + FINISH,
            settings={"confirm_destination_container_each_group": False},
        )

        self.assertEqual(result, DONE)

    async def test_no_destination_container_skips_its_scan(self):
        rows = [{**D1, "to_container_id": None}, {**D2, "to_container_id": None}]
        result = await self.run_script([
            TITLE,
            get("/tasks", resume_params(**{"filter[user_id]": 7}), ok([{**TASK, "status": "IN_PROGRESS", "container_id": None}])),
            REFRESH,
            details(rows),
            product(),
            location("A-01", text="Scan Location A-01\nWidget\nQty 5 | 2 order lines\nTo bulk container"),
            scan_product(),
            product_lookup(),
            quantity("5", text="Pick 5 of\nWidget\nTo None"),
            complete(to_location_id="DOCK", to_container_id=None),
            REFRESH,
            details(PICKED),
            error("Picking complete, but no bulk container was found for staging"),
            release(),
        ], settings={"require_equipment_scan": False})

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Task has no container_id"})

    # Completing a group

    async def test_held_location_is_reported_and_refresh_can_be_switched_off(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:5] + [
            complete(ok({"short_held_quantity": "2"})),
            info("Location A-01 is held until it is counted (2 unit(s) held)."),
        ] + FINISH, settings={"refresh_desktop_ui_after_each_group": False})

        self.assertEqual(result, DONE)

    async def test_rejected_completion_reloads_and_asks_for_the_location_again(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:5] + [
            complete((409, {"message": "Detail already complete"})),
            error("Pick changed. Refreshing work.\nDetail already complete"),
            *GROUP,
        ] + PICK + FINISH)

        self.assertEqual(result, DONE)

    # Serial numbers

    SERIAL_SETTINGS = {"enable_scan_product": False, "confirm_destination_container_each_group": False}
    SERIAL_ROW = {**D1, "planned_quantity": "2"}
    SERIAL_GROUP = [details([SERIAL_ROW]), product(data={"description": "Widget", "serial_capture": "full"})]
    SERIAL_LOCATION = location("A-01", text="Scan Location A-01\nWidget\nQty 2 | 1 order line\nTo BULK-1")
    SERIAL_QUANTITY = "Pick 2 of\nWidget\nTo BULK-1"

    def serial(self, number, answer, last=None):
        rows = [f"Scan serial {number} of 2 picked", "SKU-1", "Widget"] + ([f"Last: {last}"] if last else [])
        return ask("\n".join(rows), ["back"] + (["Undo last"] if last else []), answer)

    def serial_complete(self, serials, response=None):
        return complete(
            response,
            task_detail_ids=[5],
            actual_qty="2",
            scanned_product_id=None,
            picked_serials=serials,
            allow_inventory_swap=False,
        )

    def serial_pick(self, first="S1", second="S2"):
        return [
            quantity("2", text=self.SERIAL_QUANTITY),
            self.serial(1, first),
            self.serial(2, second, last=first),
        ]

    async def test_serial_tracked_pick_scans_one_serial_per_unit(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_serial_exchange_follows_the_swap_setting(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            complete(task_detail_ids=[5], actual_qty="2", scanned_product_id=None, picked_serials=["S1", "S2"],
                     allow_inventory_swap=True),
            REFRESH,
        ] + FINISH, settings={**self.SERIAL_SETTINGS, "allow_inventory_swap": True})

        self.assertEqual(result, DONE)

    async def test_back_at_serial_scan_reloads_and_keeps_the_location(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [
            self.SERIAL_LOCATION,
            quantity("2", text=self.SERIAL_QUANTITY),
            self.serial(1, "back"),
            *self.SERIAL_GROUP,
        ] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_zero_pick_of_serial_product_scans_nothing(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [
            self.SERIAL_LOCATION,
            quantity("0", text=self.SERIAL_QUANTITY),
            ask("Select short pick reason", REASONS, "Damaged Item", type="buttons"),
            complete(task_detail_ids=[5], actual_qty="0", scanned_product_id=None, reason_code="SHORT: Damaged Item"),
            REFRESH,
            details([{**self.SERIAL_ROW, "status": "SHORT"}]),
            details([{**self.SERIAL_ROW, "status": "SHORT"}]),
            REFRESH,
            COMPLETE_ALERT,
            logoff(),
            REFRESH,
        ], settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_rejected_serial_is_rescanned_and_resubmitted(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"], (422, {"message": "Serial S2 is not on hand"})),
            error("Serial S2 is not on hand"),
            ask("Rescan serial 2 of 2\nSKU-1\nWidget\nWas: S2", ["back"], "S9"),
            self.serial_complete(["S1", "S9"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_unnamed_serial_rejection_asks_the_server_which_scan(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"], (422, {"message": "Invalid serial"})),
            get("/serials/SKU-1/S1", None, ok({})),
            get("/serials/SKU-1/S2", None, (422, {"message": "Unknown"})),
            error("Invalid serial"),
            ask("Rescan serial 2 of 2\nSKU-1\nWidget\nWas: S2", ["back"], "back"),
            *self.SERIAL_GROUP,
            self.SERIAL_LOCATION,
        ] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_whole_request_rejection_scans_the_serials_again(self):
        rejection = (422, {"message": "Invalid", "errors": {"serial_numbers": [
            {"index": None, "serial": None, "message": "one serial per unit"},
        ]}})
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"], rejection),
            error("one serial per unit"),
            self.serial(1, "T1"),
            self.serial(2, "T2", last="T1"),
            self.serial_complete(["T1", "T2"], rejection),
            error("one serial per unit"),
            self.serial(1, "back"),
            *self.SERIAL_GROUP,
            self.SERIAL_LOCATION,
        ] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_serial_rejection_that_names_no_scan_reloads_the_work(self):
        rejection = (422, {"message": "Nope", "errors": {"serial_numbers": []}})
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"], rejection),
            error("Pick changed. Refreshing work.\nNope"),
            *self.SERIAL_GROUP,
            self.SERIAL_LOCATION,
        ] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    async def test_other_rejection_with_serials_reloads_the_work(self):
        result = await self.run_script(START + FIND_TASK + self.SERIAL_GROUP + [self.SERIAL_LOCATION] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"], (400, {"message": "Location is locked"})),
            error("Pick changed. Refreshing work.\nLocation is locked"),
            *self.SERIAL_GROUP,
            self.SERIAL_LOCATION,
            quantity("back", text=self.SERIAL_QUANTITY),
            *self.SERIAL_GROUP,
        ] + self.serial_pick() + [
            self.serial_complete(["S1", "S2"]),
            REFRESH,
        ] + FINISH, settings=self.SERIAL_SETTINGS)

        self.assertEqual(result, DONE)

    # Staging

    async def test_staging_scan_errors_and_back(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            staging("PACK-OUT"),
            error("Wrong staging location. Expected PACK-IN"),
            staging(" pack-in "),
            move_to_staging(),
            REFRESH,
            COMPLETE_ALERT,
            logoff(),
            REFRESH,
        ])

        self.assertEqual(result, DONE)

    async def test_back_at_staging_scan_warns_and_releases_the_task(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            staging("back"),
            error("Staging drop-off is required to finish"),
        ] + LEAVE)

        self.assertEqual(result, CANCEL)

    async def test_back_after_a_wrong_staging_scan_does_not_warn(self):
        # Characterises the original: only Back at the first staging prompt shows the warning.
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            staging("PACK-OUT"),
            error("Wrong staging location. Expected PACK-IN"),
            staging("PACK-OUT"),
            error("Wrong staging location. Expected PACK-IN"),
            staging(" back"),
        ] + LEAVE)

        self.assertEqual(result, CANCEL)

    async def test_staging_drop_confirmed_with_next_when_scan_is_off(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            ask("Drop BULK-1 at staging PACK-IN", ["Next"], "anything", type="buttons"),
            move_to_staging(),
            REFRESH,
            COMPLETE_ALERT,
            logoff(),
            REFRESH,
        ], settings={"require_staging_location_scan": False})

        self.assertEqual(result, DONE)

    async def test_nothing_picked_skips_staging(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK[:3] + [
            quantity("0"),
            ask("Select short pick reason", REASONS, "Location Empty", type="buttons"),
            destination(),
            complete(actual_qty="0", reason_code="SHORT: Location Empty"),
            REFRESH,
            details(NOTHING_PICKED),
            details(NOTHING_PICKED),
            REFRESH,
            COMPLETE_ALERT,
            logoff(),
            REFRESH,
        ])

        self.assertEqual(result, DONE)

    async def test_staging_move_error_ends_the_process_and_releases_the_task(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            staging(),
            move_to_staging((409, {"message": "Location full"})),
            error("Bulk picking error: Location full"),
        ] + LEAVE)

        self.assertEqual(result, {"status": "error", "outputs": {}, "message": "Location full"})

    async def test_failed_release_on_exit_is_ignored(self):
        result = await self.run_script(START + FIND_TASK + GROUP + PICK + [
            details(PICKED),
            details(PICKED),
            staging("back"),
            error("Staging drop-off is required to finish"),
            post("/tasks/release", release().event[2], (500, {"message": "Database unavailable"})),
            logoff(),
            REFRESH,
        ])

        self.assertEqual(result, CANCEL)


if __name__ == "__main__":
    unittest.main()
