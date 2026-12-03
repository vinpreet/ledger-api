# ledger-api

**A double-entry bookkeeping REST service: balanced, immutable journal entries, exact money arithmetic and safe retries.**

[![CI](https://github.com/vinpreet/ledger-api/actions/workflows/ci.yml/badge.svg)](https://github.com/vinpreet/ledger-api/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0-d71f00)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

`ledger-api` is the kind of service that sits under invoicing, payments or payroll.
Every movement of money is recorded as a journal entry whose debits equal its credits,
so the books stay balanced at every point in time.

## Features

- **Chart of accounts**: asset, liability, equity, income and expense accounts, each in one currency.
  Accounts with postings cannot be deleted.
- **Journal entries** with two or more lines. The service rejects entries that don't balance or that
  mix currencies.
- **Exact money**: amounts go in and out as decimal strings (`"1250.00"`) and are stored as integer
  minor units, with per-currency precision (USD 2, JPY 0, BHD 3).
- **Immutable history**: posted entries are never edited or deleted. `POST /entries/{id}/reverse`
  posts the mirror entry, and both entries link to each other.
- **Idempotent posting**: retries with the same `Idempotency-Key` return the original entry, and
  reusing a key with a different body returns `409`.
- **Keyset (cursor) pagination** over entries, filtered by date range and account.
- **Reports**: account balance and trial balance, both point-in-time (`?as_of=`). The trial balance
  is grouped by currency and always nets to zero.
- **RFC 7807 errors**: every error, including validation, 404 and 405, is `application/problem+json`.
- **OpenAPI 3.1** docs at `/docs` and `/openapi.json`.
- **SQLite or PostgreSQL**: SQLite by default, Postgres through `DATABASE_URL`. CI runs the whole
  suite against both.
- **Tested**: 87 tests, including Hypothesis property tests that post random entries and check
  that the trial balance stays at zero. Coverage is about 96%.

## Quick start

### Local (Python 3.11+)

```bash
git clone https://github.com/vinpreet/ledger-api.git
cd ledger-api
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python -m ledger_api.seed          # demo company, November 2026, into ./ledger.db
uvicorn --factory ledger_api.main:create_app --reload
```

Open <http://localhost:8000/docs> for interactive API docs.

### Docker (with PostgreSQL)

```bash
docker compose up --build -d
docker compose exec api python -m ledger_api.seed
curl -s localhost:8000/health
```

The image is a multi-stage `python:3.12-slim` build that runs as a non-root user and has a
`HEALTHCHECK`.

### Configuration

| Variable       | Default                 | Notes                                                                      |
| -------------- | ----------------------- | -------------------------------------------------------------------------- |
| `DATABASE_URL` | `sqlite:///./ledger.db` | `postgres://` and `postgresql://` URLs are mapped to the psycopg 3 driver |
| `SQL_ECHO`     | `false`                 | Log every SQL statement                                                    |

## API at a glance

| Method   | Path                                                      | Purpose                                        |
| -------- | --------------------------------------------------------- | ---------------------------------------------- |
| `POST`   | `/accounts`                                               | Create an account                              |
| `GET`    | `/accounts?type=`                                         | List the chart of accounts                     |
| `GET`    | `/accounts/{id}`                                          | Get one account                                |
| `PATCH`  | `/accounts/{id}`                                          | Rename or re-code an account                   |
| `DELETE` | `/accounts/{id}`                                          | Delete an account (`409` if it has postings)   |
| `GET`    | `/accounts/{id}/balance?as_of=`                           | Debits, credits and balance on the normal side |
| `POST`   | `/entries`                                                | Post an entry (supports `Idempotency-Key`)     |
| `GET`    | `/entries?limit=&cursor=&from_date=&to_date=&account_id=` | Page through entries                           |
| `GET`    | `/entries/{id}`                                           | Get one entry                                  |
| `POST`   | `/entries/{id}/reverse`                                   | Post the mirror entry                          |
| `GET`    | `/reports/trial-balance?as_of=`                           | Trial balance per currency                     |
| `GET`    | `/health`                                                 | Liveness and database check                    |

## Examples

These are real responses from a database filled by `python -m ledger_api.seed`. The demo company,
Larkspur Cycle Works, is fictional. Timestamps and headers are trimmed for brevity.

**Post a sale** (debit cash, credit revenue and sales tax):

```bash
curl -si -X POST localhost:8000/entries \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: inv-1006' \
  -d '{"date": "2026-11-30", "memo": "Bicycle sale, invoice 1006",
       "lines": [{"account_id": 1, "debit": "1350.00"},
                 {"account_id": 9, "credit": "1250.00"},
                 {"account_id": 6, "credit": "100.00"}]}'
```

```http
HTTP/1.1 201 Created
content-type: application/json
location: /entries/30

{"id":30,"date":"2026-11-30","memo":"Bicycle sale, invoice 1006","currency":"USD","total":"1350.00",
 "lines":[{"id":70,"account_id":1,"account_code":"1000","debit":"1350.00","credit":null},
          {"id":71,"account_id":9,"account_code":"4000","debit":null,"credit":"1250.00"},
          {"id":72,"account_id":6,"account_code":"2100","debit":null,"credit":"100.00"}],
 "reverses_id":null,"reversed_by_id":null,"created_at":"2026-12-03T22:21:40.540722Z"}
```

**Retry the same request.** The response has the same body, status `200` and no new entry:

```http
HTTP/1.1 200 OK
content-type: application/json
idempotent-replayed: true
location: /entries/30
```

**Reuse the key with a different amount:**

```http
HTTP/1.1 409 Conflict
content-type: application/problem+json

{"type":"/problems/idempotency-key-reused","title":"Idempotency key reused","status":409,
 "detail":"This Idempotency-Key was already used with a different request body.",
 "instance":"/entries","entry_id":30}
```

**Post an entry that doesn't balance:**

```bash
curl -si -X POST localhost:8000/entries -H 'Content-Type: application/json' \
  -d '{"date": "2026-11-30", "lines": [{"account_id": 1, "debit": "100.00"},
                                       {"account_id": 9, "credit": "90.00"}]}'
```

```http
HTTP/1.1 422 Unprocessable Entity
content-type: application/problem+json

{"type":"/problems/unbalanced-entry","title":"Entry does not balance","status":422,
 "detail":"Debits (100.00) must equal credits (90.00).","instance":"/entries",
 "debits":"100.00","credits":"90.00","currency":"USD"}
```

**Reverse an entry.** Every line is mirrored:

```bash
curl -s -X POST localhost:8000/entries/30/reverse \
  -H 'Content-Type: application/json' -d '{"memo": "Customer returned the bike"}'
```

```json
{
  "id": 31,
  "date": "2026-11-30",
  "memo": "Customer returned the bike",
  "currency": "USD",
  "total": "1350.00",
  "lines": [
    { "id": 73, "account_id": 1, "account_code": "1000", "debit": null, "credit": "1350.00" },
    { "id": 74, "account_id": 9, "account_code": "4000", "debit": "1250.00", "credit": null },
    { "id": 75, "account_id": 6, "account_code": "2100", "debit": "100.00", "credit": null }
  ],
  "reverses_id": 30,
  "reversed_by_id": null,
  "created_at": "2026-12-03T22:21:40.574684Z"
}
```

Reversing the same entry again returns
`409 {"type": "/problems/already-reversed", "detail": "Entry 30 was already reversed by entry 31.", ...}`.

**Account balance at month end:**

```bash
curl -s 'localhost:8000/accounts/1/balance?as_of=2026-11-30'
```

```json
{
  "account_id": 1,
  "code": "1000",
  "currency": "USD",
  "as_of": "2026-11-30",
  "debits": "69445.92",
  "credits": "27918.30",
  "balance": "41527.62",
  "normal_balance": "debit"
}
```

**Trial balance** (rows abridged):

```bash
curl -s 'localhost:8000/reports/trial-balance?as_of=2026-11-30'
```

```json
{
  "as_of": "2026-11-30",
  "balanced": true,
  "rows": [
    { "account_id": 1, "code": "1000", "name": "Cash at Bank", "type": "asset", "currency": "USD", "debit": "41527.62", "credit": "0.00" },
    { "account_id": 7, "code": "2500", "name": "Equipment Loan", "type": "liability", "currency": "USD", "debit": "0.00", "credit": "14590.00" },
    { "account_id": 8, "code": "3000", "name": "Owner's Capital", "type": "equity", "currency": "USD", "debit": "0.00", "credit": "40000.00" },
    { "account_id": 9, "code": "4000", "name": "Bicycle Sales", "type": "income", "currency": "USD", "debit": "0.00", "credit": "9379.00" },
    { "account_id": 13, "code": "6100", "name": "Wages", "type": "expense", "currency": "USD", "debit": "8400.00", "credit": "0.00" }
  ],
  "totals": [
    { "currency": "USD", "debit": "80600.52", "credit": "80600.52", "difference": "0.00" }
  ]
}
```

**Page through entries for one account:**

```bash
curl -s 'localhost:8000/entries?account_id=1&from_date=2026-11-01&limit=10'
# -> {"items": [...10 entries...], "next_cursor": "MjAyNi0xMS0xNXwxNA"}
curl -s 'localhost:8000/entries?account_id=1&from_date=2026-11-01&limit=10&cursor=MjAyNi0xMS0xNXwxNA'
# -> {"items": [...10 entries...], "next_cursor": "MjAyNi0xMS0zMHwyNg"}
```

## Architecture

```mermaid
flowchart LR
    client([HTTP client]) --> routers
    subgraph app [FastAPI app]
        routers["routers/<br/>accounts · entries · reports · health"]
        schemas["schemas.py<br/>Pydantic v2 validation"]
        services["services/<br/>ledger rules, idempotency,<br/>pagination, reports"]
        money["money.py<br/>decimal string ⇄ minor units"]
        errors["errors.py<br/>RFC 7807 problem+json"]
        models["models.py<br/>SQLAlchemy 2.0 ORM<br/>+ immutability guard"]
        routers --> schemas
        routers --> services
        services --> money
        services --> models
        services -. raises .-> errors
    end
    models --> db[(SQLite / PostgreSQL)]
```

Routers only translate between HTTP and Python, and every rule lives in `services/`. The seed script
calls the same service functions as the API, so demo data passes the same checks as real requests.

### Data model

```mermaid
erDiagram
    ACCOUNT ||--o{ JOURNAL_LINE : "posted to"
    JOURNAL_ENTRY ||--|{ JOURNAL_LINE : "has 2+"
    JOURNAL_ENTRY |o--o| JOURNAL_ENTRY : "reverses"
    IDEMPOTENCY_KEY }o--|| JOURNAL_ENTRY : "produced"

    ACCOUNT {
        int id PK
        string code UK
        string name
        string type "asset | liability | equity | income | expense"
        string currency "ISO 4217"
    }
    JOURNAL_ENTRY {
        int id PK
        date entry_date
        text memo
        string currency
        int reverses_id FK,UK "null unless this is a reversal"
    }
    JOURNAL_LINE {
        int id PK
        int entry_id FK
        int account_id FK
        bigint debit_minor "CHECK: exactly one side > 0"
        bigint credit_minor
    }
    IDEMPOTENCY_KEY {
        string key PK
        string request_hash "SHA-256 of the canonical body"
        int entry_id FK
    }
```

## Design decisions

### Why integer minor units?

Binary floating point cannot represent `0.10` exactly, so float totals drift. Over many entries,
"debits equal credits" turns into "debits roughly equal credits". To avoid that:

- The API accepts **decimal strings only**. JSON numbers are rejected because many clients parse them
  into floats before the request is sent.
- `money.py` converts the strings to **integers in the currency's minor unit**: cents for USD, whole
  yen for JPY, fils for BHD. Too much precision (`"1.005"` USD) is rejected instead of rounded.
- Every sum and comparison is integer arithmetic in the database or in Python. Values become decimal
  strings again only at the API boundary.

A check constraint makes each stored line positive on exactly one side, so a bad row can't reach the
database even if application code is wrong.

### Why immutability plus reversal?

A ledger is an audit trail. If entries could be edited, a report run yesterday might not match the
same report run today, and nobody could tell why. In this service:

- No route updates or deletes an entry. Those methods return `405`.
- As **defence in depth**, a SQLAlchemy `before_flush` hook raises if any code modifies or deletes a
  posted entry or line.
- To correct an entry, you post its **mirror image** with `POST /entries/{id}/reverse` and then post
  the correct entry. Both the original and the reversal stay in the history, linked through
  `reverses_id` and `reversed_by_id`.
- A **unique constraint** on `reverses_id` means an entry can be reversed at most once, even when two
  reversal requests arrive at the same time. A reversal can't be dated before its original, and a
  reversal can't itself be reversed.

### How does idempotency work?

Networks fail after the server commits but before the client hears back. Without protection, a
client that retries posts the payment twice.

1. The client sends an `Idempotency-Key` header with `POST /entries`.
2. The server hashes a **canonical form** of the body with SHA-256. Amounts are normalised, so
   `"50"` and `"50.00"` count as the same request.
3. The new entry and an `idempotency_keys` row are committed in **one transaction**. Either both
   exist or neither does.
4. On a retry, a matching key and hash return the stored entry with `200` and
   `Idempotent-Replayed: true`. A matching key with a different hash returns `409`.
5. If two requests race on the same key, the primary key on `idempotency_keys` makes one of them
   fail. The losing request rolls back and replays the winner's entry.
6. A request that fails validation stores nothing, so the client can fix it and retry with the same
   key.

### Other choices

- **Keyset pagination** on `(entry_date, id)` instead of `OFFSET`. Pages stay stable when entries
  are inserted, and a deep page costs the same as the first one. The cursor is opaque base64.
- **Balances are computed, not stored.** Each balance is one indexed `SUM` over lines, so there's no
  running total that could drift out of sync. Caching it per period would be the next step at scale.
- **Trial balance per currency.** Different currencies can't be added together, so each currency
  totals separately and each total must net to zero.
- **Problem types** use relative URIs (`/problems/unbalanced-entry`) that are stable for clients to
  match on. Extra fields (`debits`, `credits`, `account_ids`, ...) make errors machine-readable.

## Running the tests

```bash
pytest                      # 87 tests against in-memory SQLite, about 3 s
pytest --cov                # with branch coverage
ruff check . && ruff format --check .

# the same suite against PostgreSQL
docker compose up -d db
TEST_DATABASE_URL=postgresql+psycopg://ledger:ledger@localhost:5432/ledger pytest
```

Tables are dropped after each test, so point `TEST_DATABASE_URL` at a throwaway database.

| File                                               | What it covers                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `test_entries.py`                                  | balancing, malformed lines, precision, mixed currency, immutability (HTTP and ORM) |
| `test_idempotency.py`                              | replay, conflicting reuse, canonicalisation, keys not used up by failed requests   |
| `test_reversal.py`                                 | mirrored lines, two-way links, double reversal, date rules                         |
| `test_pagination.py`                               | full traversal without duplicates, stability under inserts, filters, bad cursors   |
| `test_reports.py`                                  | normal-side balances, `as_of`, multi-currency trial balance                        |
| `test_properties.py`                               | Hypothesis and seeded random ledgers: the trial balance is always zero             |
| `test_accounts.py`, `test_money.py`, `test_app.py` | CRUD rules, money parsing, health, OpenAPI, seed                                   |

CI runs lint, format and tests on Python 3.11, 3.12 and 3.13, plus a separate job against a
PostgreSQL 16 service container.

## Project layout

```
src/ledger_api/
├── main.py            # app factory (uvicorn --factory ledger_api.main:create_app)
├── config.py          # env-driven settings
├── db.py              # engine/session setup, FastAPI session dependency
├── models.py          # SQLAlchemy models and the immutability guard
├── schemas.py         # Pydantic request/response models
├── money.py           # decimal string <-> minor units
├── errors.py          # domain errors -> problem+json
├── routers/           # HTTP layer
├── services/          # business rules
├── seed.py            # python -m ledger_api.seed
└── openapi.py         # python -m ledger_api.openapi > openapi.json
```

## Roadmap

- [ ] Alembic migrations, replacing `create_all` at start-up
- [ ] Authentication (API keys or OAuth2) and per-tenant ledgers
- [ ] Accounting periods with period close, which locks entries dated in a closed period
- [ ] Balance snapshots per period, so balance reads stay fast on large ledgers
- [ ] Expiry for stored idempotency keys, for example after 24 hours
- [ ] Multi-currency entries with explicit FX rates and a currency-gain/loss account
- [ ] Income statement and balance sheet reports
- [ ] Structured logging and OpenTelemetry tracing

## License

[MIT](LICENSE) © 2026 Vinpreet Bagga
