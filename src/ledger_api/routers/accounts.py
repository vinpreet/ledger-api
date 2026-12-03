from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from ledger_api.db import SessionDep
from ledger_api.errors import problem_responses
from ledger_api.models import AccountType
from ledger_api.money import format_minor_units
from ledger_api.schemas import AccountBalance, AccountCreate, AccountOut, AccountUpdate
from ledger_api.services import accounts as service

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(409, 422),
    summary="Create an account",
)
def create_account(payload: AccountCreate, session: SessionDep, response: Response) -> AccountOut:
    account = service.create_account(session, payload)
    response.headers["Location"] = f"/accounts/{account.id}"
    return AccountOut.from_model(account)


@router.get("", summary="List the chart of accounts")
def list_accounts(
    session: SessionDep,
    type: Annotated[AccountType | None, Query(description="Only accounts of this type.")] = None,
) -> list[AccountOut]:
    return [AccountOut.from_model(a) for a in service.list_accounts(session, type_=type)]


@router.get("/{account_id}", responses=problem_responses(404), summary="Get an account")
def get_account(account_id: int, session: SessionDep) -> AccountOut:
    return AccountOut.from_model(service.get_account(session, account_id))


@router.patch(
    "/{account_id}",
    responses=problem_responses(404, 409, 422),
    summary="Rename or re-code an account",
)
def update_account(account_id: int, payload: AccountUpdate, session: SessionDep) -> AccountOut:
    return AccountOut.from_model(service.update_account(session, account_id, payload))


@router.delete(
    "/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=problem_responses(404, 409),
    summary="Delete an account that has no postings",
)
def delete_account(account_id: int, session: SessionDep) -> Response:
    service.delete_account(session, account_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{account_id}/balance",
    responses=problem_responses(404, 422),
    summary="Account balance, optionally as of a date",
)
def get_balance(
    account_id: int,
    session: SessionDep,
    as_of: Annotated[
        dt.date | None, Query(description="Include entries dated on or before this day.")
    ] = None,
) -> AccountBalance:
    totals = service.account_balance(session, account_id, as_of=as_of)
    account = totals.account
    return AccountBalance(
        account_id=account.id,
        code=account.code,
        currency=account.currency,
        as_of=as_of,
        debits=format_minor_units(totals.debit_minor, account.currency),
        credits=format_minor_units(totals.credit_minor, account.currency),
        balance=format_minor_units(totals.natural_minor, account.currency),
        normal_balance=account.type.normal_balance,  # type: ignore[arg-type]
    )
