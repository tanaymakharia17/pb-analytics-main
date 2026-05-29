# End-to-End Test Plan — PagarBook Analytics

Dense, methodical test of every flow. Each test lists: **command**, **expected result**, **pass/fail criterion**, and **how to debug if it fails**. Run in order. Fix bugs as found before moving on.

## Phase 1 — Component unit tests (services in isolation)

| # | What | How | Expected |
|---|---|---|---|
| 1.1 | Postgres reachable | `docker compose exec -T postgres pg_isready -U pb_user` | `accepting connections` |
| 1.2 | Postgres migrations applied | `SELECT name FROM django_migrations WHERE app='analytics'` | `0001_initial` |
| 1.3 | Postgres catalog intact | `SELECT count(*) FROM events_catalog` | 151 or 152 |
| 1.4 | Redis reachable | `docker compose exec redis redis-cli ping` | `PONG` |
| 1.5 | Kafka broker healthy | `kafka-broker-api-versions.sh --bootstrap-server localhost:9092` | version list |
| 1.6 | Kafka topics exist | `kafka-topics.sh --list` | `events.raw, events.dlq` |
| 1.7 | Kafka retention 168h | topic config check | `retention.ms=604800000` |
| 1.8 | ClickHouse reachable | `clickhouse-client -q 'SELECT 1'` | `1` |
| 1.9 | CH events schema + TTL | `SELECT engine_full FROM system.tables` | shows `TTL toDateTime(occurred_at)+INTERVAL 180 DAY` |
| 1.10 | CH MVs exist | `SELECT count() FROM system.tables WHERE database='pb_analytics'` | ≥ 3 (events + 2 MVs) |
| 1.11 | django-ingest /healthz | `curl localhost:8000/healthz` | `ok:true` |
| 1.12 | django-query /healthz | `curl localhost:8001/healthz` | `ok:true` |
| 1.13 | Writer process running | `docker compose ps writer` | `Up` |
| 1.14 | Streamlit /_stcore/health | `curl localhost:8501/_stcore/health` | `ok` |

## Phase 2 — Ingest path (valid + invalid envelopes)

| # | What | Expected |
|---|---|---|
| 2.1 | Valid event | `202` with `accepted:1, event_id:<uuid>` |
| 2.2 | Missing Authorization header | `401 "missing bearer"` |
| 2.3 | Wrong token | `401 "invalid token"` |
| 2.4 | Malformed JSON body | `400 "invalid json"` |
| 2.5 | Body not a dict | `400 "body must be an object"` |
| 2.6 | Missing event_name | `400` |
| 2.7 | Missing occurred_at | `400` |
| 2.8 | Missing country | `400` |
| 2.9 | Missing source | `400` |
| 2.10 | Invalid source (e.g. "mars") | `400 "invalid source"` |
| 2.11 | Empty user_id | `400 "user_id must be a non-empty string"` |
| 2.12 | Future occurred_at (2099) | `400 "in the future"` |
| 2.13 | Ancient occurred_at (1970) | `400 "too old"` |
| 2.14 | Malformed occurred_at string | `400 "not a parseable timestamp"` |
| 2.15 | event_name normalization | "  AUTH.Foo  " stored as "auth.foo" |
| 2.16 | Body > 64KB | `413` |
| 2.17 | End-to-end: event → Kafka → writer → CH in < 30s | row visible |

## Phase 3 — Dedup (Redis)

| # | What | Expected |
|---|---|---|
| 3.1 | Same event_id sent twice | 1 row in CH (dedup) |
| 3.2 | Different event_ids | N rows |
| 3.3 | Redis down mid-ingest | events still accepted (no dedup, at-least-once OK) |
| 3.4 | Redis comes back | dedup resumes automatically (no writer restart needed) |

## Phase 4 — Disk fallback

| # | What | Expected |
|---|---|---|
| 4.1 | Kafka stopped, event fired | `202` (buffered OR librdkafka-queued) |
| 4.2 | After ~35s (delivery timeout) | `.log` files appear in `/app/queue/` |
| 4.3 | Kafka restarted | drain kicks in, files disappear |
| 4.4 | Events arrive in CH after drain | all N events present |
| 4.5 | Concurrent drain claims (8 workers, no race) | no duplicates from race |
| 4.6 | Queue file format uses startup_stamp | `{hour}-{pid}-{stamp}.log` |
| 4.7 | Disk queue full → 503 | event rejected cleanly |

## Phase 5 — Schema validation (writer)

| # | What | Expected |
|---|---|---|
| 5.1 | Unknown event_name, source=client | accepted (lenient) |
| 5.2 | Unknown event_name, source=server | DLQ'd |
| 5.3 | Missing required property, server | DLQ'd |
| 5.4 | Missing required property, client | accepted (lenient) |
| 5.5 | Wrong enum value, server | DLQ'd |
| 5.6 | Schema edit → cache refresh within 15s | new schema enforced |
| 5.7 | Poison pill (malformed JSON in Kafka) | DLQ, writer continues |

## Phase 6 — Query API (auth + correctness)

| # | What | Expected |
|---|---|---|
| 6.1 | GET /panels/overview without token | `401` |
| 6.2 | GET /panels/overview with token | `200` |
| 6.3 | POST /panels/overview (wrong method, no auth) | `401` (auth first!) |
| 6.4 | GET /panels/trend valid | series with points |
| 6.5 | GET /panels/trend range > 365 | `400` |
| 6.6 | Trend 5-day range | daily grain, 5 points |
| 6.7 | Funnel compute valid | step counts, conversions |
| 6.8 | Funnel range > 90d | `400 "range too wide"` |
| 6.9 | Funnel duplicate steps | `400 "duplicate steps"` |
| 6.10 | Funnel unknown steps | `400 "unknown event names"` |
| 6.11 | Catalog list w/o status filter returns all | deprecated visible |
| 6.12 | Catalog list with status=active | only active |
| 6.13 | Catalog detail | name, schema, sample |
| 6.14 | Teams list | distinct owner_teams |

## Phase 7 — Catalog CRUD

| # | What | Expected |
|---|---|---|
| 7.1 | POST /events valid | 201 |
| 7.2 | POST duplicate name | 409 |
| 7.3 | POST status=deprecated at creation | 400 (not allowed) |
| 7.4 | POST status=active | 201 |
| 7.5 | POST status=planned | 201 |
| 7.6 | DELETE /events/<name> | 200, status→deprecated |
| 7.7 | DELETE twice | 200 (idempotent) |
| 7.8 | POST with invalid regex name | 400 |

## Phase 8 — Funnel CRUD

| # | What | Expected |
|---|---|---|
| 8.1 | POST valid funnel | 201 |
| 8.2 | POST duplicate name | 409 |
| 8.3 | POST < 2 steps | 400 |
| 8.4 | POST > 8 steps | 400 |
| 8.5 | POST duplicate steps | 400 |
| 8.6 | POST unknown step | 400 |
| 8.7 | PUT update funnel | 200 |
| 8.8 | DELETE funnel | 200 |
| 8.9 | Compute funnel, windowFunnel sanity | first_step_users > last_step_users |

## Phase 9 — Load / stress

| # | What | Expected |
|---|---|---|
| 9.1 | 1k req/s sustained for 30s | 0 errors, all events in CH |
| 9.2 | 3k req/s sustained for 30s | 0 errors |
| 9.3 | Concurrent panel queries during load | no 500s |
| 9.4 | Kafka stopped mid-load | events queue to disk, no 5xx |

## Phase 10 — Data consistency

| # | What | Expected |
|---|---|---|
| 10.1 | count(events) ≈ sum(mv_events_daily.cnt) | within 0.1% |
| 10.2 | Timezone: occurred_at stored as UTC | no drift |
| 10.3 | Event properties are valid JSON | JSONExtract works |
| 10.4 | event_id uniqueness in ClickHouse | no perfect duplicates (dedup working) |
