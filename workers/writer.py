"""
Writer service — Kafka consumer → schema validate → ClickHouse bulk insert.

Pipeline:
  1. Consume from events.raw with a consumer group
  2. For each event, look up its compiled JSON schema (cached 30s)
  3. Validate `properties` against the schema
       - source=server: strict (mismatch → events.dlq)
       - source=client: lenient (log + sample 1% to events.dlq)
  4. Accumulate rows in a batch
  5. Flush on whichever is first: BATCH_ROWS or BATCH_TIMEOUT_S
  6. Bulk insert to ClickHouse via clickhouse-connect
  7. Commit Kafka offsets only after successful insert
"""
import json
import logging
import os
import random
import signal
import sys
import threading
import time
import uuid
from datetime import datetime
from typing import Any

import django
from confluent_kafka import Consumer, KafkaError, KafkaException, Producer
from jsonschema import Draft202012Validator, ValidationError

# ── Django setup so we can use the ORM for schema lookups ───────────────────
# The api/ project is mounted at /app/api via docker-compose volume,
# and PYTHONPATH=/app/api is set in the Dockerfile so `import api.settings`
# and `import analytics.models` both resolve.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")

# ── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] writer: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("writer")

# ── Config from env ─────────────────────────────────────────────────────────
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
TOPIC_RAW = os.environ.get("KAFKA_TOPIC_RAW", "events.raw")
TOPIC_DLQ = os.environ.get("KAFKA_TOPIC_DLQ", "events.dlq")

CLICKHOUSE_HOST = os.environ.get("CLICKHOUSE_HOST", "clickhouse")
CLICKHOUSE_PORT = int(os.environ.get("CLICKHOUSE_PORT", "8123"))
CLICKHOUSE_USER = os.environ.get("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = os.environ.get("CLICKHOUSE_PASSWORD", "")
CLICKHOUSE_DB = os.environ.get("CLICKHOUSE_DATABASE", "pb_analytics")

CONSUMER_GROUP = "writer-v1"
BATCH_ROWS = 5000
BATCH_TIMEOUT_S = 5.0
SCHEMA_CACHE_TTL_S = 15.0  # shorter so PM schema edits propagate faster
# Catalog miss (event not yet registered) is cached very briefly so a PM
# creating a new event sees ingest start accepting it within ~1s. Without
# this, a freshly-published event is rejected for SCHEMA_CACHE_TTL_S after
# every workerpoll that happened to miss.
SCHEMA_CACHE_NEGATIVE_TTL_S = 1.0
CLIENT_DLQ_SAMPLE_RATE = 0.01  # 1% of client validation failures go to DLQ

# Heartbeat — writer writes a unix timestamp to Redis on every successful
# flush so the query API can tell "writer is alive AND keeping up". Used by
# /healthz to fail loudly when the writer is wedged.
HEARTBEAT_KEY = "writer:heartbeat"
HEARTBEAT_TTL_SECONDS = 300

# Redis dedup — at-least-once delivery means duplicates can end up in Kafka
# (disk-fallback replay, consumer rebalance, writer crash mid-batch). Before
# inserting each event into ClickHouse we check if event_id has been seen
# in the last DEDUP_TTL_SECONDS. Redis SADD returns 1 for new members, 0 for
# existing — we skip rows that return 0.
REDIS_HOST = os.environ.get("REDIS_HOST", "redis")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_DB = int(os.environ.get("REDIS_DB", "0"))
DEDUP_KEY_PREFIX = "writer:seen:"
# 24 hours. Covers realistic failure/replay windows — a writer crash on
# Monday + disk fallback replay on Tuesday still dedupes correctly. Memory
# cost at 10k events/sec × 86400 sec = 864M keys/day × ~60 bytes = 52 GB
# in Redis at peak. For our t3.xlarge class that's too much, so the
# actual cap in production should be tuned to available Redis memory.
# For pilot (< 1k events/sec average), 24h is comfortable.
DEDUP_TTL_SECONDS = 86400


# ── Module state ────────────────────────────────────────────────────────────
# Schema cache is accessed from both the main poll loop and the Kafka
# client's background callback thread. A simple lock is enough — reads
# and writes are all O(1) dict ops.
_schema_cache: dict[str, tuple[float, Draft202012Validator | None]] = {}
_schema_cache_lock = threading.Lock()
_should_run = True
_redis_client = None        # Lazy — import only when first needed
_redis_last_try = 0.0       # When did we last attempt to reconnect?
_REDIS_RETRY_INTERVAL = 30  # seconds


def _get_redis():
    """Lazy Redis client with auto-reconnect. Returns None if Redis is
    unreachable so the writer degrades to non-dedup mode instead of
    crashing. Retries every _REDIS_RETRY_INTERVAL seconds so dedup
    resumes automatically when Redis comes back."""
    global _redis_client, _redis_last_try
    now = time.monotonic()
    if _redis_client is None or (
        _redis_client is False and now - _redis_last_try > _REDIS_RETRY_INTERVAL
    ):
        _redis_last_try = now
        try:
            import redis
            client = redis.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                db=REDIS_DB,
                socket_timeout=1.0,
                socket_connect_timeout=1.0,
                decode_responses=False,
            )
            client.ping()
            if _redis_client is False:
                log.warning("redis dedup back online")
            _redis_client = client
        except Exception as exc:  # noqa: BLE001
            if _redis_client is None:
                log.warning("redis dedup unavailable: %s", exc)
            _redis_client = False
    return _redis_client if _redis_client is not False else None


def _already_seen(event_id: str) -> bool:
    """Read-only check: True if event_id was inserted in the last DEDUP_TTL.

    Why read-only? The old implementation used SET NX to atomically claim
    the event_id *before* ClickHouse insert. That was unsafe: if the insert
    failed (3x retry → DLQ), the Redis key persisted and a replay-from-DLQ
    silently skipped the same event. _mark_seen() now writes to Redis only
    AFTER a successful insert. If a duplicate slips through a race window
    between two workers, the cost is one extra row in ClickHouse — much
    cheaper than permanent silent data loss.
    """
    client = _get_redis()
    if client is None:
        return False
    try:
        key = f"{DEDUP_KEY_PREFIX}{event_id}"
        return client.exists(key) > 0
    except Exception as exc:  # noqa: BLE001
        log.warning("redis dedup check failed, allowing: %s", exc)
        return False


def _mark_seen(event_ids: list[str]) -> None:
    """Record event_ids as seen AFTER a successful ClickHouse insert.

    Pipelined for throughput — a 5000-row batch is one round-trip. If Redis
    is unavailable we log and skip; the events are already in ClickHouse so
    the worst case is a future replay re-inserts them.
    """
    if not event_ids:
        return
    client = _get_redis()
    if client is None:
        return
    try:
        pipe = client.pipeline(transaction=False)
        for ev_id in event_ids:
            pipe.set(f"{DEDUP_KEY_PREFIX}{ev_id}", b"1", ex=DEDUP_TTL_SECONDS)
        pipe.execute()
    except Exception as exc:  # noqa: BLE001
        log.warning("redis dedup write failed (events may be reprocessed on replay): %s", exc)


def _write_heartbeat() -> None:
    """Record 'writer is alive and flushing' as a unix timestamp in Redis.

    /healthz on django-query reads this to detect a wedged or dead writer.
    The TTL is long enough that a brief Redis outage during shutdown
    doesn't immediately flap the alarm.
    """
    client = _get_redis()
    if client is None:
        return
    try:
        client.set(HEARTBEAT_KEY, str(int(time.time())).encode(), ex=HEARTBEAT_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        log.debug("heartbeat write failed: %s", exc)


def _signal_handler(signum, _frame):
    global _should_run
    log.info("received signal %s, shutting down", signum)
    _should_run = False


signal.signal(signal.SIGTERM, _signal_handler)
signal.signal(signal.SIGINT, _signal_handler)


# ── ClickHouse client ───────────────────────────────────────────────────────
def make_clickhouse_client():
    import clickhouse_connect
    return clickhouse_connect.get_client(
        host=CLICKHOUSE_HOST,
        port=CLICKHOUSE_PORT,
        username=CLICKHOUSE_USER,
        password=CLICKHOUSE_PASSWORD,
        database=CLICKHOUSE_DB,
    )


# ── Kafka clients ───────────────────────────────────────────────────────────
def make_consumer() -> Consumer:
    return Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "group.id": CONSUMER_GROUP,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "max.poll.interval.ms": 600000,
        "session.timeout.ms": 45000,
        "fetch.min.bytes": 65536,
        "fetch.wait.max.ms": 100,
    })


def make_dlq_producer() -> Producer:
    return Producer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "client.id": "writer-dlq",
        "linger.ms": 50,
        "batch.size": 16384,
        "compression.type": "lz4",
        "acks": "1",
    })


# ── Schema lookup with TTL cache ────────────────────────────────────────────
def get_schema_validator(event_name: str) -> Draft202012Validator | None:
    """Return a compiled jsonschema validator for an event, or None if no
    schema exists for it. Cached for SCHEMA_CACHE_TTL_S seconds.
    """
    now = time.monotonic()
    with _schema_cache_lock:
        cached = _schema_cache.get(event_name)
        if cached is not None:
            cached_at, validator = cached
            # Negative entries (validator is None — event not in catalog) get
            # a much shorter TTL so a PM publishing a new event sees ingest
            # start accepting it within ~1s rather than after SCHEMA_CACHE_TTL.
            ttl = SCHEMA_CACHE_TTL_S if validator is not None else SCHEMA_CACHE_NEGATIVE_TTL_S
            if now - cached_at < ttl:
                return validator

    # Cache miss — query Postgres via Django ORM. Held outside the lock
    # so a slow Postgres lookup doesn't block other threads reading
    # already-cached entries.
    from analytics.models import EventCatalog, EventSchema

    try:
        catalog_entry = EventCatalog.objects.filter(
            name=event_name, status="active"
        ).first()
        if catalog_entry is None:
            with _schema_cache_lock:
                # Explicitly evict any cached validator so a deleted
                # event's old schema isn't served for up to
                # SCHEMA_CACHE_TTL_S more.
                if event_name in _schema_cache and _schema_cache[event_name][1] is not None:
                    log.info("schema evicted for deleted/deprecated event: %s", event_name)
                _schema_cache[event_name] = (now, None)
            return None

        schema_row = EventSchema.objects.filter(
            event=catalog_entry, is_active=True
        ).order_by("-version").first()
        if schema_row is None:
            with _schema_cache_lock:
                _schema_cache[event_name] = (now, None)
            return None

        validator = Draft202012Validator(schema_row.json_schema)
        with _schema_cache_lock:
            _schema_cache[event_name] = (now, validator)
        return validator
    except Exception as exc:  # noqa: BLE001
        log.warning("schema lookup failed for %s: %s", event_name, exc)
        # Fail-open: serve any previously-cached validator (even if past TTL)
        # rather than rejecting all events for a transient Postgres outage.
        # A 200ms PG blip should not produce a wave of DLQ rejections.
        with _schema_cache_lock:
            stale = _schema_cache.get(event_name)
        if stale is not None:
            return stale[1]
        return None


# ── Validation routing ──────────────────────────────────────────────────────
def validate_event(envelope: dict[str, Any]) -> tuple[bool, str]:
    """Return (accept, reason). DLQ routing is the caller's job."""
    event_name = envelope.get("event_name")
    source = envelope.get("source", "server")
    properties = envelope.get("properties", {})

    if not event_name:
        return False, "missing event_name"

    validator = get_schema_validator(event_name)
    if validator is None:
        if source == "server":
            return False, f"unknown event: {event_name}"
        return True, "ok (lenient: client unknown event)"

    try:
        validator.validate(properties)
        return True, "ok"
    except ValidationError as exc:
        if source == "server":
            return False, f"schema validation failed: {exc.message}"
        # Lenient for client: accept but note
        return True, f"ok (lenient: client schema mismatch: {exc.message})"


# ── ClickHouse insert ───────────────────────────────────────────────────────
EVENT_COLUMNS = (
    "event_id",
    "event_name",
    "occurred_at",
    "received_at",
    "user_id",
    "session_id",
    "country",
    "source",
    "app_version",
    "schema_version",
    "properties",
)


def envelope_to_row(envelope: dict[str, Any]) -> tuple:
    event_id_str = envelope.get("event_id") or str(uuid.uuid4())
    try:
        event_id = uuid.UUID(event_id_str)
    except ValueError:
        event_id = uuid.uuid4()

    occurred_at_raw = envelope.get("occurred_at")
    occurred_at = _to_datetime(occurred_at_raw)
    received_at_raw = envelope.get("received_at")
    if isinstance(received_at_raw, (int, float)):
        received_at = datetime.fromtimestamp(received_at_raw)
    else:
        received_at = datetime.utcnow()

    properties_raw = envelope.get("properties", {})
    if isinstance(properties_raw, str):
        properties_str = properties_raw
    else:
        properties_str = json.dumps(properties_raw, separators=(",", ":"))

    return (
        event_id,
        envelope.get("event_name", ""),
        occurred_at,
        received_at,
        envelope.get("user_id", ""),
        envelope.get("session_id", ""),
        envelope.get("country", ""),
        envelope.get("source", ""),
        envelope.get("app_version", ""),
        int(envelope.get("schema_version", 1)),
        properties_str,
    )


def _to_datetime(value) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value)
    if isinstance(value, str):
        # Accept ISO 8601, with or without 'Z'
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            log.warning(
                "writer: unparseable occurred_at %r, falling back to utcnow",
                value,
            )
    else:
        log.warning(
            "writer: occurred_at has unexpected type %s, falling back to utcnow",
            type(value).__name__,
        )
    return datetime.utcnow()


def insert_batch(client, rows: list[tuple]) -> None:
    if not rows:
        return
    client.insert(
        "events",
        rows,
        column_names=EVENT_COLUMNS,
        database=CLICKHOUSE_DB,
    )


# ── Main loop ───────────────────────────────────────────────────────────────
def main():
    log.info("writer starting up — Session 2 real consumer")
    log.info(
        "config: kafka=%s topic=%s clickhouse=%s:%d db=%s batch_rows=%d batch_timeout=%.1fs",
        KAFKA_BOOTSTRAP, TOPIC_RAW, CLICKHOUSE_HOST, CLICKHOUSE_PORT,
        CLICKHOUSE_DB, BATCH_ROWS, BATCH_TIMEOUT_S,
    )

    django.setup()
    log.info("django ORM initialized")

    ch_client = make_clickhouse_client()
    log.info("clickhouse connected")

    consumer = make_consumer()
    consumer.subscribe([TOPIC_RAW])
    log.info("consumer subscribed to %s", TOPIC_RAW)

    dlq_producer = make_dlq_producer()
    log.info("dlq producer ready (target topic: %s)", TOPIC_DLQ)

    batch_rows: list[tuple] = []
    batch_messages: list = []  # for offset commits
    batch_started_at = time.monotonic()

    accepted_total = 0
    rejected_total = 0
    last_log_at = time.monotonic()

    try:
        while _should_run:
            # Outer try/except on the poll loop itself so a transient Kafka
            # client exception can't kill the writer.
            try:
                msg = consumer.poll(timeout=0.5)
            except Exception as exc:  # noqa: BLE001
                log.error("consumer.poll raised: %s", exc)
                time.sleep(0.5)
                continue

            now = time.monotonic()
            should_flush_time = (now - batch_started_at) >= BATCH_TIMEOUT_S

            if msg is None:
                if batch_rows and should_flush_time:
                    _flush(ch_client, consumer, dlq_producer, batch_rows, batch_messages)
                    batch_rows.clear()
                    batch_messages.clear()
                    batch_started_at = now
                _maybe_log_progress(accepted_total, rejected_total, last_log_at)
                last_log_at = _maybe_update_log_time(last_log_at)
                continue

            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                log.error("consumer error: %s", msg.error())
                continue

            # Per-message poison-pill guard. Any unexpected exception for
            # one message routes it to DLQ and we move on — the writer
            # never crash-loops on a single bad event.
            try:
                try:
                    envelope = json.loads(msg.value())
                except (json.JSONDecodeError, TypeError, UnicodeDecodeError) as exc:
                    log.warning("malformed message at offset %d: %s", msg.offset(), exc)
                    rejected_total += 1
                    _route_to_dlq(dlq_producer, msg.value(), reason=f"malformed: {exc}")
                    continue

                try:
                    ok, reason = validate_event(envelope)
                except Exception as exc:  # noqa: BLE001
                    log.warning("validate_event raised at offset %d: %s", msg.offset(), exc)
                    rejected_total += 1
                    _route_to_dlq(dlq_producer, msg.value(), reason=f"validator raised: {exc}")
                    continue

                if not ok:
                    rejected_total += 1
                    _route_to_dlq(dlq_producer, msg.value(), reason=reason)
                    continue

                # Dedup check — skip events we've already inserted recently.
                # Kills at-least-once duplicates from disk-fallback replays,
                # consumer rebalances, and mid-batch writer restarts.
                #
                # Dedup is idempotent-safe: we add the event_id to the
                # Kafka batch_messages list (so the offset commits), but
                # NOT to batch_rows (so CH doesn't get a duplicate row).
                # If _already_seen returns False because Redis is down,
                # we accept the possible duplicate rather than dropping
                # the event — at-least-once is always safer than
                # at-most-once on this path.
                ev_id = envelope.get("event_id")
                if ev_id and _already_seen(str(ev_id)):
                    batch_messages.append(msg)
                    continue

                try:
                    row = envelope_to_row(envelope)
                    batch_rows.append(row)
                    batch_messages.append(msg)
                    accepted_total += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("envelope_to_row failed at offset %d: %s", msg.offset(), exc)
                    rejected_total += 1
                    _route_to_dlq(dlq_producer, msg.value(), reason=f"row build failed: {exc}")
                    continue

                if len(batch_rows) >= BATCH_ROWS or (time.monotonic() - batch_started_at) >= BATCH_TIMEOUT_S:
                    _flush(ch_client, consumer, dlq_producer, batch_rows, batch_messages)
                    batch_rows.clear()
                    batch_messages.clear()
                    batch_started_at = time.monotonic()
                    _maybe_log_progress(accepted_total, rejected_total, last_log_at)
                    last_log_at = _maybe_update_log_time(last_log_at)
            except Exception as exc:  # noqa: BLE001
                # Last-resort catch-all. Anything at all raised for this
                # single message gets DLQ'd so the writer keeps moving.
                log.error(
                    "unexpected writer error at offset %d: %s",
                    msg.offset() if msg else -1, exc,
                )
                rejected_total += 1
                try:
                    _route_to_dlq(dlq_producer, msg.value(), reason=f"writer exception: {exc}")
                except Exception:
                    pass

    finally:
        log.info("flushing remaining %d rows before shutdown", len(batch_rows))
        if batch_rows:
            try:
                _flush(ch_client, consumer, dlq_producer, batch_rows, batch_messages)
            except Exception as exc:  # noqa: BLE001
                log.error("final flush failed: %s", exc)
        try:
            dlq_producer.flush(5)
        except Exception:  # noqa: BLE001
            pass
        consumer.close()
        log.info(
            "writer shutdown complete. accepted=%d rejected=%d",
            accepted_total, rejected_total,
        )


def _flush(ch_client, consumer, dlq_producer, rows, messages):
    # Commit offsets even when there's nothing to insert (e.g. every event
    # in the batch was a dedup skip). Otherwise duplicates we intentionally
    # dropped would get re-read on restart and loop forever.
    if not rows:
        if messages:
            try:
                consumer.commit(asynchronous=False)
            except KafkaException as exc:
                log.warning("offset commit (dedup-only batch) failed: %s", exc)
        return
    t0 = time.monotonic()

    # Retry CH insert with exponential backoff so a transient CH hiccup
    # doesn't silently drop a batch. After 3 failures, route each row to
    # the DLQ individually and commit offsets so the pipeline moves on.
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            insert_batch(ch_client, rows)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            wait = 2 ** attempt
            log.error(
                "clickhouse insert failed (attempt %d/3) for %d rows: %s; "
                "retrying in %ds",
                attempt + 1, len(rows), exc, wait,
            )
            time.sleep(wait)

    if last_exc is not None:
        # 3 attempts failed. Preserve the FULL original message bytes for
        # every row in the DLQ — that's the only recoverable copy of the
        # data once we commit offsets. The old code wrote a summary
        # (event_id + event_name + occurred_at) and dropped properties on
        # the floor, making DLQ replay impossible.
        log.error(
            "clickhouse insert gave up after 3 attempts; DLQ-ing %d full payloads: %s",
            len(messages), last_exc,
        )
        reason = f"ch_insert_failed_3x: {last_exc}"
        for msg in messages:
            try:
                _route_to_dlq(dlq_producer, msg.value(), reason=reason)
            except Exception:  # noqa: BLE001
                pass
        try:
            dlq_producer.flush(5)
        except Exception:  # noqa: BLE001
            pass
        if messages:
            try:
                consumer.commit(asynchronous=False)
            except KafkaException as exc:
                log.warning("offset commit after DLQ failed: %s", exc)
        return

    # Insert succeeded. Mark dedup keys NOW (not before insert) so a failed
    # insert doesn't leave Redis claiming "already seen". Then commit offsets.
    _mark_seen([str(r[0]) for r in rows])

    if messages:
        try:
            consumer.commit(asynchronous=False)
        except KafkaException as exc:
            log.warning("offset commit failed: %s", exc)

    # Heartbeat after successful flush — query API /healthz reads this to
    # detect a wedged/dead writer.
    _write_heartbeat()

    elapsed = time.monotonic() - t0
    log.info("flushed %d rows in %.0fms (%.0f rows/s)",
             len(rows), elapsed * 1000, len(rows) / max(elapsed, 0.001))


def _route_to_dlq(dlq_producer, payload, reason: str) -> None:
    try:
        # Wrap original payload + reason in a small envelope
        wrapped = json.dumps({
            "reason": reason,
            "payload": payload.decode("utf-8", errors="replace") if isinstance(payload, (bytes, bytearray)) else str(payload),
            "ts": time.time(),
        }).encode("utf-8")
        dlq_producer.produce(TOPIC_DLQ, value=wrapped)
        dlq_producer.poll(0)
    except Exception as exc:  # noqa: BLE001
        log.warning("dlq produce failed: %s", exc)


def _maybe_log_progress(accepted: int, rejected: int, last_log_at: float) -> None:
    if time.monotonic() - last_log_at >= 5.0:
        log.info("progress: accepted=%d rejected=%d", accepted, rejected)


def _maybe_update_log_time(last_log_at: float) -> float:
    if time.monotonic() - last_log_at >= 5.0:
        return time.monotonic()
    return last_log_at


if __name__ == "__main__":
    main()
