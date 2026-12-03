from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledger_api.models import Account, AccountType, JournalEntry, JournalLine


@dataclass(frozen=True, slots=True)
class TrialBalanceLine:
    account_id: int
    code: str
    name: str
    type: AccountType
    currency: str
    debit_minor: int
    credit_minor: int

    @property
    def net_minor(self) -> int:
        return self.debit_minor - self.credit_minor


def trial_balance(session: Session, *, as_of: dt.date | None = None) -> list[TrialBalanceLine]:
    """Per-account debit and credit totals for every account with postings."""
    stmt = (
        select(
            Account.id,
            Account.code,
            Account.name,
            Account.type,
            Account.currency,
            func.coalesce(func.sum(JournalLine.debit_minor), 0),
            func.coalesce(func.sum(JournalLine.credit_minor), 0),
        )
        .join(JournalLine, JournalLine.account_id == Account.id)
        .join(JournalEntry, JournalLine.entry_id == JournalEntry.id)
        .group_by(Account.id, Account.code, Account.name, Account.type, Account.currency)
        .order_by(Account.currency, Account.code)
    )
    if as_of is not None:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    return [
        TrialBalanceLine(
            account_id=row[0],
            code=row[1],
            name=row[2],
            type=row[3],
            currency=row[4],
            debit_minor=int(row[5]),
            credit_minor=int(row[6]),
        )
        for row in session.execute(stmt)
    ]
