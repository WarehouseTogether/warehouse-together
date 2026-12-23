"""Serial normalisation and request rules that need no database."""

import pytest

from Web.engine.inventory import serials


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("SN0001", "SN0001"),
        ("  sn0001\r\n", "sn0001"),  # Trimmed; case kept as scanned.
        ("SN\x000\x0701", "SN001"),  # Control characters removed.
        ("(21)SN\x1d", "SN"),  # Including a trailing GS1 group separator.
        ("Ab-1 2", "Ab-1 2"),
        ("(01)09506000134352(21)abc123", "abc123"),
        ("(21)XYZ(10)LOT1", "XYZ"),
        ("]d201095060001343522112345\x1d10LOT", "12345"),
        ("]C121SER-9\x1d17270101", "SER-9"),
        ("\x1d0109506000134352172701012199x", "99x"),
        ("]C0PLAIN", "PLAIN"),  # A non-GS1 symbology identifier is stripped.
        (12345, "12345"),
    ],
)
def test_normalise_serial(raw, expected):
    assert serials.normalise_serial(raw) == expected


@pytest.mark.parametrize(
    "raw,message",
    [
        ("", "blank"),
        ("   \x07 ", "blank"),
        ("\x1d", r"no serial number \(21\)"),
        ("X" * 51, "longer than 50"),
        ("(01)09506000134352(10)LOT", r"no serial number \(21\)"),
        ("]d20109506000134352", r"no serial number \(21\)"),
        ("é1", "printable ASCII"),
        ("SN\u00a01", "printable ASCII"),
        (None, "must be text"),
        (True, "must be text"),
    ],
)
def test_normalise_serial_rejects(raw, message):
    with pytest.raises(serials.SerialError, match=message):
        serials.normalise_serial(raw)


def test_fifty_characters_is_the_limit():
    assert serials.normalise_serial("X" * 50) == "X" * 50


def test_serial_key_and_duplicates_ignore_case():
    assert serials.serial_key("ab1") == serials.serial_key("AB1") == "AB1"
    with pytest.raises(serials.SerialError, match="more than once"):
        serials.normalise_serials(["ab1", " AB1 "])
    assert serials.normalise_serials(["ab1", "ab2"]) == ["ab1", "ab2"]


def test_one_serial_per_unit():
    with pytest.raises(serials.SerialError, match="expected 3, got 2"):
        serials.normalise_serials(["A", "B"], expected_count=3)
    with pytest.raises(serials.SerialError, match="must be a list"):
        serials.normalise_serials("A")


@pytest.mark.parametrize("value", [None, "", "none", "NONE"])
def test_missing_mode_is_none(value):
    assert serials.capture_mode(type("P", (), {"serial_capture": value})()) in {"NONE"}


def test_unknown_mode_is_rejected():
    with pytest.raises(serials.SerialError):
        serials.capture_mode(type("P", (), {"serial_capture": "SOMETIMES"})())
