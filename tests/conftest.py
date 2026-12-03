"""Shared fixtures.

Tests run against an in-memory SQLite database by default. Set TEST_DATABASE_URL
(e.g. ``postgresql+psycopg://ledger:ledger@localhost/ledger_test``) to run the same
suite against Postgres; tables are dropped before and after each test.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ledger_api.config import Settings
from ledger_api.main import create_app
from ledger_api.models import Base

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")


def make_client(database_url: str = TEST_DATABASE_URL) -> TestClient:
    return TestClient(create_app(Settings(database_url=database_url)))


@pytest.fixture
def client() -> Iterator[TestClient]:
    test_client = make_client()
    engine = test_client.app.state.engine  # type: ignore[attr-defined]
    Base.metadata.drop_all(engine)
    with test_client:
        yield test_client
    Base.metadata.drop_all(engine)
    engine.dispose()


AccountFactory = Callable[..., dict[str, Any]]
EntryPoster = Callable[..., dict[str, Any]]


@pytest.fixture
def make_account(client: TestClient) -> AccountFactory:
    counter = iter(range(1, 10_000))

    def _make(
        type: str = "asset", currency: str = "USD", code: str | None = None, name: str = ""
    ) -> dict[str, Any]:
        code = code or f"{next(counter):04d}"
        response = client.post(
            "/accounts",
            json={
                "code": code,
                "name": name or f"Account {code}",
                "type": type,
                "currency": currency,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _make


@pytest.fixture
def post_entry(client: TestClient) -> EntryPoster:
    def _post(
        lines: list[tuple[int, str, str]],
        *,
        date: str = "2026-11-02",
        memo: str = "test entry",
        expect: int = 201,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body = {
            "date": date,
            "memo": memo,
            "lines": [{"account_id": acc, side: amount} for acc, side, amount in lines],
        }
        response = client.post("/entries", json=body, headers=headers)
        assert response.status_code == expect, response.text
        return response.json()

    return _post


@pytest.fixture
def cash_and_revenue(make_account: AccountFactory) -> tuple[int, int]:
    cash = make_account(type="asset", code="1000", name="Cash")
    revenue = make_account(type="income", code="4000", name="Sales")
    return cash["id"], revenue["id"]


def assert_problem(response: Any, status: int, slug: str | None = None) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == status
    assert "title" in body
    if slug is not None:
        assert body["type"] == f"/problems/{slug}"
    return body
