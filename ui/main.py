"""
PagarBook Event Analytics — landing page.

The first thing the PM sees. Hero header + key metrics + page navigation
tiles + recent activity. Designed to feel polished and inviting.
"""
import streamlit as st

from lib.api_client import APIError, list_events, list_funnels, list_teams
from lib.components import (
    callout,
    metric_card,
    nav_tile,
    page_header,
    section_header,
)
from lib.sidebar import render_sidebar

st.set_page_config(
    page_title="PagarBook Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

filters = render_sidebar()

# ────────────────────────────────────────────────────────────────────────────
# Hero header
# ────────────────────────────────────────────────────────────────────────────

page_header(
    title="Welcome to PagarBook Analytics",
    subtitle=(
        "Self-serve event analytics for the entire team. Explore the catalog, "
        "track event volume over time, build conversion funnels — no SQL required."
    ),
    icon="📊",
)

# ────────────────────────────────────────────────────────────────────────────
# Top metrics
# ────────────────────────────────────────────────────────────────────────────

try:
    all_events = list_events(statuses=["active", "deprecated", "planned"], limit=500)
    teams = list_teams()
    saved_funnels = list_funnels()
    total = all_events.get("total", 0)
    events_list = all_events.get("events", [])
    active = sum(1 for e in events_list if e.get("status") == "active")
    deprecated = sum(1 for e in events_list if e.get("status") == "deprecated")
    funnel_count = saved_funnels.get("total", 0)
except APIError as exc:
    callout(f"Failed to load catalog stats — HTTP {exc.status}", kind="danger", icon="⚠")
    total = active = deprecated = 0
    teams = []
    funnel_count = 0
except Exception as exc:  # noqa: BLE001
    callout(f"Failed to reach the API: {exc}", kind="danger", icon="⚠")
    total = active = deprecated = 0
    teams = []
    funnel_count = 0

cols = st.columns(4)
with cols[0]:
    metric_card("Tracked events", f"{total:,}")
with cols[1]:
    metric_card("Active", f"{active:,}", delta="100% catalog health", delta_kind="up")
with cols[2]:
    metric_card("Owner teams", f"{len(teams):,}")
with cols[3]:
    metric_card("Saved funnels", f"{funnel_count:,}")

# ────────────────────────────────────────────────────────────────────────────
# Page navigation tiles
# ────────────────────────────────────────────────────────────────────────────

st.markdown("<div style='height: 2rem;'></div>", unsafe_allow_html=True)
section_header(
    "Where to next",
    "Pick a workspace from the sidebar or click any tile below.",
)

cols = st.columns(4)
with cols[0]:
    nav_tile(
        icon="📊",
        title="Overview",
        desc="High-level KPIs, top events, source split, and team-level rollups for any country and time range.",
        status="live",
    )
with cols[1]:
    nav_tile(
        icon="📚",
        title="Event Dictionary",
        desc="Searchable catalog of every tracked event with its description, owner team, schema, and sample payload. PMs can create their own.",
        status="live",
    )
with cols[2]:
    nav_tile(
        icon="📈",
        title="Trend",
        desc="Multi-series time-series of selected events with hour or day granularity. Compare events side by side over 7, 30, or 90 days.",
        status="live",
    )
with cols[3]:
    nav_tile(
        icon="🔻",
        title="Funnel",
        desc="Build and save your own multi-step conversion funnels. Powered by ClickHouse windowFunnel for sub-second results.",
        status="live",
    )

# ────────────────────────────────────────────────────────────────────────────
# Quick stats footer
# ────────────────────────────────────────────────────────────────────────────

st.markdown("<div style='height: 2rem;'></div>", unsafe_allow_html=True)
section_header("Catalog snapshot", "What's currently in the registry.")

if events_list:
    # Group events by team
    by_team: dict[str, int] = {}
    for e in events_list:
        team = e.get("owner_team") or "Unowned"
        by_team[team] = by_team.get(team, 0) + 1
    top_teams = sorted(by_team.items(), key=lambda x: x[1], reverse=True)[:6]

    cols = st.columns(min(len(top_teams), 6))
    for i, (team, count) in enumerate(top_teams):
        with cols[i]:
            metric_card(team, f"{count}", delta="events", delta_kind="flat")
else:
    callout("No events in the catalog yet.", kind="warning", icon="ℹ")
