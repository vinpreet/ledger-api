"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_DATABASE_URL = "sqlite:///./ledger.db"


def normalize_database_url(url: str) -> str:
    """Map common Postgres URL spellings onto the psycopg 3 driver.

    Hosting providers usually hand out ``postgres://`` or ``postgresql://`` URLs;
    SQLAlchemy would pick psycopg2 for those, but this project ships psycopg 3.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str = DEFAULT_DATABASE_URL
    sql_echo: bool = False

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            database_url=normalize_database_url(
                os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
            ),
            sql_echo=os.environ.get("SQL_ECHO", "").lower() in {"1", "true", "yes"},
        )
