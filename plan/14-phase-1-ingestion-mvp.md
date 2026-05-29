---
name: Phase 1 — Ingestion MVP (superseded)
description: Superseded by the 2-week execution plan. Original content described a ~3-week ingestion MVP for a 2–3 engineer team.
type: plan
status: superseded
---

# 14 — Phase 1: Ingestion MVP (superseded)

> **This file is superseded.** The original 15-week, multi-engineer phased plan has been replaced by a **2-week, 14-session solo AI-assisted build**. Per-session task checklists live in `~/.claude/plans/concurrent-wondering-rocket.md`.

The "ingestion MVP" work — Django async `POST /v1/ingest`, bearer-token auth, envelope validation, Kafka producer, writer consumer, ClickHouse bulk insert, schema validation, materialized views, catalog seeding, synthetic load generator — is now **Sessions 1 and 2** of the execution plan (the two long weekend sessions at the start of Week 1).

See:
- `12-milestones.md` for the 2-week session table
- `06-ingestion.md` for the ingestion flow (still accurate)
- `05-data-model-and-schema.md` for the event envelope and ClickHouse DDL (still accurate)
- `~/.claude/plans/concurrent-wondering-rocket.md` → **Session 1 — Pipeline end-to-end** and **Session 2 — Data layer complete** for the full task list
