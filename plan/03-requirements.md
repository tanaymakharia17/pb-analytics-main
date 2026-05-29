---
name: Requirements
description: Numbered functional and non-functional requirements for v1 and later.
type: plan
status: draft
---

# 03 — Requirements

Requirements are numbered so other docs can reference them. `FR` = functional, `NFR` = non-functional. Items marked `[v1]` are in-scope for GA. Items marked `[later]` are post-GA.

## Functional — v1

- **FR-1 [v1] Event catalog.** Every tracked event has: name, description, owner team, source (server/client), tags, sample payload, schema version. Catalog is queryable by search / team / tag / source / status.
- **FR-2 [v1] Event dictionary UI.** Searchable, sortable table. Click-to-detail drawer with full catalog entry and sample payload.
- **FR-3 [v1] Overview panel.** KPI cards (total volume, distinct events, avg daily), top events bar chart, server/client split, team volume bars.
- **FR-4 [v1] Trend panel.** Multi-series line chart of selected events over the active range. Hover tooltip with per-series value at cursor.
- **FR-5 [v1] Funnel panel.** User picks 2–8 ordered steps (events). Output: conversion per step, absolute drop-off count, overall conversion. Default conversion window 7d.
- **FR-6 [v1] Global filters.** Country (IN / BD / both) and range (7d / 30d / custom). Filter state is URL-encoded so views are shareable.
- **FR-7 [v1] Saved views.** Bookmark a panel + filter state. Name it, share it, delete it. Optional "shared with team" flag.
- **FR-8 [v1] SSO login.** Google Workspace only, domain-locked to @pagarbook. No local accounts.
- **FR-9 [v1] Audit log.** Every catalog mutation and saved-view share action logged with actor, entity, before/after, timestamp. Admin-only view.

## Functional — later

- **FR-10 [later] Event health panel.** Volume, delta %, platform split, status badge, mini distribution bars. Sortable.
- **FR-11 [later] Cohort / retention grid.** Weekly retention heatmap with configurable start/return events.
- **FR-12 [later] Schema validation + drift alerts.** Writer rejects or warns on schema mismatches per-event policy.
- **FR-13 [later] Volume anomaly alerting.** Slack webhook per owning team when volume drops or spikes beyond threshold.
- **FR-14 [later] Export.** CSV for tables, PNG for charts. PDF for full panels.
- **FR-15 [later] Comparison mode.** IN vs BD side-by-side. Or this week vs last week side-by-side.
- **FR-16 [later] Catalog self-service.** Owners edit their catalog entries from the UI instead of via engineer PRs.

## Non-functional

- **NFR-1 Query latency.** p95 < 3s for any v1 panel endpoint over a 30d range against a dataset of ≤50M rows. p95 < 500ms for overview and trend, < 3s for funnel.
- **NFR-2 Ingest throughput.** Sustained ≥20k events/sec. Headroom for 3× current PagarBook peak volume.
- **NFR-3 Ingest-to-queryable lag.** p95 < 60s from `POST /v1/ingest` to "visible in a query result."
- **NFR-4 Availability.** Ingest API 99.9%. Query API / UI 99.5%. Measured monthly.
- **NFR-5 Retention.** 13 months of hot, raw events. Beyond that: archived to object storage or dropped per event-level policy.
- **NFR-6 PII handling.** No raw PII in event properties. Enforced at ingest via schema registry. Violations routed to DLQ.
- **NFR-7 RBAC.** Staff-only access (domain-locked SSO). Three roles: viewer, owner, admin. See `10-auth-rbac-governance.md`.
- **NFR-8 Auditability.** Every catalog mutation and privileged action is logged for ≥ 12 months.
- **NFR-9 Data residency.** `?? IN data stays in IN?` — see open questions. Plan defaults to a single region until confirmed.
- **NFR-10 Cost ceiling.** `?? Infra budget/month not yet set` — see open questions. This drives ClickHouse sizing.
- **NFR-11 Backups.** Catalog Postgres: PITR, daily snapshot retained 30d. ClickHouse: weekly snapshot of raw + daily snapshot of materialized views. Tested restore quarterly.
- **NFR-12 Security review.** Dependency audit on each release. CSP on the frontend. ClickHouse reachable only from the query API's network.
- **NFR-13 Local dev.** An engineer can bring up the whole stack locally via `docker-compose up` with synthetic data seeded.

## Requirements explicitly deferred

We keep these written down so we don't re-argue them:

- Real-time (sub-second) dashboards. 60s is good enough for v1.
- SQL passthrough. Power users can go to the warehouse.
- Multi-tenancy. This is a single-tenant internal tool.
- Webhook ingestion. Only HTTP POST from our own apps/services in v1.
- Third-party integrations (Mixpanel import, Amplitude import, etc.). Out of scope.
