# PagarBook Event Analytics — Plan (long-form reference)

Internal event analytics platform for PagarBook. **Solo, AI-assisted, 2-week build of the full distributed 20k events/sec architecture as a local prototype + AWS lift-and-shift, in service of a PM pitch.**

## Two documents, two purposes

This `plan/` folder is the **strategic context and component-level reference**. It explains *what* we're building, *why* each component exists, and *how* the data and auth flow.

The **execution plan** — the actual session-by-session task list for the 2-week build — lives at `~/.claude/plans/concurrent-wondering-rocket.md`. That's the source of truth for *what to do this week*.

If you're about to write code, open the execution plan. If you're trying to remember why a decision was made, open this folder.

## How to read this folder

Read in order. Each doc builds on the previous. Files marked **(superseded)** describe the original 15-week, multi-engineer phased plan and are kept only as redirect notes pointing to the execution plan.

| # | Doc | What it answers |
|---|-----|-----------------|
| 01 | Vision and goals | Why we're building this. What "done" means. |
| 02 | Users and use cases | Who v1 serves and the jobs they hire the tool for. |
| 03 | Requirements | Functional + non-functional, numbered so we can reference them. |
| 04 | **Architecture** | The 8-container component layout: Django split into ingest/query, Kafka KRaft, ClickHouse, Streamlit. |
| 05 | Data model and schema | Event envelope, ClickHouse table, materialized views, Django catalog models. |
| 06 | Ingestion | How events get from a client into the writer and onto ClickHouse. |
| 07 | Storage and query | Partitioning, materialized views, query templates T1–T4. |
| 08 | Backend API | The endpoints `django-query` exposes to Streamlit. |
| 09 | **Frontend** | Streamlit + Plotly: pages, theming, Google SSO handoff, status sidebar. |
| 10 | Auth, RBAC, governance | Role model and the Google OAuth flow on `django-query`. |
| 11 | Observability and ops | Aspirational targets for the post-pitch phase. |
| 12 | **Milestones** | 2-week, 14-session delivery roadmap. |
| 13 | Phase 0 — Foundations *(superseded)* | Now: Session 1. |
| 14 | Phase 1 — Ingestion MVP *(superseded)* | Now: Sessions 1 + 2. |
| 15 | Phase 2 — Query API *(superseded)* | Now: Sessions 3 + 4. |
| 16 | Phase 3 — UI MVP *(superseded)* | Now: Sessions 5 + 6 + 7. |
| 17 | Phase 4 — Funnels + saved views *(superseded)* | Funnel: Session 7. Saved views: cut. |
| 18 | Phase 5 — Health + launch *(superseded)* | Health: cut. Launch (pitch): Sessions 8–14. |
| 19 | Open questions | Decisions still outstanding. |

## What changed from the original plan

This folder was originally written as a 15-week phased plan for a 2–3 engineer team using Node.js + Fastify + Redpanda + Next.js. After multiple planning rounds, it was redirected to:

- **Python end-to-end** instead of Node.js (Django + Streamlit + standalone Python writer)
- **Kafka KRaft** instead of Redpanda (better ecosystem and AI training data, simpler ops than ZooKeeper-mode Kafka)
- **Streamlit + Plotly** instead of Next.js + Recharts (faster path for a solo Python developer)
- **2 weeks solo, AI-assisted** instead of 15 weeks for 2–3 engineers
- **Single EC2 + docker-compose** for the AWS deploy instead of Terraform + Fargate + MSK + RDS
- **Google SSO on local only** via `django-allauth`; AWS uses bearer tokens
- **Django split into two services** (`django-ingest` and `django-query`) from the same codebase, so the ingest hot path and query path have independent worker pools — faithful to the 20k/sec reference architecture

Files **04**, **09**, and **12** have been rewritten to reflect the current plan. Files **13–18** are now redirect notes pointing to the execution plan. Files **01–03**, **05–08**, **10–11**, and **19** carry forward unchanged because they describe component-level concerns that haven't shifted (event envelope, catalog schema, query templates, role model, etc.).

## Conventions

- Each doc has a **Status** line at the top: `draft` / `locked` / `superseded`.
- Anything prefixed with `??` is an open question — collected in `19-open-questions.md`.
- The execution plan at `~/.claude/plans/concurrent-wondering-rocket.md` is the authoritative source for the 2-week task list.

## Assumptions baked into the current plan

1. **Solo developer with ~2 years of Django experience**, working 2h/weekday + 6–7h/weekend day, heavily AI-assisted.
2. **Local prototype first.** All 8 services run in `docker-compose` on a laptop. Week 2 ports the same `docker-compose.yml` to a single EC2 instance — no Terraform, no managed services, no Fargate.
3. **Google SSO only on local.** The AWS deploy uses bearer-token auth because public-URL OAuth setup isn't worth the time for a pilot.
4. **Streamlit stays local in both weeks.** During the pitch, Streamlit runs on the laptop and points at either `localhost:8001` or `<ec2-ip>:8001` via an env var.
5. **The pitch is the goal.** This is not a production launch. Polish, alerts, runbooks, real SSO on AWS, CI/CD, and managed-services migration all happen post-pitch if the PM approves the direction.
6. **The 38 events from `test_analytics.html` are the v1 catalog seed.** Visual and content target for the Streamlit pages.
