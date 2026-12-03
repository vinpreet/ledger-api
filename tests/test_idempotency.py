from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import assert_problem


def _body(cash: int, revenue: int, amount: str = "50.00", memo: str = "sale") -> dict[str, Any]:
    return {
        "date": "2026-11-05",
        "memo": memo,
        "lines": [
            {"account_id": cash, "debit": amount},
            {"account_id": revenue, "credit": amount},
        ],
    }


def test_replay_returns_original_entry(
    client: TestClient, cash_and_revenue: tuple[int, int]
) -> None:
    body = _body(*cash_and_revenue)
    headers = {"Idempotency-Key": "order-7f3a"}

    first = client.post("/entries", json=body, headers=headers)
    second = client.post("/entries", json=body, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.headers["idempotent-replayed"] == "true"
    assert "idempotent-replayed" not in first.headers
    assert second.json() == first.json()
    assert len(client.get("/entries").json()["items"]) == 1


def test_same_key_different_body_is_conflict(
    client: TestClient, cash_and_revenue: tuple[int, int]
) -> None:
    headers = {"Idempotency-Key": "order-7f3a"}
    first = client.post("/entries", json=_body(*cash_and_revenue), headers=headers)
    response = client.post(
        "/entries", json=_body(*cash_and_revenue, amount="51.00"), headers=headers
    )
    body = assert_problem(response, 409, "idempotency-key-reused")
    assert body["entry_id"] == first.json()["id"]
    assert len(client.get("/entries").json()["items"]) == 1


def test_equivalent_amount_spelling_counts_as_same_body(
    client: TestClient, cash_and_revenue: tuple[int, int]
) -> None:
    headers = {"Idempotency-Key": "k-1"}
    first = client.post("/entries", json=_body(*cash_and_revenue, amount="50"), headers=headers)
    again = client.post("/entries", json=_body(*cash_and_revenue, amount="50.00"), headers=headers)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["id"] == first.json()["id"]


def test_distinct_keys_create_distinct_entries(
    client: TestClient, cash_and_revenue: tuple[int, int]
) -> None:
    body = _body(*cash_and_revenue)
    a = client.post("/entries", json=body, headers={"Idempotency-Key": "a"})
    b = client.post("/entries", json=body, headers={"Idempotency-Key": "b"})
    c = client.post("/entries", json=body)  # no key: never deduplicated
    d = client.post("/entries", json=body)
    assert {r.status_code for r in (a, b, c, d)} == {201}
    assert len({r.json()["id"] for r in (a, b, c, d)}) == 4


def test_rejected_request_does_not_consume_key(
    client: TestClient, cash_and_revenue: tuple[int, int]
) -> None:
    cash, revenue = cash_and_revenue
    headers = {"Idempotency-Key": "retry-me"}
    bad = _body(cash, revenue)
    bad["lines"][1]["credit"] = "49.00"
    assert_problem(client.post("/entries", json=bad, headers=headers), 422, "unbalanced-entry")

    good = client.post("/entries", json=_body(cash, revenue), headers=headers)
    assert good.status_code == 201


def test_overlong_key_is_rejected(client: TestClient, cash_and_revenue: tuple[int, int]) -> None:
    response = client.post(
        "/entries", json=_body(*cash_and_revenue), headers={"Idempotency-Key": "x" * 256}
    )
    assert_problem(response, 422, "validation-error")
