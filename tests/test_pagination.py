import pytest
from fastapi.testclient import TestClient

from tests.conftest import AccountFactory, EntryPoster, assert_problem


@pytest.fixture
def ledger(make_account: AccountFactory, post_entry: EntryPoster) -> dict[str, int]:
    """Twelve entries over six days, posted out of date order."""
    cash, sales, rent = make_account(), make_account(type="income"), make_account(type="expense")
    for i, day in enumerate([5, 1, 3, 1, 6, 2, 4, 3, 5, 2, 6, 4]):
        if i % 3 == 0:
            lines = [(rent["id"], "debit", f"{i + 1}.00"), (cash["id"], "credit", f"{i + 1}.00")]
        else:
            lines = [(cash["id"], "debit", f"{i + 1}.00"), (sales["id"], "credit", f"{i + 1}.00")]
        post_entry(lines, date=f"2026-11-{day:02d}", memo=f"entry {i}")
    return {"cash": cash["id"], "sales": sales["id"], "rent": rent["id"]}


def _all_pages(client: TestClient, **params: object) -> list[list[dict]]:
    pages, cursor = [], None
    while True:
        query = {**params, **({"cursor": cursor} if cursor else {})}
        body = client.get("/entries", params=query).json()
        pages.append(body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            return pages


def test_cursor_pages_cover_every_entry_once_in_order(
    client: TestClient, ledger: dict[str, int]
) -> None:
    pages = _all_pages(client, limit=5)
    assert [len(p) for p in pages] == [5, 5, 2]
    items = [entry for page in pages for entry in page]
    keys = [(e["date"], e["id"]) for e in items]
    assert keys == sorted(keys)
    assert len({e["id"] for e in items}) == 12


def test_exact_page_boundary_has_no_empty_trailing_page(
    client: TestClient, ledger: dict[str, int]
) -> None:
    assert [len(p) for p in _all_pages(client, limit=6)] == [6, 6]


def test_new_entries_do_not_shift_later_pages(
    client: TestClient, ledger: dict[str, int], post_entry: EntryPoster
) -> None:
    first = client.get("/entries", params={"limit": 4}).json()
    # Insert an entry that sorts before the cursor; offset pagination would repeat an item.
    post_entry(
        [(ledger["cash"], "debit", "9"), (ledger["sales"], "credit", "9")], date="2026-10-31"
    )
    second = client.get("/entries", params={"limit": 4, "cursor": first["next_cursor"]}).json()
    first_ids = {e["id"] for e in first["items"]}
    assert first_ids.isdisjoint(e["id"] for e in second["items"])


def test_filter_by_date_range(client: TestClient, ledger: dict[str, int]) -> None:
    items = [
        e
        for page in _all_pages(client, from_date="2026-11-02", to_date="2026-11-03", limit=3)
        for e in page
    ]
    assert len(items) == 4
    assert {e["date"] for e in items} == {"2026-11-02", "2026-11-03"}


def test_filter_by_account(client: TestClient, ledger: dict[str, int]) -> None:
    rent_entries = client.get("/entries", params={"account_id": ledger["rent"]}).json()["items"]
    assert len(rent_entries) == 4
    assert all(any(ln["account_id"] == ledger["rent"] for ln in e["lines"]) for e in rent_entries)
    sales_entries = client.get("/entries", params={"account_id": ledger["sales"]}).json()["items"]
    assert len(sales_entries) == 8


def test_invalid_cursor(client: TestClient, ledger: dict[str, int]) -> None:
    assert_problem(client.get("/entries", params={"cursor": "not-a-cursor"}), 400, "invalid-cursor")


@pytest.mark.parametrize("limit", [0, 201, -1])
def test_limit_bounds(client: TestClient, limit: int) -> None:
    assert_problem(client.get("/entries", params={"limit": limit}), 422, "validation-error")
