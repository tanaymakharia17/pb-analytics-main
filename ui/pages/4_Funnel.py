"""Funnel page — themed with the warm Airbnb design system."""
import plotly.graph_objects as go
import streamlit as st

from lib.api_client import (
    APIError,
    compute_funnel,
    create_funnel,
    delete_funnel,
    list_events,
    list_funnels,
    update_funnel,
)
from lib.charts import primary_color, style_figure, success_color
from lib.components import callout, empty_state, metric_card, page_header
from lib.sidebar import render_sidebar
from lib.theme import get_theme

st.set_page_config(
    page_title="Funnel — PagarBook Analytics",
    page_icon="🔻",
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
    title="🔻 Funnel",
    subtitle=(
        "Ordered step conversion. Pick a saved funnel from the dropdown, "
        "edit it inline, or build a brand-new one. Powered by ClickHouse "
        "windowFunnel for sub-second results across 50M events."
    ),
)

MIN_STEPS = 2
MAX_STEPS = 8

# ────────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────────

def _toast(msg: str, icon: str = "✅"):
    try:
        st.toast(msg, icon=icon)
    except Exception:  # noqa: BLE001
        pass


def _load_event_options() -> list[str]:
    try:
        result = list_events(statuses=["active"], limit=500)
        return [e["name"] for e in result.get("events", [])]
    except Exception:  # noqa: BLE001
        return []


def _load_saved_funnels() -> list[dict]:
    try:
        result = list_funnels()
        return result.get("funnels", [])
    except Exception:  # noqa: BLE001
        return []


def _enter_edit_mode(funnel: dict | None):
    if funnel is None:
        st.session_state["editor_open"] = True
        st.session_state["editor_id"] = None
        st.session_state["editor_name"] = ""
        st.session_state["editor_description"] = ""
        st.session_state["editor_steps"] = ["", ""]
        st.session_state["editor_window"] = 7
    else:
        st.session_state["editor_open"] = True
        st.session_state["editor_id"] = funnel["id"]
        st.session_state["editor_name"] = funnel["name"]
        st.session_state["editor_description"] = funnel.get("description", "")
        st.session_state["editor_steps"] = list(funnel["steps"])
        st.session_state["editor_window"] = funnel.get("window_days", 7)


def _close_editor():
    for k in [
        "editor_open", "editor_id", "editor_name", "editor_description",
        "editor_steps", "editor_window",
    ]:
        st.session_state.pop(k, None)


# ────────────────────────────────────────────────────────────────────────────
# Top bar: saved funnel selector + create button
# ────────────────────────────────────────────────────────────────────────────

saved_funnels = _load_saved_funnels()
event_options = _load_event_options()

with st.container(border=True):
    selector_col, btn_col = st.columns([4, 1])

    with selector_col:
        if saved_funnels:
            funnel_labels = ["— pick a saved funnel —"] + [
                f"{f['name']}  ·  {len(f['steps'])} steps" for f in saved_funnels
            ]
            funnel_index = st.selectbox(
                "Saved funnels",
                options=range(len(funnel_labels)),
                format_func=lambda i: funnel_labels[i],
                key="funnel_picker",
                label_visibility="collapsed",
            )
            if funnel_index > 0:
                selected_funnel = saved_funnels[funnel_index - 1]
            else:
                selected_funnel = None
        else:
            callout(
                "No saved funnels yet. Click ➕ Create new funnel to build one.",
                kind="info",
                icon="ℹ",
            )
            selected_funnel = None

    with btn_col:
        if st.button("➕ New funnel", use_container_width=True, key="btn_create_funnel", type="primary"):
            _enter_edit_mode(None)
            st.rerun()

# ────────────────────────────────────────────────────────────────────────────
# Editor
# ────────────────────────────────────────────────────────────────────────────

if st.session_state.get("editor_open"):
    is_edit = st.session_state.get("editor_id") is not None
    title = "✏️ Edit funnel" if is_edit else "➕ New funnel"

    with st.container(border=True):
        st.markdown(f"#### {title}")

        st.session_state["editor_name"] = st.text_input(
            "Funnel name *",
            value=st.session_state.get("editor_name", ""),
            placeholder="e.g. Reimbursement claim journey",
            key="editor_name_input",
        )
        st.session_state["editor_description"] = st.text_area(
            "Description (optional)",
            value=st.session_state.get("editor_description", ""),
            placeholder="What does this funnel measure? Who cares about it?",
            height=70,
            key="editor_description_input",
        )

        st.markdown("**Steps** (in the order users go through them)")
        steps = list(st.session_state.get("editor_steps", ["", ""]))
        new_steps = []

        for i, current in enumerate(steps):
            cols = st.columns([6, 1])
            with cols[0]:
                options = [""] + event_options
                if current and current not in options:
                    options = [""] + [current] + event_options
                try:
                    idx = options.index(current) if current in options else 0
                except ValueError:
                    idx = 0
                picked = st.selectbox(
                    f"Step {i + 1}",
                    options=options,
                    index=idx,
                    key=f"editor_step_{i}",
                    label_visibility="collapsed",
                )
                new_steps.append(picked)
            with cols[1]:
                if len(steps) > MIN_STEPS:
                    if st.button("✕", key=f"editor_remove_{i}", help="Remove this step"):
                        new_steps.pop()
                        st.session_state["editor_steps"] = new_steps + steps[i + 1:]
                        st.rerun()

        if len(new_steps) < MAX_STEPS:
            if st.button("➕ Add step", key="editor_add_step"):
                new_steps.append("")
                st.session_state["editor_steps"] = new_steps
                st.rerun()

        st.session_state["editor_steps"] = new_steps

        st.session_state["editor_window"] = st.slider(
            "Conversion window (days)",
            min_value=1,
            max_value=30,
            value=st.session_state.get("editor_window", 7),
            key="editor_window_slider",
            help="Time allowed for a user to complete the funnel from step 1 to the last step.",
        )

        action_cols = st.columns([1, 1, 4])
        with action_cols[0]:
            save_clicked = st.button("💾 Save", type="primary", key="editor_save")
        with action_cols[1]:
            cancel_clicked = st.button("✖ Cancel", key="editor_cancel")

        if cancel_clicked:
            _close_editor()
            st.rerun()

        if save_clicked:
            payload = {
                "name": st.session_state["editor_name"],
                "description": st.session_state["editor_description"],
                "steps": [s for s in st.session_state["editor_steps"] if s],
                "window_days": int(st.session_state["editor_window"]),
            }
            try:
                if is_edit:
                    update_funnel(st.session_state["editor_id"], payload)
                    _toast(f"Updated: {payload['name']}", icon="✅")
                else:
                    create_funnel(payload)
                    _toast(f"Created: {payload['name']}", icon="✅")
                _close_editor()
                st.rerun()
            except APIError as exc:
                msg = exc.body
                if isinstance(msg, dict) and "errors" in msg:
                    for e in msg["errors"]:
                        callout(e, kind="danger", icon="⚠")
                elif isinstance(msg, dict) and "error" in msg:
                    callout(msg["error"], kind="danger", icon="⚠")
                else:
                    callout(f"HTTP {exc.status}: {msg}", kind="danger")
            except Exception as exc:  # noqa: BLE001
                callout(f"Failed to save: {exc}", kind="danger")

# ────────────────────────────────────────────────────────────────────────────
# Display
# ────────────────────────────────────────────────────────────────────────────

display_funnel = None
if selected_funnel and not st.session_state.get("editor_open"):
    display_funnel = selected_funnel

if display_funnel is None:
    if not st.session_state.get("editor_open"):
        empty_state(
            icon="🔻",
            title="No funnel selected",
            message="Pick a saved funnel above or create a new one to see its conversion chart.",
        )
    st.stop()

st.markdown("<div style='height: 1.25rem;'></div>", unsafe_allow_html=True)

# Header card with metadata + actions
with st.container(border=True):
    head_l, head_r = st.columns([5, 2])
    with head_l:
        st.markdown(f"### {display_funnel['name']}")
        if display_funnel.get("description"):
            st.caption(display_funnel["description"])
        st.markdown(
            f"<div style='color:{t['text_secondary']};font-size:0.85rem;margin-top:0.5rem;'>"
            f"<b>{len(display_funnel['steps'])}</b> steps  ·  "
            f"<b>{display_funnel['window_days']}</b>-day window  ·  "
            f"country <b>{country_label}</b>  ·  <b>{range_label}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )
    with head_r:
        action_cols = st.columns(2)
        with action_cols[0]:
            if st.button("✏️ Edit", key="display_edit_btn", use_container_width=True):
                _enter_edit_mode(display_funnel)
                st.rerun()
        with action_cols[1]:
            confirm_key = f"delete_confirm_{display_funnel['id']}"
            if st.session_state.get(confirm_key):
                if st.button(
                    "⚠️ Confirm",
                    key="display_delete_commit",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        delete_funnel(display_funnel["id"])
                        _toast(f"Deleted: {display_funnel['name']}", icon="🗑️")
                        st.session_state.pop(confirm_key, None)
                        st.rerun()
                    except APIError as exc:
                        callout(f"Delete failed — HTTP {exc.status}", kind="danger")
            else:
                if st.button("🗑️ Delete", key="display_delete_init", use_container_width=True):
                    st.session_state[confirm_key] = True
                    st.rerun()

# ────────────────────────────────────────────────────────────────────────────
# Compute funnel
# ────────────────────────────────────────────────────────────────────────────

try:
    result = compute_funnel(
        steps=display_funnel["steps"],
        countries=countries,
        from_date=from_date,
        to_date=to_date,
        window_days=display_funnel["window_days"],
    )
except APIError as exc:
    callout(f"Funnel query failed — HTTP {exc.status}: {exc.body}", kind="danger")
    st.stop()
except Exception as exc:  # noqa: BLE001
    callout(f"Failed to reach API: {exc}", kind="danger")
    st.stop()

steps_data = result.get("steps", [])
overall = result.get("overall_conversion", 0.0)
first_count = result.get("first_step_users", 0)
last_count = result.get("last_step_users", 0)

# Headline metric cards
st.markdown("<div style='height: 1.25rem;'></div>", unsafe_allow_html=True)

m_cols = st.columns(4)
with m_cols[0]:
    metric_card("Step 1 users", f"{first_count:,}")
with m_cols[1]:
    metric_card("Final step users", f"{last_count:,}")
with m_cols[2]:
    overall_pct = overall * 100
    metric_card(
        "Overall conversion",
        f"{overall_pct:.1f}%",
        delta="entered → completed" if first_count > 0 else None,
        delta_kind="up" if overall_pct >= 50 else ("flat" if overall_pct >= 20 else "down"),
    )
with m_cols[3]:
    metric_card("Total drop-off", f"{first_count - last_count:,}")

st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────
# Funnel chart
# ────────────────────────────────────────────────────────────────────────────

with st.container(border=True):
    if first_count == 0:
        empty_state(
            icon="🌬",
            title="No users entered the funnel",
            message=(
                f"Try a wider range, a longer conversion window, or different events. "
                f"Current filters: country={country_label}, {range_label}, "
                f"window={display_funnel['window_days']}d."
            ),
        )
    else:
        labels = [
            f"<b>Step {sr['step_index']}</b><br>{sr['event_name']}"
            for sr in steps_data
        ]
        users = [sr["users"] for sr in steps_data]
        pct_first = [sr["conversion_from_first"] * 100 for sr in steps_data]
        pct_prev = [sr["conversion_from_prev"] * 100 for sr in steps_data]

        text_labels = [
            (
                f"{u:,} users · {pf:.1f}% of step 1"
                + (f" · {pp:.0f}% from prev" if i > 0 else "")
            )
            for i, (u, pf, pp) in enumerate(zip(users, pct_first, pct_prev))
        ]

        # Coral → forest gradient based on conversion-from-first
        fig = go.Figure(go.Bar(
            x=users,
            y=labels,
            orientation="h",
            text=text_labels,
            textposition="inside",
            insidetextanchor="start",
            textfont=dict(color="white", size=13, family="DM Sans"),
            marker=dict(
                color=pct_first,
                colorscale=[
                    [0.0, primary_color()],
                    [0.5, "#F2A93B"],
                    [1.0, success_color()],
                ],
                showscale=False,
                line=dict(color="rgba(0,0,0,0)", width=0),
            ),
            hovertemplate="<b>%{y}</b><br>%{x:,} users<extra></extra>",
        ))
        fig.update_layout(
            yaxis=dict(autorange="reversed"),
            showlegend=False,
            bargap=0.25,
        )
        style_figure(fig, height=max(320, 110 * len(steps_data)))
        st.plotly_chart(fig, use_container_width=True)

        # Step-by-step breakdown table
        st.markdown("#### Step-by-step breakdown")
        table_rows = []
        for sr in steps_data:
            table_rows.append({
                "Step": sr["step_index"],
                "Event": sr["event_name"],
                "Users": f"{sr['users']:,}",
                "% of step 1": f"{sr['conversion_from_first'] * 100:.1f}%",
                "% from prev": f"{sr['conversion_from_prev'] * 100:.1f}%",
                "Drop-off": f"{sr['drop_off_from_prev']:,}",
            })
        st.dataframe(table_rows, use_container_width=True, hide_index=True)

with st.expander("🔧 Query metadata"):
    st.json({
        "countries": result.get("countries"),
        "from": result.get("from"),
        "to": result.get("to"),
        "span_days": result.get("span_days"),
        "window_days": result.get("window_days"),
        "step_count": result.get("step_count"),
    })
