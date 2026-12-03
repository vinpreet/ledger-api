from fastapi.testclient import TestClient

from tests.conftest import AccountFactory, EntryPoster, assert_problem


def test_balance_uses_normal_side(
    client: TestClient, make_account: AccountFactory, post_entry: EntryPoster
) -> None:
    cash, loan = make_account(type="asset"), make_account(type="liability")
    post_entry([(cash["id"], "debit", "5000.00"), (loan["id"], "credit", "5000.00")])
    post_entry([(loan["id"], "debit", "250.00"), (cash["id"], "credit", "250.00")])

    cash_balance = client.get(f"/accounts/{cash['id']}/balance").json()
    assert cash_balance == {
        "account_id": cash["id"],
        "code": cash["code"],
        "currency": "USD",
        "as_of": None,
        "debits": "5000.00",
        "credits": "250.00",
        "balance": "4750.00",
        "normal_balance": "debit",
    }
    loan_balance = client.get(f"/accounts/{loan['id']}/balance").json()
    assert loan_balance["balance"] == "4750.00"
    assert loan_balance["normal_balance"] == "credit"


def test_balance_as_of_excludes_later_entries(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    post_entry([(cash, "debit", "10"), (revenue, "credit", "10")], date="2026-11-01")
    post_entry([(cash, "debit", "20"), (revenue, "credit", "20")], date="2026-11-15")

    def balance(as_of: str) -> str:
        return client.get(f"/accounts/{cash}/balance", params={"as_of": as_of}).json()["balance"]

    assert balance("2026-10-31") == "0.00"
    assert balance("2026-11-01") == "10.00"
    assert balance("2026-11-14") == "10.00"
    assert balance("2026-11-15") == "30.00"


def test_balance_of_missing_account(client: TestClient) -> None:
    assert_problem(client.get("/accounts/77/balance"), 404, "not-found")


def test_trial_balance_of_empty_ledger(client: TestClient) -> None:
    body = client.get("/reports/trial-balance").json()
    assert body == {"as_of": None, "balanced": True, "rows": [], "totals": []}


def test_trial_balance_sums_to_zero_per_currency(
    client: TestClient, make_account: AccountFactory, post_entry: EntryPoster
) -> None:
    cash, capital = make_account(code="1000"), make_account(code="3000", type="equity")
    rent, eur_bank = (
        make_account(code="6000", type="expense"),
        make_account(code="1010", currency="EUR"),
    )
    eur_sales = make_account(code="4010", type="income", currency="EUR")
    post_entry([(cash["id"], "debit", "1000"), (capital["id"], "credit", "1000")])
    post_entry([(rent["id"], "debit", "400"), (cash["id"], "credit", "400")])
    post_entry([(eur_bank["id"], "debit", "80"), (eur_sales["id"], "credit", "80")])

    body = client.get("/reports/trial-balance").json()
    assert body["balanced"] is True
    rows = {r["code"]: (r["debit"], r["credit"]) for r in body["rows"]}
    assert rows == {
        "1000": ("600.00", "0.00"),
        "3000": ("0.00", "1000.00"),
        "6000": ("400.00", "0.00"),
        "1010": ("80.00", "0.00"),
        "4010": ("0.00", "80.00"),
    }
    assert body["totals"] == [
        {"currency": "EUR", "debit": "80.00", "credit": "80.00", "difference": "0.00"},
        {"currency": "USD", "debit": "1000.00", "credit": "1000.00", "difference": "0.00"},
    ]


def test_trial_balance_as_of(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    post_entry([(cash, "debit", "10"), (revenue, "credit", "10")], date="2026-11-01")
    post_entry([(cash, "debit", "20"), (revenue, "credit", "20")], date="2026-11-15")
    body = client.get("/reports/trial-balance", params={"as_of": "2026-11-10"}).json()
    assert body["as_of"] == "2026-11-10"
    assert body["totals"] == [
        {"currency": "USD", "debit": "10.00", "credit": "10.00", "difference": "0.00"}
    ]
