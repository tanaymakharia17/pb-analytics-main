"""
Realistic bulk seed for ClickHouse — direct insert path.

Loads the 151-event catalog + strict JSON schemas from Postgres, generates
schema-compliant dummy events with realistic time shape (section rates,
day-of-week, hour-of-day, month-boundary spikes, growth trend, festival
dips, Gaussian noise), and bulk-inserts straight into ClickHouse via
clickhouse-connect.

Skips the HTTP/Kafka path entirely — this is the fast path for filling
200 days of history in ~20 minutes at 130k+ rows/sec.

Funnel correlation pass: after the main random generator, fires dedicated
"completer" users for each of the 11 SavedFunnels with proper step-by-step
drop-offs so windowFunnel() reports realistic conversion curves.

Usage:
    python tools/bulk_seed.py                                # 160M over 200d
    python tools/bulk_seed.py --reset                        # wipe first
    python tools/bulk_seed.py --events 40000000 --days 200
    python tools/bulk_seed.py --batch-size 200000
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import clickhouse_connect

import common


CLICKHOUSE_HOST = common._env("CLICKHOUSE_HOST_LOCAL", "localhost")
CLICKHOUSE_PORT = int(common._env("CLICKHOUSE_PORT", "8123"))
CLICKHOUSE_USER = common._env("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = common._env("CLICKHOUSE_PASSWORD", "ch_dev_password")
CLICKHOUSE_DB = common._env("CLICKHOUSE_DATABASE", "pb_analytics")


EVENT_COLUMNS = [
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
]


def _row_for(event_name: str, entry: common.CatalogEntry, d: date, now_dt: datetime) -> tuple:
    section = common.section_of(event_name)
    profile = common.SECTION_PROFILES.get(section)
    hod = profile.hod if profile else "flat"
    hour = common.weighted_hour(hod)
    occurred_at = datetime.combine(d, datetime.min.time()).replace(
        hour=hour,
        minute=random.randint(0, 59),
        second=random.randint(0, 59),
        tzinfo=timezone.utc,
    )
    import json as _json
    return (
        uuid.uuid4(),
        event_name,
        occurred_at,
        now_dt,
        common.random_user_id(),
        common.random_session_id(),
        common.random_country(),
        common.DEFAULT_SOURCE,
        common.random_app_version(),
        1,
        _json.dumps(entry.gen_properties(), default=str),
    )


def _correlated_row(
    event_name: str,
    entry: common.CatalogEntry,
    user_id: str,
    occurred_at: datetime,
    country: str,
    now_dt: datetime,
) -> tuple:
    import json as _json
    return (
        uuid.uuid4(),
        event_name,
        occurred_at,
        now_dt,
        user_id,
        common.random_session_id(),
        country,
        common.DEFAULT_SOURCE,
        common.random_app_version(),
        1,
        _json.dumps(entry.gen_properties(), default=str),
    )


def main():
    parser = argparse.ArgumentParser(description="Realistic bulk seed for ClickHouse")
    parser.add_argument("--days", type=int, default=200)
    parser.add_argument("--events", type=int, default=160_000_000,
                        help="Approximate total events (actual varies +/-10 percent due to seasonality)")
    parser.add_argument("--batch-size", type=int, default=150_000)
    parser.add_argument("--reset", action="store_true",
                        help="TRUNCATE events + materialized views first")
    parser.add_argument("--seed", type=int, default=None,
                        help="Random seed for reproducibility")
    args = parser.parse_args()

    if args.seed is not None:
        random.seed(args.seed)

    print(f"bulk_seed: target ~{args.events:,} events across {args.days} days")
    print(f"bulk_seed: clickhouse={CLICKHOUSE_HOST}:{CLICKHOUSE_PORT} db={CLICKHOUSE_DB}")
    print(f"bulk_seed: postgres={common.POSTGRES_HOST}:{common.POSTGRES_PORT}")
    print(f"bulk_seed: batch_size={args.batch_size:,}")
    if args.reset:
        print("bulk_seed: --reset enabled, will TRUNCATE existing data")
    print()

    catalog = common.load_catalog()
    if not catalog:
        print("ERROR: empty catalog — run migrations first.")
        sys.exit(1)
    print(f"loaded catalog: {len(catalog)} active events")

    # Compute per-day base total from section profiles
    base_total_per_day = 0.0
    for name in catalog:
        section = common.section_of(name)
        profile = common.SECTION_PROFILES.get(section)
        if profile:
            base_total_per_day += profile.rate_per_event
    target_per_day = args.events / max(args.days, 1)
    rate_scale = target_per_day / base_total_per_day if base_total_per_day > 0 else 1.0
    print(f"base sum: {base_total_per_day:,.0f}/day, target: {target_per_day:,.0f}/day, "
          f"scale: {rate_scale:.3f}")

    client = clickhouse_connect.get_client(
        host=CLICKHOUSE_HOST,
        port=CLICKHOUSE_PORT,
        username=CLICKHOUSE_USER,
        password=CLICKHOUSE_PASSWORD,
        database=CLICKHOUSE_DB,
    )

    insert_settings = {
        "max_partitions_per_insert_block": 2000,
        "async_insert": 0,
    }

    if args.reset:
        print("\n— truncating events + materialized views —")
        client.command("TRUNCATE TABLE pb_analytics.events")
        client.command("TRUNCATE TABLE pb_analytics.mv_events_daily")
        client.command("TRUNCATE TABLE pb_analytics.mv_events_hourly_7d")
        print("truncate complete")

    before = client.query("SELECT count(*) FROM pb_analytics.events").result_rows[0][0]
    print(f"\nbefore: {before:,} events in pb_analytics.events\n")

    started_at = time.monotonic()
    now_dt = datetime.now(timezone.utc)
    today = now_dt.date()

    # Pre-compute target counts per (day, event) so we can show progress
    print("computing daily targets...")
    daily_targets: list[tuple[date, dict[str, int]]] = []
    for day_offset in range(args.days, -1, -1):
        d = today - timedelta(days=day_offset)
        day_counts = {}
        for name in catalog:
            day_counts[name] = common.expected_daily_count(name, d, today, args.days, rate_scale)
        daily_targets.append((d, day_counts))

    total_target = sum(sum(c.values()) for _, c in daily_targets)
    print(f"computed: {total_target:,} total events, {total_target / len(daily_targets):,.0f}/day avg\n")

    # ── Main random generation ────────────────────────────────────────
    batch: list[tuple] = []
    inserted = 0
    batches_run = 0

    def flush_batch():
        nonlocal batches_run
        if not batch:
            return
        client.insert(
            "events", batch, column_names=EVENT_COLUMNS,
            database=CLICKHOUSE_DB, settings=insert_settings,
        )
        batches_run += 1
        elapsed = time.monotonic() - started_at
        rate = inserted / max(elapsed, 0.001)
        pct = (inserted / total_target) * 100 if total_target else 0.0
        eta_sec = (total_target - inserted) / max(rate, 1) if total_target else 0
        print(
            f"  batch {batches_run:>4d}: inserted={inserted:>12,} / {total_target:,}  "
            f"({pct:5.1f}%)  rate={rate:>7,.0f} rows/s  eta={eta_sec:5.0f}s"
        )
        batch.clear()

    for d, counts in daily_targets:
        for name, n in counts.items():
            if n == 0:
                continue
            entry = catalog[name]
            for _ in range(n):
                batch.append(_row_for(name, entry, d, now_dt))
                inserted += 1
                if len(batch) >= args.batch_size:
                    flush_batch()
    flush_batch()

    # ── Funnel correlation pass ────────────────────────────────────────
    print("\n— funnel correlation pass —")
    funnel_started = time.monotonic()
    funnel_inserted = 0

    for funnel in common.FUNNEL_COHORTS:
        rows = _generate_funnel_completers(funnel, catalog, args.days, today, now_dt)
        if not rows:
            print(f"  {funnel['name']:<30} (no rows)")
            continue
        for i in range(0, len(rows), args.batch_size):
            chunk = rows[i:i + args.batch_size]
            client.insert(
                "events", chunk, column_names=EVENT_COLUMNS,
                database=CLICKHOUSE_DB, settings=insert_settings,
            )
        funnel_inserted += len(rows)
        print(f"  {funnel['name']:<30} +{len(rows):>10,} rows")

    funnel_elapsed = time.monotonic() - funnel_started
    print(f"  funnel correlation done: {funnel_inserted:,} rows in {funnel_elapsed:.1f}s")
    inserted += funnel_inserted

    elapsed = time.monotonic() - started_at
    after = client.query("SELECT count(*) FROM pb_analytics.events").result_rows[0][0]

    print()
    print("=" * 72)
    print(f"  inserted {inserted:,} events in {elapsed:.1f}s ({elapsed / 60:.1f} min)")
    print(f"  rate: {inserted / elapsed:,.0f} rows/sec")
    print(f"  ClickHouse events: {before:,} -> {after:,} (delta {after - before:,})")
    print("=" * 72)

    mv_daily = client.query("SELECT count(*), sum(cnt) FROM pb_analytics.mv_events_daily").result_rows[0]
    mv_hourly = client.query("SELECT count(*), sum(cnt) FROM pb_analytics.mv_events_hourly_7d").result_rows[0]
    print(f"  mv_events_daily:     {mv_daily[0]:,} rows, sum(cnt)={mv_daily[1]:,}")
    print(f"  mv_events_hourly_7d: {mv_hourly[0]:,} rows, sum(cnt)={mv_hourly[1]:,}")

    print("\n  top 10 events by total volume:")
    top = client.query("""
        SELECT event_name, sum(cnt) AS total
        FROM pb_analytics.mv_events_daily
        GROUP BY event_name
        ORDER BY total DESC
        LIMIT 10
    """).result_rows
    for name, total in top:
        print(f"    {name:<55} {total:>14,}")

    print("\n  bottom 5 events by total volume:")
    bot = client.query("""
        SELECT event_name, sum(cnt) AS total
        FROM pb_analytics.mv_events_daily
        GROUP BY event_name
        ORDER BY total ASC
        LIMIT 5
    """).result_rows
    for name, total in bot:
        print(f"    {name:<55} {total:>14,}")


def _generate_funnel_completers(
    funnel: dict,
    catalog: dict,
    days: int,
    today: date,
    now_dt: datetime,
) -> list[tuple]:
    rows: list[tuple] = []
    steps = [s for s in funnel["steps"] if s in catalog]
    if len(steps) < 2:
        return rows
    starters_per_day = funnel["starters_per_day"]
    conversions = funnel["conversions"]
    base_uid = funnel["user_id_base"]
    max_gap_min = funnel["max_step_gap_minutes"]
    uses_attendance = any(s.startswith(("attendance.", "staff_details.mark")) for s in steps)
    uses_work = any(
        common.section_of(s) in ("attendance", "staff_details", "staff", "payment", "reports", "cashbook")
        for s in steps
    )
    uid_counter = 0

    for day_offset in range(days, -1, -1):
        d = today - timedelta(days=day_offset)
        weekday = d.weekday()
        day_mod = 1.0
        if uses_work or uses_attendance:
            if weekday == 6:
                day_mod *= 0.40
            elif weekday == 5:
                day_mod *= 0.80
        day_mod *= common.growth_factor(d, today, days)
        day_mod *= common.festival_dip(d, random)
        n_starters = max(0, int(round(starters_per_day * day_mod * max(0.0, random.gauss(1.0, 0.10)))))

        for _ in range(n_starters):
            user_id = f"user_{base_uid + uid_counter}"
            uid_counter += 1
            country = common.random_country()

            # Step 1 timestamp — pick a plausible hour based on the first step's section
            first_section = common.section_of(steps[0])
            profile = common.SECTION_PROFILES.get(first_section)
            hod = profile.hod if profile else "business"
            hour = common.weighted_hour(hod)
            t = datetime.combine(d, datetime.min.time()).replace(
                hour=hour,
                minute=random.randint(0, 59),
                second=random.randint(0, 59),
                tzinfo=timezone.utc,
            )

            rows.append(_correlated_row(steps[0], catalog[steps[0]], user_id, t, country, now_dt))
            for i in range(1, len(steps)):
                if random.random() >= conversions[i - 1]:
                    break
                gap = random.randint(1, max_gap_min)
                t = t + timedelta(minutes=gap)
                rows.append(_correlated_row(steps[i], catalog[steps[i]], user_id, t, country, now_dt))
    return rows


if __name__ == "__main__":
    main()
