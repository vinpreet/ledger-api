"""Seed a demo ledger for a fictional bicycle shop.

    python -m ledger_api.seed            # seed DATABASE_URL (default: ./ledger.db)
    python -m ledger_api.seed --reset    # drop and recreate all tables first

Larkspur Cycle Works is invented for this demo; any resemblance to a real
business is coincidental.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from decimal import Decimal

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from ledger_api.config import Settings
from ledger_api.db import create_engine_from_url, make_session_factory
from ledger_api.models import Account, AccountType, Base, JournalEntry
from ledger_api.schemas import AccountCreate, EntryCreate, LineIn, ReverseRequest
from ledger_api.services import accounts as account_service
from ledger_api.services import entries as entry_service

COMPANY = "Larkspur Cycle Works"

CHART_OF_ACCOUNTS: list[tuple[str, str, AccountType]] = [
    ("1000", "Cash at Bank", AccountType.ASSET),
    ("1100", "Accounts Receivable", AccountType.ASSET),
    ("1200", "Inventory", AccountType.ASSET),
    ("1500", "Workshop Equipment", AccountType.ASSET),
    ("2000", "Accounts Payable", AccountType.LIABILITY),
    ("2100", "Sales Tax Payable", AccountType.LIABILITY),
    ("2500", "Equipment Loan", AccountType.LIABILITY),
    ("3000", "Owner's Capital", AccountType.EQUITY),
    ("4000", "Bicycle Sales", AccountType.INCOME),
    ("4100", "Repair Services", AccountType.INCOME),
    ("5000", "Cost of Goods Sold", AccountType.EXPENSE),
    ("6000", "Rent", AccountType.EXPENSE),
    ("6100", "Wages", AccountType.EXPENSE),
    ("6200", "Utilities", AccountType.EXPENSE),
    ("6300", "Interest Expense", AccountType.EXPENSE),
]

Line = tuple[str, str, str]  # (account code, "dr" | "cr", amount)
Entry = tuple[dt.date, str, list[Line]]

YEAR, MONTH = 2026, 11


def _transfer(day: int, memo: str, debit: str, credit: str, amount: str) -> Entry:
    """A two-line entry: debit one account, credit another."""
    return dt.date(YEAR, MONTH, day), memo, [(debit, "dr", amount), (credit, "cr", amount)]


def _taxed_income(day: int, memo: str, debit: str, income: str, net: str, tax: str) -> Entry:
    """Revenue with 8% sales tax collected on top."""
    gross = str(Decimal(net) + Decimal(tax))
    lines = [(debit, "dr", gross), (income, "cr", net), ("2100", "cr", tax)]
    return dt.date(YEAR, MONTH, day), memo, lines


def _bike_sale(day: int, invoice: int, net: str, tax: str, cost: str) -> list[Entry]:
    return [
        _taxed_income(day, f"Bicycle sale, invoice {invoice}", "1000", "4000", net, tax),
        _transfer(day, f"Cost of bicycle sold, invoice {invoice}", "5000", "1200", cost),
    ]


ENTRIES: list[Entry] = [
    _transfer(1, "Owner capital contribution", "1000", "3000", "40000.00"),
    _transfer(1, "Equipment loan drawn down", "1000", "2500", "15000.00"),
    _transfer(2, "November rent", "6000", "1000", "2800.00"),
    _transfer(3, "Workshop stands and truing jigs", "1500", "1000", "6450.00"),
    _transfer(4, "Bike stock from supplier, bill B-118", "1200", "2000", "18200.00"),
    *_bike_sale(6, 1001, "1250.00", "100.00", "780.00"),
    _taxed_income(7, "Repair jobs, week 1", "1000", "4100", "400.00", "32.00"),
    *_bike_sale(9, 1002, "2400.00", "192.00", "1510.00"),
    _taxed_income(
        10, "Fleet servicing for a courier, on account", "1100", "4100", "1500.00", "120.00"
    ),
    _taxed_income(13, "Repair jobs, week 2", "1000", "4100", "520.00", "41.60"),
    _transfer(14, "Wages, first half of November", "6100", "1000", "4200.00"),
    *_bike_sale(15, 1003, "899.00", "71.92", "540.00"),
    _transfer(16, "Electricity and water", "6200", "1000", "385.40"),
    _transfer(17, "Courier invoice paid", "1000", "1100", "1620.00"),
    _transfer(18, "Part payment of bill B-118", "2000", "1000", "9000.00"),
    *_bike_sale(20, 1004, "3150.00", "252.00", "1985.00"),
    _taxed_income(21, "Repair jobs, week 3", "1000", "4100", "650.00", "52.00"),
    _transfer(24, "Accessories stock, bill B-131", "1200", "2000", "2750.00"),
    *_bike_sale(27, 1005, "1680.00", "134.40", "1050.00"),
    _taxed_income(28, "Repair jobs, week 4", "1000", "4100", "570.00", "45.60"),
    _transfer(30, "Wages, second half of November", "6100", "1000", "4200.00"),
    (
        dt.date(YEAR, MONTH, 30),
        "Loan repayment: principal and interest",
        [("2500", "dr", "410.00"), ("6300", "dr", "87.50"), ("1000", "cr", "497.50")],
    ),
]

# Posted twice by mistake, then corrected with a reversal.
DUPLICATE = _transfer(16, "Electricity and water (duplicate)", "6200", "1000", "385.40")
DUPLICATE_REVERSED_ON = dt.date(YEAR, MONTH, 17)


def _post(
    session: Session, codes: dict[str, int], date: dt.date, memo: str, lines: list[Line]
) -> JournalEntry:
    payload = EntryCreate(
        date=date,
        memo=memo,
        lines=[
            LineIn(account_id=codes[code], **{"debit" if side == "dr" else "credit": amount})
            for code, side, amount in lines
        ],
    )
    entry, _ = entry_service.create_entry(session, payload)
    return entry


def seed(engine: Engine, *, reset: bool = False) -> bool:
    """Populate the database. Returns False if it already held accounts."""
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as session:
        if session.scalar(select(func.count()).select_from(Account)):
            return False
        codes: dict[str, int] = {}
        for code, name, type_ in CHART_OF_ACCOUNTS:
            account = account_service.create_account(
                session, AccountCreate(code=code, name=name, type=type_, currency="USD")
            )
            codes[code] = account.id
        for date, memo, lines in sorted(ENTRIES, key=lambda e: e[0]):
            _post(session, codes, date, memo, lines)
        duplicate = _post(session, codes, *DUPLICATE)
        entry_service.reverse_entry(
            session,
            duplicate.id,
            ReverseRequest(date=DUPLICATE_REVERSED_ON, memo="Reverse duplicate utilities bill"),
        )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Seed a demo ledger for {COMPANY}.")
    parser.add_argument("--reset", action="store_true", help="drop all tables before seeding")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    engine = create_engine_from_url(settings.database_url)
    try:
        if seed(engine, reset=args.reset):
            count = len(ENTRIES) + 2
            print(f"Seeded {COMPANY}: {len(CHART_OF_ACCOUNTS)} accounts, {count} entries.")
        else:
            print("Database already contains accounts; nothing to do (use --reset to start over).")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
