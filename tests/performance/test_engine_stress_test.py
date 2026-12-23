import pytest

from tests.performance.engine_stress_test import (
    ApiError,
    PhysicalModel,
    is_retryable,
    metric_key,
    parse_args,
    split,
)


def test_metric_key_groups_endpoints_without_ids():
    assert metric_key("POST", "/api/task-details/5250/complete") == "POST /api/task-details/{id}/complete"
    assert metric_key("POST", "/api/containers/EST-1-CTN00003/packing-completion") == (
        "POST /api/containers/{id}/packing-completion"
    )
    assert metric_key("GET", "/api/inventory?filter[location_id]=X") == "GET /api/inventory"


@pytest.mark.parametrize("status,message,expected", [
    (409, "Stock is being changed by another operation; retry", True),
    (400, "Inventory move failed: Location is being changed by another operation; refresh and try again", True),
    (422, "Location is being changed by another operation; refresh and try again", True),
    (503, "unavailable", True),
    (422, "Validation failed", False),
    (409, "Task 4 is already assigned to user 2", False),
    (404, "retry", False),
])
def test_only_contention_is_retried(status, message, expected):
    assert is_retryable(ApiError("POST", "/x", status, {"message": message})) is expected


def test_physical_model_tracks_losses_finds_and_wrong_adjustments():
    model = PhysicalModel()
    shelf = ("B1", "SKU", "LP1")
    model.lose(shelf, 3)
    model.find(shelf, 1)
    model.bad_adjustment(shelf, 2)  # system says 2 more; the shelf is unchanged
    assert model.discrepancy(shelf) == -3 + 1 - 2
    assert model.physical_change["SKU"] == -2
    assert model.bad_adjustments["SKU"] == 2
    assert model.locations_with_discrepancy() == {"B1"}
    model.counted("B1")
    assert model.discrepancy(shelf) == 0
    assert model.outstanding() == {}
    # The ledger of what really happened survives the count.
    assert model.physical_change["SKU"] == -2


def test_location_locks_are_reentrant_free_and_ordered():
    model = PhysicalModel()
    with model.locations("B2", "B1", None, "B1"):
        pass
    with model.locations("B1"):
        pass


def test_split_keeps_every_item():
    assert split([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]


def test_arguments_are_validated(monkeypatch):
    monkeypatch.setenv("WT_STRESS_EMAIL", "ops@example.com")
    monkeypatch.setenv("WT_STRESS_PASSWORD", "test-only")
    args = parse_args(["--run-id", "T1", "--seed", "7"])
    assert (args.run_id, args.seed, args.order_lines) == ("T1", 7, 4)
    with pytest.raises(SystemExit):
        parse_args(["--order-lines", "1"])
    with pytest.raises(SystemExit):
        parse_args(["--orders-per-wave", "501"])


def test_short_scoreboard_groups_outcomes_by_kind_and_policy():
    from tests.performance.engine_stress_shorts import ShortEvent, ShortLedger, scoreboard

    ledger = ShortLedger()
    base = dict(header_id=1, orderline_id="L1", location_id="P1", product_id="S", container_id=None,
                at="2026-11-22T00:00:00+00:00")
    ledger.add(ShortEvent(kind="pick", policy="reallocate", detail_id=1, planned=4, picked=0, false_short=False,
                          reallocated=True, held=4, count_task_id=9, **base))
    ledger.add(ShortEvent(kind="pick", policy="reallocate", detail_id=2, planned=3, picked=1, false_short=True,
                          message="No full replacement was available at P2", **base))
    board = scoreboard(ledger)
    group = board["by_kind_and_policy"]["pick:reallocate"]
    assert (group["shorts"], group["units_short"], group["reallocated"], group["to_zero"], group["false_shorts"]) == (
        2, 6, 1, 1, 1)
    assert board["declined_reasons"] == {"No full replacement was available": 1}
