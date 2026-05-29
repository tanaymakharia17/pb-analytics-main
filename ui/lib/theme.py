"""
Theme tokens for PagarBook Analytics — docs.streamlit.io inspired palette.

Single light theme only. Clean neutral background, near-black text, subtle
grays, Streamlit's red as the single accent.
"""

THEME = {
    "name": "light",

    # Backgrounds — neutral, flat, no warm tint
    "bg":             "#FFFFFF",  # main canvas
    "bg_elevated":    "#FFFFFF",  # cards match body (flat)
    "bg_alt":         "#F9FAFB",  # subtle surfaces (code blocks, filter strips)
    "bg_subtle":      "#F0F2F6",  # hover states, sidebar tint

    # Text
    "text":           "#1A1A1A",
    "text_secondary": "#555A63",
    "text_muted":     "#8791A0",

    # Borders
    "border":         "#E5E7EB",
    "border_strong":  "#D1D5DB",

    # Brand — Streamlit red, used sparingly as accent
    "primary":        "#FF4B4B",
    "primary_hover":  "#E33F3F",
    "primary_soft":   "#FFE5E5",

    # Semantic
    "success":        "#09AB3B",
    "success_soft":   "#E3F9EA",
    "warning":        "#F5A623",
    "warning_soft":   "#FFF4E0",
    "info":           "#0068C9",
    "info_soft":      "#E1EFFD",
    "danger":         "#D32F2F",
    "danger_soft":    "#FCE4E4",

    # Chart palette
    "chart_palette": [
        "#FF4B4B",  # Streamlit red
        "#0068C9",  # blue
        "#09AB3B",  # green
        "#F5A623",  # orange
        "#7E56C2",  # purple
    ],

    # Shadows — minimal; docs look uses borders, not shadows
    "shadow_sm":  "0 1px 2px rgba(0, 0, 0, 0.04)",
    "shadow_md":  "0 1px 3px rgba(0, 0, 0, 0.06)",
    "shadow_lg":  "0 2px 6px rgba(0, 0, 0, 0.08)",

    # Plotly
    "plotly_template":  "plotly_white",
    "plot_bg":          "rgba(255, 255, 255, 0)",
    "paper_bg":         "rgba(255, 255, 255, 0)",
    "grid_color":       "rgba(0, 0, 0, 0.06)",
    "axis_color":       "#8791A0",
}


def get_theme() -> dict:
    """Return the single light theme. Kept as a function so existing
    `from lib.theme import get_theme` call sites don't need to change."""
    return THEME
