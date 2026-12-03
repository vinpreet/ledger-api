"""Property-style tests: whatever valid entries are posted, the books stay balanced."""

from __future__ import annotations

import itertools
import random
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ledger_api.money import to_minor_units
from tests.conftest import AccountFactory

ACCOUNT_TYPES = ["asset", "liability", "equity", "income", "expense"]


def _split(total: int, parts: int, rng: random.Random) -> list[int]:
    """Split ``total`` minor units into ``parts`` positive integers."""
    cuts = sorted(rng.sample(range(1, total), parts - 1)) if parts > 1 else []
    bounds = [0, *cuts, total]
    return [b - a for a, b in itertools.pairwise(bounds)]


def _cents(minor: int) -> str:
    return f"{minor // 100}.{minor % 100:02d}"


def _assert_books_balance(client: TestClient, account_ids: list[int]) -> None:
    tb = client.get("/reports/trial-balance").json()
    assert tb["balanced"] is True
    for total in tb["totals"]:
        assert total["debit"] == total["credit"]
        assert total["difference"] == "0.00"
    # Independent check: the signed sum of every account's net position is zero.
    net = 0
    for account_id in account_ids:
        bal = client.get(f"/accounts/{account_id}/balance").json()
        net += to_minor_units(bal["debits"], "USD") - to_minor_units(bal["credits"], "USD")
    assert net == 0


@st.composite
def balanced_entries(draw: Any, n_accounts: int) -> dict[str, Any]:
    n_debits = draw(st.integers(1, 4))
    debits = draw(st.lists(st.integers(1, 5_000_000), min_size=n_debits, max_size=n_debits))
    total = sum(debits)
    n_credits = draw(st.integers(1, min(4, total)))
    credits = _split(total, n_credits, random.Random(draw(st.integers(0, 2**32))))
    pick = st.integers(0, n_accounts - 1)
    lines = [{"idx": draw(pick), "debit": _cents(d)} for d in debits]
    lines += [{"idx": draw(pick), "credit": _cents(c)} for c in credits]
    if len(lines) < 2:  # pragma: no cover - n_debits + n_credits >= 2 always
        raise AssertionError
    return {
        "day": draw(st.integers(1, 28)),
        "lines": draw(st.permutations(lines)),
        "reverse": draw(st.booleans()),
    }


@pytest.fixture
def accounts(make_account: AccountFactory) -> list[int]:
    return [make_account(type=t)["id"] for t in ACCOUNT_TYPES * 2]


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(spec=balanced_entries(n_accounts=len(ACCOUNT_TYPES) * 2))
def test_trial_balance_stays_zero_for_random_entries(
    client: TestClient, accounts: list[int], spec: dict[str, Any]
) -> None:
    # The fixture's database is shared across examples on purpose: the invariant
    # must hold for the cumulative ledger, not just for one entry at a time.
    lines = []
    for line in spec["lines"]:
        side = "debit" if "debit" in line else "credit"
        lines.append({"account_id": accounts[line["idx"]], side: line[side]})
    response = client.post("/entries", json={"date": f"2026-11-{spec['day']:02d}", "lines": lines})
    assert response.status_code == 201, response.text
    if spec["reverse"]:
        assert client.post(f"/entries/{response.json()['id']}/reverse").status_code == 201
    _assert_books_balance(client, accounts)


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    spec=balanced_entries(n_accounts=len(ACCOUNT_TYPES) * 2),
    skew=st.integers(-1_000, 1_000).filter(bool),
)
def test_unbalanced_random_entries_are_rejected_and_leave_no_trace(
    client: TestClient, accounts: list[int], spec: dict[str, Any], skew: int
) -> None:
    before = client.get("/reports/trial-balance").json()
    lines = [
        {"account_id": accounts[line["idx"]], "debit": line["debit"]}
        if "debit" in line
        else {"account_id": accounts[line["idx"]], "credit": line["credit"]}
        for line in spec["lines"]
    ]
    # Skew one line by a non-zero number of cents, keeping it positive.
    target = lines[0]
    side = "debit" if "debit" in target else "credit"
    minor = to_minor_units(target[side], "USD")
    target[side] = _cents(minor + skew if minor + skew > 0 else minor + abs(skew))
    response = client.post("/entries", json={"date": "2026-11-15", "lines": lines})
    assert response.status_code == 422
    assert response.json()["type"] == "/problems/unbalanced-entry"
    assert client.get("/reports/trial-balance").json() == before


@pytest.mark.parametrize("seed", range(5))
def test_seeded_random_ledger_with_reversals(
    client: TestClient, accounts: list[int], seed: int
) -> None:
    rng = random.Random(seed)
    posted: list[int] = []
    for _ in range(40):
        total = rng.randint(1, 2_000_000)
        debit_parts = _split(total, rng.randint(1, min(3, total)), rng)
        credit_parts = _split(total, rng.randint(1, min(3, total)), rng)
        lines = [{"account_id": rng.choice(accounts), "debit": _cents(p)} for p in debit_parts]
        lines += [{"account_id": rng.choice(accounts), "credit": _cents(p)} for p in credit_parts]
        rng.shuffle(lines)
        day = rng.randint(1, 28)
        response = client.post("/entries", json={"date": f"2026-11-{day:02d}", "lines": lines})
        assert response.status_code == 201, response.text
        posted.append(response.json()["id"])
        if posted and rng.random() < 0.25:
            victim = posted.pop(rng.randrange(len(posted)))
            assert client.post(f"/entries/{victim}/reverse").status_code == 201

        as_of = f"2026-11-{rng.randint(1, 28):02d}"
        tb = client.get("/reports/trial-balance", params={"as_of": as_of}).json()
        assert all(t["debit"] == t["credit"] for t in tb["totals"])
    _assert_books_balance(client, accounts)
