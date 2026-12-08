"""Publishing payment events. Kafka in CI, an in-memory list everywhere else."""
import json
import os
from typing import Protocol

PAYMENTS_TOPIC = "payments.accepted"


class Publisher(Protocol):
    def publish(self, topic: str, key: str, value: dict) -> None: ...


class InMemoryPublisher:
    """Keeps published events in a list, so tests can inspect them without a broker."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict]] = []

    def publish(self, topic: str, key: str, value: dict) -> None:
        self.events.append((topic, key, value))


class KafkaPublisher:
    def __init__(self, bootstrap_servers: str) -> None:
        from kafka import KafkaProducer  # imported here so the library is needed only with Kafka

        self._producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            key_serializer=lambda k: k.encode("utf-8"),
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            acks="all",
        )

    def publish(self, topic: str, key: str, value: dict) -> None:
        # Wait for the broker to confirm, so a lost event fails the request instead of vanishing.
        self._producer.send(topic, key=key, value=value).get(timeout=10)


def publisher_from_env() -> Publisher:
    servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS")
    return KafkaPublisher(servers) if servers else InMemoryPublisher()
