"""
Async HTTP load generator for the PagarBook ingestion pipeline.

Fires events against django-ingest at a target req/s using aiohttp. Catalog
and JSON schemas are loaded dynamically from Postgres so properties always
match the 151 active events in events_catalog.

Purpose:
  - Smoke-test the live pipeline: load_gen -> django-ingest -> Kafka ->
    writer -> ClickHouse.
  - Produce a small slice (~2M events over 10 min at 3.5k/s) so panels
    show real end-to-end flow before bulk_seed fills the rest.

Usage:
    python tools/load_gen.py                            # 3500 req/s for 30s
    python tools/load_gen.py --rate 3500 --duration 600 # 10-min smoke run
    python tools/load_gen.py --base http://localhost:8000

Uses aiohttp (not httpx). httpx chokes at high concurrency because of
internal connection-pool locking; aiohttp is ~18x faster in our stack.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from datetime import datetime, timedelta, timezone

import aiohttp

import common


DEFAULT_BASE = "http://localhost:8000"
DEFAULT_TOKEN = "dev-load-gen-token"
DEFAULT_RATE = 3500
DEFAULT_DURATION = 30
DEFAULT_CONCURRENCY = 300
DEFAULT_SPREAD_DAYS = 0   # 0 = use now(); >0 = scatter occurred_at across past N days


def _pick_event_by_section_weights(catalog_names: list[str]) -> str:
    """Pick an event, weighted so each section's pick probability is
    proportional to its SECTION_PROFILES rate_per_event × (events in section).
    Avoids the uniform bias of random.choice(), which would drown out
    attendance/auth under 54-event staff_details."""
    # Compute once lazily
    if not hasattr(_pick_event_by_section_weights, "_weights"):
        import common as c
        per_event_weights = []
        for name in catalog_names:
            section = c.section_of(name)
            profile = c.SECTION_PROFILES.get(section)
            per_event_weights.append(profile.rate_per_event if profile else 0)
        _pick_event_by_section_weights._names = catalog_names
        _pick_event_by_section_weights._weights = per_event_weights
    return random.choices(
        _pick_event_by_section_weights._names,
        weights=_pick_event_by_section_weights._weights,
        k=1,
    )[0]


def _spread_timestamp(spread_days: int) -> datetime:
    """Scatter occurred_at across the past spread_days days, biased by
    hour-of-day so live traffic looks like organic shift patterns."""
    now = datetime.now(timezone.utc)
    day_offset = random.uniform(0, spread_days)
    base = now - timedelta(days=day_offset)
    hour = common.weighted_hour("business")
    return base.replace(
        hour=hour,
        minute=random.randint(0, 59),
        second=random.randint(0, 59),
        microsecond=0,
    )


def make_envelope(catalog: dict, catalog_names: list[str], spread_days: int) -> dict:
    name = _pick_event_by_section_weights(catalog_names)
    entry = catalog[name]
    occurred_at = (
        _spread_timestamp(spread_days) if spread_days > 0 else datetime.now(timezone.utc)
    ).isoformat()
    return {
        "event_id": str(common.random_event_id()),
        "event_name": name,
        "occurred_at": occurred_at,
        "user_id": common.random_user_id(),
        "session_id": common.random_session_id(),
        "country": common.random_country(),
        "source": common.DEFAULT_SOURCE,
        "app_version": common.random_app_version(),
        "schema_version": 1,
        "properties": entry.gen_properties(),
    }


# ── Stats ─────────────────────────────────────────────────────────────────

class Stats:
    def __init__(self):
        self.sent = 0
        self.success = 0
        self.client_error = 0
        self.server_error = 0
        self.connection_error = 0
        self.latencies_ms: list[float] = []

    def snapshot(self) -> dict:
        if self.latencies_ms:
            sorted_lat = sorted(self.latencies_ms)
            n = len(sorted_lat)
            p50 = sorted_lat[n // 2]
            p95 = sorted_lat[int(n * 0.95)]
            p99 = sorted_lat[int(n * 0.99)]
        else:
            p50 = p95 = p99 = 0.0
        return {
            "sent": self.sent,
            "success": self.success,
            "client_error": self.client_error,
            "server_error": self.server_error,
            "connection_error": self.connection_error,
            "p50_ms": round(p50, 1),
            "p95_ms": round(p95, 1),
            "p99_ms": round(p99, 1),
        }


# ── Worker loop ───────────────────────────────────────────────────────────

async def worker(
    worker_id: int,
    session: aiohttp.ClientSession,
    base: str,
    token: str,
    rate_per_worker: float,
    duration: float,
    spread_days: int,
    catalog: dict,
    catalog_names: list[str],
    stats: Stats,
):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    url = f"{base}/v1/ingest"
    interval = 1.0 / rate_per_worker if rate_per_worker > 0 else 0
    end_at = time.monotonic() + duration
    next_send = time.monotonic()

    while time.monotonic() < end_at:
        now = time.monotonic()
        if now < next_send:
            await asyncio.sleep(min(next_send - now, 0.001))
            continue

        envelope = make_envelope(catalog, catalog_names, spread_days)
        body = json.dumps(envelope, default=str)

        t0 = time.monotonic()
        try:
            async with session.post(url, data=body, headers=headers) as response:
                await response.read()
                elapsed_ms = (time.monotonic() - t0) * 1000
                stats.latencies_ms.append(elapsed_ms)
                stats.sent += 1
                if 200 <= response.status < 300:
                    stats.success += 1
                elif 400 <= response.status < 500:
                    stats.client_error += 1
                else:
                    stats.server_error += 1
        except aiohttp.ClientError:
            stats.sent += 1
            stats.connection_error += 1

        next_send += interval


# ── Main ──────────────────────────────────────────────────────────────────

async def run(args):
    print(f"load_gen: loading catalog from postgres...")
    catalog = common.load_catalog()
    if not catalog:
        print("ERROR: empty catalog — run migrations first.")
        return
    catalog_names = list(catalog.keys())
    print(f"load_gen: {len(catalog_names)} active events loaded")

    print(f"load_gen: target rate {args.rate} req/s, duration {args.duration}s, "
          f"concurrency {args.concurrency}")
    print(f"load_gen: base={args.base} token={'<set>' if args.token else '<unset>'}")
    if args.spread_days > 0:
        print(f"load_gen: scattering occurred_at across past {args.spread_days} days")

    rate_per_worker = args.rate / args.concurrency
    print(f"load_gen: each of {args.concurrency} workers sends ~{rate_per_worker:.1f} req/s\n")

    connector = aiohttp.TCPConnector(
        limit=args.concurrency * 2,
        limit_per_host=args.concurrency * 2,
        keepalive_timeout=30,
    )
    timeout = aiohttp.ClientTimeout(total=15, connect=5)

    stats = Stats()
    started_at = time.monotonic()

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        workers = [
            asyncio.create_task(worker(
                worker_id=i,
                session=session,
                base=args.base,
                token=args.token,
                rate_per_worker=rate_per_worker,
                duration=args.duration,
                spread_days=args.spread_days,
                catalog=catalog,
                catalog_names=catalog_names,
                stats=stats,
            ))
            for i in range(args.concurrency)
        ]
        progress_task = asyncio.create_task(
            print_progress(stats, args.duration, started_at)
        )
        await asyncio.gather(*workers, return_exceptions=True)
        progress_task.cancel()

    elapsed = time.monotonic() - started_at
    snapshot = stats.snapshot()
    actual_rate = snapshot["sent"] / max(elapsed, 0.001)

    print()
    print("=" * 64)
    print(f"  FINAL RESULTS  (elapsed {elapsed:.1f}s)")
    print("=" * 64)
    print(f"  target rate:       {args.rate} req/s")
    print(f"  actual rate:       {actual_rate:.0f} req/s")
    print(f"  total sent:        {snapshot['sent']:,}")
    print(f"  success (2xx):     {snapshot['success']:,}")
    print(f"  client error 4xx:  {snapshot['client_error']:,}")
    print(f"  server error 5xx:  {snapshot['server_error']:,}")
    print(f"  connection errors: {snapshot['connection_error']:,}")
    print(f"  latency p50:       {snapshot['p50_ms']} ms")
    print(f"  latency p95:       {snapshot['p95_ms']} ms")
    print(f"  latency p99:       {snapshot['p99_ms']} ms")
    print("=" * 64)


async def print_progress(stats: Stats, duration: float, started_at: float):
    try:
        while True:
            await asyncio.sleep(5)
            elapsed = time.monotonic() - started_at
            snapshot = stats.snapshot()
            rate = snapshot["sent"] / max(elapsed, 0.001)
            print(
                f"  [{elapsed:5.1f}s/{duration:.0f}s]  sent={snapshot['sent']:>10,}  "
                f"rate={rate:>6,.0f}/s  success={snapshot['success']:>10,}  "
                f"4xx={snapshot['client_error']:>5,}  5xx={snapshot['server_error']:>5,}  "
                f"errs={snapshot['connection_error']:>5,}  p95={snapshot['p95_ms']:>5.1f}ms"
            )
    except asyncio.CancelledError:
        pass


def main():
    parser = argparse.ArgumentParser(description="PagarBook ingestion load generator")
    parser.add_argument("--base", default=DEFAULT_BASE,
                        help=f"Ingest API base URL (default: {DEFAULT_BASE})")
    parser.add_argument("--token", default=DEFAULT_TOKEN,
                        help="Bearer token for /v1/ingest")
    parser.add_argument("--rate", type=int, default=DEFAULT_RATE,
                        help=f"Target requests per second (default: {DEFAULT_RATE})")
    parser.add_argument("--duration", type=int, default=DEFAULT_DURATION,
                        help=f"Test duration in seconds (default: {DEFAULT_DURATION})")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help=f"Concurrent workers (default: {DEFAULT_CONCURRENCY})")
    parser.add_argument("--spread-days", type=int, default=DEFAULT_SPREAD_DAYS,
                        help="Scatter occurred_at across past N days (0 = now)")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
