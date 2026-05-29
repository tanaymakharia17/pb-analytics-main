"""
Sidebar — pure Streamlit native widgets.

Layout (all inside the same sidebar card):
  - PagarBook brand
  - Page navigation (st.page_link)
  - Filters (country, time range presets, optional custom date picker)
  - System health
  - Theme toggle

Streamlit's auto-generated nav is hidden so the st.page_link calls render
inside the same content block as the brand, instead of above it.

Date range filter:
  - Single `st.selectbox` for quick presets ("Last 30 days", ..., "Custom")
  - Picking "Custom range" reveals a `st.date_input` tuple picker
  - Picking a preset derives (from, to) from today's date
  - State persists via st.query_params so URLs are shareable
"""
import os
from datetime import date, timedelta

import requests
import streamlit as st

from lib.css import inject_css


COUNTRIES = ["IN", "BD"]

# Data span in the dataset (bulk seed covers ~200 days). The backend
# caps at 400 days but we keep the UI sane with a 365-day max lookback.
MAX_LOOKBACK_DAYS = 365
DEFAULT_PRESET = "Last 30 days"

# Ordered list of preset labels → lookback days (None = Custom, -1 = All time)
RANGE_PRESETS: list[tuple[str, int]] = [
    ("Last 7 days",    7),
    ("Last 30 days",   30),
    ("Last 90 days",   90),
    ("Last 180 days",  180),
    ("Last 365 days",  365),
    ("Custom range…",  -2),
]
PRESET_LABELS = [label for label, _ in RANGE_PRESETS]
PRESET_DAYS = dict(RANGE_PRESETS)


def _today() -> date:
    return date.today()


def _preset_to_range(label: str, today: date) -> tuple[date, date]:
    days = PRESET_DAYS[label]
    return today - timedelta(days=days - 1), today


def _infer_preset(from_date: date, to_date: date, today: date) -> str:
    """If (from, to) matches a preset exactly, return its label; else 'Custom'."""
    if to_date != today:
        return "Custom range…"
    span = (to_date - from_date).days + 1
    for label, days in RANGE_PRESETS:
        if days == span:
            return label
    return "Custom range…"


def _read_date_from_query(key: str, fallback: date) -> date:
    v = st.query_params.get(key)
    if not v:
        return fallback
    try:
        return date.fromisoformat(v)
    except ValueError:
        return fallback


def render_sidebar() -> dict:
    """Render the sidebar and return the selected filter values.

    Returns:
        {
            "countries": list[str],  # one or more of COUNTRIES
            "from_date": date,
            "to_date":   date,
        }
    """
    inject_css()
    _hide_auto_nav()

    today = _today()
    min_allowed = today - timedelta(days=MAX_LOOKBACK_DAYS)

    with st.sidebar:
        # ── Brand ─────────────────────────────────────────────────
        st.subheader("PagarBook")
        st.caption("Event Analytics")

        # ── Navigation ────────────────────────────────────────────
        st.markdown("**Workspace**")
        st.page_link("main.py",                    label="Home",       icon="🏠")
        st.page_link("pages/1_Overview.py",        label="Overview",   icon="📊")
        st.page_link("pages/2_Dictionary.py",      label="Dictionary", icon="📚")
        st.page_link("pages/3_Trend.py",           label="Trend",      icon="📈")
        st.page_link("pages/4_Funnel.py",          label="Funnel",     icon="🔻")

        # ── Filters ───────────────────────────────────────────────
        st.divider()
        st.markdown("**Filters**")

        # Country — multi-select, no default. Empty selection = "all
        # countries", so the backend falls back to IN + BD combined.
        raw_country = st.query_params.get("country", "")
        query_defaults = [c for c in raw_country.split(",") if c in COUNTRIES]
        countries_picked = st.multiselect(
            "Country",
            COUNTRIES,
            default=query_defaults,
            key="filter_country",
            placeholder="All countries",
        )
        # When the user hasn't picked anything, we still need a concrete list
        # for the API call — expand to all allowed countries transparently.
        countries = countries_picked if countries_picked else list(COUNTRIES)
        st.query_params["country"] = ",".join(countries_picked)

        # ── Time range ────────────────────────────────────────────
        # Seed from query params on first load; otherwise keep session state.
        if "filter_from_date" not in st.session_state:
            default_from, default_to = _preset_to_range(DEFAULT_PRESET, today)
            st.session_state["filter_from_date"] = _read_date_from_query("from", default_from)
            st.session_state["filter_to_date"] = _read_date_from_query("to", default_to)

        stored_from: date = st.session_state["filter_from_date"]
        stored_to: date = st.session_state["filter_to_date"]

        # Clamp to backend limits
        if stored_from < min_allowed:
            stored_from = min_allowed
        if stored_to > today:
            stored_to = today
        if stored_from > stored_to:
            stored_from = stored_to

        # Infer which preset currently matches the stored range
        if "filter_preset" not in st.session_state:
            st.session_state["filter_preset"] = _infer_preset(stored_from, stored_to, today)

        preset_label = st.selectbox(
            "Time range",
            PRESET_LABELS,
            index=PRESET_LABELS.index(st.session_state["filter_preset"]),
            key="filter_preset_select",
        )

        # If the user picked a non-custom preset, derive (from, to) from today
        if preset_label != "Custom range…":
            from_date, to_date = _preset_to_range(preset_label, today)
        else:
            # Custom mode: show a date_input range picker
            picked = st.date_input(
                "Custom dates",
                value=(stored_from, stored_to),
                min_value=min_allowed,
                max_value=today,
                key="filter_date_range",
                label_visibility="collapsed",
            )
            if isinstance(picked, tuple) and len(picked) == 2:
                from_date, to_date = picked
            elif isinstance(picked, tuple) and len(picked) == 1:
                from_date = to_date = picked[0]
            elif isinstance(picked, date):
                from_date = to_date = picked
            else:
                from_date, to_date = stored_from, stored_to

        # Persist state + query params
        st.session_state["filter_from_date"] = from_date
        st.session_state["filter_to_date"] = to_date
        st.session_state["filter_preset"] = preset_label
        st.query_params["from"] = from_date.isoformat()
        st.query_params["to"] = to_date.isoformat()

        # Resolved span summary
        span_days = (to_date - from_date).days + 1
        st.caption(
            f"{from_date.strftime('%b %d, %Y')} → {to_date.strftime('%b %d, %Y')}"
            f"  ·  {span_days} day{'s' if span_days != 1 else ''}"
        )

        # ── System health (compact footer) ───────────────────────
        st.divider()
        _render_health()

    return {
        "countries": countries,
        "from_date": from_date,
        "to_date": to_date,
    }


def _hide_auto_nav() -> None:
    """Hide Streamlit's auto-generated page nav so we can render our own
    page links inside the sidebar content block."""
    st.html(
        """
        <style>
        [data-testid="stSidebarNav"] { display: none !important; }
        </style>
        """
    )


def _render_health() -> None:
    """One-line status summary — no expander to save vertical space."""
    api_base = os.environ.get("PB_API_BASE", "http://django-query:8001")
    try:
        response = requests.get(f"{api_base}/healthz", timeout=3)
        body = response.json()
    except Exception:  # noqa: BLE001
        st.error("● API unreachable")
        return

    overall_ok = body.get("ok", False)
    deps = body.get("deps", {})
    healthy_count = sum(1 for d in deps.values() if d.get("ok"))
    total_count = len(deps)

    if overall_ok:
        st.success(f"● Healthy · {healthy_count}/{total_count}")
    else:
        unhealthy = [n for n, info in deps.items() if not info.get("ok")]
        st.error(f"● Issue: {', '.join(unhealthy)} ({healthy_count}/{total_count})")
