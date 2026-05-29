---
name: Users and Use Cases
description: Personas for v1 and later phases, jobs-to-be-done, and explicit non-users.
type: plan
status: draft
---

# 02 — Users and Use Cases

## Primary persona — v1

**PM at PagarBook.** Knows the product, doesn't write SQL, owns one or more features across attendance / payroll / reimbursement / etc. Today they Slack the data team when they need a number. They want answers in minutes and the ability to share a link with the number baked in.

### Jobs-to-be-done (v1)

1. **"I shipped feature X last week — is anyone using it?"**
   Path: Dictionary → search event → Trend panel → compare last 7d vs 30d.
2. **"Where do users drop off in the reimbursement claim flow?"**
   Path: Funnel → pick ordered steps → read conversion + drop-off per step.
3. **"Is attendance check-in volume trending up or down, split by country?"**
   Path: Trend → pick event → toggle IN/BD.
4. **"Show me every event my team owns."**
   Path: Dictionary → filter by team.
5. **"Send this view to my lead."**
   Path: Saved view → share link.

All five are answerable in v1 without talking to anyone.

## Secondary personas — later phases

- **Backend engineer.** Event health, schema drift, per-release smoke testing. Served by the health panel + alerting (Phase 5+).
- **Data analyst.** Export, saved views, lightweight segmentation. Served by export features and saved view sharing.
- **Engineering lead.** Team-level rollups, "is my team's surface area healthy." Partly served by health panel, partly by the team-owned event filter.

Each of these gets surface area post-GA. The plan mentions them so v1 design doesn't paint us into a corner, but they do not gate launch.

## Explicit non-users (v1)

- **PagarBook customers (employers).** Different product, different data boundary, different auth story.
- **End users / workers.** Never see this UI.
- **Finance / leadership dashboards.** Those are warehouse + BI territory and not what we're replacing.
- **External auditors.** RBAC isn't designed for external party access.

## What v1 does not ask users to do

- Learn SQL.
- Learn a query DSL.
- Configure ClickHouse anything.
- Create events in the catalog (read-only for non-admins in v1; catalog entries come from engineer PRs via a seeding script).

The cost of these exclusions: catalog updates flow through the engineering team in v1. This is intentional — we'd rather have correct metadata than self-serve metadata.

## Design partners

Identify 5 PMs across different domains (attendance, payroll, reimbursement, geo, onboarding) before Phase 3 starts. They get staging access, a dedicated Slack channel for feedback, and weekly 30m sessions during Phase 3 → Phase 5. `?? Specific names TBD — see open questions.`

## Anti-personas (who this is NOT built for)

- Anyone expecting a warehouse-grade BI tool. Tell them about the data warehouse.
- Anyone expecting to query every field of every event with zero latency. We cache. We precompute. Some questions will require an engineer.
- Anyone wanting to track PII. Properties are schema-validated and PII-denied at ingest.
