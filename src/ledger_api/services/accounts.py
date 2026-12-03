from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledger_api.errors import AccountHasPostings, DuplicateAccountCode, NotFound
from ledger_api.models import Account, AccountType, JournalEntry, JournalLine
from ledger_api.schemas import AccountCreate, AccountUpdate


def get_account(session: Session, account_id: int) -> Account:
    account = session.get(Account, account_id)
    if account is None:
        raise NotFound(f"Account {account_id} does not exist.")
    return account


def list_accounts(session: Session, *, type_: AccountType | None = None) -> Sequence[Account]:
    stmt = select(Account).order_by(Account.code)
    if type_ is not None:
        stmt = stmt.where(Account.type == type_)
    return session.scalars(stmt).all()


def _commit_or_duplicate(session: Session, code: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateAccountCode(f"An account with code {code!r} already exists.") from exc


def create_account(session: Session, data: AccountCreate) -> Account:
    account = Account(code=data.code, name=data.name, type=data.type, currency=data.currency)
    session.add(account)
    _commit_or_duplicate(session, data.code)
    return account


def update_account(session: Session, account_id: int, data: AccountUpdate) -> Account:
    account = get_account(session, account_id)
    if data.code is not None:
        account.code = data.code
    if data.name is not None:
        account.name = data.name
    _commit_or_duplicate(session, account.code)
    return account


def has_postings(session: Session, account_id: int) -> bool:
    return bool(session.scalar(select(exists().where(JournalLine.account_id == account_id))))


def delete_account(session: Session, account_id: int) -> None:
    account = get_account(session, account_id)
    if has_postings(session, account_id):
        raise AccountHasPostings(
            f"Account {account.code} has postings and cannot be deleted.",
            account_id=account_id,
        )
    session.delete(account)
    session.commit()


@dataclass(frozen=True, slots=True)
class BalanceTotals:
    account: Account
    debit_minor: int
    credit_minor: int

    @property
    def natural_minor(self) -> int:
        """Balance expressed on the account's normal side."""
        net = self.debit_minor - self.credit_minor
        return net if self.account.type.normal_balance == "debit" else -net


def account_balance(
    session: Session, account_id: int, *, as_of: dt.date | None = None
) -> BalanceTotals:
    account = get_account(session, account_id)
    stmt = (
        select(
            func.coalesce(func.sum(JournalLine.debit_minor), 0),
            func.coalesce(func.sum(JournalLine.credit_minor), 0),
        )
        .join(JournalEntry, JournalLine.entry_id == JournalEntry.id)
        .where(JournalLine.account_id == account_id)
    )
    if as_of is not None:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    debit, credit = session.execute(stmt).one()
    return BalanceTotals(account=account, debit_minor=int(debit), credit_minor=int(credit))
