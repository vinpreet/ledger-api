from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import json
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledger_api.errors import (
    AlreadyReversed,
    IdempotencyKeyReused,
    InvalidAmount,
    InvalidCursor,
    InvalidReversal,
    MixedCurrency,
    NotFound,
    UnbalancedEntry,
    UnknownAccount,
)
from ledger_api.models import Account, IdempotencyKey, JournalEntry, JournalLine
from ledger_api.money import format_minor_units, to_minor_units
from ledger_api.schemas import EntryCreate, LineIn, ReverseRequest

# ------------------------------------------------------------------ reads


def get_entry(session: Session, entry_id: int) -> JournalEntry:
    entry = session.get(JournalEntry, entry_id)
    if entry is None:
        raise NotFound(f"Journal entry {entry_id} does not exist.")
    return entry


def encode_cursor(entry: JournalEntry) -> str:
    raw = f"{entry.entry_date.isoformat()}|{entry.id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[dt.date, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        date_part, id_part = base64.urlsafe_b64decode(padded).decode().split("|")
        return dt.date.fromisoformat(date_part), int(id_part)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InvalidCursor("The pagination cursor is malformed.") from exc


def list_entries(
    session: Session,
    *,
    limit: int,
    cursor: str | None = None,
    from_date: dt.date | None = None,
    to_date: dt.date | None = None,
    account_id: int | None = None,
) -> tuple[Sequence[JournalEntry], str | None]:
    """Keyset pagination ordered by (entry_date, id): stable under concurrent inserts
    and O(limit) per page regardless of how deep the client has paged."""
    stmt = select(JournalEntry).order_by(JournalEntry.entry_date, JournalEntry.id)
    if from_date is not None:
        stmt = stmt.where(JournalEntry.entry_date >= from_date)
    if to_date is not None:
        stmt = stmt.where(JournalEntry.entry_date <= to_date)
    if account_id is not None:
        stmt = stmt.where(
            JournalEntry.id.in_(
                select(JournalLine.entry_id).where(JournalLine.account_id == account_id)
            )
        )
    if cursor is not None:
        after_date, after_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                JournalEntry.entry_date > after_date,
                and_(JournalEntry.entry_date == after_date, JournalEntry.id > after_id),
            )
        )
    rows = session.scalars(stmt.limit(limit + 1)).all()
    if len(rows) > limit:
        return rows[:limit], encode_cursor(rows[limit - 1])
    return rows, None


# ----------------------------------------------------------------- writes


def _canonical_amount(value: str | None) -> str | None:
    return None if value is None else format(Decimal(value).normalize(), "f")


def request_fingerprint(data: EntryCreate) -> str:
    """Hash of the semantic content of a request, so "10" and "10.00" match."""
    payload = {
        "date": data.date.isoformat(),
        "memo": data.memo,
        "lines": [
            {
                "account_id": line.account_id,
                "debit": _canonical_amount(line.debit),
                "credit": _canonical_amount(line.credit),
            }
            for line in data.lines
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_entry(
    session: Session, *, entry_date: dt.date, memo: str, lines: Sequence[LineIn]
) -> JournalEntry:
    """Validate lines against the ledger rules and build an unsaved entry."""
    account_ids = {line.account_id for line in lines}
    accounts = {
        account.id: account
        for account in session.scalars(select(Account).where(Account.id.in_(account_ids)))
    }
    missing = sorted(account_ids - accounts.keys())
    if missing:
        raise UnknownAccount(
            f"Account(s) {', '.join(map(str, missing))} do not exist.", account_ids=missing
        )

    currencies = sorted({account.currency for account in accounts.values()})
    if len(currencies) > 1:
        raise MixedCurrency(
            "All lines of an entry must use accounts in the same currency.",
            currencies=currencies,
        )
    currency = currencies[0]

    built: list[JournalLine] = []
    for index, line in enumerate(lines):
        try:
            debit = to_minor_units(line.debit, currency) if line.debit is not None else 0
            credit = to_minor_units(line.credit, currency) if line.credit is not None else 0
        except InvalidAmount as exc:
            exc.extensions["line"] = index
            raise
        built.append(
            JournalLine(account_id=line.account_id, debit_minor=debit, credit_minor=credit)
        )

    total_debit = sum(line.debit_minor for line in built)
    total_credit = sum(line.credit_minor for line in built)
    if total_debit != total_credit:
        debits = format_minor_units(total_debit, currency)
        credits = format_minor_units(total_credit, currency)
        raise UnbalancedEntry(
            f"Debits ({debits}) must equal credits ({credits}).",
            debits=debits,
            credits=credits,
            currency=currency,
        )
    return JournalEntry(entry_date=entry_date, memo=memo, currency=currency, lines=built)


def _replay(record: IdempotencyKey, fingerprint: str) -> tuple[JournalEntry, bool]:
    if record.request_hash != fingerprint:
        raise IdempotencyKeyReused(
            "This Idempotency-Key was already used with a different request body.",
            entry_id=record.entry_id,
        )
    return record.entry, False


def create_entry(
    session: Session, data: EntryCreate, *, idempotency_key: str | None = None
) -> tuple[JournalEntry, bool]:
    """Post a journal entry. Returns ``(entry, created)``; ``created`` is False when an
    earlier request with the same Idempotency-Key and body is being replayed."""
    fingerprint = request_fingerprint(data) if idempotency_key else ""
    if idempotency_key:
        record = session.get(IdempotencyKey, idempotency_key)
        if record is not None:
            return _replay(record, fingerprint)

    entry = build_entry(session, entry_date=data.date, memo=data.memo, lines=data.lines)
    session.add(entry)
    if idempotency_key:
        session.add(IdempotencyKey(key=idempotency_key, request_hash=fingerprint, entry=entry))
    try:
        session.commit()
    except IntegrityError:
        # Lost a race with a concurrent request using the same key: replay its result.
        session.rollback()
        record = session.get(IdempotencyKey, idempotency_key) if idempotency_key else None
        if record is None:
            raise
        return _replay(record, fingerprint)
    return entry, True


def reverse_entry(session: Session, entry_id: int, data: ReverseRequest) -> JournalEntry:
    """Post the mirror image of an entry, cancelling its effect on every balance."""
    original = get_entry(session, entry_id)
    if original.reverses_id is not None:
        raise InvalidReversal(
            f"Entry {entry_id} is itself a reversal; post a new entry instead.",
        )
    if original.reversed_by is not None:
        raise AlreadyReversed(
            f"Entry {entry_id} was already reversed by entry {original.reversed_by.id}.",
            reversed_by_id=original.reversed_by.id,
        )
    reversal_date = data.date or original.entry_date
    if reversal_date < original.entry_date:
        raise InvalidReversal(
            f"A reversal cannot be dated before the original entry ({original.entry_date})."
        )

    reversal = JournalEntry(
        entry_date=reversal_date,
        memo=data.memo if data.memo is not None else f"Reversal of entry #{original.id}",
        currency=original.currency,
        reverses_id=original.id,
        lines=[
            JournalLine(
                account_id=line.account_id,
                debit_minor=line.credit_minor,
                credit_minor=line.debit_minor,
            )
            for line in original.lines
        ],
    )
    session.add(reversal)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AlreadyReversed(f"Entry {entry_id} was already reversed.") from exc
    return reversal
