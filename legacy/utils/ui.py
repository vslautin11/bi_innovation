import streamlit as st
import os


def load_css() -> None:
    css_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "style.css",
    )
    with open(css_path, "r", encoding="utf-8") as f:
        css = f.read()
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "", badge_text: str = "") -> None:
    badge_html = (
        f'<span class="page-header-badge">{badge_text}</span>'
        if badge_text else ""
    )
    subtitle_html = (
        f'<div class="page-header-subtitle">{subtitle}</div>'
        if subtitle else ""
    )
    st.markdown(
        f"""<div class="page-header">
            <div class="page-header-left">
                <div class="page-header-title">{title}</div>
                {subtitle_html}
            </div>
            {badge_html}
        </div>""",
        unsafe_allow_html=True,
    )


def kpi_row(cards: list[dict]) -> None:
    cols = st.columns(len(cards))
    for col, card in zip(cols, cards):
        with col:
            delta_html = ""
            if card.get("delta"):
                delta = card["delta"]
                cls = "kpi-delta-pos" if str(delta).startswith("+") else "kpi-delta-neg"
                delta_html = f'<div class="{cls}">{delta}</div>'

            hint_html = ""
            if card.get("hint"):
                hint_html = '<div class="kpi-hint">' + card["hint"] + '</div>'

            color = card.get("color", "blue")
            html = (
                '<div class="kpi-card ' + color + '">'
                '<div class="kpi-label">' + card["label"] + '</div>'
                '<div class="kpi-value">' + card["value"] + '</div>'
                + delta_html
                + hint_html +
                '</div>'
            )
            st.markdown(html, unsafe_allow_html=True)

            
def card_title(text: str) -> None:
    """Заголовок внутри секции."""
    st.markdown(f'<div class="card-title">{text}</div>', unsafe_allow_html=True)


def category_badge(category: str) -> str:
    mapping = {
        "Требует приоритетной поддержки": ("red",   "Приоритетная поддержка"),
        "Требует внимания":               ("amber",  "Требует внимания"),
        "Эффективна":                     ("green",  "Эффективна"),
    }
    color, label = mapping.get(category, ("blue", category))
    return f'<span class="badge badge-{color}">{label}</span>'


def sidebar_logo() -> None:
    st.sidebar.markdown(
        """
        <div class="sidebar-logo">
            <div class="sidebar-logo-title">BI Инновации РФ</div>
            <div class="sidebar-logo-sub">Аналитическая система регионов</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def plotly_layout(title: str = "", height: int = 380) -> dict:
    return dict(
        title=dict(
            text=title,
            font=dict(family="Inter, sans-serif", size=13, color="#0f172a", weight=600),
            x=0,
            xanchor="left",
            y=0.98,
            yanchor="top",
            pad=dict(l=0, t=4),
        ),
        font=dict(family="Inter, sans-serif", size=11, color="#475569"),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=height,
        margin=dict(l=8, r=8, t=90, b=8),
        legend=dict(
            bgcolor="rgba(255,255,255,0)",
            bordercolor="rgba(0,0,0,0)",
            borderwidth=0,
            font=dict(size=10),
            orientation="h",
            yanchor="top",
            y=1.3,
            xanchor="left",
            x=0,
        ),
        xaxis=dict(
            gridcolor="#f1f5f9",
            linecolor="#e2e8f0",
            tickfont=dict(size=10),
            title_font=dict(size=10),
        ),
        yaxis=dict(
            gridcolor="#f1f5f9",
            linecolor="#e2e8f0",
            tickfont=dict(size=10),
            title_font=dict(size=10),
        ),
        coloraxis_colorbar=dict(
            tickfont=dict(size=9),
            title_font=dict(size=10),
            thickness=12,
            len=0.8,
        ),
    )