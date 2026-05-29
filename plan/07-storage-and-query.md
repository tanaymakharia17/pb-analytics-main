---
name: Storage and Query
description: ClickHouse layout, materialized views, and the named query templates that power every UI panel.
type: plan
status: draft
---

# 07 — Storage and Query

## Storage

See `05-data-model-and-schema.md` for the DDL. Recap:

- `events` — raw events, partitioned daily, ordered by `(event_name, country, timestamp)`, 13-month TTL.
- `mv_events_daily` — daily rollup by `(day, event_name, country, source)`.
- `mv_events_hourly_7d` — hourly rollup, 8-day TTL, for the 7d range panels.
- `mv_funnel_user_events` — per-user first-touch table for funnels.

## Why this layout

- **Partition by day.** Natural query pattern (most filters are date ranges). Enables partition drop on TTL.
- **Order by event_name first.** Every UI query filters by one or a few event names. Putting event_name in the primary key means ClickHouse skips 99% of the table for a typical query.
- **LowCardinality on enums.** ~5× compression on country / source / event_name columns.
- **JSON string for `properties`.** We accept the ~20% query-time penalty because (a) materialized views handle hot paths, (b) schema flexibility matters more than raw speed on properties lookups, (c) PMs rarely query by property values in v1.

## Query templates

The query API exposes **no SQL passthrough**. Every endpoint is backed by a named template. Parameters are typed. This is how we hold the NFR-1 p95 budget.

### T1 — `overview(country, range)`
```sql
SELECT
    sum(cnt) AS total_volume,
    uniqExact(event_name) AS distinct_events,
    sum(cnt) / {range_days} AS avg_daily,
    sumIf(cnt, source = 'server') AS server_volume,
    sumIf(cnt, source != 'server') AS client_volume
FROM mv_events_daily
WHERE day BETWEEN {from} AND {to}
  AND country IN ({countries});
```

### T2 — `top_events(country, range, limit)`
```sql
SELECT event_name, sum(cnt) AS total
FROM mv_events_daily
WHERE day BETWEEN {from} AND {to}
  AND country IN ({countries})
GROUP BY event_name
ORDER BY total DESC
LIMIT {limit};
```

### T3 — `trend(event_names[], country, range, grain)`
```sql
SELECT
    {grain_fn}(day) AS bucket,
    event_name,
    sum(cnt) AS cnt
FROM {source_mv}  -- mv_events_daily or mv_events_hourly_7d by grain
WHERE event_name IN ({event_names})
  AND day BETWEEN {from} AND {to}
  AND country IN ({countries})
GROUP BY bucket, event_name
ORDER BY bucket;
```

### T4 — `funnel(steps[], country, range, window_days)`
Approach: use `mv_funnel_user_events` to get per-user first-touch per event, then sequence within the window.
```sql
WITH user_events AS (
    SELECT
        user_id,
        event_name,
        finalizeAggregation(first_ts) AS first_ts
    FROM mv_funnel_user_events
    WHERE country IN ({countries})
      AND event_name IN ({steps})
      AND first_ts BETWEEN {from} AND {to}
)
SELECT
    step,
    count() AS users
FROM (
    SELECT
        arrayCompact(
            arrayFilter(x -> x > 0, [
                /* for each step index, emit first_ts or 0 */
            ])
        ) AS chain,
        length(chain) AS step
    FROM user_events
    GROUP BY user_id
)
GROUP BY step
ORDER BY step;
```
(Exact SQL to be finalized in Phase 4. The shape here is for review, not a final implementation.)

### T5 — `event_health(range)` — later phase
```sql
SELECT
    event_name,
    sum(cnt) AS total,
    sumIf(cnt, source = 'android') AS android,
    sumIf(cnt, source = 'ios') AS ios,
    sumIf(cnt, source = 'web') AS web,
    sumIf(cnt, source = 'server') AS server,
    /* period delta computed via two ranges */
FROM mv_events_daily
WHERE day BETWEEN {from} AND {to}
GROUP BY event_name;
```

## Query API surface

One endpoint per template:

| Endpoint | Template | Panel |
|---|---|---|
| `GET /panels/overview` | T1 + T2 | Overview |
| `GET /panels/trend` | T3 | Trend |
| `GET /panels/funnel` | T4 | Funnel |
| `GET /panels/health` | T5 | Health (later) |
| `GET /events` | Postgres | Dictionary |

All endpoints take `country` and `range` as standard params. Others are endpoint-specific.

## Caching

- **Where.** In the query API, not in ClickHouse.
- **Key.** `(endpoint, canonical_params, max_received_at // 60)` — rounding `max_received_at` to the minute gives free invalidation as time moves.
- **Store.** Redis in prod, in-process LRU in local dev.
- **TTL.** 5 min. Most dashboard reloads within that window return cached.
- **Invalidation.** Natural expiry. Catalog mutations invalidate the `GET /events` cache explicitly.

## Latency budgets (enforced in CI via synthetic dataset)

| Endpoint | p95 budget |
|---|---|
| `GET /panels/overview` | 500 ms |
| `GET /panels/trend` | 500 ms |
| `GET /panels/funnel` | 3 s |
| `GET /panels/health` | 1 s |
| `GET /events` | 100 ms |

Cache misses. With cache, p95 should be well under half of these.

## When to scale

Triggers for moving from single-node to sharded/replicated ClickHouse:

- Disk usage > 70% for 7 days.
- Any single query template p95 > 80% of its latency budget for 7 days.
- Writer lag p95 > 30s for 7 days.

Don't pre-shard. Single-node ClickHouse will comfortably hold PagarBook's volume for a long time — don't add operational complexity until a metric tells you to.
