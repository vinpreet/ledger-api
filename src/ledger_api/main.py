"""Application factory.

Run with ``uvicorn --factory ledger_api.main:create_app``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ledger_api import __version__
from ledger_api.config import Settings
from ledger_api.db import create_engine_from_url, make_session_factory
from ledger_api.errors import install_error_handlers
from ledger_api.models import Base
from ledger_api.routers import accounts, entries, health, reports

DESCRIPTION = """
A double-entry bookkeeping service.

* **Accounts** form the chart of accounts (asset, liability, equity, income, expense).
* **Journal entries** must balance and stay in one currency. Once posted they are
  immutable; corrections are made with `POST /entries/{id}/reverse`.
* **Money** is sent and returned as decimal strings and stored as integer minor units.
* **Errors** are [RFC 7807](https://www.rfc-editor.org/rfc/rfc7807) `application/problem+json`.
* `POST /entries` honours an `Idempotency-Key` header so retries are safe.
"""

TAGS = [
    {"name": "accounts", "description": "Chart of accounts and balances."},
    {"name": "entries", "description": "Posting, listing and reversing journal entries."},
    {"name": "reports", "description": "Financial reports."},
    {"name": "health", "description": "Operational endpoints."},
]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = create_engine_from_url(settings.database_url, echo=settings.sql_echo)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Small service, no migrations yet: create missing tables on start-up.
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="Ledger API",
        version=__version__,
        description=DESCRIPTION,
        openapi_tags=TAGS,
        license_info={"name": "MIT", "identifier": "MIT"},
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    install_error_handlers(app)
    for module in (accounts, entries, reports, health):
        app.include_router(module.router)
    return app
