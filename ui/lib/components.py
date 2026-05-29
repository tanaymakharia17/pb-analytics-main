"""
Reusable UI components — use st.html() for raw HTML so Streamlit's
sanitization doesn't strip our custom markup.
"""
from contextlib import contextmanager
from typing import Optional

import streamlit as st

from lib.theme import get_theme


# ────────────────────────────────────────────────────────────────────────────
# Hero header
# ────────────────────────────────────────────────────────────────────────────

def page_header(title: str, subtitle: Optional[str] = None, icon: Optional[str] = None) -> None:
    icon_html = f'<div class="pb-hero-icon">{icon}</div>' if icon else ""
    subtitle_html = f"<p>{subtitle}</p>" if subtitle else ""
    st.html(
        f"""
        <div class="pb-hero">
            {icon_html}
            <h1>{title}</h1>
            {subtitle_html}
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Metric card
# ────────────────────────────────────────────────────────────────────────────

def metric_card(label: str, value, delta: Optional[str] = None, delta_kind: str = "flat") -> None:
    delta_html = ""
    if delta is not None:
        arrow = "↑" if delta_kind == "up" else ("↓" if delta_kind == "down" else "·")
        delta_html = f'<div class="pb-metric-delta {delta_kind}">{arrow} {delta}</div>'

    st.html(
        f"""
        <div class="pb-metric">
            <div class="pb-metric-label">{label}</div>
            <div class="pb-metric-value">{value}</div>
            {delta_html}
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Navigation tile
# ────────────────────────────────────────────────────────────────────────────

def nav_tile(icon: str, title: str, desc: str, status: str = "live") -> None:
    pill_label = "● Live" if status == "live" else "○ Coming soon"
    st.html(
        f"""
        <div class="pb-tile">
            <div class="pb-tile-icon">{icon}</div>
            <div class="pb-tile-title">{title}</div>
            <div class="pb-tile-desc">{desc}</div>
            <span class="pb-tile-pill {status}">{pill_label}</span>
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Status badge
# ────────────────────────────────────────────────────────────────────────────

def badge(text: str, kind: str = "neutral") -> str:
    return f'<span class="pb-badge {kind}">{text}</span>'


# ────────────────────────────────────────────────────────────────────────────
# Section header
# ────────────────────────────────────────────────────────────────────────────

def section_header(title: str, subtitle: Optional[str] = None) -> None:
    t = get_theme()
    sub_html = (
        f'<div style="color:{t["text_secondary"]};font-size:1rem;margin-top:0.35rem;font-weight:500;">{subtitle}</div>'
        if subtitle
        else ""
    )
    st.html(
        f"""
        <div style="margin: 2rem 0 1.25rem 0;">
            <h3 style="margin:0;color:{t["text"]};">{title}</h3>
            {sub_html}
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Empty state
# ────────────────────────────────────────────────────────────────────────────

def empty_state(icon: str, title: str, message: str) -> None:
    t = get_theme()
    st.html(
        f"""
        <div style="
            padding: 3.5rem 2rem;
            text-align: center;
            background: {t["bg_alt"]};
            border: 2px dashed {t["border_strong"]};
            border-radius: 18px;
            color: {t["text_secondary"]};
        ">
            <div style="font-size: 3.5rem; margin-bottom: 1rem; opacity: 0.7;">{icon}</div>
            <div style="font-size: 1.2rem; font-weight: 700; color: {t["text"]}; margin-bottom: 0.5rem;">{title}</div>
            <div style="font-size: 1rem;">{message}</div>
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Inline callout
# ────────────────────────────────────────────────────────────────────────────

def callout(message: str, kind: str = "info", icon: Optional[str] = None) -> None:
    t = get_theme()
    bg_map = {
        "info":    t["info_soft"],
        "success": t["success_soft"],
        "warning": t["warning_soft"],
        "danger":  t["danger_soft"],
    }
    color_map = {
        "info":    t["info"],
        "success": t["success"],
        "warning": t["warning"],
        "danger":  t["danger"],
    }
    bg = bg_map.get(kind, t["bg_alt"])
    fg = color_map.get(kind, t["text"])
    icon_html = f'<span style="font-size:1.3rem;margin-right:0.7rem;">{icon}</span>' if icon else ""
    st.html(
        f"""
        <div style="
            background: {bg};
            color: {fg};
            border-left: 4px solid {fg};
            border-radius: 14px;
            padding: 1.1rem 1.4rem;
            margin: 1rem 0;
            font-weight: 600;
            font-size: 0.95rem;
            display: flex;
            align-items: center;
        ">
            {icon_html}<span>{message}</span>
        </div>
        """
    )


# ────────────────────────────────────────────────────────────────────────────
# Card context manager
# ────────────────────────────────────────────────────────────────────────────

@contextmanager
def card():
    container = st.container(border=True)
    with container:
        yield container
