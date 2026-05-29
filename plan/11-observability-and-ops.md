---
name: Observability and Ops
description: Metrics, alerts, SLOs, runbooks, and incident response for the analytics platform itself.
type: plan
status: draft
---

# 11 — Observability and Ops

We monitor the analytics platform the same way we expect teams to monitor their product using it. If we can't answer "is the analytics tool healthy?" in one glance, we built the wrong thing.

## Metrics (Prometheus)

### Ingest API
- `ingest_requests_total{status}` — counter.
- `ingest_request_duration_seconds` — histogram.
- `ingest_events_total{result}` — counter (accepted / rejected / unknown).
- `ingest_batch_size` — histogram.
- `ingest_auth_failures_total` — counter.

### Redpanda
- `kafka_consumer_group_lag{group}` — gauge.
- `kafka_topic_bytes{topic}` — gauge.
- `kafka_broker_up` — gauge (0 or 1).

### Writer
- `writer_batches_total{result}` — counter (ok / retry / dlq).
- `writer_rows_total` — counter.
- `writer_batch_duration_seconds` — histogram.
- `writer_insert_duration_seconds` — histogram.
- `writer_schema_mismatch_total{event_name, source}` — counter.
- `writer_lag_seconds` — gauge (now − last committed event timestamp).

### ClickHouse
- `ch_queries_total{template, status}` — counter.
- `ch_query_duration_seconds{template}` — histogram.
- `ch_disk_used_bytes` — gauge.
- `ch_active_queries` — gauge.
- `ch_replication_lag_seconds` — gauge (when HA).

### Query API
- `query_api_requests_total{endpoint, status}` — counter.
- `query_api_duration_seconds{endpoint}` — histogram.
- `query_api_cache_hits_total{endpoint}` — counter.
- `query_api_cache_misses_total{endpoint}` — counter.

### Frontend
- Web vitals (LCP, CLS, INP) reported to a `GET /api/metrics/vitals` endpoint, then to Prometheus.
- Error boundary hits → structured log → metric.

## Dashboards (Grafana)

Three main dashboards, each tells one story.

1. **Platform health.** Ingest req/s, writer lag, ClickHouse disk, query API p95. If all five are green, the platform is healthy.
2. **Data flow.** Per-topic lag, per-event-name ingest rate, DLQ rate, schema mismatch rate. Tells engineers where a pipeline problem is.
3. **Product usage.** DAU, panel popularity, top queries, saved view count, adoption per team. Feeds success-metric reporting.

## Alerts (PagerDuty → platform team)

Severity ladder: `page` (now), `ticket` (business hours), `log` (record only).

| Alert | Severity | Trigger |
|---|---|---|
| Ingest 5xx rate > 1% for 5m | page | Customers losing data |
| Ingest down (all instances) | page | Worst case |
| Writer lag > 5m for 5m | page | Data not queryable |
| Writer lag > 1m for 10m | ticket | Trending toward pain |
| Redpanda broker down | page | SPOF now |
| ClickHouse disk > 80% | page | Will be full soon |
| ClickHouse disk > 70% | ticket | Plan capacity |
| Query API p95 > budget for 10m | ticket | UX degradation |
| Query API error rate > 2% | ticket | Bugs or upstream flake |
| DLQ rate > 0.1% for 10m | ticket | Schema drift |
| Catalog DB replication lag > 30s | ticket | Rare, investigate |
| TLS cert < 14d from expiry | ticket | Hygiene |

All alerts include: runbook link, dashboard link, owning service.

## SLOs

| SLO | Target | Window | Error budget |
|---|---|---|---|
| Ingest API availability | 99.9% | 30d | 43 min/month |
| Ingest API p95 latency < 200ms | 99% | 30d | 7.2h/month |
| Query API availability | 99.5% | 30d | 3.6h/month |
| Query API p95 latency (panel endpoints) < 3s | 99% | 30d | 7.2h/month |
| Ingest-to-queryable lag p95 < 60s | 99% | 30d | — |

Burn-rate alerts (fast burn + slow burn) derived from these.

## Runbooks

One per alert, in `ops/runbooks/`. Each runbook has:
1. **Symptom.** What the alert actually fires on.
2. **Impact.** Who feels it and how.
3. **First checks.** Dashboard links, log queries to run first.
4. **Common causes.** Ranked by frequency.
5. **Mitigations.** Immediate actions (e.g. "restart writer", "drain queue").
6. **Resolution.** Longer-term fix.
7. **Post-incident.** What to file.

Initial runbook set (Phase 5):
- Ingest down
- Writer lagging
- ClickHouse disk full
- Catalog DB failover
- DLQ spike
- Query API latency spike

## Logging

- **Structured JSON.** One event per line. Fields: `timestamp`, `level`, `service`, `request_id`, `user_id`, `event_name`, `message`, `err`.
- **Log aggregation.** CloudWatch / Loki / whatever PagarBook already uses. Don't stand up a new log stack.
- **Retention.** 30 days hot, 90 days cold. Audit events retained 12 months per NFR-8.
- **PII in logs.** Forbidden. Same rules as event properties. Automated pre-commit check scans log strings for obvious patterns (emails, phones).

## Cost and capacity review

Monthly: platform team reviews:
- ClickHouse disk growth vs projection.
- Kafka throughput vs broker sizing.
- Query API CPU / memory headroom.
- Cost per 1M events ingested (trend line).

A capacity plan is updated from this review and attached to the monthly platform report.

## Incident response

- **On-call.** Platform team rotates weekly. One primary, one secondary.
- **Communication.** #analytics-incidents Slack channel. Status page updates for sustained incidents.
- **Post-mortem.** Blameless, within 5 business days of resolution, published in the same channel, action items tracked.

## What we are not doing

- Running our own Prometheus / Grafana from scratch if a managed or existing one is available.
- Distributed tracing in v1. Request IDs + structured logs cover most questions. Tracing is a post-GA add.
- APM tools. Metrics + logs + traces (later) are enough.
