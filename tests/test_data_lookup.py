"""The SQL queries that find test data must return what their names promise,
otherwise every test built on them would test the wrong thing."""


def test_active_account_with_balance(sql, db_path):
    row = sql("active_account_with_balance", min_cents=100_000)
    from service import db
    acc = db.connect(db_path).execute("SELECT * FROM accounts WHERE iban = ?", (row["iban"],)).fetchone()

    assert acc["blocked"] == 0
    assert acc["balance_cents"] >= 100_000


def test_account_without_funds(sql):
    assert sql("account_without_funds")["balance_cents"] == 0


def test_blocked_account(sql, db_path):
    from service import db
    iban = sql("blocked_account")["iban"]
    assert db.connect(db_path).execute("SELECT blocked FROM accounts WHERE iban = ?", (iban,)).fetchone()[0] == 1


def test_booked_total_counts_only_accepted_payments(client, sql):
    from .conftest import payment
    debtor = sql("account_without_payments")["iban"]
    client.post("/api/payments", json=payment(debtor, amount="10.00"))
    client.post("/api/payments", json=payment(debtor, amount="5.00", scheme="SCT_INST"))
    client.post("/api/payments", json=payment(debtor, amount="7.00", currency="USD"))  # rejected

    assert sql("booked_total_for_account", iban=debtor)["total_cents"] == 1500


def test_account_without_payments_changes_after_a_payment(client, sql):
    first = sql("account_without_payments")["iban"]
    from .conftest import payment
    client.post("/api/payments", json=payment(first))

    assert sql("account_without_payments")["iban"] != first
