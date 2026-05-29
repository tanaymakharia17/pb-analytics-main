---
name: Phase 4 — Funnels + Saved Views (superseded)
description: Superseded by the 2-week execution plan. Funnels are now Session 7 of Week 1; Saved Views are cut from the 2-week scope.
type: plan
status: superseded
---

# 17 — Phase 4: Funnels + Saved Views (superseded)

> **This file is superseded.** The original 15-week, multi-engineer phased plan has been replaced by a **2-week, 14-session solo AI-assisted build**. Per-session task checklists live in `~/.claude/plans/concurrent-wondering-rocket.md`.

**Funnel panel** is now part of **Session 7** (Fri Week 1) of the execution plan, alongside the Trend page and the system status sidebar. The funnel query uses ClickHouse's built-in `windowFunnel()` function against `mv_funnel_user_events` — see the "ClickHouse performance at this scale" section in the execution plan for the specific query shape and expected latency (p95 100–500 ms).

**Saved Views are cut from the 2-week scope.** The original plan included persistence + sharing + URL serialization; in the current plan, shareability is handled by URL query params (`st.query_params` in Streamlit), but there's no server-side saved-views storage UI. If the pitch lands, saved views come back in Phase 2 (post-prototype).

See:
- `12-milestones.md` for the 2-week session table
- `07-storage-and-query.md` for the funnel query template T4 (still accurate)
- `~/.claude/plans/concurrent-wondering-rocket.md` → **Session 7** for the funnel task list
