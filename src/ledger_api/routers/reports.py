from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Query

from ledger_api.db import SessionDep
from ledger_api.money import format_minor_units
from ledger_api.schemas import TrialBalance, TrialBalanceRow, TrialBalanceTotal
from ledger_api.services import reports as service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/trial-balance", summary="Trial balance, optionally as of a date")
def trial_balance(
    session: SessionDep,
    as_of: Annotated[
        dt.date | None, Query(description="Include entries dated on or before this day.")
    ] = None,
) -> TrialBalance:
    """Each account's net balance in the debit or credit column. Totals are grouped by
    currency because amounts in different currencies cannot be added together."""
    rows: list[TrialBalanceRow] = []
    debit_totals: dict[str, int] = defaultdict(int)
    credit_totals: dict[str, int] = defaultdict(int)
    for line in service.trial_balance(session, as_of=as_of):
        net = line.net_minor
        debit, credit = max(net, 0), max(-net, 0)
        debit_totals[line.currency] += debit
        credit_totals[line.currency] += credit
        rows.append(
            TrialBalanceRow(
                account_id=line.account_id,
                code=line.code,
                name=line.name,
                type=line.type,
                currency=line.currency,
                debit=format_minor_units(debit, line.currency),
                credit=format_minor_units(credit, line.currency),
            )
        )
    totals = [
        TrialBalanceTotal(
            currency=cur,
            debit=format_minor_units(debit_totals[cur], cur),
            credit=format_minor_units(credit_totals[cur], cur),
            difference=format_minor_units(debit_totals[cur] - credit_totals[cur], cur),
        )
        for cur in sorted(debit_totals)
    ]
    balanced = all(debit_totals[cur] == credit_totals[cur] for cur in debit_totals)
    return TrialBalance(as_of=as_of, balanced=balanced, rows=rows, totals=totals)
