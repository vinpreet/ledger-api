from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ledger_api import __version__
from ledger_api.db import SessionDep
from ledger_api.schemas import Health

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness and database connectivity")
def health(session: SessionDep, response: Response) -> Health:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Health(status="degraded", database="unavailable", version=__version__)
    return Health(status="ok", database="ok", version=__version__)
