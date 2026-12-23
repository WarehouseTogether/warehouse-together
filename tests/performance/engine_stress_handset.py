"""Handset operators for the engine stress test.

A handset operator signs in as its own user, connects to the handset server's
Socket.IO endpoint and runs the installed Container Picking process exactly as
a scanner would: every prompt arrives as an ``input_request`` and is answered
with an ``input_response`` in JSON. No GUI is involved.

The operator scans its trolley (equipment), links fresh totes to pick tasks,
walks each pick (location, allocated licence plate, item barcode, quantity,
tote) and drops the totes at the install's staging location. Like the API
pickers it only picks what is physically on the shelf, so missing stock turns
into handset short picks. A small share of scans are deliberately wrong to
check the process rejects them.

Everything it does is recorded so the stress test can trace each tote from
the source location and licence plate, via the trolley, to staging, packing
and the shipment.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

import requests

SELECT_MENU = "Select item"
FINISHED = {"COMPLETE", "SHORT", "CANCELLED"}


class HandsetProtocolError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Operators, trolleys and the shared task pool
# --------------------------------------------------------------------------- #

@dataclass
class HandsetOperator:
    number: int
    email: str
    user_id: int
    token: str
    trolley: str
    trolley_location: str


@dataclass
class PickTrace:
    """What one handset pick did, for traceability checks."""
    operator: int
    trolley: str
    tote: str
    location: str
    product_id: str
    licence_plate: str | None
    planned: int
    picked: int


@dataclass
class HandsetStats:
    sessions: int = 0
    prompts: int = 0
    picks: int = 0
    units: int = 0
    short_units: int = 0
    totes: int = 0
    mis_scans: int = 0
    mis_scans_rejected: int = 0
    licence_plates_scanned: int = 0
    rejected_picks: int = 0
    foreign_tasks_refused: int = 0
    unexpected_prompts: Counter = field(default_factory=Counter)

    def as_dict(self):
        out = {k: v for k, v in self.__dict__.items() if k != "unexpected_prompts"}
        out["unexpected_prompts"] = dict(self.unexpected_prompts)
        return out


class TotePool:
    """Unassigned handset pick tasks. Each tote scanned must take one first.

    The trolley process claims the highest-priority released pick task in the
    whole warehouse for each tote, so a trolley must never scan more totes than
    there are run tasks waiting, or it would pick up someone else's work. Run
    tasks can vanish at any moment (a count cancels them, a wave defers), so
    with a ``recount`` callback every grant is checked against a live count,
    one tote scan at a time across all operators.
    """

    def __init__(self, recount=None):
        self._lock = threading.Lock()
        self.available = 0
        self.recount = recount
        self.in_flight = 0

    def reset(self, count: int):
        with self._lock:
            self.available = count

    def take(self, wanted: int) -> int:
        with self._lock:
            if self.recount is not None:
                self.available = max(0, self.recount() - self.in_flight)
            granted = min(wanted, self.available)
            self.available -= granted
            self.in_flight += granted
            return granted

    def settle(self, count: int):
        """Granted totes have now been scanned (claimed) or abandoned."""
        with self._lock:
            self.in_flight = max(0, self.in_flight - count)

    def give_back(self, count: int):
        with self._lock:
            self.available += count


def create_run_install(run, role_id: int) -> int:
    """A run-only copy of the picking install: licence plate scanning on, its own staging drop.

    The shared install is left untouched. The copy is deactivated when the run ends.
    """
    args, api = run.args, run.api
    base = api.get(f"/handset/process-installs/{args.handset_install_id}")
    settings = dict(base.get("settings") or {})

    def setting(name, value, kind):
        entry = dict(settings.get(name) or {"type": kind, "default": value})
        entry["value"] = value
        settings[name] = entry

    run.handset_staging_location = f"{run.prefix}-STAGE"
    api.post("/api/locations", {"id": run.handset_staging_location, "zone_id": args.zone_pack,
                                "location_type_id": "STAGE"})
    setting("allow_inventory_swap", True, "Boolean")          # asks for the LP picked from
    setting("staging_location_id", run.handset_staging_location, "String")
    setting("require_staging_location_scan", True, "Boolean")
    setting("generate_cycle_count_on_shortage", True, "Boolean")
    # Handset waves exercise inline reallocation from the handset whenever the run uses it.
    setting("reallocate_short", "reallocate" in args.short_policy_list, "Boolean")
    setting("accept_short_as_fulfilment", False, "Boolean")
    install = api.post("/handset/process-installs", {
        "process_id": int(base["process_id"]), "display_name": f"{run.prefix} Container Picking",
        "menu_path": f"Stress/{run.prefix}", "active": True, "settings": settings,
    })
    install_id = int(install["id"])
    api.post(f"/handset/process-installs/{install_id}/roles", {"role_ids": [role_id]})
    return install_id


def retire_run_install(run):
    if getattr(run, "handset_install_id", None):
        run.api.patch(f"/handset/process-installs/{run.handset_install_id}", {"active": False})


def create_handset_operators(run, count: int) -> list[HandsetOperator]:
    """Create local test users with the handset picking role, plus a trolley each."""
    args, api = run.args, run.api
    me = api.get(f"/api/users/{api.user_id}")["data"]
    roles = {role["name"]: role["id"] for role in me.get("roles") or []}
    if args.handset_role not in roles:
        raise RuntimeError(f"The signed-in user needs the {args.handset_role!r} role to grant it to handset users")
    run.handset_install_id = create_run_install(run, roles[args.handset_role])
    operators = []
    for number in range(1, count + 1):
        email = f"{run.prefix.lower()}-hs{number}@example.test"
        password = secrets.token_urlsafe(18)  # used only to sign this run's operator in, never stored
        api.post("/api/users", {"email": email, "username": f"{run.prefix}-HS{number}", "password": password,
                                "role_ids": [roles[args.handset_role]], "active": True})
        user_id, token = sign_in_handset(args.base_url, email, password)
        trolley = f"{run.prefix}-TRL{number:02d}"
        api.post("/api/locations", {"id": trolley, "zone_id": args.zone_equipment, "location_type_id": "EQUIP"})
        api.post("/api/equipment", {"id": trolley, "equipment_type_id": args.trolley_type, "location_id": trolley})
        operators.append(HandsetOperator(number, email, user_id, token, trolley, trolley))
    return operators


def sign_in_handset(base_url: str, email: str, password: str) -> tuple[int, str]:
    session = requests.Session()
    for _ in range(30):  # sign-in is rate limited per minute
        response = session.post(f"{base_url}/api/session/login", json={"email": email, "password": password}, timeout=30)
        if response.status_code != 429:
            break
        time.sleep(5)
    response.raise_for_status()
    user = response.json()["user"]
    token = user.get("handset_token")
    if not token:
        token = session.get(f"{base_url}/api/session/whoami", timeout=30).json()["user"]["handset_token"]
    return int(user["id"]), token


# --------------------------------------------------------------------------- #
# One Container Picking session over the socket
# --------------------------------------------------------------------------- #

PATTERNS = {
    "scan_trolley": re.compile(r"^Scan a trolley to start"),
    "no_work": re.compile(r"^No picking work is currently available"),
    "scan_tote_for_trolley": re.compile(r"^Scan Totes For Trolley (?P<trolley>\S+)"),
    "confirm_back": re.compile(r"^Are you sure you want to go back"),
    "scan_location": re.compile(r"^Scan Location - (?P<location>.+)$"),
    "go_to_location": re.compile(r"^Go To Location - (?P<location>.+)$"),
    "scan_lp": re.compile(r"^Scan LP picked\s*\nAllocated LP (?P<lp>\S+)"),
    "scan_item": re.compile(r"^Scan Item Barcode\s*\nDescription: (?P<description>.+)$", re.S),
    "confirm_qty": re.compile(r"^Pick (?P<qty>\d+) units of\n(?P<description>.+)\ninto (?P<tote>\S+)", re.S),
    "short_reason": re.compile(r"^Please select reason for short pick"),
    "place_in_tote": re.compile(r"^Place in tote (?P<tote>\S+) and scan"),
    "exit_confirm": re.compile(r"^This will exit picking"),
    "drop_scan": re.compile(r"^Drop (?P<tote>\S+) at staging\s*\nScan (?P<staging>\S+)"),
    "drop_next": re.compile(r"^Drop (?P<tote>\S+) at staging (?P<staging>\S+)"),
}
REJECTIONS = ("Wrong Location Scanned", "Wrong Barcode Scanned", "Wrong Tote Scanned", "Error - Wrong Tote")


def product_from_description(run, description: str) -> str | None:
    for token in re.findall(r"\S+", description or ""):
        if token.startswith(run.prefix):
            return token
    return None


class ContainerPickingSession:
    """Drives one run of the Container Picking process for one operator."""

    def __init__(self, run, operator: HandsetOperator, pool: TotePool, stats: HandsetStats, traces: list):
        self.run, self.operator, self.pool, self.stats, self.traces = run, operator, pool, stats, traces
        self.args = run.args
        self.reserved = 0
        self.totes_scanned: list[str] = []
        self.location = None
        self.licence_plate = None
        self.product_id = None
        self.pending_pick = None      # (location, product, lp, planned, picked, tote) awaiting the tote scan
        self.held_lock = None
        self.last_mis_scan = None
        self.prompts = 0
        self.abandon = False

    # -- physical stock, held from the quantity decision until the server posts the pick --
    def _hold(self, location):
        self._release()
        self.held_lock = self.run.model.locations(location)
        self.held_lock.__enter__()

    def _release(self):
        if self.held_lock is not None:
            self.held_lock.__exit__(None, None, None)
            self.held_lock = None

    def _physical_quantity(self, location, product_id, lp, planned):
        from tests.performance.engine_stress_test import available_physically
        physical = available_physically(self.run, location, product_id, lp, None)
        return planned if physical is None else min(planned, physical)

    def answer(self, request: dict) -> tuple[str, bool] | None:
        """The operator's reply to a prompt: (input, was_option); None ends the session."""
        title = str(request.get("title") or "")
        kind = request.get("type")
        options = request.get("options") or []

        if kind == "alert":
            lowered = title.lower()
            ledger = self.run.shorts.handset
            if "reallocated" in lowered:
                ledger["reallocated_alerts"] += 1
            elif "no full replacement" in lowered or "remains queued" in lowered:
                ledger["reallocation_declined_alerts"] += 1
            if "held until it is counted" in lowered:
                ledger["hold_alerts"] += 1
        if kind == "alert" and self.pending_pick and any(
                text in title.lower() for text in ("has changed", "was cancelled", "error completing")):
            # The server refused the pick (e.g. a count cancelled it mid-pick): nothing was moved.
            self.pending_pick = None
            self.stats.rejected_picks += 1
            self._release()
            return "OK", True
        if self.last_mis_scan and kind == "alert":
            if any(text in title for text in REJECTIONS):
                self.stats.mis_scans_rejected += 1
            self.last_mis_scan = None
            return "OK", True
        if kind == "alert":
            return "OK", True

        if title == SELECT_MENU:
            return None
        if title.startswith("Scan Trolley Success"):
            self._check_trolley_work()
        if self.abandon:
            # Someone else's work reached the trolley: leave through the process's own exit, which
            # releases every untouched task back to the pool.
            if PATTERNS["exit_confirm"].match(title):
                return "Yes, Exit", True
            if not (PATTERNS["drop_scan"].match(title) or PATTERNS["drop_next"].match(title)):
                if "back" in options:
                    return "back", True
        if PATTERNS["scan_trolley"].match(title):
            return self.operator.trolley, False
        if PATTERNS["no_work"].match(title):
            return "Exit", True
        if PATTERNS["confirm_back"].match(title):
            return "No", True
        if PATTERNS["exit_confirm"].match(title):
            return "No, Continue Picking", True
        if PATTERNS["scan_tote_for_trolley"].match(title):
            # The previous tote's claim has happened by the time this prompt arrives.
            if self.reserved:
                self.pool.settle(1)
                self.reserved -= 1
            if len(self.totes_scanned) < self.args.totes_per_trolley and self.pool.take(1):
                self.reserved += 1
                tote = self.run.next_id("TOTE")
                self.totes_scanned.append(tote)
                self.stats.totes += 1
                return tote, False
            return "Complete (No More Totes)", True

        match = PATTERNS["scan_location"].match(title) or PATTERNS["go_to_location"].match(title)
        if match:
            self._settle_pick()
            self.location, self.licence_plate, self.product_id = match["location"].strip(), None, None
            if PATTERNS["go_to_location"].match(title):
                return "Next", True
            if self.run.rng.random() < self.args.mis_scan_rate:
                self.stats.mis_scans += 1
                self.last_mis_scan = "location"
                return f"{self.run.prefix}-NOWHERE", False
            return self.location, False
        match = PATTERNS["scan_lp"].match(title)
        if match:
            self.licence_plate = match["lp"]
            self.stats.licence_plates_scanned += 1
            return self.licence_plate, False
        match = PATTERNS["scan_item"].match(title)
        if match:
            self.product_id = product_from_description(self.run, match["description"])
            if self.product_id is None:
                self.abandon = True
                self.stats.foreign_tasks_refused += 1
                self.run.fail("handset.foreign_work", f"Trolley {self.operator.trolley} offered a pick outside "
                              f"the run ({title.splitlines()[-1][:60]}); exiting without picking it")
                return "back", True
            if self.run.rng.random() < self.args.mis_scan_rate:
                self.stats.mis_scans += 1
                self.last_mis_scan = "item"
                return f"{self.run.prefix}-NOT-A-SKU", False
            return self.product_id, False
        match = PATTERNS["confirm_qty"].match(title)
        if match:
            planned = int(match["qty"])
            product_id = self.product_id or product_from_description(self.run, match["description"])
            self._hold(self.location)
            picked = self._physical_quantity(self.location, product_id, self.licence_plate, planned)
            if picked > 0 and self.run.rng.random() < self.args.false_short_rate:
                picked = self.run.rng.randint(0, picked - 1)  # reports short although the stock is there
                self.run.shorts.handset["false_shorts"] += 1
            self.pending_pick = (self.location, product_id, self.licence_plate, planned, picked, match["tote"])
            return str(picked), False
        if PATTERNS["short_reason"].match(title):
            damaged = self.run.rng.random() < self.args.damaged_share
            self.run.shorts.handset["damaged_item" if damaged else "not_enough"] += 1
            return ("Damaged Item" if damaged else "Not Enough"), True
        match = PATTERNS["place_in_tote"].match(title)
        if match:
            return match["tote"], False
        match = PATTERNS["drop_scan"].match(title) or PATTERNS["drop_next"].match(title)
        if match:
            self._settle_pick()
            with self.run._state_lock:
                self.run.staging_locations.add(match["staging"])
            return ("Next", True) if PATTERNS["drop_next"].match(title) else (match["staging"], False)

        self.stats.unexpected_prompts[title.split("\n")[0][:60]] += 1
        if "back" in options:
            return "back", True
        raise HandsetProtocolError(f"Unexpected handset prompt: {request}")

    def _check_trolley_work(self):
        if self.reserved:
            self.pool.settle(self.reserved)
            self.reserved = 0
        foreign = []
        for header in self.run.api.paged("/api/tasks", **{"filter[equipment_id]": self.operator.trolley,
                                                          "filter[status]": ["ASSIGNED", "IN_PROGRESS"],
                                                          "include": "details"}):
            if header.get("wave_id") not in self.run.handset_wave_ids:
                foreign.append(int(header["id"]))
        if foreign:
            self.abandon = True
            self.stats.foreign_tasks_refused += len(foreign)
            self.run.fail("handset.foreign_work", f"Trolley {self.operator.trolley} was given tasks outside the run: "
                          f"{foreign}; exiting so the process releases them")

    def _settle_pick(self):
        """The pick before this prompt has been posted: record it and let the shelf go."""
        if self.pending_pick:
            location, product_id, lp, planned, picked, tote = self.pending_pick
            self.pending_pick = None
            self.stats.picks += 1
            self.stats.units += picked
            self.traces.append(PickTrace(self.operator.number, self.operator.trolley, tote, location,
                                         product_id, lp, planned, picked))
            if picked < planned:
                self.stats.short_units += planned - picked
                with self.run._state_lock:
                    self.run.shorted[product_id] += planned - picked
        self._release()

    async def run_once(self) -> None:
        import socketio

        client = socketio.AsyncClient(reconnection=False)
        requests_queue: asyncio.Queue = asyncio.Queue()
        errors: list = []

        @client.on("input_request")
        async def on_request(data=None):
            if data:
                await requests_queue.put(data)

        @client.on("error")
        async def on_error(data=None):
            errors.append(data)

        @client.on("session_ended")
        async def on_ended(data=None):
            errors.append({"message": "session ended"})

        await client.connect(self.args.handset_url, auth={"handsetToken": self.operator.token},
                             transports=["websocket"], wait_timeout=20)
        started = False
        try:
            while True:
                try:
                    request = await asyncio.wait_for(requests_queue.get(), timeout=self.args.handset_timeout)
                except asyncio.TimeoutError:
                    raise HandsetProtocolError(f"No prompt for {self.args.handset_timeout}s; errors={errors}")
                if errors:
                    raise HandsetProtocolError(f"Handset server error: {errors}")
                if not started:
                    if request.get("title") != SELECT_MENU:
                        raise HandsetProtocolError(f"Expected the menu, got {request.get('title')!r}")
                    ack = await client.call("start_install", {"install_id": self.run.handset_install_id}, timeout=20)
                    if not (ack or {}).get("accepted"):
                        raise HandsetProtocolError(f"start_install refused: {ack} {errors}")
                    started = True
                    continue
                self.prompts += 1
                self.stats.prompts += 1
                reply = await asyncio.to_thread(self.answer, request)
                if reply is None:
                    return
                value, was_option = reply
                ack = await client.call("input_response", {"request_id": request["request_id"], "input": value,
                                                           "option": was_option}, timeout=30)
                if not (ack or {}).get("accepted"):
                    raise HandsetProtocolError(f"Response refused for {request.get('title')!r}: {ack}")
        finally:
            self._settle_pick()
            await client.disconnect()


def run_handset_operator(run, operator: HandsetOperator, pool: TotePool, stats: HandsetStats, traces: list):
    """Keep picking sessions going until the pool of handset work is empty."""
    idle = 0
    while idle < 2:
        if pool.available <= 0:
            return
        session = ContainerPickingSession(run, operator, pool, stats, traces)
        try:
            asyncio.run(session.run_once())
        finally:
            stats.sessions += 1
            if session.reserved:
                pool.settle(session.reserved)
            if session.totes_scanned:
                check_trolley(run, operator)
        idle = idle + 1 if not session.totes_scanned else 0


def check_trolley(run, operator: HandsetOperator):
    """After a session the trolley must carry no stock and no open work; foreign work is handed back."""
    for header in run.api.paged("/api/tasks", **{"filter[equipment_id]": operator.trolley,
                                                 "filter[status]": ["ASSIGNED", "IN_PROGRESS"], "include": "details"}):
        untouched = all(not float(d.get("actual_quantity") or 0) for d in header.get("details") or [])
        if header.get("wave_id") not in run.handset_wave_ids and untouched:
            run.api.post("/api/tasks/release", {"task_ids": [int(header["id"])], "status": "RELEASED", "force": True,
                                                "clear": ["user_id", "equipment_id", "container_id"],
                                                "reason": "Engine stress test: returned work its trolley took by mistake"})
            run.fail("handset.foreign_work", f"Released task {header['id']} from {operator.trolley}")
    leftover = [r for r in run.api.paged("/api/inventory", **{"filter[location_id]": operator.trolley_location})
                if int(r.get("quantity") or 0)]
    if leftover:
        run.fail("handset.trolley", f"Stock left on trolley {operator.trolley}: "
                 f"{[(r['product_id'], r['container_id'], r['quantity']) for r in leftover]}")
    open_tasks = list(run.api.paged("/api/tasks", **{"filter[equipment_id]": operator.trolley,
                                                     "filter[status]": ["RELEASED", "ASSIGNED", "IN_PROGRESS"]}))
    if open_tasks:
        run.fail("handset.trolley", f"Open tasks left on trolley {operator.trolley}: {[t['id'] for t in open_tasks]}")


def handset_pick(run, operators: list[HandsetOperator]) -> dict:
    """Run every handset operator in parallel over the handset waves' released pick work."""
    def count_waiting():
        waiting = 0
        for wave_id in run.handset_wave_ids:
            for header in run.api.paged("/api/tasks", **{"filter[wave_id]": wave_id, "filter[task_type]": "PICK",
                                                         "filter[status]": "RELEASED"}):
                if not header.get("user_id") and not header.get("equipment_id"):
                    waiting += 1
        return waiting

    pool = TotePool(recount=count_waiting)
    waiting = count_waiting()
    pool.reset(waiting)
    stats = HandsetStats()
    if not waiting:
        return stats.as_dict()
    threads = []
    for operator in operators:
        def work(op=operator):
            try:
                run_handset_operator(run, op, pool, stats, run.handset_traces)
            except Exception as error:  # noqa: BLE001 - recorded in the report
                run.fail("handset", error, operator=op.email)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()
    out = stats.as_dict()
    out["tasks_waiting"] = waiting
    return out


# --------------------------------------------------------------------------- #
# Traceability
# --------------------------------------------------------------------------- #

def transactions_for_container(run, container_id: str) -> list:
    return list(run.api.paged("/api/inventory/transactions", **{"filter[container_id]": container_id}))


def trace_checks(run, operators: list[HandsetOperator]) -> list[dict]:
    """Follow licence plates, totes, trolleys and cartons through the stock history."""
    checks = []

    def check(name, ok, **detail):
        checks.append({"check": name, "ok": bool(ok), **detail})

    by_tote: dict = {}
    for trace in run.handset_traces:
        by_tote.setdefault(trace.tote, []).append(trace)
    trolley_of = {op.trolley: op for op in operators}

    # 1. Each handset tote: its task carried the right trolley, tote and operator.
    task_problems = []
    for tote, picks in by_tote.items():
        headers = list(run.api.paged("/api/tasks", **{"filter[container_id]": tote, "filter[task_type]": "PICK"}))
        operator = trolley_of[picks[0].trolley]
        if not headers:
            task_problems.append({"tote": tote, "problem": "no pick task carries this tote"})
            continue
        for header in headers:
            if header.get("equipment_id") != operator.trolley or header.get("user_id") != operator.user_id:
                task_problems.append({"tote": tote, "task": header["id"], "equipment": header.get("equipment_id"),
                                      "user": header.get("user_id"), "expected": [operator.trolley, operator.user_id]})
            if str(header.get("status")).upper() not in FINISHED:
                task_problems.append({"tote": tote, "task": header["id"], "status": header.get("status")})
    check("handset tasks record the trolley, tote and operator that did them", not task_problems,
          totes=len(by_tote), problems=task_problems[:20])

    # 2. Each tote's stock history: into the tote on the trolley, then to staging, then out to a carton.
    path_problems = []
    for tote, picks in by_tote.items():
        history = transactions_for_container(run, tote)
        trolley = trolley_of[picks[0].trolley].trolley_location
        into_tote = sum(int(t.get("to_quantity") or 0) for t in history
                        if t.get("to_container_id") == tote and t.get("to_location_id") == trolley
                        and t.get("from_container_id") != tote)
        picked = sum(p.picked for p in picks)
        staged = any(t.get("from_container_id") == tote and t.get("from_location_id") == trolley
                     and t.get("to_location_id") in run.staging_locations for t in history)
        packed_out = any(t.get("from_container_id") == tote and t.get("to_container_id") not in (None, tote)
                         for t in history)
        if into_tote != picked or (picked and not staged) or (picked and not packed_out):
            path_problems.append({"tote": tote, "picked": picked, "into_tote_on_trolley": into_tote,
                                  "staged": staged, "packed_out": packed_out})
    check("every tote's history goes source -> trolley -> staging -> carton, with the picked quantity",
          not path_problems, problems=path_problems[:20])

    # 3. Licence plates scanned on the handset: the units left that plate for the right tote.
    lp_problems = []
    histories: dict = {}

    def history_of(container_id):
        if container_id not in histories:
            histories[container_id] = transactions_for_container(run, container_id)
        return histories[container_id]

    for trace in [t for t in run.handset_traces if t.licence_plate and t.picked]:
        plate, tote = history_of(trace.licence_plate), history_of(trace.tote)
        # A whole line moving keeps its row; a part pick decrements the plate and inserts into the
        # tote in the same request. Either way the request links the plate to the tote.
        into_tote = {t.get("request_id"): int(t.get("quantity_change") or t.get("to_quantity") or 0) for t in tote
                     if t.get("to_container_id") == trace.tote and t.get("from_container_id") != trace.tote}
        moved = 0
        for t in plate:
            if t.get("from_container_id") != trace.licence_plate or t.get("request_id") not in into_tote:
                continue
            if t.get("to_container_id") == trace.tote:
                moved += int(t.get("to_quantity") or 0)
            elif int(t.get("quantity_change") or 0) < 0:
                moved += -int(t["quantity_change"])
        if moved < trace.picked:
            lp_problems.append({"lp": trace.licence_plate, "tote": trace.tote, "picked": trace.picked, "moved": moved})
    check("handset picks from licence plates moved the units from that plate into the tote", not lp_problems,
          licence_plate_picks=sum(1 for t in run.handset_traces if t.licence_plate), problems=lp_problems[:20])

    # 4. Every pallet received: a receipt into the plate at receiving, then put away.
    pallet_problems = []
    for pallet, (product_id, location_id) in list(run.pallets.items()):
        history = transactions_for_container(run, pallet)
        received = [t for t in history if t.get("change_type") == "RECEIPT"]
        put_away = [t for t in history if t.get("from_container_id") == pallet
                    and t.get("to_location_id") == location_id]
        if not received or not put_away or any((t.get("new_row") or {}).get("product_id") != product_id
                                                for t in received):
            pallet_problems.append({"lp": pallet, "receipts": len(received), "put_away_to": location_id,
                                    "put_away_rows": len(put_away)})
    check("every licence plate has its receipt and putaway in the stock history", not pallet_problems,
          pallets=len(run.pallets), problems=pallet_problems[:20])

    # 5. Cartons: every shipped carton's lines name it as their root container.
    from tests.performance.engine_stress_test import shipped_lines
    by_carton = Counter()
    for line in shipped_lines(run):
        by_carton[line.get("root_container_id_snapshot")] += int(line["quantity"])
    missing = [c for c in run.shipped_cartons if not by_carton.get(c)]
    check("every shipped carton appears on its shipment lines", not missing, cartons=len(run.shipped_cartons),
          missing=missing[:20])

    # 6. Trolleys end empty and logged off.
    trolley_problems = []
    for operator in operators:
        equipment = run.api.get(f"/api/equipment/{operator.trolley}")["data"]
        stock = [r for r in run.api.paged("/api/inventory", **{"filter[location_id]": operator.trolley_location})
                 if int(r.get("quantity") or 0)]
        if stock or equipment.get("current_user_id"):
            trolley_problems.append({"trolley": operator.trolley, "stock_rows": len(stock),
                                     "logged_on_user": equipment.get("current_user_id")})
    check("trolleys finish empty and logged off", not trolley_problems, problems=trolley_problems)
    return checks
