---
name: Phase 3 — UI MVP (superseded)
description: Superseded by the 2-week execution plan. Original content described a ~3-week UI MVP phase for a 2–3 engineer team.
type: plan
status: superseded
---

# 16 — Phase 3: UI MVP (superseded)

> **This file is superseded.** The original 15-week, multi-engineer phased plan has been replaced by a **2-week, 14-session solo AI-assisted build**. Per-session task checklists live in `~/.claude/plans/concurrent-wondering-rocket.md`.

The "UI MVP" work is now covered across **Sessions 5, 6, and 7** of the execution plan:

- **Session 5 (Wed Week 1)** — Google SSO via `django-allauth` on `django-query`, JWT issuance, DRF JWT acceptance, browser test of the OAuth flow.
- **Session 6 (Thu Week 1)** — Streamlit shell + Overview + Dictionary pages + Google SSO handoff (`django-query` → Streamlit with JWT).
- **Session 7 (Fri Week 1)** — Streamlit Trend + Funnel pages + system status sidebar.

Note: the original plan targeted **Next.js + NextAuth**. The current plan uses **Streamlit + Plotly + `django-allauth`** instead. See `09-frontend.md` for the current frontend architecture.

See:
- `12-milestones.md` for the 2-week session table
- `09-frontend.md` for the Streamlit frontend architecture
- `10-auth-rbac-governance.md` for the role model (still accurate)
- `~/.claude/plans/concurrent-wondering-rocket.md` → **Sessions 5, 6, 7** for the full task list
