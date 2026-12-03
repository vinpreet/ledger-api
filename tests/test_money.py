import pytest

from ledger_api.errors import InvalidAmount
from ledger_api.money import format_minor_units, minor_unit_exponent, to_minor_units


@pytest.mark.parametrize(
    ("amount", "currency", "minor"),
    [
        ("0.01", "USD", 1),
        ("125", "USD", 12500),
        ("125.5", "USD", 12550),
        ("125.50", "USD", 12550),
        ("999999999999999.99", "USD", 99999999999999999),
        ("1500", "JPY", 1500),
        ("1.234", "BHD", 1234),
    ],
)
def test_to_minor_units(amount: str, currency: str, minor: int) -> None:
    assert to_minor_units(amount, currency) == minor


@pytest.mark.parametrize(
    ("amount", "currency"), [("0.001", "USD"), ("1.5", "JPY"), ("1.2345", "KWD")]
)
def test_excess_precision_is_rejected(amount: str, currency: str) -> None:
    with pytest.raises(InvalidAmount):
        to_minor_units(amount, currency)


@pytest.mark.parametrize("bad", ["abc", "NaN", "Infinity"])
def test_non_numeric_is_rejected(bad: str) -> None:
    with pytest.raises(InvalidAmount):
        to_minor_units(bad, "USD")


def test_formatting_round_trips() -> None:
    assert format_minor_units(12550, "USD") == "125.50"
    assert format_minor_units(-5, "USD") == "-0.05"
    assert format_minor_units(0, "EUR") == "0.00"
    assert format_minor_units(1500, "JPY") == "1500"
    assert format_minor_units(1234, "BHD") == "1.234"
    assert minor_unit_exponent("GBP") == 2
