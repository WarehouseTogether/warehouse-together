"""Run a retained-volume order cohort through allocate, pick, pack, and ship.

This is intentionally a local/disposable-environment tool.  It activates a
range of orders created by ``seed_orders.py`` and uses the application's real
engine services for every operational transition.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Iterable

from sqlalchemy import func, text


ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "Web"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from app import app  # noqa: E402
from Web.database import db  # noqa: E402
from Web.engine.allocation.allocate_orders import allocate_orders  # noqa: E402
from Web.engine.inventory.service import move_allocated, move_container  # noqa: E402
from Web.engine.lifecycle import mark_wave_released  # noqa: E402
from Web.engine.movement.cluster_wave_by_order_container import (  # noqa: E402
    cluster_wave_by_order_container,
)
from Web.engine.shipping.service import (  # noqa: E402
    add_lines_from_containers,
    create_outbound_shipment,
    ship_outbound_shipment,
)
from Web.engine.tasks.service import assign_tasks_to_user, complete_pick_step  # noqa: E402
from Web.engine.waves.commands import queue_wave
from Web.engine.waves.service import wave_release_error  # noqa: E402
from Web.models import (  # noqa: E402
    Allocations,
    Containers,
    Inventory,
    Orderlines,
    Orders,
    OutboundShipments,
    TaskDetail,
    TaskHeader,
    WaveOrderlines,
    Waves,
)


PACK_LOCATION = "PACK_IN"
PACK_OUT_LOCATION = "PACK_OUT"
SHIP_LOCATION = "SHIP01"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="VP100K")
    parser.add_argument("--start", type=int, default=1, help="First seeded order number")
    parser.add_argument("--orders", type=int, default=10)
    parser.add_argument("--operators", type=int, default=3)
    parser.add_argument("--allocation-batch-size", type=int, default=1_000)
    parser.add_argument(
        "--picks-per-second",
        type=float,
        default=100.0,
        help="Maximum pick starts per second across all operators; 0 disables pacing",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume an existing run after an interrupted operator stage",
    )
    return parser.parse_args()


def validate_args(args):
    if args.prefix != "VP100K":
        raise SystemExit("This runner only activates the reserved VP100K fixture")
    if args.start < 1 or args.orders < 1:
        raise SystemExit("--start and --orders must be positive")
    if args.start + args.orders - 1 > 100_000:
        raise SystemExit("Requested range extends beyond the 100,000-order VP100K fixture")
    if not 1 <= args.operators <= 32:
        raise SystemExit("--operators must be between 1 and 32")
    if args.allocation_batch_size < 1:
        raise SystemExit("--allocation-batch-size must be positive")
    if args.picks_per_second < 0:
        raise SystemExit("--picks-per-second cannot be negative")


def order_ids(prefix: str, start: int, count: int) -> list[str]:
    return [f"{prefix}-{number:07d}" for number in range(start, start + count)]


def split_evenly(values: list[int], workers: int) -> list[list[int]]:
    buckets = [[] for _ in range(max(1, min(workers, len(values))))]
    for index, value in enumerate(values):
        buckets[index % len(buckets)].append(value)
    return [bucket for bucket in buckets if bucket]


def percentile(values: Iterable[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * quantile))))
    return round(ordered[index], 3)


def pick_location_for_product(product_id: str, location_ids: list[str]) -> str:
    if not location_ids:
        raise ValueError("At least one pick location is required")
    digest = hashlib.blake2b(str(product_id).encode(), digest_size=8).digest()
    stable_number = int.from_bytes(digest, "big")
    return location_ids[stable_number % len(location_ids)]


class GlobalRateLimiter:
    def __init__(self, picks_per_second: float):
        self.interval = 0 if picks_per_second <= 0 else 1 / picks_per_second
        self._lock = threading.Lock()
        self._next_start = 0.0

    def wait(self) -> float:
        if self.interval <= 0:
            return 0.0
        with self._lock:
            now = time.monotonic()
            scheduled = max(now, self._next_start)
            self._next_start = scheduled + self.interval
        delay = max(0.0, scheduled - time.monotonic())
        if delay:
            time.sleep(delay)
        return delay


def timed(stage, fn):
    started = time.monotonic()
    result = fn()
    stage["seconds"] = round(time.monotonic() - started, 3)
    return result


def prepare(ids: list[str], run_tag: str) -> tuple[int, dict]:
    selected = (
        db.session.query(Orders)
        .filter(Orders.id.in_(ids))
        .order_by(Orders.id)
        .with_for_update()
        .all()
    )
    if len(selected) != len(ids):
        found = {order.id for order in selected}
        raise RuntimeError(f"Missing seeded orders: {sorted(set(ids) - found)[:5]}")

    unsafe = [
        order.id
        for order in selected
        if str(order.status or "").upper() != "CANCELLED" or order.cancelled_at is None
    ]
    if unsafe:
        raise RuntimeError(
            "The requested range is not pristine CANCELLED fixture data; choose a new --start. "
            f"First conflicts: {unsafe[:5]}"
        )
    if db.session.query(Waves.id).filter(func.lower(Waves.name) == run_tag.lower()).first():
        raise RuntimeError(f"Operational run {run_tag} already exists")

    demand_rows = (
        db.session.query(
            Orderlines.product_id,
            Orderlines.owner_id,
            func.sum(Orderlines.fulfilment_quantity).label("quantity"),
        )
        .filter(Orderlines.order_id.in_(ids))
        .group_by(Orderlines.product_id, Orderlines.owner_id)
        .all()
    )
    if not demand_rows:
        raise RuntimeError("Selected orders have no order lines")

    pick_locations = [
        str(row[0])
        for row in db.session.execute(
            text(
                """
                SELECT l.id
                  FROM wms.locations l
                  JOIN wms.location_types lt ON lt.id = l.location_type_id
                  JOIN wms.area_zones az ON az.zone_id = l.zone_id
                 WHERE lt.pick_from IS TRUE
                   AND az.area_id = 'PICK'
                 ORDER BY l.sort_sequence NULLS LAST, l.id
                """
            )
        ).all()
    ]
    if not pick_locations:
        raise RuntimeError("No locations are configured in the PICK area")

    for order in selected:
        order.status = "NEW"
        order.cancelled_at = None

    for product_id, owner_id, quantity in demand_rows:
        db.session.add(
            Inventory(
                product_id=product_id,
                owner_id=owner_id,
                location_id=pick_location_for_product(str(product_id), pick_locations),
                quantity=int(quantity),
                container_id=None,
                creation_date=datetime.now(timezone.utc),
                last_moved=datetime.now(timezone.utc),
            )
        )

    wave = Waves(
        name=run_tag,
        status="CREATED",
        priority=50,
        auto_allocate=False,
        wave_profile_id="multi_line_orders",
        wave_strategy_id="MULTI_CONTAINER_PICK",
    )
    db.session.add(wave)
    db.session.flush()
    db.session.add_all(WaveOrderlines(wave_id=wave.id, orderline_id=line.id, quantity=line.fulfilment_quantity) for order in selected for line in order.orderlines if line.fulfilment_quantity > 0)
    db.session.commit()
    return int(wave.id), {
        "orders": len(ids),
        "orderlines": sum(len(order.orderlines) for order in selected),
        "units": sum(int(row.quantity) for row in demand_rows),
        "stock_rows": len(demand_rows),
        "stock_locations": len(
            {
                pick_location_for_product(str(row.product_id), pick_locations)
                for row in demand_rows
            }
        ),
    }


def queue_and_allocate(wave_id: int, batch_size: int) -> tuple[dict, dict]:
    queue_report = queue_wave(wave_id)
    db.session.commit()
    cumulative = {"considered": 0, "succeeded": 0, "failed": 0, "errors": 0, "batches": 0}
    while True:
        report = allocate_orders(batch_size=batch_size)
        considered = int(report["rows_considered_in_batch"])
        cumulative["considered"] += considered
        cumulative["succeeded"] += int(report["succeeded_count"])
        cumulative["failed"] += int(report["failed_count"])
        cumulative["errors"] += int(report["errors_encountered"])
        if considered:
            cumulative["batches"] += 1
        if considered == 0:
            break
        if int(report["succeeded_count"]) == 0:
            break
    if cumulative["failed"] or cumulative["errors"]:
        raise RuntimeError(f"Allocation did not complete cleanly: {cumulative}")
    return queue_report, cumulative


def cluster_and_release(wave_id: int) -> dict:
    wave = db.session.query(Waves).filter(Waves.id == wave_id).one()
    wave.clustering_requested_at = datetime.now(timezone.utc)
    db.session.commit()
    report = cluster_wave_by_order_container(wave_id, "TOTE")
    if not report.get("success") or report.get("errors"):
        raise RuntimeError(f"Clustering failed: {report}")
    wave = db.session.query(Waves).filter(Waves.id == wave_id).one()
    release_error = wave_release_error(wave)
    if release_error:
        raise RuntimeError(f"Wave cannot be released: {release_error}")
    mark_wave_released(wave_id)
    db.session.commit()
    return report


def operator_user_ids(count: int) -> list[int]:
    rows = db.session.execute(
        text('SELECT id FROM public."user" WHERE active IS TRUE ORDER BY id LIMIT :count'),
        {"count": count},
    ).all()
    if len(rows) < count:
        raise RuntimeError(f"Requested {count} operators but only {len(rows)} active users exist")
    return [int(row[0]) for row in rows]


def is_deadlock(error: Exception) -> bool:
    return "deadlock detected" in str(error).lower()


def retry_deadlock(operation, *, attempts: int = 8):
    for attempt in range(attempts):
        try:
            return operation(), attempt
        except Exception as error:
            db.session.rollback()
            if not is_deadlock(error) or attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def pick_worker(task_ids: list[int], user_id: int, rate_limiter: GlobalRateLimiter) -> dict:
    latencies = []
    details_completed = 0
    deadlock_retries = 0
    rate_limit_wait_seconds = 0.0
    source_locations = set()
    with app.app_context():
        assign_tasks_to_user(user_id, task_ids)
        for task_id in task_ids:
            header = db.session.query(TaskHeader).filter(TaskHeader.id == task_id).one()
            assigned_user_id = int(header.user_id or user_id)
            detail_ids = [
                int(detail.id)
                for detail in sorted(header.details, key=lambda item: item.sequence)
                if str(detail.status or "").upper() not in {"COMPLETE", "SHORT", "CANCELLED"}
            ]
            container_id = str(header.container_id)
            for detail_id in detail_ids:
                started = time.monotonic()
                initial_detail = db.session.query(TaskDetail).filter(TaskDetail.id == detail_id).one()
                source_location_id = str(initial_detail.allocation.inventory.location_id)
                source_locations.add(source_location_id)
                rate_limit_wait_seconds += rate_limiter.wait()
                def complete():
                    detail = db.session.query(TaskDetail).filter(TaskDetail.id == detail_id).one()
                    remaining = int(detail.planned_quantity or 0) - int(detail.actual_quantity or 0)
                    if remaining <= 0 or str(detail.status or "").upper() in {"COMPLETE", "SHORT", "CANCELLED"}:
                        return None
                    return complete_pick_step(
                        detail_id=detail_id,
                        user_id=assigned_user_id,
                        scanned_qty=remaining,
                        to_location_id=PACK_LOCATION,
                        to_container_id=container_id,
                    )

                _, retries = retry_deadlock(complete)
                deadlock_retries += retries
                latencies.append(time.monotonic() - started)
                details_completed += 1
        db.session.remove()
    return {
        "tasks": len(task_ids),
        "details": details_completed,
        "latencies": latencies,
        "deadlock_retries": deadlock_retries,
        "rate_limit_wait_seconds": round(rate_limit_wait_seconds, 3),
        "source_locations": sorted(source_locations),
    }


def pack_ship_worker(task_ids: list[int], user_id: int, run_tag: str) -> dict:
    latencies = []
    shipped_units = 0
    deadlock_retries = 0
    with app.app_context():
        for task_id in task_ids:
            started = time.monotonic()
            def pack_and_ship():
                header = db.session.query(TaskHeader).filter(TaskHeader.id == task_id).one()
                order_ids_for_task = sorted(
                    {
                        str(detail.orderline.order_id)
                        for detail in header.details
                        if detail.orderline is not None
                    }
                )
                if len(order_ids_for_task) != 1:
                    raise RuntimeError(f"Task {task_id} does not represent exactly one order")

                carton_id = f"VPC-{run_tag[-14:]}-{task_id}"
                shipment_reference = f"VPSHIP-{run_tag[-12:]}-{task_id}"
                shipment = (
                    db.session.query(OutboundShipments)
                    .filter(OutboundShipments.reference == shipment_reference)
                    .first()
                )
                if shipment is not None and str(shipment.status).upper() == "SHIPPED":
                    return 0

                carton = db.session.query(Containers).filter(Containers.id == carton_id).first()
                if carton is None:
                    db.session.add(Containers(id=carton_id, type_id="PKG"))
                    db.session.commit()

                allocation_ids = [
                    int(detail.allocation_id)
                    for detail in header.details
                    if detail.allocation_id is not None
                ]
                if not allocation_ids:
                    raise RuntimeError(f"Task {task_id} has no active allocations to ship")
                for allocation_id in allocation_ids:
                    allocation = db.session.query(Allocations).filter(Allocations.id == allocation_id).one()
                    inventory = allocation.inventory
                    if str(inventory.location_id) == SHIP_LOCATION and str(inventory.container_id) == carton_id:
                        continue
                    if str(inventory.location_id) == PACK_OUT_LOCATION and str(inventory.container_id) == carton_id:
                        continue
                    move_allocated(
                        allocation_id=allocation_id,
                        quantity_to_move=int(allocation.quantity),
                        to_location_id=PACK_OUT_LOCATION,
                        to_container=carton_id,
                        change_source="performance.operational_flow.pack",
                    )
                carton_locations = {
                    str(row[0])
                    for row in db.session.query(Inventory.location_id).filter(Inventory.container_id == carton_id)
                }
                if carton_locations != {SHIP_LOCATION}:
                    move_container(
                        carton_id,
                        SHIP_LOCATION,
                        allocation_policy="allow_all_stock_moves",
                        change_source="performance.operational_flow.stage_for_ship",
                    )
                if shipment is None:
                    shipment = create_outbound_shipment(
                        reference=shipment_reference,
                        shipment_type="ORDER",
                        notes=f"V&P operator {user_id}; order {order_ids_for_task[0]}",
                    )
                line_report = add_lines_from_containers(
                    shipment.id,
                    container_ids=[carton_id],
                    strict=True,
                )
                ship_report = ship_outbound_shipment(
                    shipment.id,
                    tracking_reference=f"VPTRACK-{task_id}",
                )
                expected_lines = len(allocation_ids)
                actual_lines = int(line_report["created_lines"]) + int(line_report["skipped_lines"])
                if actual_lines != expected_lines:
                    raise RuntimeError(f"Shipment line mismatch for task {task_id}: {line_report}")
                return int(ship_report["shipped_quantity"])

            shipped_quantity, retries = retry_deadlock(pack_and_ship)
            deadlock_retries += retries
            shipped_units += shipped_quantity
            latencies.append(time.monotonic() - started)
        db.session.remove()
    return {
        "tasks": len(task_ids),
        "shipped_units": shipped_units,
        "latencies": latencies,
        "deadlock_retries": deadlock_retries,
    }


def run_workers(worker, task_ids: list[int], users: list[int], *extra_args) -> dict:
    chunks = split_evenly(task_ids, len(users))
    results = []
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        futures = [
            pool.submit(worker, chunk, users[index], *extra_args)
            for index, chunk in enumerate(chunks)
        ]
        for future in as_completed(futures):
            results.append(future.result())
    elapsed = time.monotonic() - started
    latencies = [latency for result in results for latency in result["latencies"]]
    return {
        "seconds": round(elapsed, 3),
        "tasks": sum(result["tasks"] for result in results),
        "operations_per_second": round(len(latencies) / elapsed, 3) if elapsed else 0,
        "latency_ms": {
            "p50": round(median(latencies) * 1_000, 3) if latencies else 0,
            "p95": percentile(latencies, 0.95) * 1_000,
            "max": round(max(latencies) * 1_000, 3) if latencies else 0,
        },
        "details": sum(result.get("details", 0) for result in results),
        "shipped_units": sum(result.get("shipped_units", 0) for result in results),
        "deadlock_retries": sum(result.get("deadlock_retries", 0) for result in results),
        "rate_limit_wait_seconds": round(
            sum(result.get("rate_limit_wait_seconds", 0.0) for result in results),
            3,
        ),
        "source_locations": len(
            {
                location
                for result in results
                for location in result.get("source_locations", [])
            }
        ),
    }


def verify(wave_id: int, ids: list[str], run_tag: str) -> dict:
    statuses = dict(
        db.session.query(Orders.status, func.count(Orders.id))
        .filter(Orders.id.in_(ids))
        .group_by(Orders.status)
        .all()
    )
    line_count, shipped_lines, units = (
        db.session.query(
            func.count(Orderlines.id),
            func.count(Orderlines.id).filter(Orderlines.is_shipped.is_(True)),
            func.sum(Orderlines.fulfilment_quantity),
        )
        .filter(Orderlines.order_id.in_(ids))
        .one()
    )
    open_allocations = (
        db.session.query(func.count(Allocations.id))
        .join(Orderlines, Allocations.orderline_id == Orderlines.id)
        .filter(Orderlines.order_id.in_(ids), Allocations.status == "ALLOCATED")
        .scalar()
    )
    wave = db.session.query(Waves).filter(Waves.id == wave_id).one()
    shipments = (
        db.session.query(OutboundShipments.status, func.count(OutboundShipments.id))
        .filter(OutboundShipments.reference.like(f"VPSHIP-{run_tag[-12:]}-%"))
        .group_by(OutboundShipments.status)
        .all()
    )
    expected = len(ids)
    ok = (
        statuses == {"SHIPPED": expected}
        and int(line_count or 0) == int(shipped_lines or 0)
        and int(open_allocations or 0) == 0
        and dict(shipments) == {"SHIPPED": expected}
        and str(wave.status).upper() in {"SHIPPED", "COMPLETE"}
    )
    result = {
        "ok": ok,
        "order_statuses": statuses,
        "orderlines": int(line_count or 0),
        "shipped_orderlines": int(shipped_lines or 0),
        "units": int(units or 0),
        "open_allocations": int(open_allocations or 0),
        "shipment_statuses": dict(shipments),
        "wave_status": wave.status,
    }
    if not ok:
        raise RuntimeError(f"End-to-end verification failed: {result}")
    return result


def main():
    args = parse_args()
    validate_args(args)
    ids = order_ids(args.prefix, args.start, args.orders)
    end = args.start + args.orders - 1
    run_tag = f"VP-E2E-{args.start:07d}-{end:07d}"
    report = {
        "run": run_tag,
        "operators": args.operators,
        "picks_per_second_limit": args.picks_per_second,
        "stages": {},
    }

    with app.app_context():
        prepare_stage = report["stages"].setdefault("prepare", {})
        existing_wave = db.session.query(Waves).filter(func.lower(Waves.name) == run_tag.lower()).first()
        if args.resume:
            if existing_wave is None:
                raise RuntimeError(f"Cannot resume: operational run {run_tag} does not exist")
            wave_id = int(existing_wave.id)
            setup = {"resumed": True, "orders": len(ids)}
            prepare_stage["seconds"] = 0
        else:
            if existing_wave is not None:
                raise RuntimeError(f"Operational run {run_tag} already exists; pass --resume")
            wave_id, setup = timed(prepare_stage, lambda: prepare(ids, run_tag))
        report["wave_id"] = wave_id
        prepare_stage.update(setup)

        if not args.resume:
            queue_stage = report["stages"].setdefault("queue_and_allocate", {})
            queue_report, allocation_report = timed(
                queue_stage,
                lambda: queue_and_allocate(wave_id, args.allocation_batch_size),
            )
            queue_stage["queue"] = queue_report
            queue_stage["allocation"] = allocation_report

            cluster_stage = report["stages"].setdefault("cluster_and_release", {})
            cluster_stage["result"] = timed(cluster_stage, lambda: cluster_and_release(wave_id))

        task_ids = [
            int(row[0])
            for row in (
                db.session.query(TaskHeader.id)
                .filter(TaskHeader.wave_id == wave_id)
                .order_by(TaskHeader.id)
                .all()
            )
        ]
        if not task_ids:
            raise RuntimeError("Clustering created no pick tasks")
        users = operator_user_ids(args.operators)

    rate_limiter = GlobalRateLimiter(args.picks_per_second)
    report["stages"]["pick"] = run_workers(pick_worker, task_ids, users, rate_limiter)
    report["stages"]["pack_and_ship"] = run_workers(
        pack_ship_worker,
        task_ids,
        users,
        run_tag,
    )

    with app.app_context():
        report["verification"] = verify(wave_id, ids, run_tag)
        db.session.remove()
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
