"""Pydantic v2 request and response models."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ledger_api.models import Account, AccountType, JournalEntry
from ledger_api.money import format_minor_units

AccountCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
]
AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Amount = Annotated[
    str,
    StringConstraints(pattern=r"^\d{1,15}(\.\d{1,6})?$"),
    Field(description='Positive decimal string, e.g. `"125.00"`.', examples=["125.00"]),
]
Memo = Annotated[str, StringConstraints(max_length=500)]


def _as_utc(value: dt.datetime) -> dt.datetime:
    # SQLite drops tzinfo on the way back; every timestamp we write is UTC.
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


# ---------------------------------------------------------------- accounts


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AccountCode = Field(examples=["1000"])
    name: AccountName = Field(examples=["Cash at Bank"])
    type: AccountType
    currency: CurrencyCode = Field(default="USD", examples=["USD"])


class AccountUpdate(BaseModel):
    """Only descriptive fields are mutable; type and currency define how postings
    are interpreted, so they are fixed at creation."""

    model_config = ConfigDict(extra="forbid")

    code: AccountCode | None = None
    name: AccountName | None = None


class AccountOut(BaseModel):
    id: int
    code: str
    name: str
    type: AccountType
    normal_balance: Literal["debit", "credit"]
    currency: str
    created_at: dt.datetime

    @classmethod
    def from_model(cls, account: Account) -> Self:
        return cls(
            id=account.id,
            code=account.code,
            name=account.name,
            type=account.type,
            normal_balance=account.type.normal_balance,  # type: ignore[arg-type]
            currency=account.currency,
            created_at=_as_utc(account.created_at),
        )


class AccountBalance(BaseModel):
    account_id: int
    code: str
    currency: str
    as_of: dt.date | None
    debits: str
    credits: str
    balance: str = Field(description="Balance on the account's normal side (debit or credit).")
    normal_balance: Literal["debit", "credit"]


# ----------------------------------------------------------------- entries


class LineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int = Field(gt=0)
    debit: Amount | None = None
    credit: Amount | None = None

    @model_validator(mode="after")
    def _exactly_one_side(self) -> Self:
        if (self.debit is None) == (self.credit is None):
            raise ValueError("each line needs exactly one of 'debit' or 'credit'")
        amount = self.debit if self.debit is not None else self.credit
        if Decimal(amount) <= 0:  # type: ignore[arg-type]
            raise ValueError("amounts must be greater than zero")
        return self


class EntryCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "date": "2026-11-03",
                    "memo": "Bike sale, invoice 1001",
                    "lines": [
                        {"account_id": 1, "debit": "1250.00"},
                        {"account_id": 9, "credit": "1250.00"},
                    ],
                }
            ]
        },
    )

    date: dt.date
    memo: Memo = ""
    lines: list[LineIn] = Field(min_length=2, max_length=100)


class ReverseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: dt.date | None = Field(
        default=None, description="Posting date of the reversal; defaults to the original's date."
    )
    memo: Memo | None = None


class LineOut(BaseModel):
    id: int
    account_id: int
    account_code: str
    debit: str | None
    credit: str | None


class EntryOut(BaseModel):
    id: int
    date: dt.date
    memo: str
    currency: str
    total: str = Field(description="Sum of the debits, which equals the sum of the credits.")
    lines: list[LineOut]
    reverses_id: int | None
    reversed_by_id: int | None
    created_at: dt.datetime

    @classmethod
    def from_model(cls, entry: JournalEntry) -> Self:
        cur = entry.currency

        def fmt(minor: int) -> str | None:
            return format_minor_units(minor, cur) if minor else None

        return cls(
            id=entry.id,
            date=entry.entry_date,
            memo=entry.memo,
            currency=cur,
            total=format_minor_units(sum(line.debit_minor for line in entry.lines), cur),
            lines=[
                LineOut(
                    id=line.id,
                    account_id=line.account_id,
                    account_code=line.account.code,
                    debit=fmt(line.debit_minor),
                    credit=fmt(line.credit_minor),
                )
                for line in entry.lines
            ],
            reverses_id=entry.reverses_id,
            reversed_by_id=entry.reversed_by.id if entry.reversed_by else None,
            created_at=_as_utc(entry.created_at),
        )


class EntryPage(BaseModel):
    items: list[EntryOut]
    next_cursor: str | None = Field(
        description="Opaque cursor for the next page, or null on the last page."
    )


# ----------------------------------------------------------------- reports


class TrialBalanceRow(BaseModel):
    account_id: int
    code: str
    name: str
    type: AccountType
    currency: str
    debit: str
    credit: str


class TrialBalanceTotal(BaseModel):
    currency: str
    debit: str
    credit: str
    difference: str = Field(description="Total debits minus total credits; always zero.")


class TrialBalance(BaseModel):
    as_of: dt.date | None
    balanced: bool
    rows: list[TrialBalanceRow]
    totals: list[TrialBalanceTotal]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    version: str
