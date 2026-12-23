from types import SimpleNamespace

import pytest

from tests.performance.operational_flow import (
    GlobalRateLimiter,
    is_deadlock,
    order_ids,
    pick_location_for_product,
    split_evenly,
    validate_args,
)


def test_order_ids_select_a_stable_seed_range():
    assert order_ids("VP100K", 8, 3) == [
        "VP100K-0000008",
        "VP100K-0000009",
        "VP100K-0000010",
    ]


def test_split_evenly_preserves_all_tasks():
    chunks = split_evenly([1, 2, 3, 4, 5], 3)
    assert chunks == [[1, 4], [2, 5], [3]]


def test_runner_rejects_ranges_outside_the_reserved_fixture():
    args = SimpleNamespace(
        prefix="VP100K",
        start=99_999,
        orders=3,
        operators=3,
        allocation_batch_size=100,
        picks_per_second=100.0,
    )
    with pytest.raises(SystemExit, match="beyond"):
        validate_args(args)


def test_deadlock_detection_matches_wrapped_database_errors():
    assert is_deadlock(RuntimeError("Inventory move failed: deadlock detected"))
    assert not is_deadlock(RuntimeError("lock timeout"))


def test_products_are_distributed_stably_across_pick_locations():
    locations = ["PICK-1", "PICK-2", "PICK-3"]
    assignments = [
        pick_location_for_product(f"VP-SKU-{number:06d}", locations)
        for number in range(1, 31)
    ]
    assert assignments == [
        pick_location_for_product(f"VP-SKU-{number:06d}", locations)
        for number in range(1, 31)
    ]
    assert set(assignments) == set(locations)


def test_zero_rate_limit_disables_waiting():
    assert GlobalRateLimiter(0).wait() == 0
