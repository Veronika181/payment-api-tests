"""Every accepted payment is published as an event; rejected ones are not.

Locally the events go to an in-memory publisher. With KAFKA_BOOTSTRAP_SERVERS set
(GitHub Actions starts a Kafka container), the 'kafka' tests use a real broker.
"""
import json
import os
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from service.app import create_app
from service.events import PAYMENTS_TOPIC

from .conftest import payment


def test_accepted_payment_publishes_one_event(client, publisher, sql):
    debtor = sql("active_account_with_balance", min_cents=4250)["iban"]

    resp = client.post("/api/payments", json=payment(debtor, endToEndId="E2E-EVT-1", amount="42.50"))

    assert len(publisher.events) == 1
    topic, key, value = publisher.events[0]
    assert topic == PAYMENTS_TOPIC
    assert key == "E2E-EVT-1"  # keyed by EndToEndId, so events of one payment stay in order
    assert value == {
        "paymentId": resp.json()["id"], "endToEndId": "E2E-EVT-1", "scheme": "SCT",
        "status": "ACCP", "debtorIban": debtor, "creditorIban": "DE89370400440532013000",
        "amount": "42.50", "currency": "EUR",
    }


def test_rejected_payment_publishes_nothing(client, publisher, sql):
    client.post("/api/payments", json=payment(sql("blocked_account")["iban"]))

    assert publisher.events == []


def test_batch_publishes_one_event_per_accepted_transaction(client, publisher):
    from .test_pain001 import pain001, p, send
    doc = pain001()
    p(doc, "(//p:CdtTrfTxInf)[2]/p:CdtrAcct/p:Id/p:IBAN").text = "NL92ABNA0417164300"

    send(client, doc)

    assert [key for _, key, _ in publisher.events] == ["E2E-XML-0001"]


class FailingPublisher:
    def publish(self, topic, key, value):
        raise ConnectionError("broker unavailable")


def test_payment_is_not_booked_when_event_cannot_be_published(db_path, sql, balance):
    """No money may leave the account without the event that tells other systems about it."""
    client = TestClient(create_app(db_path, FailingPublisher(), Decimal("100000.00")),
                        raise_server_exceptions=False)
    debtor = sql("active_account_with_balance", min_cents=1000)["iban"]
    before = balance(debtor)

    resp = client.post("/api/payments", json=payment(debtor, endToEndId="E2E-EVT-FAIL"))

    assert resp.status_code == 500
    assert balance(debtor) == before
    assert sql("booked_total_for_account", iban=debtor)["total_cents"] == 0


# ------------------------------------------------------------ real Kafka (CI)

KAFKA = os.getenv("KAFKA_BOOTSTRAP_SERVERS")


@pytest.mark.kafka
@pytest.mark.skipif(not KAFKA, reason="KAFKA_BOOTSTRAP_SERVERS is not set")
def test_event_arrives_in_kafka(db_path, sql):
    from kafka import KafkaConsumer

    from service.events import KafkaPublisher

    client = TestClient(create_app(db_path, KafkaPublisher(KAFKA)))
    debtor = sql("active_account_with_balance", min_cents=1999)["iban"]
    e2e = f"E2E-KAFKA-{uuid.uuid4().hex[:8].upper()}"

    resp = client.post("/api/payments", json=payment(debtor, endToEndId=e2e, amount="19.99",
                                                    scheme="SCT_INST"))
    assert resp.status_code == 201

    consumer = KafkaConsumer(PAYMENTS_TOPIC, bootstrap_servers=KAFKA, auto_offset_reset="earliest",
                             consumer_timeout_ms=15000, group_id=f"test-{uuid.uuid4()}")
    try:
        found = next((m for m in consumer if m.key == e2e.encode()), None)
    finally:
        consumer.close()

    assert found is not None, f"No event with key {e2e} within 15 s"
    event = json.loads(found.value)
    assert event["status"] == "ACSC"
    assert event["amount"] == "19.99"
    assert event["paymentId"] == resp.json()["id"]
