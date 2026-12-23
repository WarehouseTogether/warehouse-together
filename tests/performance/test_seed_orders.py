from argparse import Namespace

import pytest

from tests.performance.seed_orders import validate_args


def _args(**overrides):
    values = {
        "orders": 100_000,
        "lines_per_order": 3,
        "products": 1_000,
        "prefix": "VP100K",
    }
    values.update(overrides)
    return Namespace(**values)


def test_default_seed_arguments_are_valid():
    validate_args(_args())


@pytest.mark.parametrize(
    "overrides",
    [
        {"orders": 0},
        {"lines_per_order": 0},
        {"products": 9},
        {"prefix": "bad prefix"},
    ],
)
def test_invalid_seed_arguments_stop(overrides):
    with pytest.raises(SystemExit):
        validate_args(_args(**overrides))
