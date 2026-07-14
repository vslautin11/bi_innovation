import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from analytics.metrics import calculate_all_metrics
from utils.ui import load_css, page_header, kpi_row, sidebar_logo, plotly_layout

st.set_page_config(page_title="Обзор регионов", layout="wide")
load_css()


GEOJSON_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "assets", "russia_regions.geojson"
)


@st.cache_data(ttl=3600)
def load_data() -> pd.DataFrame:
    return calculate_all_metrics()


@st.cache_data(ttl=3600)
def load_geojson() -> dict:
    with open(GEOJSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def build_map_df(df: pd.DataFrame, year: int) -> pd.DataFrame:
    """Агрегируем показатели по региону для выбранного года."""
    agg_dict = dict(
        kio=("kio", "mean"),
        ipo=("ipo", "mean"),
        pe=("pe", "mean"),
        mi=("mi", "mean"),
        rppo=("rppo", "mean"),
        support_category=("support_category", lambda x: x.value_counts().index[0]),
    )
    # Если в данных есть объём инновационной продукции — агрегируем суммой
    if "innov_prod" in df.columns:
        agg_dict["innov_prod"] = ("innov_prod", "sum")

    return (
        df[df["year"] == year]
        .groupby("region_name", as_index=False)
        .agg(**agg_dict)
        .round(3)
    )


def build_choropleth(map_df: pd.DataFrame, geojson: dict, selected_region: str | None) -> go.Figure:

    marker_line_colors = []
    marker_line_widths = []
    for region in map_df["region_name"]:
        if region == selected_region:
            marker_line_colors.append("#ffffff")
            marker_line_widths.append(2.5)
        else:
            marker_line_colors.append("#c8d8e8")
            marker_line_widths.append(0.4)

    hover_texts = []
    for _, row in map_df.iterrows():
        category_icons = {
            "Требует приоритетной поддержки": "▼ Приоритетная поддержка",
            "Требует внимания":               "◆ Требует внимания",
            "Эффективна":                     "▲ Эффективна",
        }
        icon = category_icons.get(row["support_category"], row["support_category"])
        text = (
            f"<b>{row['region_name']}</b><br>"
            f"──────────────────<br>"
            f"КИО:  <b>{row['kio']:.2f}</b><br>"
            f"ИПО:  <b>{row['ipo']:.1f}%</b><br>"
            f"ПЭ:   <b>{row['pe']:.3f}</b><br>"
            f"МИ:   <b>{row['mi']:.2f}</b><br>"
            f"РППО: <b>{row['rppo']:.3f}</b><br>"
            f"──────────────────<br>"
            f"{icon}"
        )
        hover_texts.append(text)

    fig = go.Figure(go.Choropleth(
        geojson=geojson,
        locations=map_df["region_name"],
        featureidkey="properties.name",
        z=map_df["innov_prod"],
        colorscale=[
            [0.0,  "#dbeafe"],
            [0.25, "#93c5fd"],
            [0.5,  "#60a5fa"],
            [0.75, "#2563eb"],
            [1.0,  "#1e3a5f"],
        ],
        zmin=map_df["innov_prod"].min(),
        zmax=map_df["innov_prod"].max(),
        text=hover_texts,
        hovertemplate="%{text}<extra></extra>",
        marker_line_color=marker_line_colors,
        marker_line_width=marker_line_widths,
        colorbar=dict(
            title=dict(text="ОИП", font=dict(size=11, family="Inter")),
            thickness=12,
            len=0.5,
            x=1.0,
            tickfont=dict(size=10, family="Inter"),
            outlinewidth=0,
        ),
    ))

    fig.update_geos(
        visible=False,
        showcountries=False,
        showcoastlines=False,
        showland=True,
        landcolor="#eef2f7",
        showocean=True,
        oceancolor="#dde8f5",
        showlakes=False,
        projection_type="mercator",
        lonaxis_range=[19, 192],
        lataxis_range=[41, 78],
    )   

    layout = plotly_layout(height=600)
    layout["margin"] = dict(l=0, r=0, t=0, b=0)
    layout["geo"] = dict(
        bgcolor="rgba(0,0,0,0)",
        lonaxis=dict(range=[19, 192]),
        lataxis=dict(range=[41, 78]),
    )
    layout["paper_bgcolor"] = "rgba(0,0,0,0)"
    layout["plot_bgcolor"]  = "rgba(0,0,0,0)"
    layout["dragmode"]      = "pan"
    layout["uirevision"]    = "russia_map"

    fig.update_layout(**layout)
    return fig


def get_region_metrics(df: pd.DataFrame, year: int, region: str) -> dict:
    """Возвращает средние показатели региона за год."""
    subset = df[(df["region_name"] == region) & (df["year"] == year)]
    if subset.empty:
        return {}
    avg = subset.mean(numeric_only=True)
    return {
        "kio": avg.get("kio", 0),
        "ipo": avg.get("ipo", 0),
        "pe":  avg.get("pe", 0),
        "mi":  avg.get("mi", 0),
        "rppo": avg.get("rppo", 0),
        "support_category": subset["support_category"].value_counts().index[0],
    }


# ─── Layout ──────────────────────────────────────────────────────────────────

page_header(
    "Обзор инновационной активности регионов",
    "Выберите регион на карте для детализации показателей",
    badge_text="2018 — 2024",
)

with st.spinner("Загружаем данные..."):
    df   = load_data()
    geo  = load_geojson()

# ── Боковая панель ────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(
        '<div style="font-size:0.7rem;font-weight:600;color:#94a3b8;'
        'text-transform:uppercase;letter-spacing:0.07em;margin-bottom:0.4rem">'
        'Год</div>',
        unsafe_allow_html=True,
    )
    years = sorted(df["year"].unique(), reverse=True)
    selected_year = st.selectbox("Год", years, label_visibility="collapsed")

# ── Состояние выбранного региона ──────────────────────────────────────────────
if "selected_region" not in st.session_state:
    st.session_state.selected_region = "Москва"

# ── KPI-карточки ──────────────────────────────────────────────────────────────
metrics = get_region_metrics(df, selected_year, st.session_state.selected_region)

st.markdown(
    f'<div style="font-size:0.72rem;font-weight:600;color:#64748b;'
    f'text-transform:uppercase;letter-spacing:0.06em;margin-bottom:0.5rem">'
    f'Показатели — {st.session_state.selected_region}</div>',
    unsafe_allow_html=True,
)

category = metrics.get("support_category", "")
category_colors = {
    "Требует приоритетной поддержки": "red",
    "Требует внимания": "amber",
    "Эффективна": "green",
}
cat_color = category_colors.get(str(category), "blue")

kpi_row([
    {
        "label": "КИО — инновационная отдача",
        "value": f"{metrics.get('kio', 0):.2f}",
        "hint": "руб. продукции / руб. вложений",
        "color": "blue",
    },
    {
        "label": "ИПО — индекс проседания",
        "value": f"{metrics.get('ipo', 0):.1f}%",
        "hint": "< 70% — требует поддержки",
        "color": "amber",
    },
    {
        "label": "ПЭ — патентная эффективность",
        "value": f"{metrics.get('pe', 0):.3f}",
        "hint": "патентов / млн руб. R&D",
        "color": "green",
    },
    {
        "label": "МИ — мультипликатор инноваций",
        "value": f"{metrics.get('mi', 0):.2f}",
        "hint": "прирост ВРП / затраты на инновации",
        "color": "violet",
    },
    {
        "label": "Категория поддержки",
        "value": str(category) if category else "—",
        "hint": "на основе ИПО",
        "color": cat_color,
    },
])

st.markdown("<div style='margin-top:0.75rem'></div>", unsafe_allow_html=True)

# ── Карта ─────────────────────────────────────────────────────────────────────
map_df = build_map_df(df, selected_year)
fig    = build_choropleth(map_df, geo, st.session_state.selected_region)

event = st.plotly_chart(
    fig,
    use_container_width=True,
    on_select="rerun",
    selection_mode="points",
    key="russia_map",
)

# Обрабатываем клик по региону
if event and event.selection and event.selection.get("points"):
    point     = event.selection["points"][0]
    clicked   = point.get("location")
    if clicked and clicked != st.session_state.selected_region:
        st.session_state.selected_region = clicked
        st.rerun()

# Подпись под картой
st.markdown(
    '<div style="font-size:0.68rem;color:#94a3b8;text-align:center;margin-top:-0.5rem">'
    'Нажмите на регион для просмотра показателей. '
    'Цвет отражает КИО — коэффициент инновационной отдачи.'
    '</div>',
    unsafe_allow_html=True,
)