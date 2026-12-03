"""Conversion between decimal strings and integer minor units.

Amounts never touch binary floating point: the API accepts and returns decimal
strings, and the database stores integers in the currency's minor unit
(cents for USD, whole yen for JPY, fils for BHD, ...).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from ledger_api.errors import InvalidAmount

# ISO 4217 exponents that differ from the default of 2.
_NON_DEFAULT_EXPONENTS: dict[str, int] = {
    "BHD": 3,
    "CLP": 0,
    "ISK": 0,
    "JOD": 3,
    "JPY": 0,
    "KRW": 0,
    "KWD": 3,
    "OMR": 3,
    "TND": 3,
    "VND": 0,
}


def minor_unit_exponent(currency: str) -> int:
    return _NON_DEFAULT_EXPONENTS.get(currency, 2)


def to_minor_units(amount: str, currency: str) -> int:
    """Parse a positive decimal string into integer minor units.

    Raises ``InvalidAmount`` if the value has more precision than the currency allows.
    """
    try:
        value = Decimal(amount)
    except InvalidOperation as exc:
        raise InvalidAmount(f"{amount!r} is not a decimal number.") from exc
    if not value.is_finite():
        raise InvalidAmount(f"{amount!r} is not a finite number.")
    exponent = minor_unit_exponent(currency)
    scaled = value.scaleb(exponent)
    if scaled != scaled.to_integral_value():
        raise InvalidAmount(
            f"{amount} has more than {exponent} decimal place(s), "
            f"which is the precision of {currency}."
        )
    return int(scaled)


def format_minor_units(minor: int, currency: str) -> str:
    """Render integer minor units as a fixed-precision decimal string."""
    exponent = minor_unit_exponent(currency)
    return f"{Decimal(minor).scaleb(-exponent):.{exponent}f}"
