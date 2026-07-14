import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from analytics.metrics import calculate_all_metrics
from utils.ui import load_css, page_header, sidebar_logo, plotly_layout

st.set_page_config(page_title="Анализ регионов и отраслей", layout="wide")
load_css()



@st.cache_data(ttl=3600)
def load_data() -> pd.DataFrame:
    return calculate_all_metrics()


METRIC_LABELS = {
    "kio":  "Коэффициент инновационной отдачи",
    "pe":   "Патентная эффективность",
    "mi":   "Мультипликатор инноваций",
    "rppo": "Рейтинг приоритетности поддержки отрасли",
}

COLORS = [
    "#2563eb", "#dc2626", "#16a34a", "#d97706",
    "#7c3aed", "#0891b2", "#be185d", "#065f46",
]


def line_chart(df_plot: pd.DataFrame, x: str, y: str, color: str, title: str, y_label: str) -> go.Figure:
    regions = df_plot[color].unique()
    fig = go.Figure()
    for i, region in enumerate(regions):
        subset = df_plot[df_plot[color] == region]
        fig.add_trace(go.Scatter(
            x=subset[x],
            y=subset[y],
            mode="lines+markers",
            name=region,
            line=dict(color=COLORS[i % len(COLORS)], width=2),
            marker=dict(size=5),
        ))
    layout = plotly_layout(title=title, height=340)
    layout["xaxis"]["title"] = "Год"
    layout["yaxis"]["title"] = y_label
    fig.update_layout(**layout)
    return fig


def bar_chart(df_plot: pd.DataFrame, x: str, y: str, color: str, title: str, x_label: str) -> go.Figure:
    color_map = {
        "Требует приоритетной поддержки": "#dc2626",
        "Требует внимания":               "#d97706",
        "Эффективна":                     "#16a34a",
    }
    fig = go.Figure()
    for category, clr in color_map.items():
        subset = df_plot[df_plot[color] == category]
        if subset.empty:
            continue
        fig.add_trace(go.Bar(
            x=subset[x],
            y=subset[y],
            name=category,
            orientation="h",
            marker_color=clr,
            marker_line_width=0,
        ))
    layout = plotly_layout(title=title, height=460)
    layout["legend"]["y"] = 1.15
    layout["barmode"] = "stack"
    layout["xaxis"]["title"] = x_label
    layout["yaxis"]["title"] = ""
    layout["yaxis"]["tickfont"] = dict(size=9)

    avg = df_plot[x].mean()
    fig.update_layout(**layout)
    fig.add_vline(
        x=avg,
        line_dash="dash",
        line_color="#94a3b8",
        line_width=1,
        annotation_text=f"Среднее: {avg:.2f}",
        annotation_font_size=10,
        annotation_font_color="#94a3b8",
    )
    return fig


def heatmap_chart(pivot: pd.DataFrame, title: str) -> go.Figure:
    fig = go.Figure(go.Heatmap(
        z=pivot.values,
        x=list(pivot.columns),
        y=list(pivot.index),
        colorscale=[
            [0.0, "#dbeafe"],
            [0.5, "#2563eb"],
            [1.0, "#1e3a5f"],
        ],
        hoverongaps=False,
        hovertemplate="Регион: <b>%{y}</b><br>Отрасль: <b>%{x}</b><br>КИО: <b>%{z:.2f}</b><extra></extra>",
        colorbar=dict(
            title=dict(text="КИО", font=dict(size=10, family="Inter")),
            thickness=10,
            outlinewidth=0,
            tickfont=dict(size=9),
        ),
    ))
    layout = plotly_layout(title=title, height=max(380, len(pivot) * 16))
    layout["xaxis"]["tickangle"] = 30
    layout["xaxis"]["tickfont"] = dict(size=9)
    layout["margin"] = dict(l=8, r=8, t=44, b=60)
    fig.update_layout(**layout)
    return fig


def scatter_chart(df_plot: pd.DataFrame, title: str) -> go.Figure:
    fig = go.Figure()
    districts = df_plot["federal_district"].unique()
    for i, fd in enumerate(districts):
        subset = df_plot[df_plot["federal_district"] == fd]
        fig.add_trace(go.Scatter(
            x=subset["kio"],
            y=subset["pe"],
            mode="markers",
            name=fd,
            marker=dict(
                size=subset["mi"].fillna(0.5).clip(lower=0.5) * 3,
                color=COLORS[i % len(COLORS)],
                opacity=0.75,
                line=dict(width=0.5, color="#ffffff"),
            ),
            text=subset["region_name"],
            hovertemplate=(
                "<b>%{text}</b><br>"
                "КИО: %{x:.2f}<br>"
                "Патентная эффективность: %{y:.3f}<extra></extra>"
            ),
        ))
    layout = plotly_layout(title=title, height=400)
    layout["legend"]["y"] = 1.15
    layout["xaxis"]["title"] = "Коэффициент инновационной отдачи"
    layout["yaxis"]["title"] = "Патентная эффективность"
    fig.update_layout(**layout)
    return fig


def fd_bar_chart(df_plot: pd.DataFrame, title: str) -> go.Figure:
    metrics = ["kio", "pe", "mi", "rppo"]
    labels  = ["Инновационная отдача", "Патентная эффективность", "Мультипликатор инноваций", "Приоритетность поддержки"]
    fig = go.Figure()
    for i, (m, lbl) in enumerate(zip(metrics, labels)):
        fig.add_trace(go.Bar(
            name=lbl,
            x=df_plot["federal_district"],
            y=df_plot[m],
            marker_color=COLORS[i],
            marker_line_width=0,
        ))
    layout = plotly_layout(title=title, height=380)
    layout["legend"]["y"] = 1.2
    layout["barmode"] = "group"
    layout["xaxis"]["tickangle"] = -15
    layout["xaxis"]["tickfont"]  = dict(size=10)
    layout["yaxis"]["title"] = "Значение показателя"
    fig.update_layout(**layout)
    return fig


# ─── Layout ──────────────────────────────────────────────────────────────────

page_header(
    "Анализ регионов и отраслей",
    "Динамика показателей, сравнение регионов и отраслей",
    badge_text="2018 — 2024",
)

with st.spinner("Загружаем данные..."):
    df = load_data()

# ── Боковая панель ────────────────────────────────────────────────────────────
with st.sidebar:
    years = sorted(df["year"].unique(), reverse=True)
    selected_year = st.selectbox("Год", years)

    districts = ["Все"] + sorted(df["federal_district"].unique())
    selected_fd = st.selectbox("Федеральный округ", districts)

    df_fd = df if selected_fd == "Все" else df[df["federal_district"] == selected_fd]
    regions_list = sorted(df_fd["region_name"].unique())

    selected_regions = st.multiselect(
        "Регионы для сравнения",
        options=regions_list,
        default=regions_list[:4],
    )

    okved_list = sorted(df["okved_name"].unique())
    selected_okved = st.selectbox("Отрасль", okved_list)

    selected_metric = st.selectbox(
        "Показатель для динамики",
        options=list(METRIC_LABELS.keys()),
        format_func=lambda x: METRIC_LABELS[x],
    )

# ── Вкладки ───────────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs([
    "Динамика по регионам",
    "Анализ по отраслям",
    "Тепловые карты",
    "Федеральные округа",
])

# ── Вкладка 1: Динамика ───────────────────────────────────────────────────────
with tab1:
    if not selected_regions:
        st.info("Выберите хотя бы один регион в боковой панели")
    else:
        df_dyn = (
            df[df["region_name"].isin(selected_regions)]
            .groupby(["region_name", "year"], as_index=False)[selected_metric]
            .mean()
        )
        fig = line_chart(
            df_dyn, "year", selected_metric, "region_name",
            title=f"{METRIC_LABELS[selected_metric]} по регионам",
            y_label=METRIC_LABELS[selected_metric],
        )
        st.plotly_chart(fig, use_container_width=True)

        st.markdown(
            '<div class="card-title" style="margin-top:0.5rem">'
            f'Детальный анализ отрасли «{selected_okved}»'
            '</div>',
            unsafe_allow_html=True,
        )
        df_okved = df[
            (df["okved_name"] == selected_okved) &
            (df["region_name"].isin(selected_regions))
        ]
        if df_okved.empty:
            st.warning("Нет данных для выбранных фильтров")
        else:
            fig2 = line_chart(
                df_okved, "year", "kio", "region_name",
                title=f"Коэффициент инновационной отдачи — «{selected_okved}»",
                y_label="Коэффициент инновационной отдачи",
            )
            st.plotly_chart(fig2, use_container_width=True)

# ── Вкладка 2: Отрасли ────────────────────────────────────────────────────────
with tab2:
    df_f = df[df["year"] == selected_year].copy()
    if selected_fd != "Все":
        df_f = df_f[df_f["federal_district"] == selected_fd]

    df_okved_agg = (
        df_f.groupby(["okved_name", "support_category"], as_index=False)
        .agg(kio=("kio", "mean"))
        .round(2)
        .sort_values("kio", ascending=True)
    )

    fig = bar_chart(
        df_okved_agg, "kio", "okved_name", "support_category",
        title=f"Коэффициент инновационной отдачи по отраслям — {selected_fd}, {selected_year} г.",
        x_label="Коэффициент инновационной отдачи",
    )
    st.plotly_chart(fig, use_container_width=True)

    st.markdown('<div class="card-title">Распределение отраслей по категориям</div>', unsafe_allow_html=True)
    df_table = (
        df_f.groupby(["okved_name", "support_category"], as_index=False)["kio"]
        .mean()
        .round(2)
        .sort_values("kio", ascending=False)
        .rename(columns={
            "okved_name": "Отрасль",
            "support_category": "Категория",
            "kio": "Коэффициент инновационной отдачи",
        })
        .reset_index(drop=True)
    )
    df_table.index += 1
    st.dataframe(df_table, use_container_width=True, hide_index=False)

# ── Вкладка 3: Тепловые карты ─────────────────────────────────────────────────
with tab3:
    df_f = df[df["year"] == selected_year].copy()
    if selected_fd != "Все":
        df_f = df_f[df_f["federal_district"] == selected_fd]

    pivot = df_f.pivot_table(
        index="region_name",
        columns="okved_name",
        values="kio",
        aggfunc="mean",
    ).round(2)
    pivot = pivot.loc[pivot.mean(axis=1).sort_values(ascending=False).index]

    fig = heatmap_chart(
        pivot,
        title=f"Коэффициент инновационной отдачи: регион × отрасль, {selected_year} г.",
    )
    st.plotly_chart(fig, use_container_width=True)

    st.markdown('<div class="card-title" style="margin-top:0.5rem">Пузырьковая диаграмма</div>', unsafe_allow_html=True)
    df_scatter = (
        df[df["year"] == selected_year]
        .groupby(["region_name", "federal_district"], as_index=False)
        .agg(kio=("kio", "mean"), pe=("pe", "mean"), mi=("mi", "mean"))
        .round(3)
    )
    fig2 = scatter_chart(
        df_scatter,
        title=f"Инновационная отдача vs Патентная эффективность, {selected_year} г.",
    )
    st.plotly_chart(fig2, use_container_width=True)

# ── Вкладка 4: Федеральные округа ─────────────────────────────────────────────
with tab4:
    df_fd_agg = (
        df[df["year"] == selected_year]
        .groupby("federal_district", as_index=False)
        .agg(
            kio=("kio", "mean"),
            pe=("pe", "mean"),
            mi=("mi", "mean"),
            rppo=("rppo", "mean"),
        )
        .round(2)
    )
    fig = fd_bar_chart(
        df_fd_agg,
        title=f"Сравнение федеральных округов по показателям, {selected_year} г.",
    )
    st.plotly_chart(fig, use_container_width=True)