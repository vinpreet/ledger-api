from fastapi.testclient import TestClient

from tests.conftest import AccountFactory, EntryPoster, assert_problem


def test_create_account(client: TestClient) -> None:
    response = client.post(
        "/accounts", json={"code": "1000", "name": "Cash at Bank", "type": "asset"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "1000"
    assert body["currency"] == "USD"
    assert body["normal_balance"] == "debit"
    assert response.headers["location"] == f"/accounts/{body['id']}"


def test_liability_has_credit_normal_balance(make_account: AccountFactory) -> None:
    assert make_account(type="liability")["normal_balance"] == "credit"
    assert make_account(type="expense")["normal_balance"] == "debit"


def test_duplicate_code_is_conflict(client: TestClient, make_account: AccountFactory) -> None:
    make_account(code="1000")
    response = client.post("/accounts", json={"code": "1000", "name": "Again", "type": "asset"})
    assert_problem(response, 409, "duplicate-account-code")


def test_invalid_type_and_currency_are_rejected(client: TestClient) -> None:
    bad_type = client.post("/accounts", json={"code": "9", "name": "X", "type": "revenue"})
    body = assert_problem(bad_type, 422, "validation-error")
    assert any(err["loc"][-1] == "type" for err in body["errors"])

    bad_currency = client.post(
        "/accounts", json={"code": "9", "name": "X", "type": "asset", "currency": "usd"}
    )
    assert_problem(bad_currency, 422, "validation-error")


def test_get_missing_account_is_problem_json(client: TestClient) -> None:
    body = assert_problem(client.get("/accounts/999"), 404, "not-found")
    assert body["instance"] == "/accounts/999"


def test_list_accounts_sorted_and_filtered(
    client: TestClient, make_account: AccountFactory
) -> None:
    make_account(code="4000", type="income")
    make_account(code="1000", type="asset")
    make_account(code="2000", type="liability")
    codes = [a["code"] for a in client.get("/accounts").json()]
    assert codes == ["1000", "2000", "4000"]
    income = client.get("/accounts", params={"type": "income"}).json()
    assert [a["code"] for a in income] == ["4000"]


def test_update_account(client: TestClient, make_account: AccountFactory) -> None:
    account = make_account(code="1000", name="Cash")
    response = client.patch(f"/accounts/{account['id']}", json={"name": "Operating Cash"})
    assert response.status_code == 200
    assert response.json()["name"] == "Operating Cash"
    assert response.json()["code"] == "1000"


def test_update_cannot_change_type_or_steal_code(
    client: TestClient, make_account: AccountFactory
) -> None:
    make_account(code="1000")
    other = make_account(code="1001")
    assert_problem(client.patch(f"/accounts/{other['id']}", json={"type": "expense"}), 422)
    assert_problem(
        client.patch(f"/accounts/{other['id']}", json={"code": "1000"}),
        409,
        "duplicate-account-code",
    )


def test_delete_unused_account(client: TestClient, make_account: AccountFactory) -> None:
    account = make_account()
    assert client.delete(f"/accounts/{account['id']}").status_code == 204
    assert_problem(client.get(f"/accounts/{account['id']}"), 404)


def test_cannot_delete_account_with_postings(
    client: TestClient, cash_and_revenue: tuple[int, int], post_entry: EntryPoster
) -> None:
    cash, revenue = cash_and_revenue
    post_entry([(cash, "debit", "10.00"), (revenue, "credit", "10.00")])
    body = assert_problem(client.delete(f"/accounts/{cash}"), 409, "account-has-postings")
    assert body["account_id"] == cash
    assert client.get(f"/accounts/{cash}").status_code == 200
