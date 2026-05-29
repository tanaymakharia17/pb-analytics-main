"""
Streamlit CSS injection — uses st.html() (not st.markdown) for reliability.

Docs.streamlit.io-inspired visual system:
  - Clean white canvas
  - Flat sidebar, flush against left edge, with a tinted background
  - Text-only navigation with Streamlit-red accent for the current page
  - Minimal chrome: borders over shadows, no rounded-card artifacts
  - Source Sans 3 typography to match the Streamlit docs look
"""
import streamlit as st

from lib.theme import get_theme


def inject_css() -> None:
    t = get_theme()
    css = _build_css(t)
    st.html(f"<style>{css}</style>")


def _build_css(t: dict) -> str:
    return f"""
    /* ── Fonts ────────────────────────────────────────────────────── */
    @import url('https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

    html, body, [class*="st-"], [data-testid="stAppViewContainer"] {{
        font-family: 'Source Sans 3', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
    }}

    .stApp {{
        background: {t["bg"]} !important;
        color: {t["text"]} !important;
    }}

    /* Hide Streamlit chrome — Deploy button and toolbar only.
       We keep the <header> container in place (with transparent background)
       so Streamlit's sidebar layout calculations aren't disrupted. */
    #MainMenu {{ visibility: hidden; }}
    footer {{ visibility: hidden; }}
    header[data-testid="stHeader"] {{
        background: transparent !important;
    }}
    [data-testid="stDecoration"] {{ display: none !important; }}
    [data-testid="stToolbar"] {{ display: none !important; }}
    [data-testid="stDeployButton"] {{ display: none !important; }}

    /* ── Sidebar: absolutely flat, flush, no card ─────────────────── */
    /* Force the whole sidebar subtree to have no radius, no border,
       no shadow, and to sit flush against the left edge.            */
    section[data-testid="stSidebar"],
    section[data-testid="stSidebar"] * {{
        border-radius: 0 !important;
    }}
    section[data-testid="stSidebar"] {{
        background: {t["bg_alt"]} !important;
        border: none !important;
        padding: 0 !important;
        margin: 0 !important;
        box-shadow: none !important;
        top: 0 !important;
        left: 0 !important;
        height: 100vh !important;
        width: 260px !important;
        min-width: 260px !important;
        max-width: 260px !important;
    }}
    section[data-testid="stSidebar"] > div,
    section[data-testid="stSidebar"] > div > div,
    [data-testid="stSidebarContent"],
    [data-testid="stSidebarUserContent"] {{
        background: {t["bg_alt"]} !important;
        border: none !important;
        box-shadow: none !important;
        margin: 0 !important;
        width: 100% !important;
        max-width: 100% !important;
    }}
    section[data-testid="stSidebar"] > div {{
        padding: 1rem 1rem 0.75rem 1rem !important;
        height: 100vh !important;
        overflow-y: auto !important;
    }}
    [data-testid="stSidebarUserContent"] {{
        padding-top: 0 !important;
        padding-bottom: 0 !important;
    }}
    [data-testid="stSidebarNav"] {{ display: none !important; }}
    [data-testid="stSidebarResizeHandle"] {{ display: none !important; }}

    /* Sidebar brand (st.subheader → h3) */
    section[data-testid="stSidebar"] h3 {{
        font-size: 1.1rem !important;
        font-weight: 700 !important;
        color: {t["text"]} !important;
        margin: 0 !important;
        padding: 0 !important;
        line-height: 1.2 !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {{
        font-size: 0.75rem !important;
        font-weight: 500 !important;
        color: {t["text_secondary"]} !important;
        text-transform: none !important;
        letter-spacing: 0 !important;
        margin: 0.15rem 0 0.9rem 0 !important;
        line-height: 1.3 !important;
    }}

    /* Section labels ("WORKSPACE", "FILTERS") */
    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] strong {{
        font-size: 0.72rem !important;
        font-weight: 700 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.08em !important;
        color: {t["text_muted"]} !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {{
        margin: 0.9rem 0 0.35rem 0 !important;
        line-height: 1.2 !important;
    }}

    /* Sidebar page links — larger icons + text, docs.streamlit.io style */
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] {{
        padding: 0.55rem 0.85rem !important;
        margin: 0.15rem -1rem 0.15rem 0 !important;
        min-height: unset !important;
        color: {t["text_secondary"]} !important;
        font-weight: 500 !important;
        border-left: 3px solid transparent !important;
        padding-left: 1rem !important;
        display: flex !important;
        align-items: center !important;
        gap: 0.6rem !important;
    }}
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"]:hover {{
        background: {t["bg_subtle"]} !important;
        color: {t["text"]} !important;
    }}
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"][aria-current="page"],
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"].current {{
        background: {t["bg_subtle"]} !important;
        color: {t["primary"]} !important;
        font-weight: 600 !important;
        border-left: 3px solid {t["primary"]} !important;
    }}
    /* Label text */
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] p,
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] span {{
        font-size: 1rem !important;
        line-height: 1.3 !important;
    }}
    /* Icons — bigger emoji/glyph */
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] svg,
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] img {{
        width: 22px !important;
        height: 22px !important;
    }}
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] > span:first-child,
    section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"] {{
        font-size: 1.25rem !important;
    }}

    /* Dividers in sidebar */
    section[data-testid="stSidebar"] hr {{
        margin: 0.9rem 0 !important;
        border-color: {t["border"]} !important;
    }}

    /* Sidebar widget labels + spacing */
    section[data-testid="stSidebar"] .stSelectbox label,
    section[data-testid="stSidebar"] .stMultiSelect label,
    section[data-testid="stSidebar"] .stDateInput label {{
        font-size: 0.78rem !important;
        font-weight: 600 !important;
        color: {t["text_secondary"]} !important;
        margin: 0 0 0.25rem 0 !important;
        padding: 0 !important;
    }}
    section[data-testid="stSidebar"] .stSelectbox,
    section[data-testid="stSidebar"] .stMultiSelect,
    section[data-testid="stSidebar"] .stDateInput {{
        margin-bottom: 0.7rem !important;
    }}

    /* Alerts in sidebar stay tight */
    section[data-testid="stSidebar"] [data-testid="stAlert"] {{
        padding: 0.5rem 0.7rem !important;
        margin: 0.3rem 0 !important;
        min-height: unset !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stAlert"] p {{
        font-size: 0.8rem !important;
        line-height: 1.3 !important;
        margin: 0 !important;
    }}

    /* Sidebar buttons (theme toggle) */
    section[data-testid="stSidebar"] .stButton button {{
        padding: 0.4rem 0.75rem !important;
        font-size: 0.85rem !important;
        min-height: unset !important;
        line-height: 1.2 !important;
        background: transparent !important;
        border: 1px solid {t["border"]} !important;
        color: {t["text"]} !important;
        box-shadow: none !important;
    }}
    section[data-testid="stSidebar"] .stButton button:hover {{
        border-color: {t["primary"]} !important;
        color: {t["primary"]} !important;
    }}

    /* ── Main content — full bleed, starts from top (header hidden) ── */
    .main .block-container,
    [data-testid="stAppViewContainer"] .main .block-container {{
        padding-top: 2rem !important;
        padding-bottom: 2rem !important;
        padding-left: 2.5rem !important;
        padding-right: 2.5rem !important;
        max-width: 100% !important;
    }}
    [data-testid="stAppViewContainer"] {{
        margin: 0 !important;
        padding: 0 !important;
    }}
    .main {{
        margin: 0 !important;
        padding: 0 !important;
    }}

    /* ── Typography ───────────────────────────────────────────────── */
    h1, h2, h3, h4, h5, h6 {{
        color: {t["text"]} !important;
        font-family: 'Source Sans 3', sans-serif !important;
        letter-spacing: -0.01em !important;
    }}
    h1 {{ font-size: 2.4rem !important; line-height: 1.15 !important; font-weight: 700 !important; margin-bottom: 0.6rem !important; }}
    h2 {{ font-size: 1.8rem !important; line-height: 1.2 !important; font-weight: 700 !important; }}
    h3 {{ font-size: 1.35rem !important; line-height: 1.3 !important; font-weight: 700 !important; }}
    h4 {{ font-size: 1.1rem !important; line-height: 1.4 !important; font-weight: 600 !important; }}
    h6 {{ font-size: 0.72rem !important; font-weight: 700 !important; text-transform: uppercase; letter-spacing: 0.08em; color: {t["text_muted"]} !important; }}

    p, span, div, label {{ color: {t["text"]} !important; }}
    [data-testid="stCaptionContainer"] {{
        color: {t["text_secondary"]} !important;
        font-size: 0.95rem !important;
        line-height: 1.55 !important;
    }}

    /* ── Top navbar — flat docs-style, sticky above content ──────── */
    .pb-navbar {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 0.85rem 0 0.85rem 0;
        margin: -2rem -2.5rem 1.5rem -2.5rem;
        padding-left: 2.5rem;
        padding-right: 2.5rem;
        border-bottom: 1px solid {t["border"]};
        background: {t["bg"]};
    }}
    .pb-navbar-brand {{
        display: flex;
        align-items: center;
        gap: 0.55rem;
        font-weight: 700;
        font-size: 1rem;
        color: {t["text"]};
    }}
    .pb-navbar-logo {{
        font-size: 1.15rem;
        line-height: 1;
    }}
    .pb-navbar-title {{
        color: {t["text"]} !important;
        letter-spacing: -0.01em;
    }}
    .pb-navbar-breadcrumb {{
        display: flex;
        align-items: center;
        gap: 0.5rem;
        font-size: 0.88rem;
    }}
    .pb-navbar-crumb {{
        color: {t["text_secondary"]} !important;
    }}
    .pb-navbar-sep {{
        color: {t["text_muted"]} !important;
        font-size: 0.95rem;
    }}
    .pb-navbar-current {{
        color: {t["text"]} !important;
        font-weight: 600;
    }}

    /* ── Hero header — flat, no border, no gradient ──────────────── */
    .pb-hero {{
        padding: 0.25rem 0 1.25rem 0;
        margin-bottom: 1.25rem;
    }}
    .pb-hero h1 {{
        margin: 0 !important;
        color: {t["text"]} !important;
        font-weight: 700 !important;
    }}
    .pb-hero p {{
        margin: 0.5rem 0 0 0 !important;
        color: {t["text_secondary"]} !important;
        font-size: 1.05rem !important;
        max-width: 760px;
        line-height: 1.55 !important;
    }}
    .pb-hero-icon {{ display: none; }}

    /* ── Metric cards — big prominent numbers ────────────────────── */
    .pb-metric {{
        background: {t["bg"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
        padding: 1.4rem 1.5rem;
        height: 100%;
    }}
    .pb-metric-label {{
        font-size: 0.78rem;
        font-weight: 600;
        color: {t["text_secondary"]};
        margin-bottom: 0.6rem;
        line-height: 1.3;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }}
    .pb-metric-value {{
        font-size: 2.75rem;
        font-weight: 800;
        color: {t["primary"]};
        line-height: 1.05;
        font-feature-settings: "tnum";
        letter-spacing: -0.02em;
    }}
    .pb-metric-delta {{
        margin-top: 0.7rem;
        font-size: 0.85rem;
        font-weight: 600;
        display: inline-block;
    }}
    .pb-metric-delta.up    {{ color: {t["success"]}; }}
    .pb-metric-delta.down  {{ color: {t["danger"]}; }}
    .pb-metric-delta.flat  {{ color: {t["text_secondary"]}; }}

    /* Also upgrade native st.metric so any pages using it get the same feel */
    [data-testid="metric-container"] [data-testid="stMetricValue"] {{
        color: {t["primary"]} !important;
        font-weight: 800 !important;
        font-size: 2.75rem !important;
        letter-spacing: -0.02em !important;
    }}

    /* ── Nav tiles — clean bordered cards ────────────────────────── */
    .pb-tile {{
        background: {t["bg"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 1.25rem 1.4rem;
        height: 100%;
        transition: border-color 0.15s ease;
    }}
    .pb-tile:hover {{
        border-color: {t["primary"]};
    }}
    .pb-tile-icon {{
        font-size: 1.4rem;
        margin-bottom: 0.6rem;
    }}
    .pb-tile-title {{
        font-size: 1rem;
        font-weight: 700;
        color: {t["text"]};
        margin-bottom: 0.3rem;
    }}
    .pb-tile-desc {{
        font-size: 0.88rem;
        color: {t["text_secondary"]};
        line-height: 1.5;
    }}
    .pb-tile-pill {{
        display: inline-block;
        margin-top: 0.75rem;
        padding: 2px 8px;
        font-size: 0.68rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        border-radius: 4px;
    }}
    .pb-tile-pill.live   {{ background: {t["success_soft"]}; color: {t["success"]}; }}
    .pb-tile-pill.coming {{ background: {t["warning_soft"]}; color: {t["warning"]}; }}

    /* ── Status badges ───────────────────────────────────────────── */
    .pb-badge {{
        display: inline-block;
        padding: 2px 8px;
        font-size: 0.75rem;
        font-weight: 600;
        border-radius: 4px;
        line-height: 1.4;
        margin-right: 6px;
    }}
    .pb-badge.success {{ background: {t["success_soft"]}; color: {t["success"]}; }}
    .pb-badge.warning {{ background: {t["warning_soft"]}; color: {t["warning"]}; }}
    .pb-badge.danger  {{ background: {t["danger_soft"]};  color: {t["danger"]}; }}
    .pb-badge.info    {{ background: {t["info_soft"]};    color: {t["info"]}; }}
    .pb-badge.neutral {{ background: {t["bg_subtle"]};    color: {t["text_secondary"]}; }}

    /* ── Buttons — docs style: flat, red accent for primary ──────── */
    .stButton > button {{
        background: {t["bg"]} !important;
        color: {t["text"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 6px !important;
        padding: 0.5rem 0.9rem !important;
        font-weight: 500 !important;
        font-family: 'Source Sans 3', sans-serif !important;
        box-shadow: none !important;
    }}
    .stButton > button:hover {{
        border-color: {t["primary"]} !important;
        color: {t["primary"]} !important;
    }}
    .stButton > button[kind="primary"] {{
        background: {t["primary"]} !important;
        color: white !important;
        border-color: {t["primary"]} !important;
    }}
    .stButton > button[kind="primary"]:hover {{
        background: {t["primary_hover"]} !important;
        border-color: {t["primary_hover"]} !important;
        color: white !important;
    }}

    /* ── Inputs ──────────────────────────────────────────────────── */
    .stTextInput > div > div > input,
    .stTextArea textarea,
    .stNumberInput input,
    .stDateInput input {{
        background: {t["bg"]} !important;
        color: {t["text"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 6px !important;
        font-family: 'Source Sans 3', sans-serif !important;
        padding: 0.5rem 0.8rem !important;
    }}
    .stTextInput > div > div > input:focus,
    .stTextArea textarea:focus {{
        border-color: {t["primary"]} !important;
        box-shadow: 0 0 0 3px {t["primary_soft"]} !important;
    }}

    /* Selectbox + multiselect shell */
    .stSelectbox > div > div,
    .stMultiSelect > div > div {{
        background: {t["bg"]} !important;
        border-radius: 6px !important;
        color: {t["text"]} !important;
    }}
    .stSelectbox > div > div input,
    .stMultiSelect > div > div input {{
        color: {t["text"]} !important;
    }}
    .stMultiSelect [data-baseweb="tag"] {{
        background: {t["primary_soft"]} !important;
        color: {t["primary"]} !important;
        border: 1px solid {t["primary"]} !important;
        font-weight: 600 !important;
        border-radius: 4px !important;
        max-width: none !important;
        height: auto !important;
    }}
    .stMultiSelect [data-baseweb="tag"] > span,
    .stMultiSelect [data-baseweb="tag"] > div,
    .stMultiSelect [data-baseweb="tag"] span > span {{
        max-width: none !important;
        overflow: visible !important;
        text-overflow: clip !important;
        white-space: normal !important;
        color: {t["primary"]} !important;
    }}

    /* ── Dropdown popover (rendered in a portal at body level) ──── */
    [data-baseweb="popover"],
    [data-baseweb="popover"] > div,
    [data-baseweb="menu"],
    [data-baseweb="select-dropdown"] {{
        background: {t["bg_elevated"]} !important;
        color: {t["text"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 6px !important;
        box-shadow: {t["shadow_lg"]} !important;
    }}
    [data-baseweb="popover"] ul,
    [data-baseweb="menu"] ul {{ background: {t["bg_elevated"]} !important; }}
    [data-baseweb="popover"] li,
    [data-baseweb="menu"] li,
    [role="option"],
    [role="listbox"] li {{
        background: {t["bg_elevated"]} !important;
        color: {t["text"]} !important;
        font-family: 'Source Sans 3', sans-serif !important;
    }}
    [role="option"]:hover,
    [data-baseweb="menu"] li:hover {{
        background: {t["bg_subtle"]} !important;
        color: {t["text"]} !important;
    }}
    [role="option"][aria-selected="true"] {{
        background: {t["primary_soft"]} !important;
        color: {t["primary"]} !important;
        font-weight: 600 !important;
    }}
    [data-baseweb="popover"] div,
    [data-baseweb="popover"] span,
    [data-baseweb="menu"] div,
    [data-baseweb="menu"] span {{ color: {t["text"]} !important; }}

    /* ── Tooltips + calendar ─────────────────────────────────────── */
    [data-baseweb="tooltip"] {{
        background: {t["bg_elevated"]} !important;
        color: {t["text"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 6px !important;
        font-family: 'Source Sans 3', sans-serif !important;
        box-shadow: {t["shadow_md"]} !important;
    }}
    [data-baseweb="calendar"] {{
        background: {t["bg_elevated"]} !important;
        color: {t["text"]} !important;
    }}
    [data-baseweb="calendar"] button {{
        color: {t["text"]} !important;
        background: transparent !important;
    }}

    /* ── Tables ──────────────────────────────────────────────────── */
    [data-testid="stDataFrame"] {{
        border-radius: 8px !important;
        overflow: hidden !important;
        border: 1px solid {t["border"]} !important;
    }}

    /* ── Native st.metric ────────────────────────────────────────── */
    [data-testid="metric-container"] {{
        background: {t["bg"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 8px !important;
        padding: 1.1rem 1.25rem !important;
        box-shadow: none !important;
    }}
    [data-testid="metric-container"] [data-testid="stMetricLabel"] {{
        color: {t["text_secondary"]} !important;
        font-weight: 600 !important;
        font-size: 0.78rem !important;
        text-transform: uppercase !important;
        letter-spacing: 0.04em !important;
    }}
    [data-testid="metric-container"] [data-testid="stMetricValue"] {{
        color: {t["text"]} !important;
        font-weight: 700 !important;
        font-size: 1.85rem !important;
    }}

    /* ── Alerts ──────────────────────────────────────────────────── */
    [data-testid="stAlert"] {{
        border-radius: 6px !important;
        border: 1px solid {t["border"]} !important;
        padding: 0.8rem 1rem !important;
    }}

    /* ── Expanders ───────────────────────────────────────────────── */
    [data-testid="stExpander"] {{
        background: {t["bg"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 8px !important;
        box-shadow: none !important;
    }}
    [data-testid="stExpander"] summary {{
        font-weight: 600 !important;
        color: {t["text"]} !important;
        padding: 0.7rem 1rem !important;
    }}

    /* ── Containers (st.container with border=True) ──────────────── */
    [data-testid="stVerticalBlockBorderWrapper"] {{
        background: {t["bg"]} !important;
        border: 1px solid {t["border"]} !important;
        border-radius: 8px !important;
        padding: 1.25rem 1.4rem !important;
        box-shadow: none !important;
    }}

    /* ── Code blocks ─────────────────────────────────────────────── */
    code, pre, [data-testid="stCodeBlock"] {{
        background: {t["bg_alt"]} !important;
        color: {t["text"]} !important;
        border-radius: 6px !important;
        font-family: 'JetBrains Mono', 'Menlo', monospace !important;
    }}

    /* ── Tabs ────────────────────────────────────────────────────── */
    [data-testid="stTabs"] [data-baseweb="tab-list"] {{
        gap: 0;
        background: transparent !important;
        border-bottom: 1px solid {t["border"]} !important;
    }}
    [data-testid="stTabs"] [role="tab"] {{
        font-weight: 600 !important;
        color: {t["text_secondary"]} !important;
        background: transparent !important;
        border-radius: 0 !important;
        padding: 0.7rem 1.1rem !important;
        border: none !important;
        border-bottom: 2px solid transparent !important;
    }}
    [data-testid="stTabs"] [role="tab"]:hover {{
        color: {t["text"]} !important;
    }}
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] {{
        color: {t["primary"]} !important;
        background: transparent !important;
        border-bottom: 2px solid {t["primary"]} !important;
    }}

    /* ── Toasts ──────────────────────────────────────────────────── */
    [data-testid="stToast"] {{
        border-radius: 8px !important;
        border: 1px solid {t["border"]} !important;
        box-shadow: {t["shadow_lg"]} !important;
    }}

    /* ── Dividers in main content ────────────────────────────────── */
    [data-testid="stMarkdownContainer"] hr {{
        border-color: {t["border"]} !important;
        margin: 2rem 0 !important;
    }}
    """
