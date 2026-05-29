"""
Views for django-ingest and django-query.

django-ingest exposes:
- POST /v1/ingest  — async, single-event, fire-and-forget Kafka produce
- GET  /healthz    — dependency check (Postgres + Redis + Kafka)

django-query exposes:
- GET  /healthz    — dependency check (Postgres + Redis + ClickHouse)
"""
import asyncio
import json
import logging
import time
import uuid

from django.conf import settings
from django.db import connection
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from analytics.auth_cache import lookup_token
from analytics.kafka_producer import get_producer
from analytics import disk_queue

log = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────────────────────
# POST /v1/ingest  (django-ingest)
# ────────────────────────────────────────────────────────────────────────────

REQUIRED_FIELDS = ("event_name", "occurred_at", "country", "source")
ALLOWED_SOURCES = {"server", "android", "ios", "web"}

# Bounds for occurred_at sanity check — reject clearly-broken client clocks
# before events reach Kafka. Values outside this window pollute Trend / Funnel
# aggregations in ways that are very expensive to undo.
_OCCURRED_AT_MAX_FUTURE_SECS = 3600          # 1 hour in the future
_OCCURRED_AT_MAX_PAST_SECS = 2 * 365 * 86400  # 2 years in the past


@csrf_exempt
async def ingest_noop(_request):
    """Diagnostic endpoint: bare async view that does nothing.
    Used to isolate Django/middleware overhead from the ingest pipeline."""
    return JsonResponse({"ok": True}, status=200)


@csrf_exempt
@require_POST
async def ingest(request):
    # ── Auth ──
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JsonResponse({"error": "missing bearer"}, status=401)
    token_plaintext = auth_header[7:].strip()
    token_id = await lookup_token(token_plaintext)
    if token_id is None:
        return JsonResponse({"error": "invalid token"}, status=401)

    # ── Body parse ──
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json"}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "body must be an object"}, status=400)

    # ── Envelope validation ──
    missing = [f for f in REQUIRED_FIELDS if f not in body]
    if missing:
        return JsonResponse({"error": f"missing fields: {missing}"}, status=400)
    if body["source"] not in ALLOWED_SOURCES:
        return JsonResponse({"error": f"invalid source: {body['source']}"}, status=400)

    # Normalize event_name: lowercase + strip so "Foo.Bar " and "foo.bar"
    # aren't counted as separate events in ClickHouse.
    ev_name = body.get("event_name")
    if not isinstance(ev_name, str) or not ev_name.strip():
        return JsonResponse({"error": "event_name must be a non-empty string"}, status=400)
    body["event_name"] = ev_name.strip().lower()

    # user_id must be non-empty — funnels can't correlate anonymous events
    # and empty string user_ids create noise in uniqExact counts.
    user_id = body.get("user_id")
    if not isinstance(user_id, str) or not user_id.strip():
        return JsonResponse({"error": "user_id must be a non-empty string"}, status=400)
    body["user_id"] = user_id.strip()

    # Validate occurred_at range. Accept ISO-8601 or Unix seconds.
    occurred_raw = body["occurred_at"]
    try:
        if isinstance(occurred_raw, (int, float)):
            occurred_ts = float(occurred_raw)
        elif isinstance(occurred_raw, str):
            from datetime import datetime as _dt
            occurred_ts = _dt.fromisoformat(
                occurred_raw.replace("Z", "+00:00")
            ).timestamp()
        else:
            return JsonResponse(
                {"error": "occurred_at must be ISO-8601 string or unix timestamp"},
                status=400,
            )
    except (ValueError, TypeError):
        return JsonResponse(
            {"error": "occurred_at is not a parseable timestamp"},
            status=400,
        )
    now_ts = time.time()
    if occurred_ts > now_ts + _OCCURRED_AT_MAX_FUTURE_SECS:
        return JsonResponse({"error": "occurred_at is in the future"}, status=400)
    if occurred_ts < now_ts - _OCCURRED_AT_MAX_PAST_SECS:
        return JsonResponse({"error": "occurred_at is too old"}, status=400)

    # ── Server-side stamping ──
    if "event_id" not in body or not body["event_id"]:
        body["event_id"] = str(uuid.uuid4())
    body["received_at"] = time.time()

    # ── Fire-and-forget Kafka produce (off the event loop) ──
    # Producer.produce() is sync and acquires the GIL; calling it directly
    # from the async view serializes all in-flight requests on this worker.
    # asyncio.to_thread dispatches to the default executor so multiple
    # requests can produce in parallel.
    #
    # If the produce fails for ANY reason (Kafka unreachable, buffer full,
    # timeout, broker restart), we fall back to the on-disk queue and
    # still return 202 to the client. A background drain task ships those
    # envelopes back into Kafka once it recovers. The only time we reject
    # a valid request is when the disk queue itself is full (503).
    # Two layers of fallback:
    # 1. Sync: if producer.produce() raises (e.g. BufferError because the
    #    librdkafka internal queue is completely full), we immediately
    #    enqueue to disk and return 202.
    # 2. Async via delivery callback: if produce() returns successfully
    #    but the broker later fails to accept the message (delivery timeout,
    #    broker down during the flight), the delivery callback writes the
    #    envelope to the disk queue from the poll thread.
    fallback_used = False
    try:
        from analytics.kafka_producer import _delivery_callback

        def _do_produce():
            producer = get_producer()
            producer.produce(
                topic=settings.KAFKA_TOPIC_RAW,
                value=json.dumps(body).encode("utf-8"),
                key=body["event_name"].encode("utf-8"),
                on_delivery=_delivery_callback,
            )

        await asyncio.to_thread(_do_produce)
    except Exception as exc:  # noqa: BLE001
        log.warning("produce failed, falling back to disk queue: %s", exc)
        try:
            await asyncio.to_thread(disk_queue.enqueue, body)
            fallback_used = True
        except disk_queue.QueueFullError:
            log.error("disk queue full, rejecting request")
            return JsonResponse({"error": "queue full, retry later"}, status=503)
        except Exception as disk_exc:  # noqa: BLE001
            log.error("disk queue enqueue failed: %s", disk_exc)
            return JsonResponse({"error": "internal error"}, status=500)

    resp = {"accepted": 1, "event_id": body["event_id"]}
    if fallback_used:
        resp["buffered"] = True
    return JsonResponse(resp, status=202)


# ────────────────────────────────────────────────────────────────────────────
# GET /healthz  (both services, different dep checks)
# ────────────────────────────────────────────────────────────────────────────

def _check_postgres() -> tuple[bool, str]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _check_redis() -> tuple[bool, str]:
    try:
        cache.set("healthz_probe", "1", timeout=10)
        if cache.get("healthz_probe") != "1":
            return False, "round-trip mismatch"
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _check_kafka() -> tuple[bool, str]:
    try:
        from confluent_kafka.admin import AdminClient

        admin = AdminClient(
            {"bootstrap.servers": settings.KAFKA_BOOTSTRAP_SERVERS}
        )
        metadata = admin.list_topics(timeout=5)
        broker_count = len(metadata.brokers)
        if broker_count == 0:
            return False, "no brokers reachable"
        return True, f"{broker_count} broker(s)"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _check_clickhouse() -> tuple[bool, str]:
    try:
        import clickhouse_connect

        client = clickhouse_connect.get_client(
            host=settings.CLICKHOUSE_HOST,
            port=settings.CLICKHOUSE_PORT,
            username=settings.CLICKHOUSE_USER,
            password=settings.CLICKHOUSE_PASSWORD,
            connect_timeout=5,
        )
        result = client.query("SELECT 1").result_rows
        if not result or result[0][0] != 1:
            return False, "unexpected query result"
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


# ── Real liveness checks (not just dep reachability) ─────────────────────
#
# /healthz returning 200 used to mean "Postgres/Redis/Kafka can be reached."
# That's necessary but nowhere near sufficient — the writer can be wedged,
# consumer lag can be hours, and the disk queue can be filling, all while
# every dep check passes. These two functions promote /healthz from a
# reachability probe to an actual pipeline-alive probe.

# Writer's heartbeat is fresh within this many seconds. Writer writes the
# key every successful flush; flushes happen at most every BATCH_TIMEOUT_S
# (5s in the writer). 120s gives plenty of margin for a slow CH insert
# during an actual flush attempt.
WRITER_HEARTBEAT_MAX_AGE_S = 120
WRITER_HEARTBEAT_KEY = "writer:heartbeat"

# Disk-queue thresholds. Anything older than 5 minutes means Kafka has
# been unreachable for a while; anything >80% of cap means we're at risk
# of returning 503 to clients soon.
DISK_QUEUE_OLDEST_MAX_S = 300
DISK_QUEUE_BYTES_PCT = 0.8


def _check_writer_heartbeat() -> tuple[bool, str]:
    """Returns OK if the writer is alive.

    "Alive" means one of:
      - never flushed yet (cold start — writer might just be starting)
      - flushed within WRITER_HEARTBEAT_MAX_AGE_S

    Only fails when the writer has flushed at least once historically
    AND the most recent flush is stale — that's the wedged-writer case
    we actually want to page on. The grace period for cold start is
    necessary because the container healthcheck blocks startup; failing
    on missing heartbeat would create a dependency loop.
    """
    try:
        raw = cache.client.get_client().get(WRITER_HEARTBEAT_KEY)
    except Exception as exc:  # noqa: BLE001
        return True, f"redis unavailable: {exc}"
    if raw is None:
        return True, "writer has not yet flushed (cold start)"
    try:
        last = int(raw)
    except (TypeError, ValueError):
        return False, f"unparseable heartbeat: {raw!r}"
    age = int(time.time()) - last
    if age > WRITER_HEARTBEAT_MAX_AGE_S:
        return False, f"writer heartbeat is {age}s old (>{WRITER_HEARTBEAT_MAX_AGE_S}s)"
    return True, f"writer flushed {age}s ago"


def _check_disk_queue() -> tuple[bool, str]:
    """Returns OK if the disk-fallback queue is empty OR draining freshly.
    Fails loudly when files are aging or bytes approach the cap."""
    try:
        stats = disk_queue.status()
    except Exception as exc:  # noqa: BLE001
        return False, f"status read failed: {exc}"
    age = int(stats.get("oldest_file_age_seconds", 0) or 0)
    bytes_used = int(stats.get("total_bytes", 0) or 0)
    bytes_max = int(stats.get("max_bytes", 1) or 1)
    pct = bytes_used / bytes_max if bytes_max > 0 else 0.0
    if age > DISK_QUEUE_OLDEST_MAX_S:
        return False, f"oldest file is {age}s old (>{DISK_QUEUE_OLDEST_MAX_S}s)"
    if pct > DISK_QUEUE_BYTES_PCT:
        return False, f"queue is {pct:.0%} full (>{DISK_QUEUE_BYTES_PCT:.0%})"
    return True, f"{bytes_used}B / oldest {age}s"


def _build_status(checks: dict[str, tuple[bool, str]]) -> tuple[dict, int]:
    deps = {
        name: {"ok": ok, "detail": detail} for name, (ok, detail) in checks.items()
    }
    all_ok = all(item["ok"] for item in deps.values())
    return {"ok": all_ok, "deps": deps}, (200 if all_ok else 503)


def healthz_ingest(_request):
    checks = {
        "postgres": _check_postgres(),
        "redis": _check_redis(),
        "kafka": _check_kafka(),
        # Disk queue is part of liveness for the ingest path — a backed-up
        # queue means we're about to start 503-ing clients.
        "disk_queue": _check_disk_queue(),
    }
    body, status = _build_status(checks)
    body["service"] = "django-ingest"
    # Always include the raw stats blob, even when the gate passed, so
    # operators can see queue state at a glance.
    try:
        body["disk_queue_stats"] = disk_queue.status()
    except Exception as exc:  # noqa: BLE001
        body["disk_queue_stats"] = {"error": str(exc)}
    return JsonResponse(body, status=status)


def healthz_query(_request):
    checks = {
        "postgres": _check_postgres(),
        "redis": _check_redis(),
        "clickhouse": _check_clickhouse(),
        # The writer is upstream of every query result. If it's wedged,
        # the freshness SLO is busted even though queries still succeed.
        "writer_heartbeat": _check_writer_heartbeat(),
    }
    body, status = _build_status(checks)
    body["service"] = "django-query"
    return JsonResponse(body, status=status)
