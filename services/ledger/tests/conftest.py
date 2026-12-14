"""Tests run against a REAL Postgres (constraints, ON CONFLICT, row locks are the point).

Locally:  docker compose up -d postgres   (creates the ledger_test database)
CI:       a postgres service container.
"""

import os
from pathlib import Path

os.environ.setdefault("LEDGER_ENV", "test")
os.environ.setdefault(
    "LEDGER_DATABASE_URL", "postgresql+psycopg://ledger:ledger@localhost:5432/ledger_test"
)
os.environ.setdefault("LEDGER_CHAOS_ENABLED", "true")
os.environ.setdefault("LEDGER_DB_POOL_SIZE", "10")
os.environ.setdefault("LEDGER_DB_MAX_OVERFLOW", "10")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from ledger import flags  # noqa: E402
from ledger.db import get_engine, get_sessionmaker  # noqa: E402

SERVICE_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "migrations"))
    command.downgrade(cfg, "base")  # prove downgrade works too
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables():
    with get_engine().begin() as conn:
        conn.execute(text("TRUNCATE ledger_entries, transfers CASCADE"))
        conn.execute(text("DELETE FROM accounts WHERE NOT is_system"))
        conn.execute(text("UPDATE accounts SET balance_cents = 0 WHERE is_system"))
        conn.execute(text("UPDATE feature_flags SET enabled = false"))
    flags.clear_cache()
    yield


@pytest.fixture
def session():
    with get_sessionmaker()() as s:
        yield s


@pytest.fixture
def client():
    from ledger.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_account(client):
    def _make(balance: int = 10_000, name: str = "acct") -> str:
        r = client.post("/accounts", json={"name": name, "opening_balance_cents": balance})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    return _make
