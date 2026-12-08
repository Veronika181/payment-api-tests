"""Shared fixtures: a fresh database per test, the app, and SQL helpers for test data."""
import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from service import db
from service.app import create_app
from service.events import InMemoryPublisher

# A valid foreign creditor account used when the creditor does not matter to the test.
CREDITOR_IBAN = "DE89370400440532013000"
CREDITOR_BIC = "COBADEFFXXX"


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "bank.db")
    db.init_db(path)
    return path


@pytest.fixture
def publisher() -> InMemoryPublisher:
    return InMemoryPublisher()


@pytest.fixture
def client(db_path, publisher) -> TestClient:
    return TestClient(create_app(db_path, publisher, inst_limit=Decimal("100000.00")))


@pytest.fixture
def sql(db_path):
    """Run a named query from sql/test_data_queries.sql and return the first row."""
    queries = db.load_named_queries()
    conn = db.connect(db_path)

    def run(name: str, **params) -> sqlite3.Row:
        row = conn.execute(queries[name], params).fetchone()
        assert row is not None, f"No test data found by query '{name}' {params}"
        return row

    yield run
    conn.close()


@pytest.fixture
def balance(db_path):
    """Read an account balance straight from the database, not through the API."""
    conn = db.connect(db_path)

    def read(iban: str) -> int:
        return conn.execute("SELECT balance_cents FROM accounts WHERE iban = ?", (iban,)).fetchone()[0]

    yield read
    conn.close()


_counter = 0


def payment(debtor_iban: str, **overrides) -> dict:
    """A valid SEPA credit transfer; each test changes only what it is about."""
    global _counter
    _counter += 1
    body = {
        "endToEndId": f"E2E-TEST-{_counter:05d}",
        "scheme": "SCT",
        "debtorIban": debtor_iban,
        "creditorIban": CREDITOR_IBAN,
        "creditorName": "Max Mustermann",
        "creditorBic": CREDITOR_BIC,
        "amount": "10.00",
        "currency": "EUR",
        "remittanceInfo": "Invoice 2026-001",
    }
    body.update(overrides)
    return body
