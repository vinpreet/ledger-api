import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ledger_api.errors import ImmutableEntryError
from ledger_api.models import JournalEntry
from tests.conftest import AccountFactory, EntryPoster, assert_problem


def test_post_balanced_entry(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry(
        [(cash, "debit", "125.5"), (revenue, "credit", "125.50")],
        date="2026-11-03",
        memo="Invoice 1001",
    )
    assert entry["date"] == "2026-11-03"
    assert entry["currency"] == "USD"
    assert entry["total"] == "125.50"
    assert [(line["debit"], line["credit"]) for line in entry["lines"]] == [
        ("125.50", None),
        (None, "125.50"),
    ]
    assert entry["lines"][0]["account_code"] == "1000"
    assert entry["reverses_id"] is None
    assert entry["reversed_by_id"] is None
    assert client.get(f"/entries/{entry['id']}").json() == entry


def test_multi_line_entry_balances(make_account: AccountFactory, post_entry: EntryPoster) -> None:
    cash, revenue, tax = make_account(), make_account(type="income"), make_account(type="liability")
    entry = post_entry(
        [
            (cash["id"], "debit", "108.00"),
            (revenue["id"], "credit", "100"),
            (tax["id"], "credit", "8"),
        ]
    )
    assert entry["total"] == "108.00"
    assert len(entry["lines"]) == 3


def test_unbalanced_entry_is_rejected(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    response = client.post(
        "/entries",
        json={
            "date": "2026-11-03",
            "lines": [
                {"account_id": cash, "debit": "100.00"},
                {"account_id": revenue, "credit": "99.99"},
            ],
        },
    )
    body = assert_problem(response, 422, "unbalanced-entry")
    assert body["debits"] == "100.00"
    assert body["credits"] == "99.99"
    assert client.get("/entries").json()["items"] == []


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([{"debit": "10"}], id="single-line"),
        pytest.param([{"debit": "10", "credit": "10"}, {"credit": "10"}], id="both-sides"),
        pytest.param([{}, {"credit": "10"}], id="no-side"),
        pytest.param([{"debit": "0"}, {"credit": "0"}], id="zero"),
        pytest.param([{"debit": "-10"}, {"credit": "-10"}], id="negative"),
        pytest.param([{"debit": 10}, {"credit": 10}], id="json-number-not-string"),
        pytest.param([{"debit": "1e3"}, {"credit": "1000"}], id="exponent-notation"),
    ],
)
def test_malformed_lines_are_rejected(
    client: TestClient, cash_and_revenue: tuple[int, int], lines: list[dict]
) -> None:
    cash, revenue = cash_and_revenue
    accounts = [cash, revenue]
    body = {
        "date": "2026-11-03",
        "lines": [{"account_id": accounts[i % 2], **line} for i, line in enumerate(lines)],
    }
    assert_problem(client.post("/entries", json=body), 422, "validation-error")


def test_currency_precision_is_enforced(
    client: TestClient, make_account: AccountFactory, post_entry: EntryPoster
) -> None:
    usd_a, usd_b = make_account(), make_account(type="income")
    response = client.post(
        "/entries",
        json={
            "date": "2026-11-03",
            "lines": [
                {"account_id": usd_a["id"], "debit": "1.005"},
                {"account_id": usd_b["id"], "credit": "1.005"},
            ],
        },
    )
    body = assert_problem(response, 422, "invalid-amount")
    assert body["line"] == 0

    jpy_a, jpy_b = make_account(currency="JPY"), make_account(type="income", currency="JPY")
    entry = post_entry([(jpy_a["id"], "debit", "1500"), (jpy_b["id"], "credit", "1500")])
    assert entry["total"] == "1500"
    assert entry["currency"] == "JPY"


def test_mixed_currencies_are_rejected(client: TestClient, make_account: AccountFactory) -> None:
    usd, eur = make_account(currency="USD"), make_account(type="income", currency="EUR")
    response = client.post(
        "/entries",
        json={
            "date": "2026-11-03",
            "lines": [
                {"account_id": usd["id"], "debit": "10.00"},
                {"account_id": eur["id"], "credit": "10.00"},
            ],
        },
    )
    body = assert_problem(response, 422, "mixed-currency")
    assert body["currencies"] == ["EUR", "USD"]


def test_unknown_account_is_rejected(client: TestClient, cash_and_revenue: tuple[int, int]) -> None:
    cash, _ = cash_and_revenue
    response = client.post(
        "/entries",
        json={
            "date": "2026-11-03",
            "lines": [{"account_id": cash, "debit": "5"}, {"account_id": 424242, "credit": "5"}],
        },
    )
    body = assert_problem(response, 422, "unknown-account")
    assert body["account_ids"] == [424242]


def test_get_missing_entry(client: TestClient) -> None:
    assert_problem(client.get("/entries/31337"), 404, "not-found")


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_entries_cannot_be_edited_over_http(
    client: TestClient,
    cash_and_revenue: tuple[int, int],
    post_entry: EntryPoster,
    method: str,
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "1"), (revenue, "credit", "1")])
    response = client.request(method, f"/entries/{entry['id']}", json={"memo": "edited"})
    assert_problem(response, 405)
    assert client.get(f"/entries/{entry['id']}").json() == entry


def test_orm_refuses_to_modify_or_delete_posted_entries(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    post_entry([(cash, "debit", "1"), (revenue, "credit", "1")])
    session_factory = client.app.state.session_factory  # type: ignore[attr-defined]

    with session_factory() as session:
        entry = session.scalars(select(JournalEntry)).one()
        entry.memo = "tampered"
        with pytest.raises(ImmutableEntryError):
            session.commit()
        session.rollback()

        entry.lines[0].debit_minor = 999
        with pytest.raises(ImmutableEntryError):
            session.commit()
        session.rollback()

        session.delete(entry)
        with pytest.raises(ImmutableEntryError):
            session.commit()

    assert client.get("/entries").json()["items"][0]["memo"] == "test entry"
