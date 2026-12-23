"""Engine stress test: drive a whole warehouse cycle through the public API.

Everything goes over HTTP to a running server, so this exercises the API and
engine exactly as an integration (or the handsets) would, never the frontend
or the database directly.

One run creates its own client, owner, products and locations (all prefixed
``EST-<run id>``), so its stock and orders are segregated from everything else
in the warehouse and every check can be scoped to the run.

Flow, with many operators working in parallel at each stage:

1. Setup:     client, owner, products, receive/bulk/pick/pack/ship locations.
2. Inbound:   purchase orders created, received onto pallets, put away to bulk.
3. Chaos:     stock goes missing (physically, the system doesn't know), stock
              turns up, and operators post wrong adjustments.
4. Counts:    random cycle counts post the variances they find to suspense.
5. Outbound:  sales orders, waves, allocation, demand-led replenishment from
              bulk to pick faces, clustering, release, picking (short picks
              when stock is physically missing), packing and shipping. Chaos
              and cycle counts (including the count tasks raised by short
              picks) keep running while this happens.
6. Close out: every location holding the run's stock is counted, checked
              again with a non-posting count, and suspense is written off.

The script keeps a model of the physical truth: for every stock line it holds
the difference between what is really there and what the system says. Counts
submit the physical figure. At the end it checks that the books balance:

    received - shipped == on hand + suspense            (nothing invented/lost)
    on hand            == physical model                (counts found the truth)
    suspense           == the losses it injected        (wrong adjustments net out)
    after write-off: on hand == received - shipped - written off

plus that every order line is shipped or accounted for by a recorded short,
no work is left open, and no stock is left in pack/ship staging.

Run it only against a local or otherwise disposable environment:

    python3 tests/performance/engine_stress_test.py --base-url http://localhost:5002 \\
        --email "$WT_STRESS_EMAIL" --password "$WT_STRESS_PASSWORD" --workers 8

The scheduler can stay running: its allocation, clustering and replenishment
jobs then race the script, which is part of the stress. The JSON report is
printed and written to ``output/engine-stress/<run id>.json``; the exit code is
non-zero when any check fails.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable

import requests


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # so the handset module imports when run as a script
SUSPENSE_LOCATION = "SUSPENSE"
STORAGE_KINDS = ("BULK", "PICK")
OPEN_TASK_STATUSES = ["PLANNED", "RELEASED", "ASSIGNED", "IN_PROGRESS"]


# --------------------------------------------------------------------------- #
# Arguments
# --------------------------------------------------------------------------- #

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=os.environ.get("WT_BASE_URL", "http://localhost:5002"))
    parser.add_argument("--email", default=os.environ.get("WT_STRESS_EMAIL"), help="Or set WT_STRESS_EMAIL")
    parser.add_argument("--password", default=os.environ.get("WT_STRESS_PASSWORD"), help="Or set WT_STRESS_PASSWORD")
    parser.add_argument("--run-id", default=None, help="Defaults to a timestamp; must be unused")
    parser.add_argument("--seed", type=int, default=None, help="Random seed (defaults to a random one, reported)")
    parser.add_argument("--workers", type=int, default=8, help="Parallel operators per stage")
    parser.add_argument("--products", type=int, default=20)
    parser.add_argument("--purchase-orders", type=int, default=20)
    parser.add_argument("--po-lines", type=int, default=4, help="Maximum lines per purchase order")
    parser.add_argument("--po-quantity", type=int, default=60, help="Maximum units per purchase order line")
    parser.add_argument("--orders", type=int, default=150)
    parser.add_argument("--order-lines", type=int, default=4, help="Maximum lines per sales order (minimum 2)")
    parser.add_argument("--order-quantity", type=int, default=6, help="Maximum units per sales order line")
    parser.add_argument("--demand-ratio", type=float, default=0.8,
                        help="Sales demand as a share of received stock; the rest stays on hand")
    parser.add_argument("--orders-per-wave", type=int, default=50)
    parser.add_argument("--bulk-locations", type=int, default=0, help="0 sizes it from the pallets received")
    parser.add_argument("--pick-locations", type=int, default=0, help="0 means one per product plus spare")
    parser.add_argument("--loss-rate", type=float, default=0.15,
                        help="Chance a chaos event makes stock go missing")
    parser.add_argument("--found-rate", type=float, default=0.05, help="Chance a chaos event makes stock turn up")
    parser.add_argument("--bad-adjustment-rate", type=float, default=0.10,
                        help="Chance a chaos event is a wrong system adjustment")
    parser.add_argument("--chaos-events", type=int, default=40, help="Chaos events per chaos phase")
    parser.add_argument("--count-share", type=float, default=0.4,
                        help="Share of storage locations cycle counted in each count phase")
    shorts = parser.add_argument_group("short-pick scenarios")
    shorts.add_argument("--short-policies", default="reallocate,requeue,accept",
                        help="Short policies given to API waves in turn: reallocate (inline, onto the tote), "
                             "requeue (back to allocation) and/or accept (reduce fulfilment)")
    shorts.add_argument("--sabotage-share", type=float, default=0.3,
                        help="Share of allocated pick-face lines made physically short just before picking")
    shorts.add_argument("--empty-face-share", type=float, default=0.4, help="Of those, the share emptied completely")
    shorts.add_argument("--chain-share", type=float, default=0.3,
                        help="Chance the product's other faces are emptied too (reallocation meets a short shelf)")
    shorts.add_argument("--false-short-rate", type=float, default=0.03,
                        help="Chance a picker reports a short although the stock is there")
    shorts.add_argument("--area-gate-share", type=float, default=0.3,
                        help="Share of reallocating shorts that pass the pick area as reallocate_short_area_id")
    shorts.add_argument("--damaged-share", type=float, default=0.4,
                        help="Share of handset shorts reported as Damaged Item rather than Not Enough")
    shorts.add_argument("--topup-share", type=float, default=0.5,
                        help="Share of products given free stock on a spare pick face each round (reallocation targets)")
    shorts.add_argument("--topup-units", type=int, default=10)
    shorts.add_argument("--replen-face-cap", type=int, default=12,
                        help="max_units_per_location for replenishment, so products spread over several faces")
    parser.add_argument("--max-outbound-rounds", type=int, default=6)
    parser.add_argument("--zone-receive", default="RECV")
    parser.add_argument("--zone-bulk", default="A_BULK")
    parser.add_argument("--zone-pick", default="A_PICK")
    parser.add_argument("--zone-pack", default="PACKING")
    parser.add_argument("--zone-ship", default="SHIP")
    parser.add_argument("--pick-area", default="PICK", help="Area the allocation template picks from")
    parser.add_argument("--wave-profile", default="multi_line_orders")
    parser.add_argument("--tote-type", default="TOTE")
    parser.add_argument("--carton-type", default="PKG")
    parser.add_argument("--pallet-type", default="PALLET")
    parser.add_argument("--count-reason", default="COUNT")
    parser.add_argument("--adjust-reason", default="DAMAGE")
    parser.add_argument("--write-off-reason", default="LOST", help="Reason for writing off missing stock")
    parser.add_argument("--found-reason", default="FOUND", help="Reason for bringing found stock onto the books")
    parser.add_argument("--pack-stations", type=int, default=0, help="Pick drop / packing locations (0: one per worker)")
    parser.add_argument("--no-write-off", action="store_true", help="Leave the losses in suspense")
    parser.add_argument("--lp-bulk-share", type=float, default=0.5,
                        help="Share of bulk locations that keep pallets as licence plates")
    parser.add_argument("--pallet-pick-share", type=float, default=0.5,
                        help="Share of products whose first pallet goes straight to a pallet pick face")
    handset = parser.add_argument_group("handset picking (Socket.IO)")
    handset.add_argument("--handsets", type=int, default=2, help="Handset operators; 0 picks everything via the API")
    handset.add_argument("--handset-url", default=os.environ.get("WT_HANDSET_URL", "http://localhost:8081"))
    handset.add_argument("--handset-install-id", type=int, default=6,
                         help="Container Picking install to copy; the run uses its own copy of it")
    handset.add_argument("--handset-role", default="operative", help="Role that grants the picking install")
    handset.add_argument("--handset-wave-share", type=float, default=0.4, help="Share of waves picked on handsets")
    handset.add_argument("--totes-per-trolley", type=int, default=4)
    handset.add_argument("--mis-scan-rate", type=float, default=0.05, help="Chance of a deliberately wrong scan")
    handset.add_argument("--handset-timeout", type=float, default=120.0, help="Seconds to wait for a prompt")
    handset.add_argument("--zone-equipment", default="EQUIP")
    handset.add_argument("--trolley-type", default="TROLLEY")
    parser.add_argument("--http-timeout", type=float, default=120.0)
    parser.add_argument("--output-dir", default=str(ROOT / "output" / "engine-stress"))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    if not args.email or not args.password:
        parser.error("give --email and --password, or set WT_STRESS_EMAIL and WT_STRESS_PASSWORD")
    if args.workers < 1 or args.workers > 64:
        parser.error("--workers must be between 1 and 64")
    if args.order_lines < 2:
        parser.error("--order-lines must be at least 2 (orders are waved as multi-line orders)")
    if not 0 < args.demand_ratio <= 1:
        parser.error("--demand-ratio must be in (0, 1]")
    if args.orders_per_wave < 1 or args.orders_per_wave > 500:
        parser.error("--orders-per-wave must be between 1 and 500")
    args.short_policy_list = [p.strip() for p in args.short_policies.split(",") if p.strip()]
    if not args.short_policy_list or set(args.short_policy_list) - {"reallocate", "requeue", "accept"}:
        parser.error("--short-policies takes reallocate, requeue and/or accept")
    if args.run_id is None:
        args.run_id = datetime.now().strftime("%m%d%H%M%S")
    if args.seed is None:
        args.seed = random.SystemRandom().randint(1, 2**31)
    return args


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

class ApiError(RuntimeError):
    def __init__(self, method, path, status, body):
        self.method, self.path, self.status, self.body = method, path, status, body
        message = body.get("message") if isinstance(body, dict) else body
        errors = body.get("errors") if isinstance(body, dict) else None
        super().__init__(f"{method} {path} -> {status}: {message}{' ' + json.dumps(errors) if errors else ''}")


RETRYABLE_MESSAGES = ("retry", "try again", "being changed", "deadlock", "currently being updated",
                      "being updated", "lock contention")


def is_retryable(error: ApiError) -> bool:
    """Transient contention. Some routes report it as 400/422 rather than 409, so match on the message."""
    if error.status in (502, 503, 504):
        return True
    if error.status not in (400, 409, 422):
        return False
    return any(part in str(error).lower() for part in RETRYABLE_MESSAGES)


class Metrics:
    def __init__(self):
        self._lock = threading.Lock()
        self.latency = defaultdict(list)
        self.errors = Counter()
        self.retries = Counter()

    def record(self, key, seconds, ok, retried=False):
        with self._lock:
            self.latency[key].append(seconds)
            if not ok:
                self.errors[key] += 1
            if retried:
                self.retries[key] += 1

    def summary(self):
        out = {}
        for key, values in sorted(self.latency.items()):
            ordered = sorted(values)
            out[key] = {
                "calls": len(values),
                "errors": self.errors[key],
                "retries": self.retries[key],
                "p50_ms": round(median(ordered) * 1000, 1),
                "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] * 1000, 1),
                "max_ms": round(ordered[-1] * 1000, 1),
            }
        return out


def metric_key(method: str, path: str) -> str:
    """Collapse ids out of a path so latency groups by endpoint."""
    parts = []
    for part in path.split("?")[0].strip("/").split("/"):
        parts.append("{id}" if any(ch.isdigit() for ch in part) or part.startswith("EST-") else part)
    return f"{method} /{'/'.join(parts)}"


class Api:
    """One operator's authenticated session. Not shared between threads."""

    def __init__(self, base_url, metrics, timeout, *, email=None, password=None, share_from: "Api | None" = None):
        self.base_url = base_url.rstrip("/")
        self.metrics = metrics
        self.timeout = timeout
        self.session = requests.Session()
        self.csrf = None
        self.user_id = None
        if share_from is not None:
            # Login is rate limited, so operators share one authenticated browser session.
            self.session.cookies.update(share_from.session.cookies)
            self.csrf, self.user_id = share_from.csrf, share_from.user_id
        else:
            self._login(email, password)

    def _login(self, email, password):
        response = self.session.post(f"{self.base_url}/api/session/login",
                                     json={"email": email, "password": password}, timeout=self.timeout)
        if response.status_code != 200:
            raise RuntimeError(f"Login failed ({response.status_code}): {response.text[:300]}")
        self.user_id = int(response.json()["user"]["id"])
        token = self.session.get(f"{self.base_url}/api/csrf-token", timeout=self.timeout)
        token.raise_for_status()
        body = token.json()
        self.csrf = body.get("csrf_token") or body.get("token") or body.get("csrfToken")
        if not self.csrf:
            raise RuntimeError(f"No CSRF token in {body}")

    def request(self, method, path, *, json_body=None, params=None, headers=None, retries=10, ok=(200, 201, 202, 204)):
        method = method.upper()
        all_headers = {"X-CSRFToken": self.csrf, **(headers or {})}
        key = metric_key(method, path)
        for attempt in range(retries + 1):
            started = time.monotonic()
            response = self.session.request(method, f"{self.base_url}{path}", json=json_body, params=params,
                                            headers=all_headers, timeout=self.timeout)
            elapsed = time.monotonic() - started
            try:
                body = response.json() if response.content else None
            except ValueError:
                body = response.text[:2000]
            if response.status_code in ok:
                self.metrics.record(key, elapsed, True, retried=attempt > 0)
                return body
            error = ApiError(method, path, response.status_code, body)
            if attempt < retries and is_retryable(error):
                self.metrics.record(key, elapsed, True, retried=True)
                time.sleep(min(2.0, 0.05 * 2 ** attempt) * (0.5 + random.random()))
                continue
            self.metrics.record(key, elapsed, False, retried=attempt > 0)
            raise error

    def get(self, path, **params):
        return self.request("GET", path, params=params or None)

    def post(self, path, body=None, **kwargs):
        return self.request("POST", path, json_body=body if body is not None else {}, **kwargs)

    def patch(self, path, body, **kwargs):
        return self.request("PATCH", path, json_body=body, **kwargs)

    def paged(self, path, page_size=500, **params):
        page = 1
        while True:
            body = self.get(path, **{**params, "page[number]": page, "page[size]": page_size})
            rows = body.get("data") or []
            yield from rows
            meta = (body.get("meta") or {}).get("page") or {}
            if page >= int(meta.get("total_pages") or 1) or not rows:
                return
            page += 1


class ApiPool:
    """One logged-in session per worker thread."""

    def __init__(self, args, metrics):
        self.args, self.metrics = args, metrics
        self._local = threading.local()
        self._root = None
        self._root_lock = threading.Lock()

    def get(self) -> Api:
        api = getattr(self._local, "api", None)
        if api is None:
            with self._root_lock:
                if self._root is None:
                    self._root = Api(self.args.base_url, self.metrics, self.args.http_timeout,
                                     email=self.args.email, password=self.args.password)
            api = Api(self.args.base_url, self.metrics, self.args.http_timeout, share_from=self._root)
            self._local.api = api
        return api


# --------------------------------------------------------------------------- #
# Physical model
# --------------------------------------------------------------------------- #

StockKey = tuple  # (location_id, product_id, container_id or None)


class PhysicalModel:
    """What is really on the shelves, as a difference from what the system says.

    ``delta[key]`` is physical minus system for one stock line. The system's own
    quantity is always read from the API, so only discrepancies are stored.
    Every operation that touches a storage location holds that location's lock,
    so a count's read-then-submit and an operator's pick see a stable shelf.
    """

    def __init__(self):
        self._guard = threading.Lock()
        self._locks = defaultdict(threading.Lock)
        self.delta = defaultdict(int)
        # Ledger of what the chaos did, per product.
        self.physical_change = defaultdict(int)  # units that really vanished (-) or appeared (+)
        self.bad_adjustments = defaultdict(int)  # wrong system adjustments posted (+/-)
        self.events = Counter()

    @contextmanager
    def locations(self, *location_ids):
        ids = sorted({str(i) for i in location_ids if i})
        with self._guard:
            locks = [self._locks[i] for i in ids]
        for lock in locks:
            lock.acquire()
        try:
            yield
        finally:
            for lock in reversed(locks):
                lock.release()

    def discrepancy(self, key: StockKey) -> int:
        with self._guard:
            return self.delta.get(key, 0)

    def lose(self, key: StockKey, quantity: int):
        with self._guard:
            self.delta[key] -= quantity
            self.physical_change[key[1]] -= quantity
            self.events["stock_lost"] += 1

    def find(self, key: StockKey, quantity: int):
        with self._guard:
            self.delta[key] += quantity
            self.physical_change[key[1]] += quantity
            self.events["stock_found"] += 1

    def bad_adjustment(self, key: StockKey, system_change: int):
        with self._guard:
            self.delta[key] -= system_change
            self.bad_adjustments[key[1]] += system_change
            self.events["bad_adjustment"] += 1

    def counted(self, location_id: str):
        with self._guard:
            for key in [k for k in self.delta if k[0] == location_id]:
                del self.delta[key]

    def outstanding(self) -> dict:
        with self._guard:
            return {"|".join(str(p) for p in k): v for k, v in self.delta.items() if v}

    def locations_with_discrepancy(self) -> set:
        with self._guard:
            return {k[0] for k, v in self.delta.items() if v}


# --------------------------------------------------------------------------- #
# Run state
# --------------------------------------------------------------------------- #

@dataclass
class Run:
    args: Any
    pool: ApiPool
    rng: random.Random
    prefix: str
    client_id: str = ""
    owner_id: str = ""
    products: list = field(default_factory=list)
    receive_location: str = ""
    bulk_locations: list = field(default_factory=list)
    pick_locations: list = field(default_factory=list)
    pack_in_locations: list = field(default_factory=list)
    pack_out_locations: list = field(default_factory=list)
    ship_location: str = ""
    model: PhysicalModel = field(default_factory=PhysicalModel)
    failures: list = field(default_factory=list)
    stages: dict = field(default_factory=dict)
    received: Counter = field(default_factory=Counter)
    purchase_orders: list = field(default_factory=list)
    order_ids: list = field(default_factory=list)
    ordered: Counter = field(default_factory=Counter)
    wave_ids: list = field(default_factory=list)
    shorted: Counter = field(default_factory=Counter)   # units picked short, per product
    po_line_products: dict = field(default_factory=dict)
    deferred_units: int = 0
    finished_units: int = 0
    shipped_cartons: list = field(default_factory=list)
    pallets: dict = field(default_factory=dict)            # licence plate -> (product, putaway location)
    pallet_pick_locations: list = field(default_factory=list)
    handset_operators: list = field(default_factory=list)
    handset_wave_ids: list = field(default_factory=list)
    handset_traces: list = field(default_factory=list)
    staging_locations: set = field(default_factory=set)
    handset_install_id: int | None = None
    wave_policy: dict = field(default_factory=dict)
    carts: dict = field(default_factory=dict)      # pack station -> picking equipment for API pickers
    shorts: Any = None
    handset_staging_location: str = ""
    seq: Counter = field(default_factory=Counter)
    _seq_lock: threading.Lock = field(default_factory=threading.Lock)
    _state_lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def api(self) -> Api:
        return self.pool.get()

    def next_id(self, kind: str) -> str:
        with self._seq_lock:
            self.seq[kind] += 1
            return f"{self.prefix}-{kind}{self.seq[kind]:05d}"

    def fail(self, stage, error, **context):
        entry = {"stage": stage, "error": str(error)[:1500], **context}
        with self._state_lock:
            self.failures.append(entry)
        if self.args.verbose:
            print(f"[{stage}] {entry['error']}", file=sys.stderr)

    def log(self, message):
        print(f"{datetime.now().strftime('%H:%M:%S')} {message}", file=sys.stderr, flush=True)

    @property
    def storage_locations(self):
        return self.bulk_locations + self.pick_locations + self.pallet_pick_locations

    @property
    def transit_locations(self):
        """Where stock only passes through; it must all be gone at the end."""
        return ({self.receive_location, *self.pack_in_locations, *self.pack_out_locations, self.ship_location,
                 *self.staging_locations} | {op.trolley_location for op in self.handset_operators})


def parallel(run: Run, stage: str, items: Iterable, worker: Callable, workers=None) -> list:
    """Run ``worker(item)`` across operators; failures are recorded, not fatal."""
    items = list(items)
    results = []
    with ThreadPoolExecutor(max_workers=workers or run.args.workers) as pool:
        futures = {pool.submit(worker, item): item for item in items}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as error:  # noqa: BLE001 - recorded in the report
                run.fail(stage, error, item=str(futures[future])[:200])
    return results


@contextmanager
def stage(run: Run, name: str):
    run.log(f"stage {name} ...")
    started = time.monotonic()
    failures_before = len(run.failures)
    info = run.stages.setdefault(name, {})
    try:
        yield info
    finally:
        info["seconds"] = round(time.monotonic() - started, 2)
        info["failures"] = len(run.failures) - failures_before
        run.log(f"stage {name} done in {info['seconds']}s ({info['failures']} failures)")


def split(values: list, size: int) -> list:
    return [values[i:i + size] for i in range(0, len(values), size)]


# --------------------------------------------------------------------------- #
# Stock reads
# --------------------------------------------------------------------------- #

def stock_at(run: Run, location_id: str) -> list:
    return [row for row in run.api.paged("/api/inventory", **{"filter[location_id]": location_id})
            if int(row.get("quantity") or 0) != 0]


def row_key(row: dict) -> StockKey:
    return (row.get("location_id"), row.get("product_id"), row.get("container_id") or None)


def run_stock(run: Run) -> list:
    """Every live inventory line owned by the run, anywhere in the warehouse.

    Consumed lines stay readable with quantity 0 and no location; they are history, not stock.
    """
    return [row for row in run.api.paged("/api/inventory", **{"filter[owner_id]": run.owner_id})
            if int(row.get("quantity") or 0) != 0 and row.get("location_id")]


# --------------------------------------------------------------------------- #
# 1. Setup
# --------------------------------------------------------------------------- #

def setup(run: Run):
    args, api = run.args, run.api
    with stage(run, "setup") as info:
        run.client_id = run.owner_id = run.prefix
        api.post("/api/clients", {"id": run.client_id, "name": f"Engine stress {args.run_id}"})
        api.post("/api/owners", {"id": run.owner_id, "client_id": run.client_id, "name": f"Engine stress {args.run_id}"})

        run.products = [f"{run.prefix}-SKU{n:04d}" for n in range(1, args.products + 1)]
        parallel(run, "setup.products", run.products, lambda product_id: run.api.post("/api/products", {
            "id": product_id, "client_id": run.client_id, "description": f"Stress product {product_id}",
            "length": 10, "width": 10, "height": 10, "weight": 100,
        }))

        pallets = args.purchase_orders * args.po_lines * 2
        bulk_count = args.bulk_locations or max(10, pallets)
        pick_count = args.pick_locations or args.products + max(5, args.products // 2)
        run.receive_location = f"{run.prefix}-RECV"
        run.pack_in_locations = [f"{run.prefix}-PACKIN{n:02d}" for n in range(1, (args.pack_stations or args.workers) + 1)]
        run.pack_out_locations = [loc.replace("PACKIN", "PACKOUT") for loc in run.pack_in_locations]
        run.ship_location = f"{run.prefix}-SHIP"
        run.bulk_locations = [f"{run.prefix}-B{n:04d}" for n in range(1, bulk_count + 1)]
        run.pick_locations = [f"{run.prefix}-P{n:04d}" for n in range(1, pick_count + 1)]
        pallet_faces = int(round(args.products * args.pallet_pick_share))
        run.pallet_pick_locations = [f"{run.prefix}-PP{n:03d}" for n in range(1, pallet_faces + 1)]
        # Standard BULK and PICK types explode pallets on putaway. These keep the licence plate.
        reserve_type, pallet_pick_type = f"{run.prefix}-RES", f"{run.prefix}-PLP"
        api.post("/api/location-types", {"id": reserve_type, "name": "Stress pallet reserve", "explode_container": False,
                                         "pick_from": False, "replenish_from": True, "ship_from": False,
                                         "merge_inventory_entries": True, "allow_negative_inventory": False})
        api.post("/api/location-types", {"id": pallet_pick_type, "name": "Stress pallet pick face",
                                         "explode_container": False, "pick_from": True, "replenish_from": False,
                                         "ship_from": False, "merge_inventory_entries": True,
                                         "allow_negative_inventory": False})
        lp_bulk = int(len(run.bulk_locations) * args.lp_bulk_share)
        # Replenishment fills the lowest-sorted empty pick face anywhere in the pick area. Each run sorts
        # below every earlier run, so its stock lands on its own faces rather than an old run's.
        first_face = -(int(time.time()) - 1_700_000_000) * 10  # fits a 32-bit sort sequence until about 2032
        locations = [
            (run.receive_location, args.zone_receive, "RECV", None),
            *[(loc, args.zone_pack, "STAGE", None) for loc in run.pack_in_locations],
            *[(loc, args.zone_pack, "STAGE", None) for loc in run.pack_out_locations],
            (run.ship_location, args.zone_ship, "SHIP", None),
            *[(loc, args.zone_bulk, reserve_type if n < lp_bulk else "BULK", 9000 + n)
              for n, loc in enumerate(run.bulk_locations)],
            *[(loc, args.zone_pick, pallet_pick_type, first_face - 10000 + n)
              for n, loc in enumerate(run.pallet_pick_locations)],
            *[(loc, args.zone_pick, "PICK", first_face + n) for n, loc in enumerate(run.pick_locations)],
        ]
        parallel(run, "setup.locations", locations, lambda spec: run.api.post("/api/locations", {
            "id": spec[0], "zone_id": spec[1], "location_type_id": spec[2],
            **({"sort_sequence": spec[3]} if spec[3] is not None else {}),
        }))
        if run.failures:
            raise RuntimeError(f"Setup failed: {run.failures[:3]}")
        # Inline reallocation needs the pick task on equipment, so API pickers push a cart per pack station.
        for n, station in enumerate(run.pack_in_locations, 1):
            cart = f"{run.prefix}-CART{n:02d}"
            api.post("/api/equipment", {"id": cart, "equipment_type_id": args.trolley_type, "location_id": station})
            run.carts[station] = cart
        if args.handsets:
            from tests.performance.engine_stress_handset import create_handset_operators
            run.handset_operators = create_handset_operators(run, args.handsets)
        info.update(products=len(run.products), bulk_locations=bulk_count, lp_bulk_locations=lp_bulk,
                    pick_locations=pick_count, pallet_pick_locations=pallet_faces,
                    handset_operators=len(run.handset_operators))


# --------------------------------------------------------------------------- #
# 2. Inbound: purchase orders, receiving, putaway
# --------------------------------------------------------------------------- #

def inbound(run: Run):
    args = run.args
    with stage(run, "inbound") as info:
        plans = []
        for n in range(1, args.purchase_orders + 1):
            po_id = f"{run.prefix}-PO{n:04d}"
            products = run.rng.sample(run.products, k=min(len(run.products), run.rng.randint(1, args.po_lines)))
            lines = [{"id": f"{po_id}-L{i}", "product_id": p, "owner_id": run.owner_id,
                      "expected_quantity": run.rng.randint(max(2, args.po_quantity // 3), args.po_quantity)}
                     for i, p in enumerate(products, 1)]
            plans.append((po_id, lines, run.rng.random()))

        free_bulk = list(run.bulk_locations)
        run.rng.shuffle(free_bulk)  # mix pallet-keeping and exploding bulk
        bulk_lock = threading.Lock()
        pallet_faces = dict(zip(run.rng.sample(run.products, k=len(run.pallet_pick_locations)),
                                run.pallet_pick_locations))
        # Products with a pallet face also get a spare loose face from their next pallet. Allocation takes
        # the pallet face first (it sorts earlier), so the spare shelf holds free stock for inline reallocation.
        seeded = [p for p in pallet_faces if run.rng.random() < args.topup_share]
        spare_faces = dict(zip(seeded, reversed(run.pick_locations)))
        first_pallet_placed = set()

        def next_location(product_id):
            with bulk_lock:
                # The first pallet of some products goes straight to its own pallet pick face.
                if product_id in pallet_faces:
                    first_pallet_placed.add(product_id)
                    return pallet_faces.pop(product_id)
                if product_id in spare_faces and product_id in first_pallet_placed:
                    return spare_faces.pop(product_id)
                if free_bulk:
                    return free_bulk.pop(0)
                return run.rng.choice(run.bulk_locations)

        def receive_po(plan):
            po_id, lines, roll = plan
            api = run.api
            with run._state_lock:
                run.po_line_products.update({line["id"]: line["product_id"] for line in lines})
            api.post("/api/inbound-orders", {"id": po_id, "owner_id": run.owner_id, "type": "PURCHASE_ORDER",
                                             "supplier": "Stress Supplier", "lines": lines})
            received = 0
            for line in lines:
                expected = line["expected_quantity"]
                # Most lines arrive in full on one or two pallets; some arrive short.
                total = expected if roll > 0.15 else max(1, expected - run.rng.randint(1, max(1, expected // 3)))
                split_at = run.rng.randint(1, total - 1) if total > 1 and run.rng.random() < 0.4 else total
                for quantity in [q for q in (split_at, total - split_at) if q > 0]:
                    pallet = run.next_id("LP")
                    api.post("/api/receipts", {
                        "product_id": line["product_id"], "owner_id": run.owner_id, "quantity": quantity,
                        "location": run.receive_location, "container": pallet,
                        "inbound_order_line_id": line["id"], "receipt_type": "PO",
                    }, headers={"Idempotency-Key": f"{pallet}-receipt"})
                    with run._state_lock:
                        run.received[line["product_id"]] += quantity
                    received += quantity
                    location_id = next_location(line["product_id"])
                    putaway(run, pallet, location_id)
                    with run._state_lock:
                        run.pallets[pallet] = (line["product_id"], location_id)
            api.patch(f"/api/inbound-orders/{po_id}", {"status": "CLOSED"})
            with run._state_lock:
                run.purchase_orders.append(po_id)
            return received

        results = parallel(run, "inbound.receive", plans, receive_po)
        info.update(purchase_orders=len(run.purchase_orders), units_received=sum(results))


def putaway(run: Run, pallet: str, location_id: str):
    with run.model.locations(location_id):
        run.api.post("/api/containers/movements", {"container_ids": [pallet], "to_location_id": location_id})


# --------------------------------------------------------------------------- #
# 3. Chaos: losses, found stock and wrong adjustments
# --------------------------------------------------------------------------- #

def chaos_event(run: Run, locations: list) -> str | None:
    args, rng = run.args, run.rng
    location_id = rng.choice(locations)
    with run.model.locations(location_id):
        rows = [r for r in stock_at(run, location_id) if r.get("owner_id") == run.owner_id and int(r["quantity"]) > 0]
        if not rows:
            return None
        row = rng.choice(rows)
        key = row_key(row)
        physical = int(row["quantity"]) + run.model.discrepancy(key)
        roll = rng.random()
        if roll < args.loss_rate:
            if physical <= 0:
                return None
            quantity = rng.randint(1, max(1, min(physical, 3)))
            run.model.lose(key, quantity)  # walked out of the door: the system can't know
            return "lost"
        roll -= args.loss_rate
        if roll < args.found_rate:
            run.model.find(key, rng.randint(1, 2))  # e.g. a mis-slot from elsewhere
            return "found"
        roll -= args.found_rate
        if roll < args.bad_adjustment_rate:
            free = int(row["quantity"]) - int(row.get("allocated_quantity") or 0)
            change = rng.choice([-1, 1]) * rng.randint(1, 2)
            if change < 0 and free < -change:
                change = abs(change)
            body = {
                "product_id": key[1], "location_id": location_id, "owner_id": run.owner_id,
                "quantity_change": change, "reason_code": args.adjust_reason, "reconciliation_mode": "SUSPEND",
                "selection_mode": "STRICT", "inventory_id": row["id"],
                **({"container_id": key[2]} if key[2] else {}),
            }
            try:
                run.api.post("/api/inventory/adjust", body)
            except ApiError as error:
                # The engine refusing a bad adjustment is a valid outcome, not a failure.
                if error.status in (400, 409, 422):
                    run.model.events["bad_adjustment_rejected"] += 1
                    return "rejected"
                raise
            run.model.bad_adjustment(key, change)
            return "bad_adjustment"
    return None


def chaos(run: Run, name: str, locations: list, events: int):
    with stage(run, name) as info:
        outcomes = parallel(run, name, range(events), lambda _: chaos_event(run, locations))
        info.update(Counter(o for o in outcomes if o))


# --------------------------------------------------------------------------- #
# 4. Cycle counts
# --------------------------------------------------------------------------- #

def count_location(run: Run, location_id: str, *, task_header_id=None, mode="COUNT") -> dict:
    """Count a location and submit what is physically there."""
    with run.model.locations(location_id):
        if mode == "COUNT":
            revision = run.api.get("/api/counts/location/revision", location_id=location_id)["data"]["stock_revision"]
        quantities = defaultdict(int)
        for row in stock_at(run, location_id):
            key = (row.get("product_id"), row.get("owner_id"), row.get("container_id") or None,
                   row.get("condition_code") or "GOOD")
            quantities[key] += int(row["quantity"])
        lines = []
        seen = set()
        for (product_id, owner_id, container_id, condition), quantity in quantities.items():
            physical = quantity
            stock_key = (location_id, product_id, container_id)
            if owner_id == run.owner_id and stock_key not in seen:
                physical += run.model.discrepancy(stock_key)
                seen.add(stock_key)
            lines.append({"product_id": product_id, "owner_id": owner_id, "counted_quantity": max(physical, 0),
                          "condition_code": condition, **({"container_id": container_id} if container_id else {})})
        # Stock that turned up where the system has none of it.
        for key, delta in list(run.model.delta.items()):
            if key[0] == location_id and key not in seen and delta > 0:
                lines.append({"product_id": key[1], "owner_id": run.owner_id, "counted_quantity": delta,
                              **({"container_id": key[2]} if key[2] else {})})
        body = {"location_id": location_id, "lines": lines, "count_mode": mode}
        if mode == "COUNT":
            body.update(reason_code=run.args.count_reason, stock_revision=revision, confirm_empty=not lines)
        if task_header_id:
            body["task_header_id"] = task_header_id
        result = run.api.post("/api/counts/location/submit", body)["data"]
        if mode == "COUNT":
            run.model.counted(location_id)
        return result


def count_summary(results: list) -> dict:
    summary = Counter()
    for result in results:
        part = result.get("summary") or {}
        summary["locations"] += 1
        summary["variance_lines"] += int(part.get("variance_lines") or 0)
        summary["posted_lines"] += int(part.get("posted_lines") or 0)
        summary["net_variance"] += sum(int(r.get("variance_quantity") or 0) for r in result.get("results") or [])
    return dict(summary)


def cycle_counts(run: Run, name: str, share: float):
    with stage(run, name) as info:
        locations = run.rng.sample(run.storage_locations, k=max(1, int(len(run.storage_locations) * share)))
        info.update(count_summary(parallel(run, name, locations, lambda loc: count_location(run, loc))))


def open_count_tasks(run: Run) -> list:
    """Count tasks the engine raised (e.g. after short picks) at the run's locations."""
    tasks = []
    for header in run.api.paged("/api/tasks", **{"filter[task_type]": "COUNT", "filter[status]": OPEN_TASK_STATUSES,
                                                  "filter[reference_like]": run.prefix, "include": "details"}):
        tasks.append(header)
    if not tasks:
        # Not every count task carries the location in its reference; look them up per location.
        for location_id in run.storage_locations:
            for header in run.api.paged("/api/tasks", **{"filter[task_type]": "COUNT",
                                                          "filter[status]": OPEN_TASK_STATUSES,
                                                          "filter[start_from_location_id]": location_id}):
                tasks.append(header)
    unique = {int(t["id"]): t for t in tasks}
    return list(unique.values())


def count_task_location(header: dict) -> str | None:
    for detail in header.get("details") or []:
        for key in ("from_location_id", "effective_from_location_id", "to_location_id"):
            if detail.get(key):
                return detail[key]
    return header.get("reference")


def complete_count_tasks(run: Run) -> dict:
    stats = Counter()
    for header in open_count_tasks(run):
        location_id = count_task_location(header)
        if not location_id or not str(location_id).startswith(run.prefix):
            continue
        try:
            status, owner = str(header.get("status")).upper(), header.get("user_id")
            if status == "IN_PROGRESS" and owner not in (None, run.api.user_id):
                continue  # another counter has it
            if status != "IN_PROGRESS":
                run.api.post("/api/tasks/claim", {"task_ids": [int(header["id"])], "set_status": "IN_PROGRESS"})
            mode = "COUNT" if is_committing(header) else "COUNT_CHECK"
            count_location(run, location_id, task_header_id=int(header["id"]), mode=mode)
            stats["count_tasks_completed"] += 1
        except ApiError as error:
            run.fail("count_tasks", error, task_id=header["id"], location_id=location_id)
            stats["count_tasks_failed"] += 1
    return dict(stats)


def is_committing(header: dict) -> bool:
    subtype = str(header.get("task_subtype") or "").upper()
    return "CHECK" not in subtype


# --------------------------------------------------------------------------- #
# 5. Outbound
# --------------------------------------------------------------------------- #

def create_orders(run: Run):
    args, rng = run.args, run.rng
    with stage(run, "outbound.orders") as info:
        budget = Counter({p: int(q * args.demand_ratio) for p, q in run.received.items()})
        plans = []
        for n in range(1, args.orders + 1):
            available = [p for p, q in budget.items() if q > 0]
            if len(available) < 2:
                break
            products = rng.sample(available, k=min(len(available), rng.randint(2, args.order_lines)))
            lines = []
            for i, product_id in enumerate(products, 1):
                quantity = min(budget[product_id], rng.randint(1, args.order_quantity))
                budget[product_id] -= quantity
                lines.append({"id": f"{run.prefix}-SO{n:05d}-L{i}", "product_id": product_id,
                              "owner_id": run.owner_id, "ordered_quantity": quantity})
            if len(lines) >= 2:
                plans.append({"id": f"{run.prefix}-SO{n:05d}", "client_id": run.client_id,
                              "customer": "Stress Customer", "shipping_address": "1 Test Street",
                              "order_type": "ECOM", "lines": lines})

        def create(order):
            run.api.post("/api/orders", order, headers={"Idempotency-Key": f"{order['id']}-create"})
            with run._state_lock:
                run.order_ids.append(order["id"])
                for line in order["lines"]:
                    run.ordered[line["product_id"]] += line["ordered_quantity"]

        parallel(run, "outbound.orders", plans, create)
        run.order_ids.sort()
        info.update(orders=len(run.order_ids), units=sum(run.ordered.values()))


def create_waves(run: Run):
    with stage(run, "outbound.waves") as info:
        batches = split(run.order_ids, run.args.orders_per_wave)
        handset_count = (min(len(batches), max(1, round(len(batches) * run.args.handset_wave_share)))
                         if run.handset_operators else 0)
        handset_indexes = set(range(len(batches) - handset_count + 1, len(batches) + 1))

        def create(batch):
            index, order_ids = batch
            # Trolleys take the highest-priority released picks in the warehouse, so handset waves outrank all else.
            priority = 999 if index in handset_indexes else 50
            policy = "handset" if index in handset_indexes else run.args.short_policy_list[
                (index - 1) % len(run.args.short_policy_list)]
            body = run.api.post("/api/waves", {"name": f"{run.prefix}-W{index:03d}",
                                                "wave_profile_id": run.args.wave_profile, "priority": priority})
            wave_id = int(body["wave_id"])
            run.api.post(f"/api/waves/{wave_id}/orders", {"order_ids": order_ids})
            run.api.post(f"/api/waves/{wave_id}/allocate", {"retry_failed": False})
            with run._state_lock:
                run.wave_policy[wave_id] = policy
                if index in handset_indexes:
                    run.handset_wave_ids.append(wave_id)
            return wave_id

        run.wave_ids = sorted(parallel(run, "outbound.waves", enumerate(batches, 1), create))
        info.update(waves=len(run.wave_ids), handset_waves=len(run.handset_wave_ids),
                    policies=dict(Counter(run.wave_policy.values())))


def allocate(run: Run, retry_failed: bool) -> dict:
    """Process the run's allocation queue until nothing more can be done."""
    totals = Counter()
    for batch in split(run.order_ids, 500):
        for _ in range(50):
            try:
                report = run.api.post("/api/allocations/executions", {
                    "order_ids": batch, "batch_size": 100, "max_batches": 10, "retry_failed": retry_failed,
                }, ok=(200, 201, 202))
            except ApiError as error:
                if error.status == 500 and isinstance(error.body, dict):
                    report = error.body  # engine errors come back with the report
                    run.fail("allocation", error)
                else:
                    raise
            summary = report.get("summary_report") or {}
            for key in ("succeeded_count", "failed_count", "errors_encountered"):
                totals[key] += int(summary.get(f"total_{key}") or 0)
            retry_failed = False
            if not summary.get("has_more"):
                break
    return dict(totals)


def replenish(run: Run) -> dict:
    body = run.api.post("/api/replenishments/generate-dynamic", {
        "area_id": run.args.pick_area, "max_skus_per_location": 1, "destination_strategy": "TOP_UP_FIRST",
        "only_consider_orders_in_waves": True, "batch_size": 500,
        "max_units_per_location": run.args.replen_face_cap,
    }, ok=(200, 500))
    report = body.get("report") or {}
    if int(report.get("errors") or 0):
        run.fail("replenishment.generate", json.dumps(report.get("messages") or report)[:1000])
    return {"tasks_created": int(report.get("tasks_created") or 0)}


def run_tasks(run: Run, task_type: str, **filters) -> list:
    rows = run.api.paged("/api/tasks", **{"filter[task_type]": task_type, "filter[status]": OPEN_TASK_STATUSES,
                                          "include": "details", **filters})
    out = []
    for header in rows:
        details = header.get("details") or []
        if any(str(d.get("product_id") or "").startswith(run.prefix) for d in details):
            out.append(header)
    return out


def available_physically(run: Run, location_id: str, product_id: str, container_id: str | None,
                         inventory_id: int | None) -> int | None:
    """Units really on the shelf for a line, or None when nothing is known to be missing."""
    key = (location_id, product_id, container_id or None)
    delta = run.model.discrepancy(key)
    if delta >= 0:
        return None
    system = sum(int(r["quantity"]) for r in stock_at(run, location_id)
                 if r.get("product_id") == product_id and (r.get("container_id") or None) == (container_id or None))
    return max(system + delta, 0)


def task_details(run: Run, header: dict, *, fresh: bool = False) -> list:
    details = None if fresh else header.get("details")
    if details is None:
        details = list(run.api.paged("/api/task-details", **{"filter[task_header_id]": header["id"]}))
    return sorted(details, key=lambda d: (d.get("sequence") or 0, d["id"]))


def work_task(run: Run, header: dict, *, to_location: str | None, to_container: str | None, kind: str,
              policy: str = "requeue", equipment: str | None = None) -> Counter:
    """Claim a task and complete its details as an operator who only picks what is really there.

    Details are re-read after each pass: an inline short reallocation appends replacement picks
    to the same task, and the operator carries on with those.
    """
    from tests.performance.engine_stress_shorts import ShortEvent, free_elsewhere, now_iso

    stats = Counter()
    api, rng, args = run.api, run.rng, run.args
    resuming = str(header.get("status")).upper() == "IN_PROGRESS" and header.get("user_id") == api.user_id
    try:
        if not resuming:
            api.post("/api/tasks/claim", {"task_ids": [int(header["id"])], "set_status": "IN_PROGRESS",
                                          **({"container_id": to_container} if to_container else {}),
                                          **({"equipment_id": equipment} if equipment else {})})
    except ApiError as error:
        if error.status in (403, 409):  # someone (the scheduler, another operator) has it, or it changed
            stats["claim_conflicts"] += 1
            return stats
        raise
    attempted = set()
    for _ in range(25):
        details = [d for d in task_details(run, header, fresh=True)
                   if d["id"] not in attempted and str(d.get("status") or "").upper() not in FINISHED_STEPS
                   and int(float(d.get("planned_quantity") or 0)) > int(float(d.get("actual_quantity") or 0))]
        if not details:
            break
        for detail in details:
            attempted.add(detail["id"])
            stats.update(work_detail(run, header, detail, to_location=to_location, to_container=to_container,
                                     kind=kind, policy=policy, ShortEvent=ShortEvent, free_elsewhere=free_elsewhere,
                                     now_iso=now_iso))
    stats[f"{kind}_tasks"] += 1
    return stats


FINISHED_STEPS = {"COMPLETE", "SHORT", "CANCELLED"}


def work_detail(run: Run, header: dict, detail: dict, *, to_location, to_container, kind, policy,
                ShortEvent, free_elsewhere, now_iso) -> Counter:
    stats = Counter()
    api, rng, args = run.api, run.rng, run.args
    remaining = int(float(detail.get("planned_quantity") or 0)) - int(float(detail.get("actual_quantity") or 0))
    source = detail.get("effective_from_location_id") or detail.get("from_location_id")
    container = detail.get("effective_from_container_id") or detail.get("from_container_id")
    destination = to_location or detail.get("to_location_id")
    with run.model.locations(source, destination if kind == "replenishment" else None):
        physical = available_physically(run, source, detail["product_id"], container, detail.get("source_inventory_id"))
        quantity = remaining if physical is None else min(remaining, physical)
        false_short = kind == "pick" and quantity > 0 and rng.random() < args.false_short_rate
        if false_short:
            quantity = rng.randint(0, quantity - 1)  # can't see it, or it looks damaged: it is really there
        body = {"user_id": api.user_id, "actual_qty": str(quantity), "to_location_id": destination,
                "expected_actual_quantity": str(int(float(detail.get("actual_quantity") or 0)))}
        if to_container:
            body["to_container_id"] = to_container
        event = None
        if quantity < remaining:
            body.update(reason_code="SHORT_PICK", generate_cycle_count_on_shortage=True)
            event = ShortEvent(kind=kind, policy=policy if kind == "pick" else "replenishment",
                               detail_id=int(detail["id"]), header_id=int(header["id"]),
                               orderline_id=detail.get("orderline_id"), location_id=source,
                               product_id=detail["product_id"], container_id=container, planned=remaining,
                               picked=quantity, false_short=false_short, at=now_iso())
            if kind == "pick" and policy == "accept":
                body["accept_short_as_fulfilment"] = True
            elif kind == "pick" and policy == "reallocate":
                body["reallocate_short"] = True
                if rng.random() < args.area_gate_share:
                    body["reallocate_short_area_id"] = event.area_gate = args.pick_area
                event.free_elsewhere = free_elsewhere(run, detail["product_id"], source)
        try:
            response = api.post(f"/api/task-details/{detail['id']}/complete", body) or {}
        except ApiError as error:
            if error.status == 409 and "cancelled" in str(error).lower():
                stats["cancelled_steps"] += 1
                return stats
            raise
        stats[f"{kind}_units"] += quantity
        if event is not None:
            data = response.get("data") or {}
            event.reallocated = bool(data.get("short_reallocated"))
            event.replacement_detail_ids = list(data.get("short_reallocation_task_detail_ids") or [])
            event.replacement_locations = list(data.get("short_reallocation_source_locations") or [])
            event.message = data.get("short_reallocation_message")
            event.skipped_in_use = int(data.get("short_reallocation_skipped_in_use") or 0)
            event.held = int(data.get("short_held_quantity") or 0)
            event.count_task_id = data.get("short_pick_count_task_id")
            event.fulfilment_adjustment = data.get("fulfilment_adjustment")
            run.shorts.add(event)
            stats[f"{kind}_short_units"] += event.short
            stats[f"{kind}_reallocated"] += event.reallocated
            if kind == "pick":
                with run._state_lock:
                    run.shorted[detail["product_id"]] += event.short
    return stats


def complete_replenishments(run: Run) -> dict:
    headers = run_tasks(run, "REPLENISHMENT")
    stats = Counter()
    for result in parallel(run, "replenishment.work", headers,
                           lambda h: work_task(run, h, to_location=None, to_container=None, kind="replenishment")):
        stats.update(result)
    return dict(stats)


def wave_state(run: Run, wave_id: int) -> dict:
    return run.api.get(f"/api/waves/{wave_id}")["wave"]


def defer_unallocated(run: Run, wave_id: int) -> bool:
    """Stop waiting for stock that is not coming so the rest of the wave can go."""
    try:
        preview = run.api.patch(f"/api/waves/{wave_id}/status", {"status": "DEFER_REMAINDER", "preview": True})
    except ApiError as error:
        if error.status in (409, 422):
            return False
        raise
    data = preview.get("data") or preview
    changes = [c for c in data.get("changes") or [] if int(c.get("quantity") or 0) > 0]
    if not changes:
        return False
    ids = [int(c["assignment_id"]) for c in changes]
    versions = {str(c["assignment_id"]): c["version"] for c in changes}
    try:
        run.api.patch(f"/api/waves/{wave_id}/status", {"status": "DEFER_REMAINDER", "assignment_ids": ids,
                                                       "expected_versions": versions, "reason": "stress test shortage"})
    except ApiError as error:
        if error.status == 409:
            return False  # a picker is still on it, or it changed: try again next round
        if error.status != 500:
            raise
        run.fail("outbound.defer", error, wave_id=wave_id)  # an engine fault: record it and keep the run going
        return False
    with run._state_lock:
        run.deferred_units += sum(int(c["quantity"]) for c in changes)
    return True


def cluster_and_release(run: Run, wave_id: int) -> dict:
    """Request clustering, cluster into totes and release (or cluster supplemental work once released)."""
    stats = Counter()
    state = wave_state(run, wave_id)
    if str(state.get("status")).upper() in {"CANCELLED", "SHIPPED", "COMPLETE", "CLOSED"}:
        return dict(stats)
    if not state.get("clustering_requested_at"):
        try:
            run.api.patch(f"/api/waves/{wave_id}/status", {"status": "CLUSTERING"})
        except ApiError as error:
            if error.status not in (409, 422):
                raise
            stats["clustering_request_refused"] += 1
            return dict(stats)
    try:
        result = run.api.post(f"/api/waves/{wave_id}/cluster", {"allowed_containers": run.args.tote_type})
        report = result.get("data") or {}
        stats["pick_tasks_created"] += int(report.get("task_headers_created") or 0)
        stats["pick_steps_created"] += int(report.get("task_details_created") or 0)
        if report.get("errors"):
            run.fail("clustering", json.dumps(report["errors"])[:1000], wave_id=wave_id)
    except ApiError as error:
        # The scheduler's clustering job may have got there first.
        if error.status not in (409, 422):
            raise
        stats["cluster_refused"] += 1
    state = wave_state(run, wave_id)
    if not state.get("released_at") and str(state.get("status")).upper() not in {"CANCELLED", "SHIPPED", "COMPLETE"}:
        try:
            run.api.post(f"/api/waves/{wave_id}/release", {})
            stats["released"] += 1
        except ApiError as error:
            if error.status not in (409, 422):
                raise
            stats["release_refused"] += 1
    return dict(stats)


def pick(run: Run) -> dict:
    """API pickers take the ordinary waves while handset operators work the handset waves.

    Allocated pick faces are made physically short first, so the short-pick paths really run.
    """
    from tests.performance.engine_stress_shorts import sabotage_pick_faces, top_up_spare_faces

    stats = Counter()
    top_up = top_up_spare_faces(run) if run.args.topup_share > 0 else {}
    sabotage = sabotage_pick_faces(run) if run.args.sabotage_share > 0 else {}
    handset_result = {}
    handset_thread = None
    if run.handset_operators and run.handset_wave_ids:
        from tests.performance.engine_stress_handset import handset_pick

        def handsets():
            handset_result.update(handset_pick(run, run.handset_operators))
        handset_thread = threading.Thread(target=handsets, daemon=True)
        handset_thread.start()
    headers = []
    for wave_id in run.wave_ids:
        if wave_id not in run.handset_wave_ids:
            headers.extend(run_tasks(run, "PICK", **{"filter[wave_id]": wave_id}))
    stats["sabotage"] = 0

    def work(header):
        tote = header.get("container_id") or run.next_id("TOTE")
        # Each tote goes to one pack station, as a picker would drop it at the nearest bench.
        station = run.pack_in_locations[hash(tote) % len(run.pack_in_locations)]
        return work_task(run, header, to_location=station, to_container=tote, kind="pick",
                         policy=run.wave_policy.get(header.get("wave_id"), "requeue"), equipment=run.carts[station])

    for result in parallel(run, "pick", headers, work):
        stats.update(result)
    out = {k: v for k, v in stats.items() if k != "sabotage"}
    out["sabotage"] = {**sabotage, **{f"top_up_{k}": v for k, v in top_up.items()}}
    if handset_thread is not None:
        handset_thread.join()
        out["handset"] = handset_result
    return out


def pack_and_ship(run: Run) -> dict:
    """Pack each picked tote into a carton and ship it."""
    stats = Counter()
    totes = defaultdict(list)
    for wave_id in run.wave_ids:
        body = run.api.get(f"/api/waves/{wave_id}/allocations", **{"filter[allocation_status]": "COMMITTED"})
        for row in (body.get("data") or {}).get("allocations") or []:
            if row.get("from_container_id") and (row.get("from_location_id") in run.pack_in_locations
                                                 or row.get("from_location_id") in run.staging_locations):
                totes[(row["from_container_id"], row["order_id"], row["from_location_id"])].append(row)

    def ship(item):
        (tote, order_id, station), rows = item
        api = run.api
        carton = run.next_id("CTN")
        # Handset totes arrive at the install's staging location; pack them at any bench.
        bench = (run.pack_in_locations.index(station) if station in run.pack_in_locations
                 else hash(tote) % len(run.pack_out_locations))
        api.post(f"/api/containers/{carton}/packing-completion", {
            "type_id": run.args.carton_type, "source_container_id": tote, "destination_id": run.pack_out_locations[bench],
            "moves": [{"allocation_id": int(r["allocation_id"]), "quantity": int(r["allocation_quantity"])} for r in rows],
        })
        api.post("/api/containers/movements", {"container_ids": [carton], "to_location_id": run.ship_location,
                                               "allocation_policy": "allow_all_stock_moves"})
        shipment = api.post("/api/outbound-shipments", {"reference": f"{carton}-SHIP", "type": "ORDER",
                                                        "notes": f"stress order {order_id}"})["data"]
        api.post(f"/api/outbound-shipments/{shipment['id']}/lines", {"container_ids": [carton], "strict": True})
        api.post(f"/api/outbound-shipments/{shipment['id']}/ship", {"tracking_reference": f"TRK-{carton}"})
        with run._state_lock:
            run.shipped_cartons.append(carton)
        return sum(int(r["allocation_quantity"]) for r in rows)

    shipped = parallel(run, "pack_and_ship", totes.items(), ship)
    stats.update(cartons=len(shipped), units=sum(shipped))
    return dict(stats)


class Background:
    """Chaos and cycle counting that keep going while the outbound work runs."""

    def __init__(self, run: Run):
        self.run = run
        self.stop = threading.Event()
        self.stats = Counter()
        self.threads = [threading.Thread(target=self._chaos, daemon=True),
                        threading.Thread(target=self._counts, daemon=True)]

    def __enter__(self):
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        for thread in self.threads:
            thread.join(timeout=300)

    def _chaos(self):
        while not self.stop.wait(self.run.rng.uniform(0.2, 1.0)):
            try:
                outcome = chaos_event(self.run, self.run.storage_locations)
                if outcome:
                    self.stats[f"chaos_{outcome}"] += 1
            except Exception as error:  # noqa: BLE001
                self.run.fail("background.chaos", error)

    def _counts(self):
        while not self.stop.wait(self.run.rng.uniform(0.5, 2.0)):
            try:
                self.stats.update(complete_count_tasks(self.run))
                location = self.run.rng.choice(self.run.storage_locations)
                count_location(self.run, location)
                self.stats["background_counts"] += 1
            except Exception as error:  # noqa: BLE001
                self.run.fail("background.counts", error)


def outbound(run: Run):
    create_orders(run)
    create_waves(run)
    with stage(run, "outbound.fulfilment") as info, Background(run) as background:
        rounds = []
        for round_number in range(1, run.args.max_outbound_rounds + 1):
            summary = {"round": round_number}
            summary["allocation"] = allocate(run, retry_failed=round_number > 1)
            summary["replenishment"] = replenish(run)
            summary["replenishment_work"] = complete_replenishments(run)
            summary["allocation_after_replenishment"] = allocate(run, retry_failed=True)
            progressed = (summary["allocation"].get("succeeded_count") or summary["replenishment"]["tasks_created"]
                          or summary["allocation_after_replenishment"].get("succeeded_count"))
            if round_number > 1 and not progressed:
                # Nothing more will arrive: defer what could not be reserved so the rest can ship.
                summary["deferred_waves"] = sum(defer_unallocated(run, w) for w in run.wave_ids)
            clustering = Counter()
            for wave_id in run.wave_ids:
                clustering.update(cluster_and_release(run, wave_id))
            summary["clustering"] = dict(clustering)
            summary["picking"] = pick(run)
            summary["shipping"] = pack_and_ship(run)
            rounds.append(summary)
            run.log(f"outbound round {round_number}: {json.dumps(summary)}")
            if not outstanding_demand(run):
                break
        info["rounds"] = rounds
        info["background"] = dict(background.stats)


def outstanding_demand(run: Run) -> int:
    remaining = 0
    for order_id in run.order_ids:
        order = run.api.get(f"/api/orders/{order_id}")["data"]
        if str(order.get("status")).upper() in {"SHIPPED", "CANCELLED", "COMPLETE"}:
            continue
        for line in order.get("lines") or order.get("orderlines") or []:
            if not line.get("is_shipped"):
                remaining += int(line.get("fulfilment_quantity") or 0)
    return remaining


# --------------------------------------------------------------------------- #
# 6. Close out and reconcile
# --------------------------------------------------------------------------- #

def finish_waves(run: Run) -> dict:
    """Finish waves whose remaining demand cannot be met, so no work is left hanging."""
    stats = Counter()
    for wave_id in run.wave_ids:
        state = wave_state(run, wave_id)
        if str(state.get("status")).upper() in {"SHIPPED", "COMPLETE", "CANCELLED", "CLOSED", "FINISHED"}:
            continue
        try:
            preview = run.api.patch(f"/api/waves/{wave_id}/status", {"status": "FINISH", "preview": True})
            data = preview.get("data") or preview
            with run._state_lock:
                run.finished_units += sum(int(c.get("quantity") or 0) for c in data.get("changes") or [])
            run.api.patch(f"/api/waves/{wave_id}/status", {
                "status": "FINISH", "expected_versions": data.get("expected_versions") or {},
                "reason": "stress test close out"})
            stats["finished"] += 1
        except ApiError as error:
            run.fail("close_out.finish_wave", error, wave_id=wave_id)
    return dict(stats)


def close_out(run: Run):
    with stage(run, "close_out") as info:
        info["count_tasks"] = complete_count_tasks(run)
        info["finish_waves"] = finish_waves(run)
        stocked = {row_key(r)[0] for r in run_stock(run)}
        storage = sorted((stocked | set(run.storage_locations) | run.model.locations_with_discrepancy())
                         - {SUSPENSE_LOCATION, *run.transit_locations})
        info["final_count"] = count_summary(parallel(run, "close_out.count", storage, lambda l: count_location(run, l)))
        info["count_tasks_after"] = complete_count_tasks(run)
        info["check_count"] = count_summary(parallel(run, "close_out.check", storage,
                                                     lambda l: count_location(run, l, mode="COUNT_CHECK")))


def write_off_suspense(run: Run) -> Counter:
    written = Counter()
    for row in run.api.paged("/api/inventory", **{"filter[location_id]": SUSPENSE_LOCATION,
                                                   "filter[owner_id]": run.owner_id}):
        quantity = int(row["quantity"])
        if quantity == 0:
            continue
        run.api.post("/api/inventory/adjust", {
            "product_id": row["product_id"], "location_id": SUSPENSE_LOCATION, "owner_id": run.owner_id,
            # Positive suspense is missing stock to write off; negative is found stock to bring on.
            "quantity_change": -quantity,
            "reason_code": run.args.write_off_reason if quantity > 0 else run.args.found_reason,
            "reconciliation_mode": "DIRECT", "selection_mode": "STRICT", "inventory_id": row["id"],
        })
        written[row["product_id"]] += quantity
    return written


def shipped_lines(run: Run) -> list:
    lines = []
    for shipment in run.api.paged("/api/outbound-shipments", **{"filter[owner_id]": run.owner_id, "include": "lines"}):
        lines.extend(line for line in shipment.get("lines") or [] if str(line.get("status")).upper() == "SHIPPED")
    return lines


def shipped_by_product(lines: list) -> Counter:
    shipped = Counter()
    for line in lines:
        shipped[line["product_id_snapshot"]] += int(line["quantity"])
    return shipped


def received_by_product(run: Run) -> Counter:
    received = Counter()
    for row in run.api.paged("/api/receipts", **{"filter[owner_id]": run.owner_id}):
        # Receipts don't expose product_id; resolve it from the purchase order line.
        product_id = row.get("product_id") or run.po_line_products.get(row.get("purchase_order_line_id"))
        received[product_id] += int(row["quantity"])
    return received


def stock_by_product(rows: list) -> tuple[Counter, Counter, Counter]:
    on_hand, suspense, staging = Counter(), Counter(), Counter()
    for row in rows:
        location = row_key(row)[0]
        quantity = int(row["quantity"])
        if location == SUSPENSE_LOCATION:
            suspense[row["product_id"]] += quantity
        else:
            on_hand[row["product_id"]] += quantity
    return on_hand, suspense, staging


def reconcile(run: Run) -> dict:
    with stage(run, "reconcile") as info:
        checks = []

        def check(name, ok, **detail):
            checks.append({"check": name, "ok": bool(ok), **detail})

        received = received_by_product(run)
        check("receipts match what was received", received == run.received,
              api=dict(received), expected=dict(run.received))
        lines_shipped = shipped_lines(run)
        shipped = shipped_by_product(lines_shipped)
        shipped_by_line = Counter()
        for line in lines_shipped:
            shipped_by_line[line["orderline_id"]] += int(line["quantity"])
        shipment_units = sum(int(r.get("quantity") or 0) for r in run_stock(run)
                             if row_key(r)[0] == run.ship_location)
        rows = run_stock(run)
        on_hand, suspense, _ = stock_by_product(rows)
        staging = {row_key(r)[0]: int(r["quantity"]) for r in rows
                   if row_key(r)[0] in run.transit_locations and int(r["quantity"])}
        check("no stock left in receiving, trolleys, staging, pack or ship", not staging, staging=staging,
              ship_units=shipment_units)

        lost = Counter({p: -q for p, q in run.model.physical_change.items()})
        per_product = []
        for product_id in run.products:
            expected_on_hand = received[product_id] - shipped[product_id] - lost[product_id]
            entry = {
                "product_id": product_id, "received": received[product_id], "ordered": run.ordered[product_id],
                "shipped": shipped[product_id], "short_picked": run.shorted[product_id],
                "lost_net": lost[product_id], "bad_adjustments_net": run.model.bad_adjustments[product_id],
                "on_hand": on_hand[product_id], "suspense": suspense[product_id],
                "conserved": received[product_id] - shipped[product_id] == on_hand[product_id] + suspense[product_id],
                "matches_physical": on_hand[product_id] == expected_on_hand,
                "suspense_matches_losses": suspense[product_id] == lost[product_id],
            }
            per_product.append(entry)
        check("received - shipped == on hand + suspense (every product)",
              all(e["conserved"] for e in per_product),
              failing=[e for e in per_product if not e["conserved"]])
        check("on hand matches the physical model (every product)",
              all(e["matches_physical"] for e in per_product),
              failing=[e for e in per_product if not e["matches_physical"]])
        check("suspense holds exactly the injected losses; wrong adjustments net to zero",
              all(e["suspense_matches_losses"] for e in per_product),
              failing=[e for e in per_product if not e["suspense_matches_losses"]])
        check("no unresolved discrepancies in the physical model", not run.model.outstanding(),
              outstanding=run.model.outstanding())
        check_count = run.stages.get("close_out", {}).get("check_count", {})
        check("verification count found no variance", int(check_count.get("variance_lines") or 0) == 0,
              check_count=check_count)

        # Orders: shipped or explicitly accounted for.
        order_problems, statuses = [], Counter()
        for order_id in run.order_ids:
            order = run.api.get(f"/api/orders/{order_id}")["data"]
            statuses[str(order.get("status"))] += 1
            for line in order.get("lines") or order.get("orderlines") or []:
                shipped_qty = shipped_by_line[line["id"]]
                if shipped_qty > int(line.get("ordered_quantity") or 0):
                    order_problems.append({"order": order_id, "line": line["id"], "problem": "over-shipped",
                                           "shipped": shipped_qty, "ordered": line.get("ordered_quantity")})
                if line.get("is_shipped") and shipped_qty == 0:
                    order_problems.append({"order": order_id, "line": line["id"], "problem": "marked shipped, none sent"})
        check("no order line over-shipped or falsely marked shipped", not order_problems, problems=order_problems[:20])
        unshipped = sum(run.ordered.values()) - sum(shipped.values())
        explained = run.deferred_units + run.finished_units + sum(run.shorted.values())
        check("every unshipped unit was deferred, finished or short-picked", unshipped <= explained,
              unshipped=unshipped, deferred=run.deferred_units, finished=run.finished_units,
              short_picked=sum(run.shorted.values()), order_statuses=dict(statuses))

        open_work = {kind: len(run_tasks(run, kind)) for kind in ("PICK", "REPLENISHMENT", "COUNT")}
        check("no open pick, replenishment or count work", not any(open_work.values()), open=open_work)
        active = []
        for batch in split(run.order_ids, 50):
            for order_id in batch:
                body = run.api.get("/api/allocations", **{"filter[order_id]": order_id, "filter[status]": "ALLOCATED",
                                                           "limit": 500})
                active.extend(body.get("data") or [])
        check("no allocations left reserved", not active, count=len(active))

        if run.handset_operators:
            from tests.performance.engine_stress_handset import trace_checks
            checks.extend(trace_checks(run, run.handset_operators))
        from tests.performance.engine_stress_shorts import short_checks
        short_results, short_board = short_checks(run)
        checks.extend(short_results)

        if not run.args.no_write_off:
            written = write_off_suspense(run)
            after_on_hand, after_suspense, _ = stock_by_product(run_stock(run))
            check("suspense written off to zero", not +after_suspense, suspense=dict(+after_suspense))
            check("after write-off: on hand == received - shipped - written off",
                  all(after_on_hand[p] == received[p] - shipped[p] - written[p] for p in run.products),
                  written_off=dict(written))

        info["checks_passed"] = sum(c["ok"] for c in checks)
        info["checks_failed"] = sum(not c["ok"] and not c.get("warning") for c in checks)
        info["warnings"] = sum(not c["ok"] and bool(c.get("warning")) for c in checks)
        return {"checks": checks, "products": per_product, "shorts": short_board,
                "totals": {"received": sum(received.values()), "ordered": sum(run.ordered.values()),
                           "shipped": sum(shipped.values()), "lost_net": sum(lost.values()),
                           "short_picked": sum(run.shorted.values()),
                           "on_hand": sum(on_hand.values()), "suspense": sum(suspense.values())}}


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    args = parse_args(argv)
    metrics = Metrics()
    run = Run(args=args, pool=ApiPool(args, metrics), rng=random.Random(args.seed), prefix=f"EST-{args.run_id}")
    from tests.performance.engine_stress_shorts import ShortLedger
    run.shorts = ShortLedger()
    report = {"run": run.prefix, "seed": args.seed, "base_url": args.base_url, "workers": args.workers,
              "started_at": datetime.now(timezone.utc).isoformat()}
    started = time.monotonic()
    reconciliation = None
    try:
        setup(run)
        inbound(run)
        chaos(run, "chaos.after_inbound", run.bulk_locations, args.chaos_events)
        cycle_counts(run, "counts.after_inbound", args.count_share)
        chaos(run, "chaos.before_outbound", run.bulk_locations, args.chaos_events)
        outbound(run)
        close_out(run)
        reconciliation = reconcile(run)
    except Exception as error:  # noqa: BLE001 - always write the report
        import traceback
        run.fail("fatal", error, traceback=traceback.format_exc()[-3000:])
        run.log(f"fatal: {error}")
    finally:
        if run.handset_install_id:
            try:
                from tests.performance.engine_stress_handset import retire_run_install
                retire_run_install(run)
            except Exception as error:  # noqa: BLE001
                run.fail("cleanup", error)
    report.update(
        seconds=round(time.monotonic() - started, 1),
        stages=run.stages,
        chaos=dict(run.model.events),
        reconciliation=reconciliation,
        failures=run.failures[:200],
        failure_count=len(run.failures),
        endpoints=metrics.summary(),
    )
    failed_checks = [c["check"] for c in (reconciliation or {}).get("checks", [])
                     if not c["ok"] and not c.get("warning")]
    report["passed"] = reconciliation is not None and not failed_checks
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{run.prefix}.json"
    path.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps({k: report[k] for k in ("run", "seed", "seconds", "passed", "failure_count", "chaos")}, indent=2))
    for item in (reconciliation or {}).get("checks", []):
        label = "PASS" if item["ok"] else ("WARN" if item.get("warning") else "FAIL")
        print(f"  [{label}] {item['check']}")
    board = (reconciliation or {}).get("shorts") or {}
    if board:
        print("Short picks: " + json.dumps({k: board[k] for k in ("sabotage", "by_kind_and_policy", "handset",
                                                                  "declined_reasons")}, indent=2))
    print(f"Full report: {path}")
    return 0 if report["passed"] and not run.failures else 1


if __name__ == "__main__":
    sys.exit(main())
