---
name: Milestones
description: 2-week, 14-session delivery roadmap for solo AI-assisted build — Week 1 local with Google SSO, Week 2 AWS lift-and-shift.
type: plan
status: locked
---

# 12 — Milestones

## Shape of the delivery

**2 calendar weeks. 14 sessions. Solo, AI-assisted.** Each session has one goal and an explicit exit criterion. Sessions can overflow their budget, but the exit criterion is non-negotiable — ship a session before starting the next.

Work cadence:
- **Weekdays: 2 hours per day.** Focused, single-purpose sessions on top of a pipeline that already works.
- **Weekend days: 6–7 hours per day.** Long uninterrupted blocks for heavy integration and deploy work where debugging tax is highest.
- **Total: ~46 hours of clock time, ~70–90 effective hours with AI assistance.**

This is not the 15-week plan originally drafted for a 2–3 engineer team. That plan is superseded. The per-phase task checklists in files `13` through `18` are superseded by the 14 sessions in `~/.claude/plans/concurrent-wondering-rocket.md`.

## The two weeks at a glance

| Week | Theme | Sessions | Exit |
|---|---|---|---|
| **1** | Full local implementation with Google SSO | 7 sessions | All 4 panels (Overview, Dictionary, Trend, Funnel) wired to real ClickHouse data via `django-query`. Google SSO working via `django-allauth`. Django admin live. System status sidebar live. ~23h used. |
| **2** | AWS lift-and-shift + load test + pitch prep | 7 sessions | Same `docker-compose.yml` running on a single EC2 instance. Streamlit switches between local and AWS via env var. Backup video recorded. Demo rehearsed twice. ~23h used. |

Pitch-ready by end of Week 2. Pitch happens Saturday of Week 3 or following Monday.

## Session-by-session summary

**Week 1 — Local with Google SSO**

| # | Day | Length | Goal |
|---|---|---|---|
| 1 | Sat | LONG (6–7h) | Pipeline end-to-end: docker-compose with 8 services, first event flows load_gen → django-ingest → Kafka → writer → ClickHouse |
| 2 | Sun | LONG (6–7h) | Data layer complete: Django models + migrations, 38-event catalog seeded, materialized views, 30 days of synthetic data, Django admin |
| 3 | Mon | SHORT (2h) | Query API part 1: DRF middleware, cache, `GET /events`, `GET /me`, `GET /panels/overview` |
| 4 | Tue | SHORT (2h) | Query API part 2: `GET /panels/trend`, `GET /panels/funnel`, `GET /admin/status` |
| 5 | Wed | SHORT (2h) | Google SSO on `django-query`: `django-allauth` + domain-locked Google OAuth + JWT issuance |
| 6 | Thu | SHORT (2h) | Streamlit Overview + Dictionary pages + Google SSO handoff integration |
| 7 | Fri | SHORT (2h) | Streamlit Trend + Funnel pages + system status sidebar |

**Week 2 — AWS + polish + pitch**

| # | Day | Length | Goal |
|---|---|---|---|
| 8 | Sat | LONG (6–7h) | Local load test at 1,000 events/sec, narrative dataset reseed, polish, cold-boot rehearsal |
| 9 | Sun | LONG (6–7h) | AWS deployment: single EC2 (t3.xlarge), `docker-compose up`, smoke test from laptop, Streamlit points at EC2 |
| 10 | Mon | SHORT (2h) | AWS resilience: restart policies, systemd unit, reboot test, Streamlit env switching (`make streamlit-local` / `make streamlit-aws`) |
| 11 | Tue | SHORT (2h) | Architecture handout + finalize `ops/demo-script.md` |
| 12 | Wed | SHORT (2h) | Record backup walkthrough video + practice run 1 |
| 13 | Thu | SHORT (2h) | Fix top papercuts from practice run 1 + practice run 2 |
| 14 | Fri | SHORT (2h) | Final cold-boot rehearsal (local + AWS), hardware prep, buffer |

## Critical path

```
Session 1 (pipeline) ──▶ Session 2 (data layer) ──▶ Session 3–4 (query API) ──▶
  ──▶ Session 5 (SSO) ──▶ Session 6–7 (Streamlit pages) ──▶
  ──▶ Session 8 (load test + polish) ──▶ Session 9 (AWS deploy) ──▶
  ──▶ Session 10–14 (AWS polish + pitch prep)
```

Session 1 is the make-or-break session. If the 8-service docker-compose doesn't come up healthy by end of Sat, everything else slips. Budget the full 6–7 hours even if it means skipping nice-to-haves.

## What each session protects

- **Session 1–2 (the weekend)** — protects the integration story. Everything downstream depends on a working pipeline.
- **Session 3–4 (weekdays)** — protects the latency story. Named query templates + Redis cache hold the p95 budgets.
- **Session 5 (Wed SSO)** — protects the "real auth" pitch beat. If deferred, the demo loses credibility.
- **Session 6–7 (Streamlit pages)** — protects the visible product. Cut polish, never cut pages.
- **Session 8 (load test)** — protects the 20k/sec pitch claim. If the stack can't survive 1k/sec locally, we can't claim 20k/sec with a straight face.
- **Session 9 (AWS deploy)** — protects the "running in AWS" pitch beat.
- **Session 10–14 (polish + rehearsal)** — protects the demo experience. A rehearsed 10-minute pitch lands better than a polished 15-minute ramble.

## Risks that can slip milestones

See the risks table in the execution plan for the full list. The big ones:

- **Session 1 Kafka KRaft docker-compose issues** — high likelihood. Budget the first hour for this.
- **Session 5 `django-allauth` + JWT integration goes long** — medium. If JWT piece slips, defer to Session 6 start.
- **Session 9 EC2 docker-compose boot failures** — medium. Usually `KAFKA_CFG_ADVERTISED_LISTENERS` hostname issues.
- **AI-generated code that compiles but fails integration** — high. Smoke test after every session, never accumulate untested code.

## Scope cuts (in order) if sessions slip

Cut in this order before compromising on the exit criteria:

1. Funnel page polish (keep the page, skip delta cards and step reordering)
2. Trend page delta cards
3. Dictionary detail expander (keep table, skip the expander)
4. Overview team-volume bars
5. Session 12–13 practice runs (skip one of two)

Never cut:
- Auth (Google SSO in Week 1)
- Overview page (the first thing the PM sees)
- System status sidebar (the "wow moment")
- Session 8 load test (the scale story collapses without it)
- Session 9 AWS deploy (the production story collapses without it)
- Cold-boot rehearsal in Session 14 (pitches fail on surprise reboots)

## What "done" looks like at end of Week 2

- All 14 sessions' exit criteria met.
- `make up` on laptop brings all 8 services healthy.
- `localhost:8501` → Google SSO → all 4 panels show real data.
- `ssh ec2` → `docker-compose ps` → all 8 services healthy.
- `make streamlit-aws` → Streamlit (local) shows all 4 panels pulling from the EC2 backend.
- `tools/load_gen.py --rate 1000 --duration 10m` passes on local.
- `ops/demo-script.md` is a single-page pitch flow.
- `ops/handout.md` is a printable architecture one-pager.
- Backup video exists and is watchable.
- Two complete cold-boot rehearsals done.

## Post-pitch path

If the pitch lands, the single-EC2 AWS deploy is explicit phase 1. Migration to managed services happens incrementally over ~5–6 weeks post-decision:

1. Stateless services (`django-ingest`, `django-query`, writer) → ECS Fargate. ~1 week.
2. Postgres → RDS. ~2 days.
3. Redis → ElastiCache. ~1 day.
4. Kafka → MSK. ~1 week.
5. ClickHouse → dedicated EC2 or ClickHouse Cloud. ~3 days.
6. Google SSO on AWS hostname. ~2 days.
7. CI/CD via GitHub Actions → ECR → ECS. ~3 days.
8. CloudWatch dashboards + alerts + runbooks. ~1 week.
9. GA rollout. ~1 week.

See `11-observability-and-ops.md` for the observability targets that Phase 2 aims at.
