"""
ASGI entry point for the django-ingest container.

Wraps Django's ASGI app with a lifespan handler so we can:
  - start the disk-queue drain background task on startup
  - flush the Kafka producer on shutdown (no events lost on container stop)
"""
import asyncio
import logging
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")
os.environ["DJANGO_URLCONF"] = "api.urls_ingest"

from django.conf import settings  # noqa: E402

settings.ROOT_URLCONF = "api.urls_ingest"

from django.core.asgi import get_asgi_application  # noqa: E402

_django_app = get_asgi_application()
log = logging.getLogger(__name__)


async def _produce_for_drain(event_name: str, value: bytes) -> None:
    """Produce callable used by the disk-queue drain loop.
    Raises on failure so the drain loop knows to pause and retry later."""
    from analytics.kafka_producer import get_producer
    producer = get_producer()
    await asyncio.to_thread(
        producer.produce,
        settings.KAFKA_TOPIC_RAW,
        value,
        event_name.encode("utf-8") if event_name else None,
    )


async def application(scope, receive, send):
    """Top-level ASGI callable. Dispatches lifespan events ourselves
    (to start the drain task + flush on shutdown) and delegates
    everything else to the Django ASGI app."""
    if scope["type"] == "lifespan":
        drain_task: asyncio.Task | None = None
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    from analytics import disk_queue
                    drain_task = asyncio.create_task(
                        disk_queue.drain_loop(_produce_for_drain),
                        name="disk-queue-drain",
                    )
                    log.info("asgi_ingest: disk_queue drain task started")
                except Exception as exc:  # noqa: BLE001
                    log.error("asgi_ingest: failed to start drain task: %s", exc)
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                if drain_task is not None:
                    drain_task.cancel()
                    try:
                        await drain_task
                    except (asyncio.CancelledError, Exception):
                        pass
                # Flush the producer so anything buffered in librdkafka
                # gets shipped before we exit. 10s cap.
                try:
                    from analytics.kafka_producer import shutdown_producer
                    await asyncio.to_thread(shutdown_producer, 10.0)
                    log.info("asgi_ingest: producer flushed")
                except Exception as exc:  # noqa: BLE001
                    log.warning("asgi_ingest: producer shutdown failed: %s", exc)
                await send({"type": "lifespan.shutdown.complete"})
                return
    else:
        await _django_app(scope, receive, send)
