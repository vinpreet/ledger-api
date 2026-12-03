"""SQLAlchemy 2.0 ORM models."""

from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    String,
    Text,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

from ledger_api.errors import ImmutableEntryError


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    pass


class AccountType(enum.StrEnum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"

    @property
    def normal_balance(self) -> str:
        """The side on which this account type normally carries its balance."""
        return "debit" if self in (AccountType.ASSET, AccountType.EXPENSE) else "credit"


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[AccountType] = mapped_column(
        Enum(
            AccountType,
            native_enum=False,
            length=16,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        )
    )
    currency: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_date: Mapped[dt.date] = mapped_column(Date, index=True)
    memo: Mapped[str] = mapped_column(Text, default="")
    currency: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # A reversal points at the entry it cancels. UNIQUE guarantees at most one
    # reversal per entry, even under concurrent requests.
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"), unique=True)

    lines: Mapped[list[JournalLine]] = relationship(
        back_populates="entry",
        cascade="all, delete-orphan",
        order_by="JournalLine.id",
        lazy="selectin",
    )
    reversed_by: Mapped[JournalEntry | None] = relationship(
        "JournalEntry",
        primaryjoin="JournalEntry.id == foreign(JournalEntry.reverses_id)",
        remote_side="JournalEntry.reverses_id",
        uselist=False,
        viewonly=True,
        lazy="selectin",
    )


class JournalLine(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit_minor >= 0 AND credit_minor >= 0", name="ck_line_non_negative"),
        CheckConstraint("(debit_minor = 0) <> (credit_minor = 0)", name="ck_line_one_side"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(
        ForeignKey("journal_entries.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    debit_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    credit_minor: Mapped[int] = mapped_column(BigInteger, default=0)

    entry: Mapped[JournalEntry] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship(lazy="selectin")


class IdempotencyKey(Base):
    """Remembers which entry a client-supplied Idempotency-Key produced."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    entry: Mapped[JournalEntry] = relationship()


@event.listens_for(Session, "before_flush")
def _forbid_changes_to_posted_entries(session: Session, _ctx: object, _instances: object) -> None:
    """Defence in depth: the API exposes no update/delete for entries, and the ORM
    refuses to flush one even if application code tries."""
    for obj in session.dirty:
        if isinstance(obj, JournalEntry | JournalLine) and session.is_modified(
            obj, include_collections=False
        ):
            raise ImmutableEntryError(
                "Posted journal entries cannot be modified; post a reversal instead."
            )
    for obj in session.deleted:
        if isinstance(obj, JournalEntry | JournalLine):
            raise ImmutableEntryError(
                "Posted journal entries cannot be deleted; post a reversal instead."
            )
