# Reliability Roadmap — Zero Downtime, No Data Loss, No Inconsistency

The three durability goals for PagarBook Analytics, ranked by what one
solo engineer can ship without infra/SRE help. Captures the full failure
catalog from the architecture review and slots each fix into a tier the
human can actually deliver.

This is not a feature roadmap. It exists to answer one question: **if a
client fires an event right now, what guarantees can we make about it
ending up in ClickHouse, queryable, and counted exactly once?**

---

## The three goals (and why they're separate)

### Goal 1 — Zero downtime (ingest always accepts events)
A valid `POST /v1/ingest` from any authenticated client returns 2xx
during normal operation AND during all "expected" failure modes
(broker restart, DB hiccup, container redeploy).

### Goal 2 — No data loss
Every event that returns 2xx to the client must eventually land in
ClickHouse. No silent drops. Recoverable from any single-component
failure (Kafka broker restart, writer crash, ClickHouse outage,
Postgres outage).

### Goal 3 — No inconsistent data
Two queries with the same parameters return the same answer. No
duplicates from at-least-once delivery, no off-by-timezone bugs, no
case/whitespace drift, no silent query truncation, no MV vs raw table
divergence.

These goals overlap but each has a different root cause class.

---

## Current state — what's already safe

These are not aspirational. They work today:

- ✅ Bearer-token auth with in-process LRU cache (Postgres only on cold
  miss)
- ✅ Async ingest view that doesn't block the event loop on producer
  calls (`asyncio.to_thread`)
- ✅ Writer commits Kafka offsets AFTER successful ClickHouse insert
  (at-least-once, no silent drops)
- ✅ Schema validation lenient for `source=client`, strict for
  `source=server` (avoids dropping mobile traffic on schema drift)
- ✅ DLQ topic exists for events that fail validation
- ✅ ClickHouse materialized views are monthly-partitioned (no more
  `TOO_MANY_PARTS` on backdated bulk inserts)
- ✅ `mv_events_hourly_7d` has 8-day TTL so it stays small
- ✅ Materialized views are populated via `POPULATE` so re-creates work
- ✅ Idempotent `event_id` UUID is auto-stamped if missing — clients
  CAN dedup on their side if they want
- ✅ Healthchecks on every container with sane retry counts
- ✅ Single dev token seeded via migration; can be rotated with
  another migration

---

## Current state — known gaps

These are the failures we have NO mitigation for today:

- ❌ Kafka unreachable → ingest returns 5xx → events lost (no disk
  fallback)
- ❌ Single Kafka broker, replication factor 1 → any broker restart =
  data loss window
- ❌ Postgres down → auth lookup fails → ingest rejects all requests
- ❌ Poison-pill message in Kafka → writer crash-loops forever
- ❌ At-least-once duplicates land in ClickHouse with no dedup
- ❌ `event_name` not normalized at ingest → `Foo.Bar` and `foo.bar `
  counted as different events
- ❌ `occurred_at` not validated → future-dated and ancient events
  pollute aggregations
- ❌ Empty `user_id` accepted → funnel correlation breaks silently
- ❌ Postgres has no backups (catalog + tokens at risk)
- ❌ ClickHouse has no backups (all events at risk)
- ❌ Query API has no auth (anyone on LAN can read all events)
- ❌ No rate limiting per token
- ❌ No monitoring/alerting on consumer lag, disk, DLQ size
- ❌ No structured logging
- ❌ Logs ship plaintext bearer tokens if `Authorization` header is
  ever logged
- ❌ Dictionary edits don't audit-log who changed what
- ❌ TLS not configured (HTTP only on LAN)
- ❌ Mobile/web clients would need long-lived bearer tokens
  (no JWT issuance)

---

## Tier 1 — Trivial wins (under 1 hour each)

These are one-file edits that ship in a single sitting. They give the
biggest reliability uplift per line of code. Each has a clear blast
radius and is hard to break.

| # | Item | Goals | LOC | File(s) |
|---|---|---|---|---|
| 1 | Normalize `event_name` (lowercase + strip) at ingest | Consistency | 3 | `api/analytics/views.py` |
| 2 | Validate `occurred_at` range (reject > 1h future, > 2y past) | Consistency | 15 | `api/analytics/views.py` |
| 3 | Reject empty `user_id` at ingest | Consistency | 5 | `api/analytics/views.py` |
| 4 | Poison-pill wrapper in writer (try/except → DLQ) | Zero downtime, no loss | 30 | `workers/writer.py` |
| 5 | Bump Postgres connection pool from 5 → 20 | Zero downtime | 1 | `api/api/settings.py` |
| 6 | Docker log file rotation (max-size 100m, max-file 3) | Operability | 6 per service | `docker-compose.yml` |
| 7 | Set `DATA_UPLOAD_MAX_MEMORY_SIZE = 65536` (64KB) explicitly | Consistency | 1 | `api/api/settings.py` |
| 8 | Scrub `Authorization` header from log records | Security | 10 | `api/api/settings.py` LOGGING |
| 9 | `restart: unless-stopped` on every service | Zero downtime | 1 per service | `docker-compose.yml` |
| 10 | Kafka retention = 168h (7 days) explicit env var | No data loss | 1 | `.env` |
| 11 | `max_execution_time: 10` + `result_overflow_mode: throw` on every CH client query | Consistency | 5 | `api/analytics/panel_views.py` |
| 12 | Token cache fail-open on Postgres errors (last-seen set) | Zero downtime | 20 | `api/analytics/auth_cache.py` |
| 13 | Graceful shutdown hook in django-ingest (producer flush on SIGTERM) | No data loss | 10 | `api/api/asgi_ingest.py` |

**Tier 1 total effort:** ~one focused weekend morning (4 hours).
**Combined LOC:** ~120 lines spread across 6 files.

After Tier 1, the biggest remaining hole is Kafka unreachability.

---

## Tier 2 — Real features (half a day each)

Each item is a small self-contained feature that meaningfully improves
durability or PM/PR usability. Not a one-liner, but no architectural
work.

### 2.1 — Disk fallback on django-ingest (the big one)

**Goal:** zero downtime + no data loss at the ingest → Kafka boundary.

**Mechanism:**
```
Client → django-ingest → [Kafka produce ok?] → Kafka → writer → CH
                                ↓ (no)
                          /app/queue/YYYYMMDDHH.log
                                ↓ (background drain task)
                            retry → Kafka
```

**Implementation:**
- On Kafka produce failure (`BufferError`, timeout, broker error),
  append the envelope as one JSON line to the current hour's queue
  file, return 202 to the client.
- A separate asyncio background task starts on django-ingest startup,
  runs every 5s. It:
  1. Tries a tiny dummy produce to Kafka to detect health
  2. If healthy, opens the oldest queue file, produces every line,
     deletes the file on success
  3. If unhealthy, sleeps and tries again
- File naming by hour so multiple files accumulate during long
  outages and drain in deterministic order.
- Metrics: count pending queue files, oldest file age (exposed via
  /healthz).
- Disk pressure check: refuse to enqueue if the queue dir is over
  some configurable size (e.g. 500 MB), return 503 to client to
  signal back-pressure (better than silent file system fill).

**Effort:** ~200 lines in `api/analytics/views.py` + `api/analytics/disk_queue.py` (new file).

**What this fixes:** every "Kafka unreachable" failure mode in the
catalog. Restart, OOM, network blip, partition reassignment, slow
broker — all become ingest-latency blips instead of data-loss events.

### 2.2 — Rate limiting per token

**Goal:** zero downtime under abuse / runaway client.

**Mechanism:** in-process sliding window per token. Cap at 10k req/s
per token by default (configurable per-token in the AppToken table).
Return 429 over the limit so the client knows to back off.

**Effort:** 50 lines in `api/analytics/middleware.py`.

### 2.3 — Query API authentication

**Goal:** consistency / security. Currently `/api/v1/panels/*` is wide
open; anyone on the LAN can read every event.

**Mechanism:** reuse the existing `AppToken` model. Add a middleware
that enforces a bearer token on all `/api/v1/*` routes, falling back
to a fixed dev token in DEBUG mode for local Streamlit access.

**Effort:** 30 lines + Streamlit api_client tweak to send the token
header on every call.

### 2.4 — Edit existing events in the Dictionary UI

**Goal:** PM usability. Today PMs can create and deprecate but not
edit. They have to deprecate the old event and create a new one with
a slightly different name.

**Mechanism:**
- New endpoint: `PUT /api/v1/events/<name>` updates description,
  team, tags, status, and creates a new `EventSchema` row (version
  bumped, old version deactivated).
- Streamlit detail panel gets an Edit button that pre-fills the
  schema builder with the current schema.
- Schema version is tracked so old events keep their old validation
  contract.

**Effort:** ~150 lines spread across catalog_views.py, models.py
(schema versioning), and Dictionary.py.

### 2.5 — `last_used_at` tracking on tokens

**Goal:** operability. Lets you spot stale tokens to revoke.

**Mechanism:** auth middleware bumps `AppToken.last_used_at` on every
successful request. To avoid one DB write per event, batch updates:
keep an in-memory dict `{token_id: last_seen_ts}`, flush every 60s.

**Effort:** 30 lines.

### 2.6 — Audit log for catalog edits

**Goal:** consistency / governance. Trace who created/edited/deprecated
events.

**Mechanism:** new `AuditLog` model with `(timestamp, actor, action,
target, before_json, after_json)`. Append a row from every catalog
mutation endpoint. Streamlit page lists the last N events.

**Effort:** ~50 lines.

### 2.7 — Structured JSON logging

**Goal:** operability. Today's logs are stringly — can't filter by
field, can't ship to an aggregator usefully.

**Mechanism:** Python `logging.Formatter` subclass that emits one JSON
object per log line, including `service`, `level`, `event_id`,
`token_id`, `latency_ms` where available. Configure on all 3 services.

**Effort:** 20 lines.

### 2.8 — Event name regex enforcement at ingest

**Goal:** consistency. Currently `event_name` is accepted as any
string at ingest; only the catalog Create endpoint enforces the
regex. Mobile clients firing typo'd names get past ingest.

**Mechanism:** regex check `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` after
the normalize step (item 1 from Tier 1). Reject with 400.

**Effort:** 5 lines.

**Tier 2 total effort:** ~3 working days for all 8 items, individually
1-4 hours each.

---

## Tier 3 — Weekend projects (half-to-full day each)

Each is its own thing requiring more thought, testing, or coordination
across files. Worth a dedicated sitting.

### 3.1 — Dedup layer in writer (Redis SET)

**Goal:** consistency. Eliminates at-least-once duplicates.

**Mechanism:** before inserting each batch into ClickHouse, call
`SADD seen:{event_id} 1` for every event. If `SADD` returns 0
(already in set), skip the row. `EXPIRE seen:{event_id} 3600`
gives a 1-hour dedup window — long enough for any realistic retry
scenario, short enough that Redis memory stays bounded.

**Effort:** ~50 lines in `workers/writer.py`. Need to add Redis
client to writer's requirements.txt.

**Alternative:** ClickHouse `ReplacingMergeTree` engine keyed on
`event_id`. Simpler to deploy (no Redis), but dedup only happens at
merge time — queries see duplicates until then. Use for archive
tables, Redis for the live path.

### 3.2 — Schema version tracking end-to-end

**Goal:** consistency. Today the writer caches schemas with a 30s TTL.
When a PM edits a schema, there's a 30s window where some events are
validated against the old schema and some against the new one. After
that, only the new schema is used — but events fired before the edit
are now retroactively re-interpreted.

**Mechanism:**
- Bump `EventSchema.version` on every edit (existing field, currently
  hardcoded to 1).
- Store `schema_version` as a column in the ClickHouse `events` table.
- Writer validates against the schema version that was active when
  the event's `received_at` happened, not the latest version.
- Old versions stay in Postgres indefinitely so historical events can
  always be re-validated if needed.

**Effort:** ~half day across models.py, writer.py, db/clickhouse/init.sql,
and a CH schema migration.

### 3.3 — Postgres backup automation

**Goal:** no data loss for catalog + tokens.

**Mechanism:**
- Cron on the host (or a sidecar container in compose) running:
  `docker exec pb-postgres pg_dump -U pb_user pb_analytics | gzip > backups/pg_$(date +%Y%m%d).sql.gz`
- Keep last 14 days, delete older with `find ... -mtime +14 -delete`.
- Test the restore once: `gunzip < backup.sql.gz | docker exec -i pb-postgres-test psql ...`
- Document the restore in ops/runbook.md.

**Effort:** ~2 hours including the restore validation.

### 3.4 — ClickHouse backup automation

**Goal:** no data loss for events.

**Mechanism:** add the `altinity/clickhouse-backup` sidecar to
docker-compose. Cron a daily `clickhouse-backup create --name daily`
inside the container. Backups land in a host-mounted volume.

**Effort:** ~2 hours.

### 3.5 — Self-monitoring script + Operations page

**Goal:** operability. Today there's no way to detect consumer lag,
disk pressure, or DLQ growth without manually hopping into containers.

**Mechanism:**
- A small Python script that runs every 60s in a sidecar container.
  Polls:
  - Kafka: consumer lag for the writer group, broker count
  - ClickHouse: disk free, merge queue depth
  - Postgres: connection count, table sizes
  - DLQ: row count
- Writes a single JSON line per minute to `/var/log/pb-monitor.log`.
- New Streamlit Operations page reads the last 60 lines and renders
  a sparkline + current values.

**Effort:** ~half day. Zero external dependencies.

### 3.6 — Healthz deeper checks

**Goal:** operability. Current `/healthz` only checks dependency
liveness. Doesn't reflect actual pipeline health.

**Mechanism:** extend `_build_status()` in views.py to include:
- `writer_lag_seconds` (from the monitoring script's output)
- `dlq_size` (latest count from monitor)
- `disk_queue_pending_files` (from item 2.1 above)
Each becomes a sub-check in the response. Docker healthcheck
fails if any sub-check is unhealthy.

**Effort:** ~1-2 hours.

### 3.7 — MV drift detection

**Goal:** consistency. Catches the case where the main events table
and `mv_events_daily` get out of sync (silent MV cascade failure).

**Mechanism:** a daily cron query:
```sql
SELECT
    (SELECT count() FROM events WHERE occurred_at >= today() - 7) AS raw,
    (SELECT sum(cnt) FROM mv_events_daily WHERE day >= today() - 7) AS rollup
```
If `abs(raw - rollup) / raw > 0.01`, log an alert. Same script
exposes the metric to the monitoring page.

**Effort:** ~30 lines.

### 3.8 — Runbook (the most important doc you'll write)

**Goal:** operability. When something breaks at 2am, the runbook is
what lets you (or a stand-in) recover without re-deriving the system
from first principles.

**Contents:**
- How to restart each service safely
- How to check Kafka consumer lag
- How to drain DLQ events back into the main topic (replay)
- How to restore Postgres from backup
- How to restore ClickHouse from backup
- How to rotate a leaked token
- How to check disk space across all volumes
- Current SLOs and alert thresholds
- Who to contact (you, your PM, your manager)

**Effort:** ~1 hour to write a v1, then update as you learn.

### 3.9 — PII scrubber for logs

**Goal:** GDPR / security hygiene. Prevent emails, phone numbers, and
auth headers from leaking into logs.

**Mechanism:** a custom logging filter that runs regex masks on every
log record before it's emitted. Email pattern, Indian phone pattern,
`Authorization:` header pattern.

**Effort:** ~30 lines.

### 3.10 — CSV export on panels

**Goal:** PM usability. The first ask any panel user has is "can I
export this to a spreadsheet?"

**Mechanism:** `st.download_button` on Overview / Trend / Funnel that
serializes the current data to CSV. Use the same data already
fetched for the chart.

**Effort:** ~1 hour per panel.

**Tier 3 total effort:** ~2 weekends to clear all 10 items.

---

## Tier 4 — Deliberately deferred (post-pitch / post-pilot)

These need infrastructure, team coordination, or external services.
They are critical for production scale but **not for the pitch demo**
and not solo-doable in the available timeframe.

| # | Item | Why deferred |
|---|---|---|
| 4.1 | 3-broker Kafka cluster (rf=3, min.insync.replicas=2, acks=all) | Multi-node infra change |
| 4.2 | ClickHouse replication (ReplicatedMergeTree + ZooKeeper) | Multi-node infra change |
| 4.3 | Postgres replication / managed RDS | Migration to managed service |
| 4.4 | TLS termination with auto cert rotation (Caddy + Let's Encrypt) | Only matters on a public hostname |
| 4.5 | JWT issuance service for mobile apps | Coordinated SDK work |
| 4.6 | OAuth / Google SSO (Session 5 in the original plan) | UI-side auth, large scope |
| 4.7 | Distributed tracing stack (Jaeger / Tempo) | Ops infrastructure |
| 4.8 | Prometheus + Grafana + Alertmanager | Ops infrastructure |
| 4.9 | SaaS error tracking (Sentry) | External service, free tier exists |
| 4.10 | CI/CD pipeline (GitHub Actions → ECR → ECS) | Pipeline work |
| 4.11 | Multi-region deploy with active/passive failover | Multi-region infra |
| 4.12 | Per-token billing/usage tracking with quotas | Product work |

When any of these become urgent, pull them out of Tier 4 and triage
them properly. None should block the pitch.

---

## Recommended execution order

If I were doing this myself, on real schedules:

### Sprint 1 — One weekend morning (4 hours)
**All of Tier 1.** ~120 lines of code, every file you've already
touched. After this:
- Bad clocks can't pollute Trend
- Whitespace/case duplicates are gone
- Writer can't crash-loop on poison pills
- Postgres hiccups don't take down ingest
- Logs don't expose tokens
- Containers auto-restart

### Sprint 2 — One full weekend day (8 hours)
**Tier 2 items 2.1 (disk fallback) + 2.3 (query API auth) + 2.7
(structured logging).** After this:
- Kafka outages become latency blips, not data loss
- Query API isn't wide-open to the LAN
- Logs are queryable

### Sprint 3 — One weekend (12 hours)
**Tier 3 items 3.3 (Postgres backup) + 3.4 (CH backup) + 3.5 (monitor)
+ 3.8 (runbook).** After this:
- Disk loss isn't permanent
- You can spot incidents before they cascade
- Future-you knows how to recover

### Sprint 4 — One weekend (12 hours)
**Tier 2 remaining + Tier 3.1 (dedup) + 3.7 (MV drift).** After this:
- Duplicates eliminated
- Aggregation drift detectable
- PM has token management UI

By the end of Sprint 4, you've shipped:
- ~600 lines of code across ~10 files
- ~4 weekends of work
- A system that can survive any single-component failure short of
  total disk loss with backups
- Monitoring that catches problems before they become data loss

---

## What the demo actually needs

For the pitch itself, **none of this is blocking**. The pitch runs on
your laptop with one client (you) and a static dataset. The dangerous
failure modes are all post-pitch concerns.

After the pitch lands and the PM says yes:
- **Week 1:** Sprint 1 + Sprint 2 (zero downtime + no data loss
  basics)
- **Week 2:** Sprint 3 (backups + monitoring)
- **Week 3:** Sprint 4 (consistency + dedup)
- **Week 4:** start picking off Tier 4 items based on what the first
  real client demands

Total realistic timeline from "pitch approved" to "ready for first
real client": **~4 weeks of weekends**.

---

## Open questions for next reviews

- Should client-side persistent queue be the client SDK's
  responsibility (preferred) or something we ship server-side via a
  longer ingest retention window?
- Do we need per-event-name rate limits as well as per-token? (Stops
  one buggy event from drowning the pipeline.)
- Should the Operations page surface the disk-fallback queue size as
  the primary "is ingest healthy" indicator?
- For backups: local disk for v1, S3 for v2 — what's the trigger to
  invest in S3?
- For monitoring: handwritten Streamlit Operations page for v1, real
  Grafana for v2 — what's the trigger?
- How do we test backup restores without disrupting the live system?
- What's the SLO for end-to-end latency (event fired → queryable in
  ClickHouse)? Currently un-measured. Suggest 30s p99 as a starting
  point.
