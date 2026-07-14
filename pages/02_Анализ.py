# -*- coding: utf-8 -*-
"""
Страница «Анализ регионов и отраслей» — сценарий вокруг региона.

Выбираешь регион → сразу видно: какие его отрасли просели (ИПО < 70%),
как их инновационная отдача (КИО) выглядит на фоне среднего по РФ, и где
регион стоит среди всех субъектов. Меньше графиков, каждый с пояснением.
"""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from db import queries as q
from etl.reference import INNOV_SECTIONS
from utils.ui import load_css, sidebar_logo, card_title, kpi_row, plotly_layout

st.set_page_config(page_title="Анализ — BI Инновации РФ", layout="wide")
load_css()
sidebar_logo()
SEC = INNOV_SECTIONS
THRESHOLD = 70.0


def _fmt(v, d=2):
    return "—" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{d}f}"


# ── выбор региона и года ──
st.markdown("#### Анализ инновационной отдачи по отраслям региона")
years = q.available_years()
c1, c2 = st.columns([1, 2])
with c1:
    year = st.selectbox("Год", years, index=len(years) - 1)
data = q.metrics_region_okved(year)
data = data[data["okved_code"].isin(SEC.keys())]
with c2:
    regions = sorted(data["region_name"].unique())
    region = st.selectbox("Регион", regions,
                          index=regions.index("Москва") if "Москва" in regions else 0)

reg = data[data["region_name"] == region].copy()
# средний по РФ КИО по отраслям (медиана по регионам за год) — эталон
rf_med = data.groupby("okved_code")["kio"].median()
reg["kio_rf"] = reg["okved_code"].map(rf_med)
reg["Отрасль"] = reg["okved_code"].map(lambda k: f"{k} — {SEC.get(k, k)}")
reg = reg.sort_values("okved_code")

if reg.empty:
    st.info("Нет данных по региону за выбранный год.")
    st.stop()

# ── карточки: резюме по региону ──
sagging = reg[reg["ipo"] < THRESHOLD]
worst = reg.loc[reg["ipo"].idxmin()] if reg["ipo"].notna().any() else None
best = reg.loc[reg["kio"].idxmax()] if reg["kio"].notna().any() else None
# позиция региона по среднему КИО среди всех
reg_rank = (data.groupby("region_name")["kio"].mean()
            .rank(ascending=False, method="min"))
pos = int(reg_rank.get(region, np.nan)) if not np.isnan(reg_rank.get(region, np.nan)) else None
total_reg = data["region_name"].nunique()

kpi_row([
    {"label": "Проседающих отраслей", "value": f"{len(sagging)} из {reg['ipo'].notna().sum()}",
     "color": "amber" if len(sagging) else "green", "hint": "ИПО < 70%"},
    {"label": "Самая проседающая",
     "value": worst["okved_code"] if worst is not None else "—", "color": "red",
     "hint": f"ИПО {_fmt(worst['ipo'], 0)}%" if worst is not None else ""},
    {"label": "Лучшая по отдаче",
     "value": best["okved_code"] if best is not None else "—", "color": "green",
     "hint": f"КИО {_fmt(best['kio'])}" if best is not None else ""},
    {"label": "Место по КИО в РФ",
     "value": f"{pos} из {total_reg}" if pos else "—", "color": "blue",
     "hint": "по среднему КИО отраслей"},
])

# ── график 1: КИО отраслей региона vs средний по РФ ──
card_title("Инновационная отдача (КИО) по отраслям: регион и средний по РФ")
st.caption("Синий — КИО отраслей региона, серый — медиана по регионам РФ. "
           "Где синий заметно ниже серого — отрасль отстаёт от типичного уровня по стране.")
g1 = go.Figure()
g1.add_bar(x=reg["Отрасль"], y=reg["kio"], name=region, marker_color="#2563eb")
g1.add_bar(x=reg["Отрасль"], y=reg["kio_rf"], name="Медиана РФ", marker_color="#cbd5e1")
g1.update_layout(**plotly_layout(height=380), barmode="group")
g1.update_xaxes(tickangle=-30)
st.plotly_chart(g1, use_container_width=True, config={"displayModeBar": False})

# ── график 2: ИПО с порогом проседания ──
card_title("Индекс проседания (ИПО) по отраслям")
st.caption("ИПО = КИО отрасли региона относительно медианы той же отрасли по РФ. "
           "Ниже 70% (красная линия) — отрасль проседает и приоритетна для поддержки.")
reg_ipo = reg.dropna(subset=["ipo"]).copy()
reg_ipo["color"] = np.where(reg_ipo["ipo"] < THRESHOLD, "проседает", "норма")
g2 = px.bar(reg_ipo, x="Отрасль", y="ipo", color="color",
            color_discrete_map={"проседает": "#dc2626", "норма": "#16a34a"},
            labels={"ipo": "ИПО, %", "color": ""})
g2.add_hline(y=THRESHOLD, line_dash="dash", line_color="#dc2626",
             annotation_text="порог 70%")
g2.update_layout(**plotly_layout(height=360))
g2.update_xaxes(tickangle=-30)
# обрезаем экстремальные значения ИПО для читаемости шкалы
ymax = float(np.nanpercentile(reg_ipo["ipo"], 95)) if len(reg_ipo) else 200
g2.update_yaxes(range=[0, max(120, ymax)])
st.plotly_chart(g2, use_container_width=True, config={"displayModeBar": False})

# ── график 3: позиция региона среди всех ──
card_title("Позиция региона среди субъектов РФ")
st.caption("Каждая точка — регион (средний КИО его отраслей). Выбранный регион выделен. "
           "Показывает, насколько инновационная отдача региона высока или низка в целом по стране.")
rank_df = data.groupby("region_name")["kio"].mean().reset_index().rename(columns={"kio": "mean_kio"})
rank_df = rank_df.sort_values("mean_kio", ascending=False).reset_index(drop=True)
rank_df["rank"] = rank_df.index + 1
rank_df["Выбран"] = np.where(rank_df["region_name"] == region, "выбранный", "прочие")
g3 = px.scatter(rank_df, x="rank", y="mean_kio", color="Выбран",
                color_discrete_map={"выбранный": "#2563eb", "прочие": "#cbd5e1"},
                hover_name="region_name", labels={"rank": "Место", "mean_kio": "Средний КИО"})
g3.update_traces(marker=dict(size=9))
# обрезаем хвост выбросов по y
ycap = float(np.nanpercentile(rank_df["mean_kio"], 95))
g3.update_yaxes(range=[0, max(1.0, ycap)])
g3.update_layout(**plotly_layout(height=340), showlegend=True)
st.plotly_chart(g3, use_container_width=True, config={"displayModeBar": False})
st.caption("Значения КИО синтезированы (RAS) и служат для сравнительного анализа. "
           "Экстремальные выбросы по оси обрезаны для читаемости.")
