"""Shared request fields for stock operations."""

from marshmallow import ValidationError, fields

from Web.engine.quantities import whole_quantity


class WholeQuantity(fields.Integer):
    def _deserialize(self, value, attr, data, **kwargs):
        try:
            return whole_quantity(value)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
