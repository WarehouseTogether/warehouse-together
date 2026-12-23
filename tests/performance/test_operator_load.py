from tests.performance.operator_load import Sample, percentile, summarize


def test_percentile_uses_nearest_rank_in_sample():
    assert percentile([10, 20, 30, 40, 50], 0.95) == 50
    assert percentile([], 0.95) is None


def test_summary_groups_scenarios_and_errors():
    report = summarize(
        [
            Sample("first_page", 10, True, 200),
            Sample("first_page", 30, False, 500, "failed"),
            Sample("deep_page", 20, True, 200),
        ],
        elapsed_seconds=1.5,
        operators=3,
    )

    assert report["requests"] == 3
    assert report["errors"] == 1
    assert report["scenarios"]["first_page"]["p50_ms"] == 20
    assert report["sample_errors"][0]["status_code"] == 500
