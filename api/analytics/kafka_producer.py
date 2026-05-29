"""
Process-local Kafka producer for django-ingest.

One Producer per uvicorn worker process. Created lazily on first use.
A background thread drains delivery callbacks every 100ms so the
producer's internal queue doesn't grow unboundedly.

Tuning targets fire-and-forget at 10k req/sec:
- linger.ms=5      → batch internally for up to 5ms
- batch.size=64KB  → send when batch fills
- compression=lz4  → cheap CPU, big network win
- acks=1           → wait for leader only, not full ISR
- large queue      → absorb bursts without backpressure
"""
import logging
import os
import threading

from confluent_kafka import Producer

log = logging.getLogger(__name__)

_producer: Producer | None = None
_producer_lock = threading.Lock()
_poll_thread: threading.Thread | None = None
_poll_stop = threading.Event()


def _delivery_callback(err, msg):
    """Fires after each message's delivery attempt. If the broker couldn't
    accept it (unreachable, timeout, etc.), we enqueue the raw envelope to
    the on-disk fallback queue so the drain loop retries later.

    Runs in the librdkafka poll thread — must be side-effect-safe and fast.
    disk_queue.enqueue is a plain file append so it's fine here.
    """
    if err is None:
        return
    try:
        # Lazy import to avoid a circular chain on module load.
        from analytics import disk_queue
        import json as _json
        payload = msg.value()
        try:
            envelope = _json.loads(payload.decode("utf-8"))
        except Exception:
            log.warning("kafka delivery failed and payload unparseable: %s", err)
            return
        try:
            disk_queue.enqueue(envelope)
            log.warning(
                "kafka delivery failed (%s); buffered event_id=%s to disk",
                err, envelope.get("event_id"),
            )
        except disk_queue.QueueFullError:
            log.error("kafka delivery failed AND disk queue full — event LOST: %s", err)
    except Exception as exc:  # noqa: BLE001
        log.error("delivery callback crashed: %s", exc)


def _poll_loop():
    while not _poll_stop.is_set():
        if _producer is not None:
            try:
                _producer.poll(0.1)
            except Exception as exc:  # noqa: BLE001
                log.warning("producer poll error: %s", exc)


def get_producer() -> Producer:
    global _producer, _poll_thread
    if _producer is None:
        with _producer_lock:
            if _producer is None:
                bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
                _producer = Producer({
                    "bootstrap.servers": bootstrap,
                    "client.id": f"django-ingest-{os.getpid()}",
                    "linger.ms": 5,
                    "batch.size": 65536,            # 64KB
                    "compression.type": "lz4",
                    # Idempotent producer — dedupes retries so broker never
                    # accepts the same message twice, even during a rebalance
                    # or partial failure. Requires acks=all, retries>0, and
                    # max.in.flight<=5 which librdkafka sets automatically.
                    #
                    # NOTE: this only prevents producer-side duplicates.
                    # Consumer-side duplicates (writer rebalance, disk-queue
                    # replay of events that already reached Kafka) are
                    # deduped separately by the writer's Redis-backed
                    # `_already_seen` check, not by this setting.
                    "enable.idempotence": True,
                    "acks": "all",
                    "max.in.flight.requests.per.connection": 5,
                    "retries": 10,
                    "queue.buffering.max.messages": 500000,
                    "queue.buffering.max.kbytes": 524288,  # 512MB queue
                    "message.max.bytes": 1000000,
                    "socket.timeout.ms": 10000,
                    "delivery.timeout.ms": 30000,
                })
                _poll_thread = threading.Thread(
                    target=_poll_loop, daemon=True, name=f"kafka-poll-{os.getpid()}"
                )
                _poll_thread.start()
                log.info("kafka producer initialized for pid=%s bootstrap=%s",
                         os.getpid(), bootstrap)
    return _producer


def shutdown_producer(timeout: float = 5.0) -> None:
    global _producer, _poll_thread
    if _producer is not None:
        try:
            _producer.flush(timeout)
        except Exception:  # noqa: BLE001
            pass
    _poll_stop.set()
    if _poll_thread is not None:
        _poll_thread.join(timeout=1.0)
