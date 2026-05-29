---
name: Data Model and Schema
description: Event envelope, ClickHouse table, catalog schema, and naming conventions.
type: plan
status: draft
---

# 05 — Data Model and Schema

## Event envelope (required fields)

Every event submitted to `/v1/ingest` must include:

| Field | Type | Notes |
|---|---|---|
| `event_id` | UUID v4 | Client-generated. Dedupe key. |
| `event_name` | string (snake_case, dotted) | Must exist in catalog or be routed to `unknown` stream. |
| `timestamp` | ISO8601 with tz | Client time. Sanity-checked ±24h vs server. |
| `user_id` | string, hashed | Nullable for pre-login events. No raw phone/email. |
| `session_id` | string | Nullable for server-only events. |
| `country` | enum: `IN` \| `BD` | Fallback derivable from IP at ingest. |
| `source` | enum: `server` \| `android` \| `ios` \| `web` | Set per SDK or service. |
| `app_version` | string | Nullable for server source. |
| `properties` | JSON object | Validated against catalog schema. |

Server-assigned at ingest:

| Field | Notes |
|---|---|
| `received_at` | Server time. Used for lag metrics and replay windows. |
| `ingest_node` | Which ingest instance processed it (for debugging). |
| `schema_version` | Which catalog schema version was used to validate. |

## Naming conventions

- Format: `domain.action_object` — e.g. `reimbursement.tab_opened`, `attendance.checkin_submitted`.
- Snake case for the action/object part. Dots separate domain from action.
- Past tense for completed actions (`claim_submitted`), present tense for UI state (`tab_opened`).
- Max length 80 chars.
- Enforced at catalog registration via regex + linter.

This matches the convention already used in `test_analytics.html`.

## ClickHouse: `events` table

```sql
CREATE TABLE events (
    event_id        UUID,
    event_name      LowCardinality(String),
    timestamp       DateTime64(3),
    received_at     DateTime64(3),
    user_id         String,
    session_id      String,
    country         LowCardinality(String),
    source          LowCardinality(String),
    app_version     LowCardinality(String),
    schema_version  UInt16,
    properties      String  -- JSON, queried via JSONExtract
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (event_name, country, timestamp)
TTL timestamp + INTERVAL 13 MONTH;
```

Notes:
- `LowCardinality(String)` for enum-ish fields — massive compression win.
- `properties` as raw JSON string, not tuple. We trade per-field columnar speed for schema flexibility. Materialized views handle the speed-critical paths.
- Partition = day. ~400 partitions at full retention, fine for ClickHouse.
- Order by `event_name` first because every UI query filters by event.

## Materialized views

### `mv_events_daily`
```sql
CREATE MATERIALIZED VIEW mv_events_daily
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (day, event_name, country, source)
AS
SELECT
    toDate(timestamp) AS day,
    event_name,
    country,
    source,
    count() AS cnt
FROM events
GROUP BY day, event_name, country, source;
```
Powers overview + trend + health panels.

### `mv_events_hourly_7d`
Same shape but `toStartOfHour(timestamp)`, TTL 8 days. Powers the 7d range with hourly fidelity.

### `mv_funnel_user_events`
```sql
CREATE MATERIALIZED VIEW mv_funnel_user_events
ENGINE = AggregatingMergeTree
ORDER BY (country, user_id, event_name)
AS
SELECT
    country,
    user_id,
    event_name,
    minState(timestamp) AS first_ts
FROM events
WHERE user_id != ''
GROUP BY country, user_id, event_name;
```
Powers funnel queries without scanning the full events table.

## Catalog (Postgres)

```sql
CREATE TABLE teams (
    id          SERIAL PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    slack_channel TEXT,
    created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE events_catalog (
    id          SERIAL PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    description TEXT NOT NULL,
    owner_team_id INT NOT NULL REFERENCES teams(id),
    source      TEXT NOT NULL CHECK (source IN ('server','client','both')),
    status      TEXT NOT NULL CHECK (status IN ('planned','active','deprecated')),
    sample_payload JSONB,
    created_at  TIMESTAMPTZ DEFAULT now(),
    updated_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE event_schemas (
    id          SERIAL PRIMARY KEY,
    event_id    INT NOT NULL REFERENCES events_catalog(id),
    version     INT NOT NULL,
    json_schema JSONB NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT now(),
    created_by  TEXT NOT NULL,
    UNIQUE (event_id, version)
);

CREATE TABLE event_tags (
    event_id    INT NOT NULL REFERENCES events_catalog(id),
    tag         TEXT NOT NULL,
    PRIMARY KEY (event_id, tag)
);

CREATE TABLE users (
    id          SERIAL PRIMARY KEY,
    email       TEXT UNIQUE NOT NULL,
    name        TEXT,
    role        TEXT NOT NULL CHECK (role IN ('viewer','owner','admin')),
    last_login  TIMESTAMPTZ
);

CREATE TABLE saved_views (
    id          SERIAL PRIMARY KEY,
    owner_user_id INT NOT NULL REFERENCES users(id),
    name        TEXT NOT NULL,
    panel_type  TEXT NOT NULL,
    filter_state JSONB NOT NULL,
    is_shared   BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE audit_log (
    id          BIGSERIAL PRIMARY KEY,
    actor_user_id INT NOT NULL REFERENCES users(id),
    action      TEXT NOT NULL,
    entity      TEXT NOT NULL,
    entity_id   TEXT,
    before      JSONB,
    after       JSONB,
    at          TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE app_tokens (
    id          SERIAL PRIMARY KEY,
    platform    TEXT NOT NULL,
    token_hash  TEXT UNIQUE NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT now(),
    expires_at  TIMESTAMPTZ
);
```

## PII policy

- Allowed in properties: opaque IDs, enum values, numerics, booleans, short free-text with an explicit allowlist.
- Disallowed: email, phone, national ID, exact geo (lat/lon beyond 2 decimals), IP.
- Enforced at schema registration: new schemas with PII-shaped fields fail CI.
- `user_id` is already a salted hash at the SDK layer.

## Seed data for v1

- Teams: one per PagarBook engineering team (payroll, attendance, reimbursement, geo, onboarding, etc.).
- Events: the 38 events in `test_analytics.html` are the v1 seed. Each gets a description, owner, source, sample payload.
- Users: lazy-created on first SSO login; default role is viewer.
