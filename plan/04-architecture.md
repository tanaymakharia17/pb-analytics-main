---
name: Architecture
description: Component-level architecture for the Python-first, Django + Kafka + ClickHouse prototype with Streamlit UI.
type: plan
status: locked
---

# 04 — Architecture

## High-level diagram

```
 ┌───────────────┐
 │ load_gen.py   │
 └───────┬───────┘
         │ HTTPS POST /v1/ingest  (batched, bearer token)
         ▼
 ┌────────────────────────┐     ┌──────────────┐     ┌───────────────┐     ┌────────────┐
 │  django-ingest :8000   │────▶│    Kafka     │────▶│ Writer (.py)  │────▶│ ClickHouse │
 │  (uvicorn ASGI)        │     │  events.raw  │     │ confluent +   │     │            │
 │                        │     │              │     │ clickhouse-   │     └─────▲──────┘
 │  POST /v1/ingest       │     └──────┬───────┘     │  connect      │           │
 │  (async)               │            │             └──────┬────────┘           │
 │                        │            ▼                    │                    │
 │  [ingest URLs only]    │     ┌──────────────┐            ▼                    │
 └────────────────────────┘     │ events.dlq   │     ┌──────────────┐            │
                                └──────────────┘     │  Postgres    │            │
                                                     │ (catalog +   │            │
                                                     │  allauth)    │            │
                                                     └──────▲───────┘            │
                                                            │                    │
 ┌────────────────────────┐                                 │                    │
 │  django-query  :8001   │─────────────────────────────────┘                    │
 │  (uvicorn ASGI)        │                                                      │
 │                        │──────────────────────────────────────────────────────┘
 │  GET /api/v1/panels/*  │      (ClickHouse reads via query templates T1–T4)
 │  GET /api/v1/events    │
 │  GET /api/v1/me        │
 │  GET /api/v1/admin/... │
 │  /accounts/google/...  │──────┐
 │  /auth/jwt/            │      │
 │  /admin (Django admin) │      │
 │                        │      │
 │  [query URLs only]     │      │
 └───────────┬────────────┘      │
             │                   │
             ▼                   │
      ┌──────────────┐           │
      │ Redis cache  │           │
      └──────────────┘           │
                                 │  Google OAuth redirect
                                 ▼
                          ┌───────────────────────┐
                          │  Streamlit (local)    │
                          │                       │
                          │  Google SSO → JWT     │
                          │  hits django-query    │
                          │  :8001 for all reads  │
                          └───────────────────────┘
```

Eight containers in `docker-compose`. All real components of the 20k events/sec reference architecture, running locally in Week 1 and on a single EC2 instance in Week 2.

## Components

### 1. `django-ingest` (port 8000)
- **Responsibility.** The front door for events. Accepts batches of events over HTTP, authenticates, validates the envelope, and enqueues to Kafka.
- **Shape.** Django 5 + DRF under ASGI (uvicorn). Async view on `POST /v1/ingest`.
- **Auth.** Bearer-token lookup against the `AppToken` model in Postgres. Cached per-process for 60s.
- **URL tree.** `api/urls_ingest.py` mounts only ingest routes. No query routes, no admin, no allauth. Served via `api/asgi_ingest.py`.
- **Why separate.** Ingest is hot-path work: fast validation, fast enqueue, return 202. Separating it from the query tier means a slow analytics query in `django-query` can never starve the ingest pool. Independent CPU, memory, and connection pools.

### 2. Kafka (KRaft mode)
- **Responsibility.** Durable buffer between ingest and writer. Enables replay after writer failures, schema-migration backfills, or bad-deploy recovery.
- **Shape.** Single `bitnami/kafka` container in KRaft mode (no ZooKeeper).
- **Topics.** `events.raw` (12 partitions, partition key = hash of `event_name`), `events.dlq` (4 partitions).
- **Retention.** 7 days on raw — enough to replay a bad writer deploy.
- **Why.** Without Kafka, the writer becomes a SPOF and ingest has to block on ClickHouse availability. Replayability is the killer feature for schema migrations.

### 3. Writer (`workers/writer.py`)
- **Responsibility.** Consume `events.raw`, validate `properties` against the schema registry, batch rows, bulk-insert into ClickHouse, commit Kafka offsets only after successful insert.
- **Shape.** Standalone Python script (not a Django management command, not Celery). Uses `confluent-kafka-python` for the consumer and `clickhouse-connect` for bulk inserts. Imports Django settings via `DJANGO_SETTINGS_MODULE` + `django.setup()` to reuse DB URLs and ORM models for schema lookups.
- **Batching.** Flushes on 5,000 rows or 5 seconds, whichever comes first.
- **Failure handling.**
  - Envelope invalid → shouldn't happen (ingest already validated), but falls to DLQ.
  - `properties` fails JSON schema on a `source=server` event → DLQ.
  - `source=client` validation failure → accept anyway, increment metric, sample 1% to DLQ for visibility.
  - ClickHouse unavailable → block, do not commit Kafka offset, retry with backoff.
- **Why a separate process.** Writer work is slow (validation + bulk insert) and bursty. Keeping it out of the HTTP path protects ingest latency.

### 4. ClickHouse
- **Responsibility.** Store raw events and serve all aggregate panel queries via three materialized views.
- **Shape.** Single node, official image. Partition by day, order by `(event_name, country, timestamp)`.
- **Materialized views.**
  - `mv_events_daily` — rollup by `(day, event_name, country, source)`. Serves Overview, Trend (30d), Event Health. ~9,000 rows at a 30-day slice.
  - `mv_events_hourly_7d` — rollup by hour with 8-day TTL. Serves Trend (7d) at hourly grain.
  - `mv_funnel_user_events` — per-user first-touch aggregation (AggregatingMergeTree). Serves Funnel via `windowFunnel()`.
- **Why ClickHouse.** Proven for event analytics at scale. Open source, self-hostable. At pilot volumes (300k–1M events/day) it's dramatically overbuilt — the real payoff is **100× headroom**: the query templates don't change shape as volume grows to 30M/day. See the plan's execution file for the latency math.

### 5. Postgres
- **Responsibility.** Small, transactional data: event catalog, schema registry, teams, users, saved views, audit log, app tokens, and `django-allauth` tables.
- **Shape.** Single instance, official image. Managed entirely via Django migrations (no separate migration tool).
- **Why Postgres.** Tiny dataset (<1 GB for catalog + allauth). ACID needs for RBAC and audit. Django ORM + migrations handle this without friction.

### 6. `django-query` (port 8001)
- **Responsibility.** Single service that the Streamlit UI calls for everything: catalog reads, panel queries, auth, Django admin, Google OAuth.
- **Shape.** Django 5 + DRF + `django-allauth` under ASGI (uvicorn). Shares the `api/` codebase with `django-ingest` — same models, same settings, same migrations — but mounts a different URL tree via `api/urls_query.py` and `api/asgi_query.py`.
- **URL tree.** `/api/v1/panels/*`, `/api/v1/events`, `/api/v1/me`, `/api/v1/admin/status`, `/accounts/*` (allauth), `/auth/jwt/`, `/admin` (Django admin).
- **Cache.** Redis via `django-redis`. Keys are `endpoint:canonical_params:minute_bucket` with 5-min TTL — natural invalidation as time moves.
- **Query templates.** Every panel endpoint uses a named, parameterized ClickHouse query template (T1–T4 in `07-storage-and-query.md`). **No SQL passthrough.** This is how we hold the latency budget and prevent a curious PM from bringing the database down.
- **Why split from ingest.** Independent resource pools. Also: `django-query` is where `django-allauth` lives, where sessions exist, where OAuth redirects come back to. Keeping the ingest tier free of session middleware is a small but real performance win.

### 7. Redis
- **Responsibility.** Query-result cache for `django-query`.
- **Shape.** Single instance, official image.
- **Why.** At 1M events/day with ~50 PMs hitting dashboards, most reloads within a minute return cached results. Even at pilot scale this is a 10–50× latency win on warm cache.

### 8. Streamlit (local)
- **Responsibility.** The UI PMs see. Multi-page Streamlit app themed to the PagarBook palette.
- **Shape.** Streamlit multi-page app in `ui/`. Four pages (Overview, Dictionary, Trend, Funnel). Plotly for all charts. `st.query_params` for URL-driven filter state. Polls `/api/v1/admin/status` every 10s for the live system-status sidebar.
- **Data path.** Pure API client — Streamlit hits `django-query` over HTTP via `requests`, never touches Postgres or ClickHouse directly. Preserves the "one API, many clients" story.
- **Auth.** Google SSO via a redirect handoff: Streamlit → `django-query` `/accounts/google/login/` → Google OAuth → `django-query` `/auth/streamlit-callback/` → Streamlit with JWT in query param. JWT stored in `st.session_state`.
- **Deployment.** Stays local throughout both weeks. In Week 1 it points at `http://localhost:8001`; in Week 2 it points at `http://<ec2-ip>:8001` via an env var. Same UI, two backends.
- **Why Streamlit.** Solo developer with a 2-week budget. Streamlit ships panels faster than React, has first-class Plotly support, and keeps the whole stack in Python. Trade-off: distinct "Streamlit" chrome that doesn't match the HTML demo pixel-for-pixel. Accepted.

## Key decisions and rationale

| Decision | Choice | Reason |
|---|---|---|
| Event store | ClickHouse (single node) | Proven at scale, open source, right cost profile. 100× headroom over pilot volume. |
| Queue | Apache Kafka in KRaft mode | Wider ecosystem than Redpanda, more AI training data, stronger pitch recognition. KRaft removes ZooKeeper operational overhead. |
| Catalog store | Postgres | Small, transactional, Django-native via the ORM + migrations. |
| Backend lang | Python / Django | 2 years of Django experience; Django admin is a free gift; single language end-to-end. |
| Ingest vs query separation | Two Django services from the same codebase | Independent resource pools without the code duplication of separate projects. |
| Frontend | Streamlit + Plotly | Fastest path to a working dashboard for a solo Python developer in 2 weeks. |
| Writer runtime | Standalone Python script | Django is a web framework; the writer is a worker. Cleanest separation. |
| Auth (local) | `django-allauth` + Google OAuth with domain lock | Real SSO, not mock. Ships in Week 1 on `django-query`. |
| Auth (AWS) | Bearer tokens only | Google OAuth for a public URL needs verified-domain setup, not worth the effort for a pilot deploy. |
| AWS deployment | Single EC2 + `docker-compose` | "Pilot lift-and-shift." Explicit phase-1. When the product is live, migrate stateful services to managed alternatives. |

## What we are deliberately not building

- Custom query language / SQL passthrough
- A separate schema-registry service (Postgres tables are enough)
- A separate catalog-editing UI (Django admin is enough for the prototype)
- Multi-region replication
- Fargate/MSK/RDS/ElastiCache from day one (deferred to post-pitch migration)
- Real-time (sub-second) pipeline — 60s ingest-to-queryable is the target
- Next.js frontend, custom React components, or a separate UI service
