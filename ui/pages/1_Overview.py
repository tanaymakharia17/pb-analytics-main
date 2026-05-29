"""Overview page — KPIs + top events + source breakdown + team rollup."""
import plotly.graph_objects as go
import streamlit as st

from lib.api_client import APIError, get_overview
from lib.charts import chart_palette, primary_color, style_figure
from lib.components import callout, empty_state, metric_card, page_header
from lib.sidebar import render_sidebar
from lib.theme import get_theme

st.set_page_config(
    page_title="Overview — PagarBook Analytics",
    page_icon="📊",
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
    title="📊 Overview",
    subtitle=(
        "High-level KPIs across all events. Filter by country and date "
        "range from the sidebar."
    ),
)

# ────────────────────────────────────────────────────────────────────────────
# Fetch data
# ────────────────────────────────────────────────────────────────────────────

try:
    payload = get_overview(countries=countries, from_date=from_date, to_date=to_date)
except APIError as exc:
    callout(f"Overview query failed — HTTP {exc.status}: {exc.body}", kind="danger", icon="⚠")
    st.stop()
except Exception as exc:  # noqa: BLE001
    callout(f"Failed to reach API: {exc}", kind="danger", icon="⚠")
    st.stop()

kpis = payload.get("kpis", {})
top_events = payload.get("top_events", [])
source_split = payload.get("source_split", [])
team_volume = payload.get("team_volume", [])

# ────────────────────────────────────────────────────────────────────────────
# KPI cards
# ────────────────────────────────────────────────────────────────────────────

c1, c2, c3, c4 = st.columns(4)
with c1:
    metric_card(
        "Total events",
        f"{kpis.get('total', 0):,}",
        delta=f"across {span_days} day{'s' if span_days != 1 else ''}",
        delta_kind="flat",
    )
with c2:
    metric_card(
        "Distinct event types",
        f"{kpis.get('distinct_event_names', 0):,}",
    )
with c3:
    metric_card(
        "Avg events / day",
        f"{kpis.get('avg_per_day', 0):,.0f}",
    )
with c4:
    server_pct = kpis.get("server_share_pct", 0.0)
    metric_card(
        "Server share",
        f"{server_pct:.1f}%",
        delta=f"{100 - server_pct:.1f}% client",
        delta_kind="flat",
    )

st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────
# Top events (full-width horizontal bar chart)
# ────────────────────────────────────────────────────────────────────────────

with st.container(border=True):
    st.markdown(
        f"#### Top events by volume"
        f"<span style='color:{t['text_secondary']};font-weight:400;margin-left:0.5rem;'>"
        f"country={country_label} · {range_label}"
        f"</span>",
        unsafe_allow_html=True,
    )

    if not top_events:
        empty_state(
            icon="📊",
            title="No events in this range",
            message="Try a wider range or different country.",
        )
    else:
        # Reversed for display: highest at top
        events_rev = list(reversed(top_events))
        names = [e["event_name"] for e in events_rev]
        totals = [e["total"] for e in events_rev]

        fig = go.Figure(go.Bar(
            x=totals,
            y=names,
            orientation="h",
            marker=dict(
                color=totals,
                colorscale=[
                    [0.0, "#FFA07A"],
                    [0.5, primary_color()],
                    [1.0, "#C2362F"],
                ],
                showscale=False,
                line=dict(width=0),
            ),
            text=[f"{v:,}" for v in totals],
            textposition="outside",
            textfont=dict(family="DM Sans", size=12, color=t["text"]),
            hovertemplate="<b>%{y}</b><br>%{x:,} events<extra></extra>",
        ))
        fig.update_layout(
            bargap=0.3,
            xaxis=dict(showticklabels=True),
        )
        style_figure(fig, height=max(360, 55 * len(top_events)))
        st.plotly_chart(fig, use_container_width=True)

st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────
# Two-column row: source split donut + team volume bar
# ────────────────────────────────────────────────────────────────────────────

c_left, c_right = st.columns([1, 2], gap="large")

# ── Source split donut ───────────────────────────────────────────────────
with c_left:
    with st.container(border=True):
        st.markdown("#### Source split")

        if not source_split:
            empty_state(icon="🍩", title="No data", message="No events to split.")
        else:
            labels = [s["source"] for s in source_split]
            values = [s["total"] for s in source_split]
            palette = chart_palette()

            fig = go.Figure(go.Pie(
                labels=labels,
                values=values,
                hole=0.62,
                marker=dict(
                    colors=palette[:len(labels)],
                    line=dict(color=t["bg_elevated"], width=2),
                ),
                textposition="outside",
                textinfo="label+percent",
                textfont=dict(family="DM Sans", size=12, color=t["text"]),
                hovertemplate="<b>%{label}</b><br>%{value:,} events (%{percent})<extra></extra>",
            ))
            fig.update_layout(
                showlegend=False,
                annotations=[
                    dict(
                        text=f"<b>{sum(values):,}</b><br><span style='font-size:11px;color:{t['text_secondary']};'>total events</span>",
                        x=0.5, y=0.5,
                        showarrow=False,
                        font=dict(family="DM Sans", size=18, color=t["text"]),
                    )
                ],
            )
            style_figure(fig, height=380)
            st.plotly_chart(fig, use_container_width=True)

# ── Volume by team ───────────────────────────────────────────────────────
with c_right:
    with st.container(border=True):
        st.markdown("#### Volume by owner team")

        if not team_volume:
            empty_state(icon="👥", title="No data", message="No team data.")
        else:
            top_teams = team_volume[:10]
            top_teams_rev = list(reversed(top_teams))
            team_names = [t_entry["team"] for t_entry in top_teams_rev]
            team_totals = [t_entry["total"] for t_entry in top_teams_rev]

            fig = go.Figure(go.Bar(
                x=team_totals,
                y=team_names,
                orientation="h",
                marker=dict(
                    color=primary_color(),
                    line=dict(width=0),
                ),
                text=[f"{v:,}" for v in team_totals],
                textposition="outside",
                textfont=dict(family="DM Sans", size=11, color=t["text"]),
                hovertemplate="<b>%{y}</b><br>%{x:,} events<extra></extra>",
            ))
            fig.update_layout(
                bargap=0.3,
            )
            style_figure(fig, height=380)
            st.plotly_chart(fig, use_container_width=True)

# ────────────────────────────────────────────────────────────────────────────
# Debug
# ────────────────────────────────────────────────────────────────────────────

with st.expander("🔧 Query metadata"):
    st.json({
        "countries": payload.get("countries"),
        "from": payload.get("from"),
        "to": payload.get("to"),
        "span_days": payload.get("span_days"),
        "kpis": kpis,
        "top_event_count": len(top_events),
        "team_count": len(team_volume),
    })
