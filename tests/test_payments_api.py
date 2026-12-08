"""REST API: SEPA credit transfers (SCT) and instant transfers (SCT Inst).

Accounts are found by SQL queries (tests/conftest.py, sql/test_data_queries.sql),
and balances are checked in the database, not only in the API response.
"""
import pytest

from .conftest import payment


@pytest.mark.smoke
def test_sct_is_accepted_and_debits_the_debtor(client, sql, balance):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]
    before = balance(debtor)

    resp = client.post("/api/payments", json=payment(debtor, amount="10.00"))

    assert resp.status_code == 201
    assert resp.json()["status"] == "ACCP"  # standard SCT: accepted, settled later
    assert resp.json()["reasonCode"] is None
    assert balance(debtor) == before - 1000


@pytest.mark.smoke
def test_instant_payment_is_settled_immediately(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, scheme="SCT_INST"))

    assert resp.status_code == 201
    assert resp.json()["status"] == "ACSC"  # instant: settled on the creditor's account


def test_payment_can_be_read_back(client, sql):
    debtor = sql("active_account_with_balance", min_cents=12345)["iban"]
    created = client.post("/api/payments", json=payment(debtor, amount="123.45")).json()

    resp = client.get(f"/api/payments/{created['id']}")

    assert resp.status_code == 200
    assert resp.json() == {
        "id": created["id"], "endToEndId": created["endToEndId"], "scheme": "SCT",
        "status": "ACCP", "reasonCode": None, "amount": "123.45", "currency": "EUR",
    }


def test_unknown_payment_returns_404(client):
    assert client.get("/api/payments/999999").status_code == 404


# ------------------------------------------------------------ instant limit (boundary values)

@pytest.mark.parametrize("amount, status, reason", [
    ("99999.99", "ACSC", None),
    ("100000.00", "ACSC", None),   # exactly at the limit is allowed
    ("100000.01", "RJCT", "AM02"),  # one cent over is rejected
])
def test_instant_limit_boundary(client, sql, amount, status, reason):
    debtor = sql("active_account_with_balance", min_cents=10_000_001)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, scheme="SCT_INST", amount=amount))

    assert resp.json()["status"] == status
    assert resp.json()["reasonCode"] == reason


def test_standard_sct_has_no_instant_limit(client, sql):
    debtor = sql("active_account_with_balance", min_cents=10_000_001)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, scheme="SCT", amount="100000.01"))

    assert resp.json()["status"] == "ACCP"


# ------------------------------------------------------------ rejections with ISO 20022 reason codes

@pytest.mark.parametrize("amount", ["0", "0.00", "-5.00", "10.001", "abc", "NaN", ""])
def test_invalid_amount_is_rejected_with_am12(client, sql, amount):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, amount=amount))

    assert resp.status_code == 422
    assert resp.json()["reasonCode"] == "AM12"


def test_smallest_amount_is_accepted(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, amount="0.01"))

    assert resp.json()["status"] == "ACCP"


@pytest.mark.parametrize("currency", ["CZK", "USD", "eur"])
def test_non_euro_currency_is_rejected_with_am03(client, sql, currency):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, currency=currency))

    assert resp.json()["reasonCode"] == "AM03"


def test_invalid_creditor_iban_is_rejected_with_ac03(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, creditorIban="DE88370400440532013000"))

    assert resp.json()["reasonCode"] == "AC03"


def test_unknown_debtor_account_is_rejected_with_ac02(client):
    # Valid IBAN, but not an account of this bank.
    resp = client.post("/api/payments", json=payment("CZ6508000000192000145399"))

    assert resp.json()["reasonCode"] == "AC02"


def test_invalid_bic_is_rejected_with_rc01(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, creditorBic="COBADE"))

    assert resp.json()["reasonCode"] == "RC01"


def test_bic_is_optional_for_sepa(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, creditorBic=None))

    assert resp.json()["status"] == "ACCP"


def test_blocked_account_is_rejected_with_ac06_and_not_debited(client, sql, balance):
    debtor = sql("blocked_account")["iban"]
    before = balance(debtor)

    resp = client.post("/api/payments", json=payment(debtor, amount="1.00"))

    assert resp.json()["reasonCode"] == "AC06"
    assert balance(debtor) == before


def test_blocked_account_is_reported_before_missing_funds(client, sql):
    # Decision table: when several rules fail, the customer gets the most important reason.
    row = sql("blocked_account")
    too_much = f"{(row['balance_cents'] + 1) / 100:.2f}"

    resp = client.post("/api/payments", json=payment(row["iban"], amount=too_much))

    assert resp.json()["reasonCode"] == "AC06"


def test_insufficient_funds_is_rejected_with_am04(client, sql, balance):
    debtor = sql("account_without_funds")["iban"]

    resp = client.post("/api/payments", json=payment(debtor, amount="0.01"))

    assert resp.json()["reasonCode"] == "AM04"
    assert balance(debtor) == 0  # the balance may never go negative


def test_whole_balance_can_be_sent(client, sql, balance):
    row = sql("active_account_with_balance", min_cents=1)
    amount = f"{row['balance_cents'] / 100:.2f}"

    resp = client.post("/api/payments", json=payment(row["iban"], amount=amount))

    assert resp.json()["status"] == "ACCP"
    assert balance(row["iban"]) == 0


# ------------------------------------------------------------ duplicates

def test_duplicate_end_to_end_id_is_rejected_and_not_booked_twice(client, sql, balance, publisher):
    debtor = sql("active_account_with_balance", min_cents=2000)["iban"]
    before = balance(debtor)
    body = payment(debtor, amount="10.00")

    first = client.post("/api/payments", json=body)
    second = client.post("/api/payments", json=body)

    assert first.json()["status"] == "ACCP"
    assert second.json()["reasonCode"] == "AM05"
    assert balance(debtor) == before - 1000
    assert [key for _, key, _ in publisher.events] == [body["endToEndId"]]


def test_rejected_payment_can_be_sent_again_with_the_same_id(client, sql):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]
    body = payment(debtor, currency="CZK")
    assert client.post("/api/payments", json=body).json()["status"] == "RJCT"

    body["currency"] = "EUR"
    resp = client.post("/api/payments", json=body)

    assert resp.json()["status"] == "ACCP"


def test_same_end_to_end_id_from_another_debtor_is_not_a_duplicate(client, db_path):
    body_a = payment("CZ5401000000001111111111", endToEndId="E2E-SHARED-1")
    body_b = payment("CZ5103000000002222222222", endToEndId="E2E-SHARED-1")

    assert client.post("/api/payments", json=body_a).json()["status"] == "ACCP"
    assert client.post("/api/payments", json=body_b).json()["status"] == "ACCP"


# ------------------------------------------------------------ request validation (before business rules)

@pytest.mark.parametrize("field, value", [
    ("scheme", "SWIFT"),
    ("endToEndId", ""),
    ("endToEndId", "X" * 36),       # Max35Text
    ("creditorName", "X" * 71),     # Max70Text
    ("remittanceInfo", "X" * 141),  # Max140Text
])
def test_malformed_request_is_refused_by_validation(client, sql, field, value):
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, **{field: value}))

    assert resp.status_code == 422
    assert "detail" in resp.json()  # framework validation error, no payment created


def test_iban_in_print_format_is_accepted(client):
    resp = client.post("/api/payments", json=payment(
        "cz54 0100 0000 0011 1111 1111", creditorIban="DE89 3704 0044 0532 0130 00"))

    assert resp.json()["status"] == "ACCP"
