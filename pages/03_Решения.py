# -*- coding: utf-8 -*-
"""
Страница «Модель поддержки принятия решений» — единый поток сверху вниз.

  1) задаёшь бюджет и сценарий;
  2) система показывает, каким регионам и сколько (адресность + эффективность):
     к распределению допускаются регионы с проседающими отраслями,
     между ними бюджет делится по эффективности (КБЭ, МИ, ПЭ);
  3) выбираешь регион — видишь его проседающие отрасли и рекомендуемые субсидии;
  4) прогноз КИО выбранной отрасли со сценариями.

Веса критериев — из AHP (проверены на согласованность). Год фиксирован на
последнем с полными данными (ВРП за 2024 ещё не опубликован).
"""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from db import queries as q
from etl.reference import INNOV_SECTIONS
from analytics.decision import (allocate_regions, allocate_okveds, eligible_regions,
                                IPO_THRESHOLD)
from analytics.forecast import forecast_holt, backtest
from utils.ui import load_css, sidebar_logo, card_title, kpi_row, plotly_layout

st.set_page_config(page_title="Решения — BI Инновации РФ", layout="wide")
load_css()
sidebar_logo()
SEC = INNOV_SECTIONS

# Годы с полными данными для модели: КБЭ доступен с 2022 (региональные субсидии)
YEARS = q.available_years()
MODEL_YEARS = [y for y in YEARS if y >= 2022] or YEARS


@st.cache_data(ttl=600)
def _forecast_okved(region_code: str, okved_code: str) -> float:
    s = q.kio_series_cell(region_code, okved_code)
    if len(s) >= 3:
        return float(forecast_holt(s["kio"].values, 1, damped=True)[0])
    return float(s["kio"].iloc[-1]) if len(s) else np.nan


# ── 1. Бюджет и сценарий ──
st.markdown("#### 1. Бюджет поддержки")
c1, c2, c3 = st.columns([2, 2, 1])
with c1:
    budget = st.number_input("Общий бюджет, млн ₽", 1000, 1_000_000, 50_000, 5000)
with c2:
    scenario = st.select_slider("Сценарий освоения",
                                ["консервативный", "базовый", "оптимистичный"], "базовый")
    scen_k = {"консервативный": 0.8, "базовый": 1.0, "оптимистичный": 1.3}[scenario]
with c3:
    YEAR = st.selectbox("Год расчёта", MODEL_YEARS, index=len(MODEL_YEARS) - 1,
                        help="Данные о региональных субсидиях доступны с 2022 г.")

# ── данные ──
reg = q.region_metrics(YEAR).rename(columns={"kbe": "КБЭ", "mi": "МИ", "pe": "ПЭ"}).set_index("name")
mult = (q.multipliers().set_index("okved_code")["multiplier"]
        if not q.multipliers().empty else pd.Series(dtype=float))
mro = q.metrics_region_okved(YEAR)

reg_ok = reg[reg["КБЭ"].notna()].copy()
for c in ("МИ", "ПЭ"):
    if reg_ok[c].notna().sum():
        reg_ok[c] = reg_ok[c].fillna(reg_ok[c].median())
if reg_ok.empty or mult.empty:
    st.warning("Недостаточно данных: нужны КБЭ/МИ/ПЭ по регионам и мультипликаторы "
               "Леонтьева. Проверьте субсидии и таблицы «затраты-выпуск».")
    st.stop()

# отбор допущенных регионов (есть проседающие отрасли) — по коду региона
name_to_code = q.region_metrics(YEAR).set_index("name")["code"].to_dict()
ipo_by = {name: mro[(mro["region_code"] == name_to_code[name]) &
                    (mro["okved_code"].isin(SEC))].set_index("okved_code")["ipo"]
          for name in reg_ok.index}
elig = eligible_regions(ipo_by, IPO_THRESHOLD)
alloc = allocate_regions(reg_ok[["КБЭ", "МИ", "ПЭ"]], budget, scen_k, eligible=elig)

# ── 2. Распределение между регионами ──
st.markdown("#### 2. Кому и сколько — распределение между регионами")
st.caption("К поддержке допущены регионы, где есть проседающие отрасли (нуждаются). "
           "Между ними бюджет распределён по эффективности (КБЭ, МИ, ПЭ). "
           "Регионы без проседающих отраслей в поддержке не нуждаются и здесь не участвуют.")
kpi_row([
    {"label": "Бюджет со сценарием",
     "value": f"{budget * scen_k:,.0f} млн ₽".replace(",", " "), "color": "blue"},
    {"label": "Регионов допущено", "value": f"{alloc.attrs['eligible_count']}", "color": "green",
     "hint": "имеют проседающие отрасли"},
    {"label": "Распределено",
     "value": f"{alloc['лимит'].sum():,.0f} млн ₽".replace(",", " "), "color": "amber",
     "hint": "резерв отсутствует"},
    {"label": "Согласованность (CR)", "value": f"{alloc.attrs['cr']:.3f}", "color": "violet",
     "hint": "AHP, норма < 0.10"},
])
top = alloc.sort_values("лимит", ascending=False).head(15)
bar = px.bar(x=top["лимит"], y=top.index, orientation="h",
             labels={"x": "Лимит, млн ₽", "y": ""}, color=top["лимит"],
             color_continuous_scale="Blues")
bar.update_layout(**plotly_layout("Топ-15 регионов по объёму поддержки", height=420),
                  coloraxis_showscale=False)
bar.update_yaxes(autorange="reversed")
st.plotly_chart(bar, use_container_width=True, config={"displayModeBar": False})

# ── 3. Внутри региона — проседающие отрасли ──
st.markdown("#### 3. Внутри региона — какие отрасли поддержать")
sel_region = st.selectbox("Регион (из допущенных, по убыванию поддержки)",
                          alloc.sort_values("лимит", ascending=False).index.tolist())
region_code = name_to_code[sel_region]
limit = float(alloc.loc[sel_region, "лимит"])

okv = mro[(mro["region_code"] == region_code) & (mro["okved_code"].isin(SEC))][
    ["okved_code", "ipo", "kio"]].dropna(subset=["ipo"]).set_index("okved_code")
okv_metrics = pd.DataFrame({
    "ИПО": okv["ipo"],
    "Прогноз": {c: _forecast_okved(region_code, c) for c in okv.index},
    "Мультипликатор": mult.reindex(okv.index),
}).dropna()

st.caption(f"Лимит региона «{sel_region}»: {limit:,.0f} млн ₽. "
           "Субсидии получают только проседающие отрасли (ИПО < 70%), "
           "приоритет — по РППО (проседание + прогноз + мультипликатор).".replace(",", " "))

if okv_metrics.empty:
    st.info("У региона нет отраслей с полными данными для расчёта.")
else:
    al = allocate_okveds(okv_metrics, limit)
    show = al.copy()
    show["Отрасль"] = [f"{k} — {SEC.get(k, k)}" for k in show.index]
    got = show[show["субсидия"] > 0].sort_values("субсидия", ascending=False)
    if got.empty:
        st.success("В регионе нет проседающих отраслей — поддержка не требуется.")
    else:
        left, right = st.columns([3, 2])
        with left:
            b = px.bar(got, x="субсидия", y="Отрасль", orientation="h",
                       color="ИПО", color_continuous_scale="RdYlGn",
                       labels={"субсидия": "Субсидия, млн ₽", "ИПО": "ИПО, %"})
            b.update_layout(**plotly_layout("Рекомендуемые субсидии по отраслям", height=360))
            b.update_yaxes(autorange="reversed")
            st.plotly_chart(b, use_container_width=True, config={"displayModeBar": False})
        with right:
            st.dataframe(got[["Отрасль", "ИПО", "РППО", "субсидия"]].round(2),
                         hide_index=True, use_container_width=True, height=360)

# ── 4. Прогноз КИО выбранной отрасли ──
st.markdown("#### 4. Прогноз отдачи (КИО) со сценариями")
if not okv.empty:
    fc_pick = st.selectbox("Отрасль для прогноза",
                           [f"{k} — {SEC.get(k, k)}" for k in okv.index])
    fc_code = fc_pick.split(" — ")[0]
    s = q.kio_series_cell(region_code, fc_code)
    if len(s) >= 3:
        yrs = s["year"].tolist()
        fut = list(range(yrs[-1] + 1, yrs[-1] + 4))
        base = forecast_holt(s["kio"].values, 3, damped=True, scenario=0.0)
        opt = forecast_holt(s["kio"].values, 3, damped=True, scenario=0.05)
        cons = forecast_holt(s["kio"].values, 3, damped=True, scenario=-0.05)
        fig = go.Figure()
        fig.add_scatter(x=yrs, y=s["kio"], name="Факт", line=dict(color="#0f172a", width=3))
        fig.add_scatter(x=fut, y=base, name="Базовый", line=dict(color="#2563eb", dash="dash"))
        fig.add_scatter(x=fut, y=opt, name="Оптимистичный", line=dict(color="#16a34a", dash="dot"))
        fig.add_scatter(x=fut, y=cons, name="Консервативный", line=dict(color="#dc2626", dash="dot"))
        fig.update_layout(**plotly_layout(f"КИО · {fc_pick} · {sel_region}", height=360))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        if len(s) >= 5:
            bt = backtest(s["kio"].values, n_test=min(3, len(s) - 3))
            best = bt.iloc[0]
            st.caption(f"Бэктест модели: лучшая — {best['model']}, "
                       f"MAPE {best['mape']}%, MASE {best['mase']} "
                       f"(MASE < 1 — точнее наивного прогноза).")
    else:
        st.info("Недостаточно точек ряда для прогноза (нужно ≥ 3 лет).")

# ── мультипликаторы Леонтьева (справочно) ──
with st.expander("Отраслевые мультипликаторы Леонтьева (межотраслевой эффект)"):
    mtab = q.multipliers().copy()
    mtab["Отрасль"] = mtab["okved_code"].map(lambda k: f"{k} — {SEC.get(k, k)}")
    mb = px.bar(mtab.sort_values("multiplier"), x="multiplier", y="Отрасль",
                orientation="h", color="multiplier", color_continuous_scale="Purples",
                labels={"multiplier": "Мультипликатор полных затрат"})
    mb.update_layout(**plotly_layout(height=380), coloraxis_showscale=False)
    st.plotly_chart(mb, use_container_width=True, config={"displayModeBar": False})
