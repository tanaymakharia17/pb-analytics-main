---
name: Vision and Goals
description: Why PagarBook is building an internal event analytics tool, what it will and will not do, and what success looks like.
type: plan
status: draft
---

# 01 — Vision and Goals

## Vision

PagarBook's single source of truth for product event data. Any PM or engineer can answer a question about how the product is being used — "is feature X alive?", "where do users drop off?", "did yesterday's release break tracking?" — without pinging the data team and without writing SQL.

## Why now

- PagarBook ships features across attendance, payroll, payments, geo, reimbursement, etc. Every one of them generates events, but today there is no common way to see them side by side.
- Slack → data team is the current "analytics API." It creates latency, it blocks the data team from higher-leverage work, and it produces answers that aren't reproducible.
- The demo (`test_analytics.html`) validated that the shape of the UI resonates. This plan turns that prototype into a real system.

## Goals (v1)

1. **Self-serve event exploration for PMs.** No SQL. Filter by country and range, pick an event, see a trend.
2. **A trustworthy event catalog.** Every active event has a name, description, owner, and schema. Deprecated events are labeled.
3. **Funnel answers in minutes, not days.** A PM can define an ordered funnel and see conversion without asking anyone.
4. **Low operational burden.** The platform team that builds it should not be on pager duty every week. NFRs are chosen to make this true.

## Non-goals (v1 — explicit)

- Not a BI tool. No free-form SQL. No joins to the warehouse.
- Not customer-facing. PagarBook's employers do not see this UI.
- Not a replacement for Grafana or infra metrics.
- Not an A/B testing / experimentation platform.
- Not a marketing attribution tool.
- Not a data warehouse. Raw events live in ClickHouse with bounded retention.

Calling these out because each one is a tempting direction that would balloon scope.

## Success metrics

Measured at **GA + 6 weeks**:

- **Adoption** — ≥80% of PM org logged in at least weekly.
- **Time-to-answer** — a "is X being used?" question goes from days (async Slack → data) to minutes (self-serve).
- **Catalog quality** — ≥95% of tracked events have owner + description in the catalog.
- **Performance** — p95 dashboard panel load < 3s against a 30d range.
- **Reliability** — ingest endpoint 99.9% availability over the 6-week window.
- **Data team offload** — ≥50% reduction in ad-hoc "how many users did X" requests to the data team.

## What we are willing to trade

- Flexibility for guardrails. No SQL passthrough. Fewer ways to shoot yourself in the foot.
- Completeness for speed. v1 covers exploration, not health or cohorts.
- Novelty for boring tech. ClickHouse, Postgres, Next.js. Nothing on the bleeding edge.

## What we are not willing to trade

- Correctness of the catalog. If the tool shows an event, the event exists and has an owner.
- Latency of ingestion. An event emitted now is queryable within one minute.
- Access control. Staff-only, domain-locked SSO, audit log on catalog edits.
