"""Trend page — multi-series line chart, themed with the warm design system."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from lib.api_client import APIError, get_trend, list_events
from lib.charts import chart_palette, style_figure
from lib.components import callout, empty_state, metric_card, page_header
from lib.sidebar import render_sidebar
from lib.theme import get_theme


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Convert #RRGGBB to rgba(r, g, b, a)."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return hex_color
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"

st.set_page_config(
    page_title="Trend — PagarBook Analytics",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

filters = render_sidebar()
countries = filters["countries"]
from_date = filters["from_date"]
to_date = filters["to_date"]
span_days = (to_date - from_date).days + 1
range_label = f"{from_date.strftime('%b %d')} → {to_date.strftime('%b %d, %Y')}"
country_label = ", ".join(countries) if len(countries) <= 3 else f"{len(countries)} countries"
t = get_theme()

page_header(
    title="📈 Trend",
    subtitle=(
        "Time-series volume for one or more events. Compare events side by "
        "side and see how usage shifts over time."
    ),
)

# ────────────────────────────────────────────────────────────────────────────
# Event picker
# ────────────────────────────────────────────────────────────────────────────

try:
    catalog = list_events(statuses=["active"], limit=500)
    event_options = [e["name"] for e in catalog.get("events", [])]
except APIError as exc:
    callout(f"Failed to load catalog — HTTP {exc.status}", kind="danger", icon="⚠")
    event_options = []
except Exception as exc:  # noqa: BLE001
    callout(f"Failed to reach API: {exc}", kind="danger", icon="⚠")
    event_options = []

with st.container(border=True):
    st.markdown("#### Pick events to compare")
    selected = st.multiselect(
        "Events (up to 5)",
        options=event_options,
        max_selections=5,
        key="trend_event_picker",
        label_visibility="collapsed",
        placeholder="Search and pick events from the catalog...",
    )

if not selected:
    st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)
    empty_state(
        icon="📈",
        title="Pick at least one event",
        message="Use the picker above to select events. You can compare up to 5 at once.",
    )
    st.stop()

# ────────────────────────────────────────────────────────────────────────────
# Fetch trend data
# ────────────────────────────────────────────────────────────────────────────

try:
    payload = get_trend(
        event_names=selected,
        countries=countries,
        from_date=from_date,
        to_date=to_date,
    )
except APIError as exc:
    callout(f"Trend query failed — HTTP {exc.status}: {exc.body}", kind="danger")
    st.stop()
except Exception as exc:  # noqa: BLE001
    callout(f"Failed to reach API: {exc}", kind="danger")
    st.stop()

grain = payload.get("grain", "day")
series = payload.get("series", [])

# ────────────────────────────────────────────────────────────────────────────
# Per-series KPI cards (top of chart)
# ────────────────────────────────────────────────────────────────────────────

st.markdown("<div style='height: 1.25rem;'></div>", unsafe_allow_html=True)

if series:
    cols = st.columns(min(len(series), 5))
    for i, s in enumerate(series):
        with cols[i % len(cols)]:
            delta = s.get("delta_pct")
            if delta is None:
                delta_str = "new"
                delta_kind = "flat"
            else:
                sign = "+" if delta >= 0 else ""
                delta_str = f"{sign}{delta}% vs prev"
                delta_kind = "up" if delta >= 0 else "down"
            metric_card(
                label=s["event_name"],
                value=f"{s['total']:,}",
                delta=delta_str,
                delta_kind=delta_kind,
            )

st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────
# Multi-series line chart
# ────────────────────────────────────────────────────────────────────────────

with st.container(border=True):
    st.markdown(
        f"#### Volume over time"
        f"<span style='color:{t['text_secondary']};font-weight:400;margin-left:0.5rem;'>"
        f"country={country_label} · {range_label} · grain={grain}"
        f"</span>",
        unsafe_allow_html=True,
    )

    rows = []
    for s in series:
        for point in s.get("points", []):
            rows.append({
                "bucket": point["bucket"],
                "event_name": s["event_name"],
                "total": point["total"],
            })

    if not rows:
        empty_state(
            icon="🌬",
            title="No data for these filters",
            message=(
                f"No events in {range_label} for {country_label}. "
                "Try a wider range or different events."
            ),
        )
    else:
        df = pd.DataFrame(rows)
        df["bucket"] = pd.to_datetime(df["bucket"])
        df = df.sort_values(["bucket", "event_name"])

        palette = chart_palette()
        fig = go.Figure()
        for i, s in enumerate(series):
            sub = df[df["event_name"] == s["event_name"]]
            color = palette[i % len(palette)]
            fig.add_trace(go.Scatter(
                x=sub["bucket"],
                y=sub["total"],
                mode="lines",
                name=s["event_name"],
                line=dict(color=color, width=2.5),
                fill="tozeroy",
                fillcolor=_hex_to_rgba(color, 0.08),
                hovertemplate="<b>%{fullData.name}</b><br>%{x|%b %d}<br>%{y:,} events<extra></extra>",
            ))
        fig.update_layout(
            hovermode="x unified",
            bargap=0.2,
        )
        style_figure(fig, height=420)
        st.plotly_chart(fig, use_container_width=True)

# ────────────────────────────────────────────────────────────────────────────
# Debug
# ────────────────────────────────────────────────────────────────────────────

with st.expander("🔧 Query metadata"):
    st.json({
        "countries": payload.get("countries"),
        "grain": payload.get("grain"),
        "from": payload.get("from"),
        "to": payload.get("to"),
        "span_days": payload.get("span_days"),
        "series_count": len(series),
        "rows_fetched": sum(len(s.get("points", [])) for s in series),
    })
