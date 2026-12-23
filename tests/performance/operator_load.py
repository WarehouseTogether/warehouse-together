"""Run a small authenticated load against the live Orders table."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import requests


CSRF_PATTERN = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')


@dataclass
class Sample:
    scenario: str
    elapsed_ms: float
    ok: bool
    status_code: int
    error: str = ""


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:5002")
    parser.add_argument("--operators", type=int, default=3)
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--think-time", type=float, default=0.25)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    return parser.parse_args()


def percentile(values, percentage):
    if not values:
        return None
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percentage)))
    return ordered[rank]


def authenticated_session(base_url, email, password):
    session = requests.Session()
    login = session.get(f"{base_url}/login", timeout=15)
    login.raise_for_status()
    match = CSRF_PATTERN.search(login.text)
    if match is None:
        raise RuntimeError("Login page did not contain a CSRF token")
    response = session.post(
        f"{base_url}/login",
        data={"email": email, "password": password, "csrf_token": match.group(1)},
        timeout=15,
        allow_redirects=True,
    )
    response.raise_for_status()
    if "/login" in response.url:
        raise RuntimeError("Login failed")
    return session


SCENARIOS = (
    ("first_page", {"start": 0, "length": 20, "draw": 1}),
    ("deep_page", {"start": 100_000, "length": 20, "draw": 1}),
    (
        "sort_order_id",
        {
            "start": 0,
            "length": 20,
            "draw": 1,
            "order[0][column]": 3,
            "order[0][dir]": "desc",
        },
    ),
)


def run_operator(operator_id, args, stop_at, samples, lock):
    session = authenticated_session(args.base_url, args.email, args.password)
    endpoint = f"{args.base_url}/pages/order_headers/table/datatables/json/"
    iteration = operator_id
    while time.monotonic() < stop_at:
        scenario, params = SCENARIOS[iteration % len(SCENARIOS)]
        started = time.monotonic()
        status_code = 0
        error = ""
        ok = False
        try:
            response = session.get(endpoint, params=params, timeout=30)
            status_code = response.status_code
            response.raise_for_status()
            payload = response.json()
            ok = payload.get("recordsTotal", 0) >= 100_000 and len(payload.get("data", [])) <= 20
            if not ok:
                error = "Unexpected table response"
        except Exception as exc:  # Keep the test running so error rate is measurable.
            error = str(exc)
        sample = Sample(
            scenario=scenario,
            elapsed_ms=(time.monotonic() - started) * 1000,
            ok=ok,
            status_code=status_code,
            error=error,
        )
        with lock:
            samples.append(sample)
        iteration += 1
        if args.think_time > 0:
            time.sleep(args.think_time)


def summarize(samples, elapsed_seconds, operators):
    grouped = defaultdict(list)
    errors = []
    for sample in samples:
        grouped[sample.scenario].append(sample)
        if not sample.ok:
            errors.append(sample)

    scenarios = {}
    for name, rows in sorted(grouped.items()):
        latencies = [row.elapsed_ms for row in rows]
        scenarios[name] = {
            "requests": len(rows),
            "errors": sum(not row.ok for row in rows),
            "p50_ms": round(statistics.median(latencies), 2),
            "p95_ms": round(percentile(latencies, 0.95), 2),
            "max_ms": round(max(latencies), 2),
        }

    return {
        "operators": operators,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "requests": len(samples),
        "errors": len(errors),
        "requests_per_second": round(len(samples) / elapsed_seconds, 2),
        "scenarios": scenarios,
        "sample_errors": [
            {
                "scenario": row.scenario,
                "status_code": row.status_code,
                "error": row.error,
            }
            for row in errors[:5]
        ],
    }


def main():
    args = parse_args()
    if not 1 <= args.operators <= 20:
        raise SystemExit("--operators must be between 1 and 20")
    if not 1 <= args.duration <= 3600:
        raise SystemExit("--duration must be between 1 and 3600 seconds")

    samples = []
    lock = threading.Lock()
    started = time.monotonic()
    stop_at = started + args.duration
    with ThreadPoolExecutor(max_workers=args.operators) as executor:
        futures = [
            executor.submit(run_operator, operator, args, stop_at, samples, lock)
            for operator in range(args.operators)
        ]
        for future in futures:
            future.result()
    report = summarize(samples, time.monotonic() - started, args.operators)
    print(json.dumps(report, indent=2))
    if report["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
