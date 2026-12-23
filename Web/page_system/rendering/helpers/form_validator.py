from __future__ import annotations

"""Server validation for the configured form contract, mirrored by formValidation.ts."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re
import math


class FormValidator:
    def __init__(self, form_structure, logger=None, *, today=None, condition_context=None):
        self.form_structure = form_structure
        self._logger = logger
        self.today = today or date.today()
        self.condition_context = condition_context or {}

    def validate(self, form_data):
        errors = {}
        from Web.page_system.conditions import behavior_state
        context = {**self.condition_context, "form": form_data}
        for field in self.form_structure:
            behavior = behavior_state(field, context)
            if not behavior["visible"]:
                continue
            name, kind = field.get("name"), field.get("type")
            if not name or kind in ("button", "header", "alert", "image", "label_preview"):
                continue
            label = field.get("label") or name
            value = form_data.get(name)
            empty = value is None or (isinstance(value, str) and not value.strip()) or (value == [] and field.get("multiple"))
            if empty:
                if behavior["required"]:
                    errors[name] = f"{label} is required."
                continue
            if field.get("multiple") and kind in ("select", "model_select"):
                # A multi-select value is a list of option values.
                if not isinstance(value, list) or any(isinstance(item, (dict, list)) for item in value):
                    errors[name] = f"{label} must be a list of values."
                continue
            if kind == "file":
                if not isinstance(value, dict) or not value.get("content"):
                    errors[name] = f"{label}: choose a file."
                continue
            text = str(value)
            if "minlength" in field and len(text) < field["minlength"]:
                errors[name] = f"{label} must be at least {field['minlength']} characters long."
                continue
            if "maxlength" in field and len(text) > field["maxlength"]:
                errors[name] = f"{label} must be no more than {field['maxlength']} characters long."
                continue
            if field.get("pattern") and not re.search(field["pattern"], text):
                errors[name] = (
                    f"{label} must look like {field['placeholder']}." if field.get("placeholder")
                    else f"{label} does not match the required pattern."
                )
                continue
            if kind == "number":
                try:
                    if isinstance(value, (bool, list, dict)) or not re.fullmatch(
                        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text.strip()
                    ):
                        raise ValueError()
                    number = Decimal(text)
                    if not number.is_finite() or not math.isfinite(float(number)):
                        raise ValueError()
                except (InvalidOperation, ValueError):
                    errors[name] = f"{label} must be a valid number."
                    continue
                if "min" in field and number < Decimal(str(field["min"])):
                    errors[name] = f"{label} must be at least {field['min']}."
                elif "max" in field and number > Decimal(str(field["max"])):
                    errors[name] = f"{label} must be no more than {field['max']}."
            if kind == "date":
                try:
                    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
                        raise ValueError()
                    actual = date.fromisoformat(text)
                except ValueError:
                    errors[name] = f"{label} must be a valid date."
                    continue
                for key in ("min", "max"):
                    if key not in field:
                        continue
                    raw = field[key]
                    boundary = self.today if raw == "today" else date.fromisoformat(raw)
                    if key == "min" and actual < boundary:
                        errors[name] = (
                            f"{label} cannot be before today."
                            if raw == "today"
                            else f"{label} must be on or after {raw}."
                        )
                        break
                    if key == "max" and actual > boundary:
                        errors[name] = (
                            f"{label} cannot be after today."
                            if raw == "today"
                            else f"{label} must be on or before {raw}."
                        )
        return not errors, errors
