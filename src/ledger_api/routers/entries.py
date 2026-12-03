from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Body, Header, Query, Response, status

from ledger_api.db import SessionDep
from ledger_api.errors import problem_responses
from ledger_api.schemas import EntryCreate, EntryOut, EntryPage, ReverseRequest
from ledger_api.services import entries as service

router = APIRouter(prefix="/entries", tags=["entries"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "Replay of an earlier request with the same Idempotency-Key."},
        **problem_responses(409, 422),
    },
    summary="Post a journal entry",
)
def create_entry(
    payload: EntryCreate,
    session: SessionDep,
    response: Response,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=255,
            description="Client-chosen key; retries with the same key and body are safe.",
        ),
    ] = None,
) -> EntryOut:
    entry, created = service.create_entry(session, payload, idempotency_key=idempotency_key)
    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    response.headers["Location"] = f"/entries/{entry.id}"
    return EntryOut.from_model(entry)


@router.get("", responses=problem_responses(400, 422), summary="List journal entries")
def list_entries(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(description="`next_cursor` from a previous page.")] = None,
    from_date: Annotated[dt.date | None, Query(description="Inclusive lower bound.")] = None,
    to_date: Annotated[dt.date | None, Query(description="Inclusive upper bound.")] = None,
    account_id: Annotated[
        int | None, Query(description="Only entries with a line on this account.")
    ] = None,
) -> EntryPage:
    entries, next_cursor = service.list_entries(
        session,
        limit=limit,
        cursor=cursor,
        from_date=from_date,
        to_date=to_date,
        account_id=account_id,
    )
    return EntryPage(items=[EntryOut.from_model(e) for e in entries], next_cursor=next_cursor)


@router.get("/{entry_id}", responses=problem_responses(404), summary="Get a journal entry")
def get_entry(entry_id: int, session: SessionDep) -> EntryOut:
    return EntryOut.from_model(service.get_entry(session, entry_id))


@router.post(
    "/{entry_id}/reverse",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(404, 409, 422),
    summary="Reverse a posted entry",
    description="Posts a new entry with every debit and credit swapped. "
    "Posted entries are never edited or deleted; this is how corrections are made.",
)
def reverse_entry(
    entry_id: int,
    session: SessionDep,
    response: Response,
    payload: Annotated[ReverseRequest | None, Body()] = None,
) -> EntryOut:
    reversal = service.reverse_entry(session, entry_id, payload or ReverseRequest())
    response.headers["Location"] = f"/entries/{reversal.id}"
    return EntryOut.from_model(reversal)
