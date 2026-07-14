import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from analytics.metrics import calculate_all_metrics
from utils.ui import load_css, page_header, sidebar_logo, kpi_row, plotly_layout

st.set_page_config(page_title="Поддержка принятия решений", layout="wide")
load_css()



@st.cache_data(ttl=3600)
def load_data() -> pd.DataFrame:
    return calculate_all_metrics()


COLORS = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed"]


def forecast_kio(series: pd.Series, horizon: int, subsidy_mult: float) -> pd.Series:
    series = series.dropna()
    last_year = int(series.index[-1])
    idx = range(last_year + 1, last_year + horizon + 1)

    if len(series) < 3:
        trend = series.diff().mean()
        vals = [series.iloc[-1] + trend * (i + 1) * subsidy_mult for i in range(horizon)]
        return pd.Series(vals, index=idx)
    try:
        fit = ExponentialSmoothing(series, trend="add", initialization_method="estimated").fit(optimized=True, disp=False)
        vals = fit.forecast(horizon).values * subsidy_mult
        return pd.Series(vals, index=idx)
    except Exception:
        trend = series.diff().mean()
        vals = [series.iloc[-1] + trend * (i + 1) * subsidy_mult for i in range(horizon)]
        return pd.Series(vals, index=idx)


def build_forecast_df(df, region, okved, horizon, subsidy_mult):
    series = (
        df[(df["region_name"] == region) & (df["okved_name"] == okved)]
        .groupby("year")["kio"].mean().sort_index()
    )
    if series.empty:
        return pd.DataFrame()

    forecast = forecast_kio(series, horizon, subsidy_mult)
    hist = pd.DataFrame({"year": series.index, "kio": series.values, "type": "Факт"})
    fore = pd.DataFrame({"year": list(forecast.index), "kio": forecast.values, "type": "Прогноз"})
    return pd.concat([hist, fore], ignore_index=True)


def build_leontief(df, year):
    pivot = (
        df[df["year"] <= year]
        .groupby(["okved_name", "year"])["kio"].mean()
        .unstack("year").T
    )
    return pivot.corr().round(3)


def scenario_chart(df, region, okved, horizon):
    scenarios = {
        "Консервативный (−20%)": 0.8,
        "Базовый": 1.0,
        "Оптимистичный (+30%)": 1.3,
    }
    colors = {"Консервативный (−20%)": "#dc2626", "Базовый": "#2563eb", "Оптимистичный (+30%)": "#16a34a"}

    fig = go.Figure()
    for name, mult in scenarios.items():
        data = build_forecast_df(df, region, okved, horizon, mult)
        if data.empty:
            continue
        hist = data[data["type"] == "Факт"]
        fore = data[data["type"] == "Прогноз"]

        if name == "Базовый":
            fig.add_trace(go.Scatter(
                x=hist["year"], y=hist["kio"],
                mode="lines+markers", name="Факт",
                line=dict(color="#94a3b8", width=2),
                marker=dict(size=5),
            ))
        fig.add_trace(go.Scatter(
            x=list(fore["year"]), y=list(fore["kio"]),
            mode="lines+markers", name=name,
            line=dict(color=colors[name], width=2, dash="dash"),
            marker=dict(size=6, symbol="diamond"),
        ))

    layout = plotly_layout(
        title=f"Прогноз коэффициента инновационной отдачи — {region}, «{okved}»",
        height=380,
    )
    layout["xaxis"]["title"] = "Год"
    layout["yaxis"]["title"] = "Коэффициент инновационной отдачи"
    fig.update_layout(**layout)
    return fig


def leontief_chart(matrix):
    fig = go.Figure(go.Heatmap(
        z=matrix.values,
        x=list(matrix.columns),
        y=list(matrix.index),
        colorscale=[[0.0, "#dc2626"], [0.5, "#f8fafc"], [1.0, "#2563eb"]],
        zmid=0,
        zmin=-1, zmax=1,
        hovertemplate="<b>%{y}</b> → <b>%{x}</b><br>Коэффициент: <b>%{z:.2f}</b><extra></extra>",
        text=matrix.values.round(2),
        texttemplate="%{text}",
        textfont=dict(size=8),
        colorbar=dict(
            title=dict(text="Связь", font=dict(size=10)),
            thickness=10, outlinewidth=0,
            tickfont=dict(size=9),
        ),
    ))
    layout = plotly_layout(title="Матрица межотраслевых связей инноваций", height=520)
    layout["xaxis"]["tickangle"] = 30
    layout["xaxis"]["tickfont"] = dict(size=9)
    layout["yaxis"]["tickfont"] = dict(size=9)
    layout["margin"] = dict(l=8, r=8, t=44, b=80)
    fig.update_layout(**layout)
    return fig


def impact_chart(matrix, okved):
    if okved not in matrix.columns:
        return None
    impact = matrix[okved].drop(okved).sort_values()
    colors = ["#dc2626" if v < 0 else "#2563eb" for v in impact.values]
    fig = go.Figure(go.Bar(
        x=impact.values,
        y=impact.index,
        orientation="h",
        marker_color=colors,
        marker_line_width=0,
        hovertemplate="<b>%{y}</b><br>Коэффициент: <b>%{x:.2f}</b><extra></extra>",
    ))
    layout = plotly_layout(
        title=f"Влияние инноваций в «{okved}» на другие отрасли",
        height=380,
    )
    layout["xaxis"]["title"] = "Коэффициент связи"
    layout["margin"] = dict(l=8, r=8, t=44, b=8)
    fig.add_vline(x=0, line_dash="dash", line_color="#94a3b8", line_width=1)
    fig.update_layout(**layout)
    return fig


# ─── Layout ──────────────────────────────────────────────────────────────────

page_header(
    "Модель поддержки принятия решений",
    "Рекомендации по субсидированию, прогнозы и матрица межотраслевых связей",
    badge_text="2018 — 2024",
)

with st.spinner("Загружаем данные..."):
    df = load_data()

with st.sidebar:
    years = sorted(df["year"].unique(), reverse=True)
    selected_year = st.selectbox("Год анализа", years)

    districts = ["Все"] + sorted(df["federal_district"].unique())
    selected_fd = st.selectbox("Федеральный округ", districts)

    df_fd = df if selected_fd == "Все" else df[df["federal_district"] == selected_fd]
    regions_list = sorted(df_fd["region_name"].unique())
    selected_region = st.selectbox("Регион", regions_list)

    okved_list = sorted(df["okved_name"].unique())
    selected_okved = st.selectbox("Отрасль", okved_list)

    st.divider()
    forecast_horizon = st.slider("Горизонт прогноза (лет)", 1, 5, 3)

tab1, tab2, tab3 = st.tabs([
    "Рекомендации по субсидиям",
    "Прогноз и сценарии",
    "Матрица межотраслевых связей",
])

# ── Вкладка 1 ─────────────────────────────────────────────────────────────────
with tab1:
    df_year = df[df["year"] == selected_year].copy()
    if selected_fd != "Все":
        df_year = df_year[df_year["federal_district"] == selected_fd]

    n_problem  = int((df_year["support_category"] == "Требует приоритетной поддержки").sum())
    n_attention = int((df_year["support_category"] == "Требует внимания").sum())
    n_ok       = int((df_year["support_category"] == "Эффективна").sum())

    kpi_row([
        {"label": "Требует приоритетной поддержки", "value": str(n_problem),  "color": "red"},
        {"label": "Требует внимания",               "value": str(n_attention), "color": "amber"},
        {"label": "Эффективна",                     "value": str(n_ok),        "color": "green"},
    ])

    st.markdown("<div style='margin-top:0.75rem'></div>", unsafe_allow_html=True)

    problem = df_year[df_year["support_category"] == "Требует приоритетной поддержки"].copy()

    if problem.empty:
        st.success("Проседающих отраслей не обнаружено")
    else:
        summary = (
            problem.groupby(["region_name", "okved_name"], as_index=False)
            .agg(
                КИО=("kio", "mean"),
                ИПО=("ipo", "mean"),
                КБЭ=("kbe", lambda x: round(x.dropna().mean(), 2) if x.dropna().any() else 0),
                Субсидия=("recommended_subsidy", "sum"),
                РППО=("rppo", "mean"),
            )
            .round(2)
            .sort_values("РППО", ascending=False)
            .rename(columns={
                "region_name": "Регион",
                "okved_name":  "Отрасль",
                "Субсидия":    "Рек. субсидия (млн руб.)",
            })
            .reset_index(drop=True)
        )
        summary.index += 1

        st.dataframe(
            summary,
            use_container_width=True,
            height=420,
            column_config={
                "Рек. субсидия (млн руб.)": st.column_config.NumberColumn(format="%.1f"),
                "РППО": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f"),
            },
        )

        total = summary["Рек. субсидия (млн руб.)"].sum()
        st.caption(
            f"Пар регион–отрасль: {len(summary)} | "
            f"Суммарная рекомендуемая субсидия: {total:,.1f} млн руб."
        )

# ── Вкладка 2 ─────────────────────────────────────────────────────────────────
with tab2:
    col_chart, col_metrics = st.columns([3, 1])

    with col_chart:
        fig = scenario_chart(df, selected_region, selected_okved, forecast_horizon)
        st.plotly_chart(fig, use_container_width=True)

    with col_metrics:
        current = (
            df[
                (df["region_name"] == selected_region) &
                (df["okved_name"]  == selected_okved) &
                (df["year"]        == selected_year)
            ].mean(numeric_only=True)
        )
        st.markdown('<div class="card-title">Текущие показатели</div>', unsafe_allow_html=True)
        kpi_row([{"label": "Коэффициент инновационной отдачи", "value": f"{current.get('kio', 0):.3f}", "color": "blue"}])
        st.markdown("<div style='margin-top:0.4rem'></div>", unsafe_allow_html=True)
        kpi_row([{"label": "Индекс проседания", "value": f"{current.get('ipo', 0):.1f}%", "color": "amber"}])
        st.markdown("<div style='margin-top:0.4rem'></div>", unsafe_allow_html=True)
        kpi_row([{"label": "Мультипликатор инноваций", "value": f"{current.get('mi', 0):.2f}", "color": "green"}])
        st.markdown("<div style='margin-top:0.4rem'></div>", unsafe_allow_html=True)
        kpi_row([{"label": "Приоритетность поддержки", "value": f"{current.get('rppo', 0):.3f}", "color": "violet"}])

# ── Вкладка 3 ─────────────────────────────────────────────────────────────────
with tab3:
    matrix = build_leontief(df, selected_year)

    st.markdown(
        '<div class="card-title">Корреляция инновационной активности между отраслями. '
        'Положительные значения — синергия, отрицательные — конкуренция за ресурсы.</div>',
        unsafe_allow_html=True,
    )

    fig = leontief_chart(matrix)
    st.plotly_chart(fig, use_container_width=True)

    fig2 = impact_chart(matrix, selected_okved)
    if fig2:
        st.plotly_chart(fig2, use_container_width=True)