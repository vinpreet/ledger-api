import pytest
from fastapi.testclient import TestClient

from ledger_api.config import Settings, normalize_database_url
from ledger_api.seed import CHART_OF_ACCOUNTS, ENTRIES, main, seed
from tests.conftest import TEST_DATABASE_URL, assert_problem


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "ok"


def test_unknown_route_is_problem_json(client: TestClient) -> None:
    assert_problem(client.get("/nope"), 404)


def test_openapi_documents_every_endpoint(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "Ledger API"
    expected = {
        "/accounts",
        "/accounts/{account_id}",
        "/accounts/{account_id}/balance",
        "/entries",
        "/entries/{entry_id}",
        "/entries/{entry_id}/reverse",
        "/reports/trial-balance",
        "/health",
    }
    assert expected <= spec["paths"].keys()
    create_entry = spec["paths"]["/entries"]["post"]
    assert any(p["name"] == "Idempotency-Key" for p in create_entry["parameters"])
    assert "application/problem+json" in create_entry["responses"]["422"]["content"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgres://u:p@db/ledger", "postgresql+psycopg://u:p@db/ledger"),
        ("postgresql://u:p@db/ledger", "postgresql+psycopg://u:p@db/ledger"),
        ("postgresql+psycopg://u:p@db/ledger", "postgresql+psycopg://u:p@db/ledger"),
        ("sqlite:///./ledger.db", "sqlite:///./ledger.db"),
    ],
)
def test_database_url_normalisation(raw: str, expected: str) -> None:
    assert normalize_database_url(raw) == expected


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@db/x")
    monkeypatch.setenv("SQL_ECHO", "true")
    settings = Settings.from_env()
    assert settings.database_url == "postgresql+psycopg://u:p@db/x"
    assert settings.sql_echo is True


def test_seed_produces_a_balanced_month(client: TestClient) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    assert seed(engine) is True
    assert seed(engine) is False  # second run is a no-op

    assert len(client.get("/accounts").json()) == len(CHART_OF_ACCOUNTS)
    entries = client.get("/entries", params={"limit": 200}).json()["items"]
    assert len(entries) == len(ENTRIES) + 2
    assert all(e["date"].startswith("2026-11") for e in entries)
    assert sum(1 for e in entries if e["reverses_id"]) == 1

    tb = client.get("/reports/trial-balance").json()
    assert tb["balanced"] is True
    assert tb["totals"][0]["difference"] == "0.00"


@pytest.mark.skipif(TEST_DATABASE_URL != "sqlite://", reason="uses a temporary SQLite file")
def test_seed_cli(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/demo.db")
    assert main([]) == 0
    assert "Seeded Larkspur Cycle Works" in capsys.readouterr().out
    assert main([]) == 0
    assert "nothing to do" in capsys.readouterr().out
    assert main(["--reset"]) == 0
    assert "Seeded" in capsys.readouterr().out
