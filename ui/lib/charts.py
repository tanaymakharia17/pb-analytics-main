"""
Plotly chart styling helpers — theme-aware, warm Airbnb-inspired palette.

Every chart in the app should go through these helpers so the visual
language stays consistent across pages.
"""
import plotly.graph_objects as go

from lib.theme import get_theme


def style_figure(fig: go.Figure, title: str | None = None, height: int = 380) -> go.Figure:
    """Apply the active theme's styling to a Plotly figure.

    Sets paper/plot backgrounds to transparent so it sits on the page bg,
    tunes axis colors, gridlines, font, and margins.
    """
    t = get_theme()

    fig.update_layout(
        title=dict(
            text=title or "",
            x=0,
            xanchor="left",
            font=dict(family="DM Sans, sans-serif", size=18, color=t["text"]),
        ),
        font=dict(
            family="DM Sans, sans-serif",
            size=13,
            color=t["text_secondary"],
        ),
        plot_bgcolor=t["plot_bg"],
        paper_bgcolor=t["paper_bg"],
        margin=dict(l=20, r=20, t=50 if title else 30, b=20),
        height=height,
        hoverlabel=dict(
            bgcolor=t["bg_elevated"],
            bordercolor=t["border_strong"],
            font=dict(family="DM Sans, sans-serif", color=t["text"]),
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
            font=dict(color=t["text"], size=12),
            bgcolor="rgba(0,0,0,0)",
        ),
        xaxis=dict(
            showgrid=True,
            gridcolor=t["grid_color"],
            zerolinecolor=t["grid_color"],
            linecolor=t["grid_color"],
            tickfont=dict(color=t["axis_color"], size=11),
            title_font=dict(color=t["text_secondary"], size=12),
        ),
        yaxis=dict(
            showgrid=True,
            gridcolor=t["grid_color"],
            zerolinecolor=t["grid_color"],
            linecolor=t["grid_color"],
            tickfont=dict(color=t["axis_color"], size=11),
            title_font=dict(color=t["text_secondary"], size=12),
        ),
    )
    return fig


def chart_palette() -> list[str]:
    """Return the active theme's 5-color chart palette for multi-series."""
    return get_theme()["chart_palette"]


def primary_color() -> str:
    return get_theme()["primary"]


def success_color() -> str:
    return get_theme()["success"]
