"""Print the OpenAPI document: ``python -m ledger_api.openapi > openapi.json``."""

from __future__ import annotations

import json

from ledger_api.config import Settings
from ledger_api.main import create_app


def main() -> None:
    app = create_app(Settings(database_url="sqlite://"))
    print(json.dumps(app.openapi(), indent=2))


if __name__ == "__main__":
    main()
