---
name: Phase 5 — Health + Launch (superseded)
description: Superseded by the 2-week execution plan. Event Health is cut from v1 scope; "launch" is replaced by Week 2 AWS deploy + pitch prep.
type: plan
status: superseded
---

# 18 — Phase 5: Health + Launch (superseded)

> **This file is superseded.** The original 15-week, multi-engineer phased plan has been replaced by a **2-week, 14-session solo AI-assisted build**. Per-session task checklists live in `~/.claude/plans/concurrent-wondering-rocket.md`.

**Event Health panel is cut from the 2-week scope.** It remains a planned post-pitch deliverable. The query template T5 in `07-storage-and-query.md` is still valid and `mv_events_daily` already supports it — the only missing piece is the Streamlit page and the `GET /panels/health` endpoint.

**"Launch" in the original plan meant GA to the PM org.** In the current plan, "launch" means **the pitch to the PM**. This is covered by **Sessions 8 through 14** of Week 2:

- **Session 8 (Sat W2)** — local 1,000/sec load test, narrative dataset, Week 1 polish, cold-boot rehearsal
- **Session 9 (Sun W2)** — AWS lift-and-shift deploy on a single EC2 instance
- **Session 10 (Mon W2)** — AWS resilience: restart policies, systemd, reboot test, env switching
- **Session 11 (Tue W2)** — architecture handout + finalize demo script
- **Session 12 (Wed W2)** — record backup walkthrough video + practice run 1
- **Session 13 (Thu W2)** — fix papercuts + practice run 2
- **Session 14 (Fri W2)** — final cold-boot rehearsal + hardware prep

**Anomaly alerting, runbooks, dependency audits, training sessions, docs site** — all deferred to post-pitch Phase 2 if the demo lands. See `11-observability-and-ops.md` for the post-pitch observability targets.

See:
- `12-milestones.md` for the 2-week session table and the post-pitch path
- `~/.claude/plans/concurrent-wondering-rocket.md` → **Sessions 8–14** for the Week 2 task list
- `~/.claude/plans/concurrent-wondering-rocket.md` → **Pitch narrative** section for the four pitch beats
