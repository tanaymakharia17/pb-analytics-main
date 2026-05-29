# PB Analytics

Pagarbook's internal event analytics platform. An Amplitude/Mixpanel alternative for PMs and engineers — ingest product events, store them in ClickHouse with 180-day retention, explore via a Streamlit UI. No SQL required.

## How it fits together

```
client / app
     │
     │ POST /events  (bearer auth)
     ▼
┌─────────────────┐    ┌───────┐    ┌───────────┐    ┌──────────────┐
│ django-ingest   │──▶ │ kafka │──▶ │  writer   │──▶ │  clickhouse  │
│ (ASGI uvicorn)  │    │       │    │ (worker)  │    │  (events DB) │
└─────────────────┘    └───────┘    └───────────┘    └──────┬───────┘
                                                            │
┌─────────────────┐                                         │
│ django-query    │ ◀───────── queries panels/funnels ──────┘
│ (ASGI uvicorn)  │
└────────┬────────┘
         ▲
         │ HTTP
         │
┌─────────────────┐    ┌──────────┐    ┌──────────┐
│  streamlit ui   │    │ postgres │    │  redis   │
│                 │    │ (catalog)│    │ (cache)  │
└─────────────────┘    └──────────┘    └──────────┘
```

Stack: Django 5 + Streamlit 1.36 + ClickHouse 24.3 + Kafka 3.7 (KRaft) + Postgres 16 + Redis 7. Designed for ~20k events/sec.

See `plan/04-architecture.md` for the long-form rationale behind each piece.

## Quickstart

Prereqs: Docker Desktop or OrbStack, ~6 GB free RAM, ~10 GB free disk.

```bash
git clone https://github.com/pagarbook/pb-analytics.git
cd pb-analytics
cp .env.example .env
make up
```

Wait ~30-60 seconds for healthchecks, then open:

- **Streamlit UI** → http://localhost:8501
- Ingest API health → http://localhost:8000/healthz
- Query API health → http://localhost:8001/healthz

To stop everything: `make down`. To wipe data and start fresh: `make clean`.

## Services

| Container | Host port | Purpose |
|---|---|---|
| `pb-streamlit` | 8501, 80 | Web UI (Streamlit + Plotly) |
| `pb-django-ingest` | 8000 | ASGI event ingest endpoint |
| `pb-django-query` | 8001 | ASGI query API (panels, funnels, catalog) |
| `pb-writer` | — | Kafka → ClickHouse worker |
| `pb-kafka` | 9092 | Event queue (KRaft mode, no ZooKeeper) |
| `pb-clickhouse` | 8123, 9000 | Events store (monthly partitions, 180-day TTL) |
| `pb-postgres` | 5432 | Catalog: events, users, panels, funnels |
| `pb-redis` | 6379 | Auth + query cache |
| `pb-kafka-init` | — | One-shot init: creates Kafka topics |
| `pb-clickhouse-backup` | — | Backup sidecar driven by `ops/backup.sh` |

## Common commands

```
make up           Start everything
make down         Stop everything (keeps data)
make rebuild      Rebuild images and start
make clean        Stop and remove volumes (DANGER: deletes data)

make ps           Show service status
make logs         Tail logs from all services
make smoke        Curl /healthz on both Django services
make ch-count     Count rows in ClickHouse events

make backup       Postgres + ClickHouse snapshot to backups/
make backup-pg    Just Postgres
make backup-ch    Just ClickHouse
```

Full list: `make help`.

## Seeding data

A fresh stack has zero events. To populate Streamlit with something interesting:

```bash
# 10 min, ~2M events through the full HTTP → Kafka → writer → ClickHouse path
make seed-http-smoke

# 20 min, ~158M events via direct ClickHouse insert (skips HTTP/Kafka for speed)
make seed-bulk

# Both in sequence (~30 min, full 160M dataset spread over 200 days)
make seed-real
```

Scope smaller runs with env overrides: `EVENTS=10000000 make seed-bulk`.

## Backups

Snapshots land in `backups/` (gitignored).

```bash
make backup        # Both, timestamped
make backup-pg     # Postgres only
make backup-ch     # ClickHouse only
```

`pb-clickhouse-backup` keeps the 14 most recent local snapshots. Restore procedure: `ops/restore.sh`.

## Project layout

```
api/              Django (ingest + query — same codebase, two ASGI apps)
workers/          Kafka → ClickHouse writer
ui/               Streamlit pages + components
db/clickhouse/    init.sql (events table + materialized views)
tools/            Load generator, bulk seeder, Kafka topic setup
ops/              Backup / restore scripts, test plan, throughput findings
plan/             Long-form architecture and requirements docs
docker-compose.yml
Makefile
```

## Troubleshooting

**Port already in use** — pb_analytics binds standard ports (5432, 6379, 8000, 8001, 8123, 9000, 9092, 8501, 80). If you run other dev stacks (e.g., backend-core's `core_dev_setup`), stop them first:

```bash
# Find which compose project holds a port
lsof -i :6379
docker inspect <container-name> --format '{{index .Config.Labels "com.docker.compose.project"}}'

# Stop another compose project (keeps containers/volumes)
docker compose -p <project> stop
```

**Kafka unhealthy for the first ~30s** — expected. Other services wait on its healthcheck before starting. If it stays unhealthy past a minute, check `docker compose logs kafka`.

**ClickHouse missing `pb_analytics` database** — happens if you reuse an old volume. The init SQL only runs on a fresh volume. `make clean` to wipe, then `make up`.

**Disk queue files appearing in `queue/django-ingest/`** — Kafka was unreachable during ingest, so events landed on disk for later drain. Once Kafka recovers, django-ingest's startup hook drains them.

## Going deeper

| Doc | What's there |
|---|---|
| `plan/04-architecture.md` | Why 8 services, how they connect, what each one owns |
| `plan/05-data-model-and-schema.md` | Event envelope, ClickHouse schema, materialized views |
| `plan/06-ingestion.md` | Ingest path: auth, validation, batching, retries |
| `plan/07-storage-and-query.md` | Partitioning, MVs, query templates |
| `ops/test-plan.md` | End-to-end test checklist (run after major changes) |
| `ops/findings-throughput.md` | Load test results and bottleneck notes |
