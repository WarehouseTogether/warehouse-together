"""Quantity validation shared by HTTP fields and stock operations."""

from decimal import Decimal, InvalidOperation


def whole_quantity(value, field_name="Quantity") -> int:
    """Accept whole numeric values without ever truncating fractions."""
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a whole number") from exc
    if isinstance(value, bool) or not quantity.is_finite() or quantity != quantity.to_integral_value():
        raise ValueError(f"{field_name} must be a whole number")
    return int(quantity)
