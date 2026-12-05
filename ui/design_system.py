"""Shared visual styling and layout helpers for MarketFlow pages."""

from __future__ import annotations

from html import escape

import plotly.graph_objects as go
import streamlit as st

NAVY = "#202B3A"
BACKGROUND = "#F3F4F8"
WHITE = "#FFFFFF"
STEEL_BLUE = "#647D9B"
PALE_BLUE = "#DCE5EF"
CHARCOAL = "#252B36"
MUTED_GREY = "#78808D"
BORDER = "#E5E7ED"
SAGE = "#8EAA91"
TEAL = "#6FA6A0"
AMBER = "#D5A45B"
TERRACOTTA = "#C98275"
LIGHT_NEUTRAL = "#E8EBEF"
CHART_BLUE = "#3978E8"
CHART_GREEN = "#36C98A"
CHART_TEAL = "#20A6A6"
CHART_AMBER = "#E6A23C"
CHART_CORAL = "#E47768"
CHART_COLORS = (CHART_BLUE, CHART_GREEN, CHART_TEAL, CHART_AMBER, CHART_CORAL)


def apply_design_system() -> None:
    """Install the shared responsive color, spacing, and component styles."""
    st.markdown(
        """
<style>
:root {
  --mf-navy: #202B3A;
  --mf-background: #F3F4F8;
  --mf-white: #FFFFFF;
  --mf-blue: #647D9B;
  --mf-pale-blue: #DCE5EF;
  --mf-text: #252B36;
  --mf-muted: #78808D;
  --mf-border: #E5E7ED;
  --mf-success: #37836B;
  --mf-warning: #B7791F;
  --mf-danger: #B94A48;
  --mf-sage: #8EAA91;
  --mf-teal: #6FA6A0;
  --mf-amber: #D5A45B;
  --mf-terracotta: #C98275;
}

.stApp, [data-testid="stAppViewContainer"] { background: var(--mf-background); color: var(--mf-text); }
[data-testid="stHeader"] { background: rgba(243, 244, 248, .96); }
.block-container {
  max-width: 1500px;
  padding: 1.65rem clamp(1rem, 3vw, 2.75rem) 3rem;
}
h1, h2, h3, h4, p, label, [data-testid="stMarkdownContainer"] { color: var(--mf-text); }
h1 { font-size: clamp(1.8rem, 2.3vw, 2.35rem) !important; font-weight: 680 !important; letter-spacing: -.035em; }
h2 { font-size: 1.22rem !important; font-weight: 650 !important; letter-spacing: -.015em; margin-top: 1.6rem !important; }
h3 { font-size: 1.02rem !important; font-weight: 620 !important; }
[data-testid="stCaptionContainer"], .mf-subtitle, .mf-eyebrow { color: var(--mf-muted) !important; }
.mf-page-header { margin: .25rem 0 1.65rem; }
.mf-page-header h1 { margin: 0 0 .35rem; }
.mf-page-header p { color: var(--mf-muted); margin: 0; font-size: .98rem; }
.mf-page-header .mf-eyebrow { color: var(--mf-blue); font-size: .7rem; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; margin-bottom: .42rem; }

section[data-testid="stSidebar"] { background: var(--mf-navy); border-right: 1px solid var(--mf-navy); }
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] [data-testid="stWidgetLabel"],
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { color: var(--mf-pale-blue) !important; }
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] a { color: var(--mf-pale-blue) !important; }
.mf-brand { display:flex; align-items:center; gap:.72rem; padding:.45rem .25rem 1.25rem; border-bottom:1px solid var(--mf-muted); margin-bottom:1.15rem; }
.mf-brand-mark { display:grid; place-items:center; width:2.45rem; height:2.45rem; border-radius:.62rem; background:var(--mf-blue); color:var(--mf-white); font-size:.9rem; font-weight:750; letter-spacing:-.04em; }
.mf-brand-name { color:#fff; font-size:1.13rem; font-weight:700; line-height:1.2; }
.mf-brand-caption { color:var(--mf-pale-blue); font-size:.62rem; font-weight:650; letter-spacing:.13em; margin-top:.2rem; }
section[data-testid="stSidebar"] [data-testid="stSidebarNav"] { padding:.2rem .35rem; }
section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a {
  border-radius:.45rem; color:var(--mf-pale-blue) !important; transition:background-color .12s ease;
}
section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a:hover { background:var(--mf-blue); }
section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a[aria-current="page"] {
  background:var(--mf-blue); box-shadow:inset 3px 0 0 var(--mf-pale-blue); color:#fff !important;
}

[data-testid="stMetric"] { background:var(--mf-white); border:1px solid var(--mf-border); border-radius:.55rem; padding:.9rem 1rem; box-shadow:none; min-height:6rem; }
[data-testid="stMetricLabel"] { color:var(--mf-muted) !important; font-size:.82rem !important; }
[data-testid="stMetricValue"] { color:var(--mf-text) !important; font-size:clamp(1.35rem, 2vw, 1.85rem) !important; font-weight:680 !important; }
[data-testid="stMetricDelta"] { font-size:.78rem; }
[data-testid="stTabs"] [data-baseweb="tab-list"] { gap:.55rem; border-bottom:1px solid var(--mf-border); }
[data-testid="stTabs"] button[role="tab"] { color:var(--mf-muted); font-weight:580; padding:.65rem .85rem; }
[data-testid="stTabs"] button[role="tab"][aria-selected="true"] { color:var(--mf-blue); border-bottom-color:var(--mf-blue); }
[data-testid="stForm"] { background:var(--mf-white); border:1px solid var(--mf-border); border-radius:.7rem; padding:1.15rem; }
div[data-baseweb="input"] > div, div[data-baseweb="select"] > div, textarea { border-color:var(--mf-border) !important; border-radius:.45rem !important; }
div[data-baseweb="input"] > div:focus-within, div[data-baseweb="select"] > div:focus-within, textarea:focus { border-color:var(--mf-blue) !important; box-shadow:0 0 0 1px var(--mf-blue) !important; }
button[kind="primary"] { background:var(--mf-blue) !important; border-color:var(--mf-blue) !important; color:#fff !important; border-radius:.45rem !important; font-weight:620 !important; }
button[kind="primary"]:hover { background:var(--mf-navy) !important; border-color:var(--mf-navy) !important; }
button[kind="secondary"] { border-color:var(--mf-border) !important; color:var(--mf-text) !important; border-radius:.45rem !important; }
button[kind="secondary"]:hover { border-color:var(--mf-blue) !important; color:var(--mf-blue) !important; }
[data-testid="stDataFrame"] { border:1px solid var(--mf-border); border-radius:.55rem; overflow:hidden; background:var(--mf-white); }
[data-testid="stPlotlyChart"] { border:1px solid var(--mf-border); border-radius:.65rem; overflow:hidden; background:var(--mf-white); }
.mf-section-note { color:var(--mf-muted); font-size:.86rem; margin-top:-.45rem; margin-bottom:.7rem; }
[data-testid="stAlert"] { border-radius:.55rem; }
hr { border-color:var(--mf-border) !important; }
.stMarkdown code { color:var(--mf-navy); background:var(--mf-pale-blue); }

@media (max-width: 900px) {
  .block-container { padding-left:1.15rem; padding-right:1.15rem; }
  [data-testid="stMetric"] { padding:.8rem; }
}
@media (max-width: 640px) {
  .block-container { padding:1rem .8rem 2rem; }
  .mf-page-header { margin-bottom:1.1rem; }
  [data-testid="stMetricValue"] { font-size:1.25rem !important; }
}
</style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, description: str, eyebrow: str = "MarketFlow") -> None:
    """Render the common page title block with safe text escaping."""
    st.markdown(
        f'<header class="mf-page-header"><div class="mf-eyebrow">{escape(eyebrow)}</div>'
        f'<h1>{escape(title)}</h1><p>{escape(description)}</p></header>',
        unsafe_allow_html=True,
    )


def style_figure(figure: go.Figure, height: int | None = None) -> go.Figure:
    """Apply the shared white chart surface, typography, and bright chart palette."""
    figure.update_layout(
        template="plotly_white",
        colorway=list(CHART_COLORS),
        paper_bgcolor=WHITE,
        plot_bgcolor=WHITE,
        font={"family": "Arial, sans-serif", "color": CHARCOAL, "size": 12},
        title={"font": {"size": 16, "color": CHARCOAL}, "x": 0.02, "xanchor": "left"},
        margin={"l": 20, "r": 20, "t": 48, "b": 28},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        hoverlabel={"bgcolor": WHITE, "font": {"color": CHARCOAL}},
    )
    figure.update_xaxes(showgrid=False, zeroline=False, automargin=True, linecolor=BORDER, tickfont={"size": 11})
    figure.update_yaxes(showgrid=True, gridcolor="#EDF0F4", zeroline=False, automargin=True, linecolor=BORDER)
    if height is not None:
        figure.update_layout(height=height)
    return figure


def style_revenue_line(figure: go.Figure, height: int = 380) -> go.Figure:
    """Style observed revenue points with smooth series lines and light fills."""
    for trace in figure.data:
        is_previous = trace.name == "Previous period"
        color = CHART_GREEN if is_previous else CHART_BLUE
        fill = "rgba(54, 201, 138, 0.08)" if is_previous else "rgba(57, 120, 232, 0.12)"
        trace.update(
            line={"color": color, "width": 3, "shape": "spline", "smoothing": 0.8},
            marker={"color": color, "size": 6, "line": {"color": WHITE, "width": 1}},
            fill="tozeroy",
            fillcolor=fill,
            connectgaps=False,
        )
    figure.update_layout(hovermode="x unified")
    figure.update_yaxes(rangemode="tozero")
    return style_figure(figure, height)

