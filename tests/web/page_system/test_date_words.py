from datetime import date
from unittest.mock import patch

import pytest

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers import param_utils
from Web.page_system.rendering.helpers.param_utils import extract_and_cast, resolve_date_word

SCHEMA = {"day": {"type": "date", "default": "next_monday"}, "word": {"type": "string", "default": "today"}}


@pytest.mark.parametrize(
    "word, expected",
    [("today", "2026-12-27"), ("tomorrow", "2026-12-28"), ("monday", "2026-12-21"), ("next_monday", "2026-12-28")],
)
def test_words_resolve_from_the_day_given(word, expected):
    # A Sunday: "monday" is the one that started its week.
    assert resolve_date_word(word, date(2026, 12, 27)) == date.fromisoformat(expected)


def test_parameters_use_the_word_when_the_url_has_no_value():
    with patch.object(param_utils, "_today", return_value=date(2026, 12, 22)):
        assert extract_and_cast({}, SCHEMA) == {"day": date(2026, 12, 28), "word": "today"}
        assert extract_and_cast({"day": "tomorrow"}, SCHEMA)["day"] == date(2026, 12, 23)
        assert extract_and_cast({"day": "2026-01-05"}, SCHEMA)["day"] == date(2026, 1, 5)
        assert extract_and_cast({"day": ""}, SCHEMA)["day"] is None


def test_an_unknown_timezone_falls_back_to_the_server_date():
    assert param_utils._today({"timezone": "Not/AZone"}) is None
    assert param_utils._today({}) is None
    assert param_utils._today({"timezone": "Europe/London"}) is not None


def _errors(config, kind):
    return ConfigValidator.validate_config(config, kind)[1]


@pytest.mark.parametrize("value, valid", [("monday", True), ("2026-12-22", True), ("", True), (None, True), ("friday", False), (5, False)])
def test_date_defaults_are_validated(value, valid):
    form = {
        "type": "form",
        "parameters": {"day": {"type": "date", "default": value}},
        "form_structure": [
            {"type": "date", "name": "first", "defaultValue": value},
            {"type": "datetime", "name": "start", "defaultValue": value},
        ],
    }
    found = [error for error in _errors(form, "form") if "must be a date or one of" in error]
    assert len(found) == (0 if valid else 3)
