-- ClickHouse schema for PagarBook Event Analytics
-- Applied on first boot via /docker-entrypoint-initdb.d

CREATE DATABASE IF NOT EXISTS pb_analytics;

-- Raw events table — monthly partitions, ordered by the dominant filter pattern.
-- LowCardinality on enums for compression. JSON properties as String (queried
-- via JSONExtract only on the rare path; panels read materialized views).
CREATE TABLE IF NOT EXISTS pb_analytics.events
(
    event_id        UUID,
    event_name      LowCardinality(String),
    occurred_at     DateTime64(3),
    received_at     DateTime64(3) DEFAULT now64(3),
    user_id         String,
    session_id      String,
    country         LowCardinality(String),
    source          LowCardinality(String),
    app_version     LowCardinality(String),
    schema_version  UInt16 DEFAULT 1,
    properties      String DEFAULT '{}'
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (event_name, country, occurred_at)
-- 180-day retention on raw events. Materialized views hold the rollups
-- used by all panels, so we don't need raw rows past 6 months.
-- Drops full monthly partitions once every row in them ages out.
TTL toDateTime(occurred_at) + INTERVAL 180 DAY
SETTINGS index_granularity = 8192;

-- ─────────────────────────────────────────────────────────────────────────
-- Materialized views for fast panel queries
-- ─────────────────────────────────────────────────────────────────────────

-- Daily rollup: powers Overview, Trend (30d/90d), Event Health.
-- ~9k rows for a 30-day slice (38 events x 2 countries x 4 sources x 30 days).
CREATE MATERIALIZED VIEW IF NOT EXISTS pb_analytics.mv_events_daily
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (day, event_name, country, source)
POPULATE
AS
SELECT
    toDate(occurred_at) AS day,
    event_name,
    country,
    source,
    count() AS cnt
FROM pb_analytics.events
GROUP BY day, event_name, country, source;

-- Hourly rollup with 8-day TTL: powers Trend (7d range) at hourly grain.
-- Auto-drops rows older than 8 days so it stays small.
-- Monthly partitioning (toYYYYMM, not toDate) because back-dated bulk inserts
-- that span many days otherwise blow past max_partitions_per_insert_block (100).
-- The 8-day TTL keeps the table small regardless of partition granularity.
CREATE MATERIALIZED VIEW IF NOT EXISTS pb_analytics.mv_events_hourly_7d
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, event_name, country, source)
TTL hour + INTERVAL 8 DAY
POPULATE
AS
SELECT
    toStartOfHour(occurred_at) AS hour,
    event_name,
    country,
    source,
    count() AS cnt
FROM pb_analytics.events
GROUP BY hour, event_name, country, source;
