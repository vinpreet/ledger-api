"""Domain errors and their RFC 7807 (problem+json) representation."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any, ClassVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_BASE = "/problems/"

logger = logging.getLogger(__name__)


class LedgerError(Exception):
    """Base class for errors that map onto a specific problem type."""

    status: ClassVar[int] = 400
    slug: ClassVar[str] = "bad-request"
    title: ClassVar[str] = "Bad request"

    def __init__(self, detail: str, **extensions: Any) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extensions = extensions


class NotFound(LedgerError):
    status, slug, title = 404, "not-found", "Resource not found"


class InvalidCursor(LedgerError):
    status, slug, title = 400, "invalid-cursor", "Invalid pagination cursor"


class InvalidAmount(LedgerError):
    status, slug, title = 422, "invalid-amount", "Invalid amount"


class UnknownAccount(LedgerError):
    status, slug, title = 422, "unknown-account", "Unknown account"


class UnbalancedEntry(LedgerError):
    status, slug, title = 422, "unbalanced-entry", "Entry does not balance"


class MixedCurrency(LedgerError):
    status, slug, title = 422, "mixed-currency", "Entry mixes currencies"


class InvalidReversal(LedgerError):
    status, slug, title = 422, "invalid-reversal", "Invalid reversal"


class DuplicateAccountCode(LedgerError):
    status, slug, title = 409, "duplicate-account-code", "Account code already exists"


class AccountHasPostings(LedgerError):
    status, slug, title = 409, "account-has-postings", "Account has postings"


class AlreadyReversed(LedgerError):
    status, slug, title = 409, "already-reversed", "Entry already reversed"


class IdempotencyKeyReused(LedgerError):
    status, slug, title = 409, "idempotency-key-reused", "Idempotency key reused"


class ImmutableEntryError(LedgerError):
    status, slug, title = 409, "entry-immutable", "Posted entries are immutable"


def problem_response(
    *,
    status: int,
    title: str,
    detail: str | None = None,
    slug: str | None = None,
    instance: str | None = None,
    headers: dict[str, str] | None = None,
    **extensions: Any,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": PROBLEM_TYPE_BASE + slug if slug else "about:blank",
        "title": title,
        "status": status,
    }
    if detail is not None:
        body["detail"] = detail
    if instance is not None:
        body["instance"] = instance
    body.update(extensions)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


async def _ledger_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, LedgerError)
    return problem_response(
        status=exc.status,
        title=exc.title,
        detail=exc.detail,
        slug=exc.slug,
        instance=request.url.path,
        **exc.extensions,
    )


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in exc.errors()
    ]
    return problem_response(
        status=422,
        title="Request validation failed",
        detail="One or more fields are invalid.",
        slug="validation-error",
        instance=request.url.path,
        errors=errors,
    )


async def _http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    title = HTTPStatus(exc.status_code).phrase
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail != title else None
    return problem_response(
        status=exc.status_code,
        title=title,
        detail=detail,
        instance=request.url.path,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return problem_response(
        status=500,
        title="Internal Server Error",
        instance=request.url.path,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(LedgerError, _ledger_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)


# Reusable OpenAPI fragment for documenting problem responses on routes.
PROBLEM_SCHEMA: dict[str, Any] = {
    "content": {
        PROBLEM_MEDIA_TYPE: {
            "schema": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "title": {"type": "string"},
                    "status": {"type": "integer"},
                    "detail": {"type": "string"},
                    "instance": {"type": "string"},
                },
                "required": ["type", "title", "status"],
            }
        }
    }
}


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {"description": HTTPStatus(status).phrase, **PROBLEM_SCHEMA} for status in statuses
    }
