"""
Create Kafka topics on first boot.

Run via docker-compose as a one-shot init task. Idempotent — if topics
already exist, it logs and exits cleanly.
"""
import logging
import os
import sys
import time

from confluent_kafka.admin import AdminClient, NewTopic

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] setup_kafka: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("setup_kafka")

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
TOPIC_RAW = os.environ.get("KAFKA_TOPIC_RAW", "events.raw")
TOPIC_DLQ = os.environ.get("KAFKA_TOPIC_DLQ", "events.dlq")

TOPICS = [
    NewTopic(TOPIC_RAW, num_partitions=12, replication_factor=1),
    NewTopic(TOPIC_DLQ, num_partitions=4, replication_factor=1),
]


def wait_for_kafka(max_attempts: int = 30, sleep_seconds: int = 2) -> AdminClient:
    """Wait for Kafka to be reachable. Returns an AdminClient when ready."""
    for attempt in range(1, max_attempts + 1):
        try:
            admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
            metadata = admin.list_topics(timeout=5)
            log.info(
                "kafka reachable on attempt %d — %d broker(s)",
                attempt, len(metadata.brokers),
            )
            return admin
        except Exception as exc:  # noqa: BLE001
            log.info("kafka not ready (attempt %d/%d): %s", attempt, max_attempts, exc)
            time.sleep(sleep_seconds)
    log.error("kafka unreachable after %d attempts — exiting", max_attempts)
    sys.exit(1)


def main():
    log.info("connecting to kafka at %s", BOOTSTRAP)
    admin = wait_for_kafka()

    existing = set(admin.list_topics(timeout=5).topics.keys())
    to_create = [t for t in TOPICS if t.topic not in existing]

    if not to_create:
        log.info("all topics already exist: %s", [t.topic for t in TOPICS])
        return

    log.info("creating topics: %s", [t.topic for t in to_create])
    futures = admin.create_topics(to_create)
    for topic, future in futures.items():
        try:
            future.result()
            log.info("created topic %s", topic)
        except Exception as exc:  # noqa: BLE001
            log.error("failed to create topic %s: %s", topic, exc)
            sys.exit(1)

    log.info("kafka topic setup complete")


if __name__ == "__main__":
    main()
