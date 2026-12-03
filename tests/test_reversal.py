from fastapi.testclient import TestClient

from tests.conftest import AccountFactory, EntryPoster, assert_problem


def test_reversal_mirrors_lines_and_links_entries(
    client: TestClient, make_account: AccountFactory, post_entry: EntryPoster
) -> None:
    cash, revenue, tax = make_account(), make_account(type="income"), make_account(type="liability")
    original = post_entry(
        [
            (cash["id"], "debit", "108.00"),
            (revenue["id"], "credit", "100"),
            (tax["id"], "credit", "8"),
        ],
        date="2026-11-10",
        memo="Invoice 1007",
    )
    response = client.post(f"/entries/{original['id']}/reverse")
    assert response.status_code == 201
    reversal = response.json()

    assert reversal["reverses_id"] == original["id"]
    assert reversal["date"] == "2026-11-10"
    assert reversal["memo"] == f"Reversal of entry #{original['id']}"
    assert [(ln["account_id"], ln["debit"], ln["credit"]) for ln in reversal["lines"]] == [
        (ln["account_id"], ln["credit"], ln["debit"]) for ln in original["lines"]
    ]
    refreshed = client.get(f"/entries/{original['id']}").json()
    assert refreshed["reversed_by_id"] == reversal["id"]
    assert refreshed["lines"] == original["lines"]


def test_reversal_brings_balances_back_to_zero(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "75.25"), (revenue, "credit", "75.25")])
    assert client.get(f"/accounts/{cash}/balance").json()["balance"] == "75.25"

    client.post(f"/entries/{entry['id']}/reverse", json={"date": "2026-11-20"})

    for account in (cash, revenue):
        balance = client.get(f"/accounts/{account}/balance").json()
        assert balance["balance"] == "0.00"
        assert balance["debits"] == balance["credits"] == "75.25"


def test_custom_date_and_memo(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "1"), (revenue, "credit", "1")], date="2026-11-01")
    response = client.post(
        f"/entries/{entry['id']}/reverse", json={"date": "2026-12-01", "memo": "Posted in error"}
    )
    assert response.json()["date"] == "2026-12-01"
    assert response.json()["memo"] == "Posted in error"


def test_cannot_reverse_twice(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "1"), (revenue, "credit", "1")])
    first = client.post(f"/entries/{entry['id']}/reverse")
    body = assert_problem(client.post(f"/entries/{entry['id']}/reverse"), 409, "already-reversed")
    assert body["reversed_by_id"] == first.json()["id"]


def test_cannot_reverse_a_reversal(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "1"), (revenue, "credit", "1")])
    reversal = client.post(f"/entries/{entry['id']}/reverse").json()
    assert_problem(client.post(f"/entries/{reversal['id']}/reverse"), 422, "invalid-reversal")


def test_reversal_cannot_predate_original(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    entry = post_entry([(cash, "debit", "1"), (revenue, "credit", "1")], date="2026-11-15")
    response = client.post(f"/entries/{entry['id']}/reverse", json={"date": "2026-11-14"})
    assert_problem(response, 422, "invalid-reversal")


def test_reverse_missing_entry(client: TestClient) -> None:
    assert_problem(client.post("/entries/9999/reverse"), 404, "not-found")
