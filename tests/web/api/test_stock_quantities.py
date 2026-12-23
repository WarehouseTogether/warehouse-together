"""Reject lossy quantity conversion at the HTTP boundary."""

from decimal import Decimal

import pytest
from marshmallow import ValidationError

from Web.api.allocations import RelocateAllocationSchema, SplitAllocationSchema
from Web.api.counts import CountLocationLineSchema
from Web.api.inventory import InventoryAdjustmentSchema
from Web.api.move import MoveLooseSchema
from Web.api.receipts import ReceiveSchema
from Web.engine.quantities import whole_quantity


CASES = [
    (
        InventoryAdjustmentSchema,
        "quantity_change",
        dict(product_id="SKU", owner_id="OWNER", location_id="BIN", reason_code="COUNT", reconciliation_mode="DIRECT"),
    ),
    (MoveLooseSchema, "quantity_to_move", dict(from_location_id="BIN", item_code="SKU", to_location_id="DEST")),
    (CountLocationLineSchema, "counted_quantity", dict(product_id="SKU", owner_id="OWNER")),
    (RelocateAllocationSchema, "quantity", dict(to_location_id="DEST")),
    (SplitAllocationSchema, "first_quantity", {}),
    (ReceiveSchema, "quantity", dict(product_id="SKU", location="BIN")),
]


@pytest.mark.parametrize("schema,field,payload", CASES)
@pytest.mark.parametrize("value", [1.9, -1.9, "1.9", True, False, "NaN", "Infinity", float("inf")])
def test_fractional_and_nonfinite_stock_quantities_are_rejected(schema, field, payload, value):
    with pytest.raises(ValidationError):
        schema().load({**payload, field: value})


@pytest.mark.parametrize("schema,field,payload", CASES)
@pytest.mark.parametrize("value", [2, 2.0, "2", "2.0"])
def test_whole_stock_quantities_are_preserved(schema, field, payload, value):
    assert schema().load({**payload, field: value})[field] == 2


@pytest.mark.parametrize("value", [None, True, False, 0.1, Decimal("-1.5"), float("nan"), "Infinity"])
def test_engine_quantity_validation_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="whole number"):
        whole_quantity(value)


def test_signed_whole_adjustments_remain_supported():
    assert whole_quantity(Decimal("-2.0")) == -2
    schema, field, payload = CASES[0]
    assert schema().load({**payload, field: -2})[field] == -2
