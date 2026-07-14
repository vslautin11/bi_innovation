# -*- coding: utf-8 -*-
"""
Страница «Обзор»: карта инновационной активности регионов РФ на один экран.

Компоновка без прокрутки: сверху — компактная полоса показателей по РФ,
слева — растянутая карта (зум, панорама, выбор региона кликом), справа —
статистика выбранного региона и график динамики. Метрика карты и фильтр
отрасли — компактными контролами. КБЭ<0 подаётся мягкой формулировкой.
"""
import json
import os

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from db import queries as q
from etl.reference import INNOV_SECTIONS
from utils.ui import load_css, kpi_row, sidebar_logo, plotly_layout

st.set_page_config(page_title="Обзор — BI Инновации РФ", layout="wide")
load_css()
sidebar_logo()

# Безопасный CSS (изменяет только карточки и поджимает верхнюю шапку приложения)
st.markdown("""
    <style>
    /* Убираем лишние отступы самого приложения сверху */
    .block-container {
        padding-top: 1rem !important;
        padding-bottom: 0rem !important;
    }
    
    /* Сжимаем высоту и padding карточек показателей (РФ и региональных) */
    div[data-testid="stMetric"], .kpi-card, .kpi-box, div[class*="kpi"] {
        padding: 5px 10px !important;
        margin: 0px !important;
    }
    
    /* Уменьшаем шрифты крупных цифр внутри блоков */
    [data-testid="stMetricValue"], .kpi-value, div[class*="value"] {
        font-size: 1.5rem !important;
        line-height: 1.1 !important;
    }
    
    /* Уменьшаем шрифты подписей */
    [data-testid="stMetricLabel"], .kpi-label, div[class*="label"] {
        font-size: 0.8rem !important;
    }
    </style>
""", unsafe_allow_html=True)

GEOJSON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "assets", "russia_regions.geojson")
SEC = INNOV_SECTIONS


@st.cache_data(ttl=3600)
def _geojson():
    with open(GEOJSON_PATH, encoding="utf-8") as f:
        return json.load(f)


def _num(v, unit="", digits=2):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "—"
    return f"{v:,.{digits}f}".replace(",", " ") + (f" {unit}" if unit else "")


def _kbe_display(v):
    """Мягкая подача КБЭ: отрицательный — словами, а не голым минусом."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "—"
    if v < 0:
        return "ниже 0 (отдача снизилась)"
    return f"{v:,.2f}".replace(",", " ")


# ── контролы (компактная строка) ──
years = q.available_years()
cc = st.columns([1, 1, 3])
with cc[0]:
    year = st.selectbox("Год", years, index=len(years) - 1)
with cc[1]:
    okv_opts = ["Все отрасли"] + list(SEC.keys())
    okved = st.selectbox("Отрасль", okv_opts,
                         format_func=lambda k: k if k == "Все отрасли" else f"{k} — {SEC[k]}")
with cc[2]:
    metric_labels = {"innov_prod": "Объём продукции", "kio_region": "КИО",
                     "pe": "ПЭ", "mi": "МИ", "kbe": "КБЭ"}
    if okved == "Все отрасли":
        try:
            metric = st.segmented_control("Показатель", list(metric_labels),
                                          format_func=lambda k: metric_labels[k],
                                          default="innov_prod")
        except Exception:
            metric = st.radio("Показатель", list(metric_labels),
                              format_func=lambda k: metric_labels[k], horizontal=True)
        metric = metric or "innov_prod"
    else:
        metric = "kio"
        st.caption(f"Карта: КИО по отрасли «{okved} — {SEC[okved]}»")

# ── данные карты ──
if okved == "Все отрасли":
    reg = q.region_metrics(year)
    mcol, mlabel = metric, metric_labels[metric]
    map_src = reg[["code", "name", "innov_prod", "kio_region", "pe", "mi", "kbe"]].copy()
    map_src["z"] = map_src[mcol]
else:
    ro = q.metrics_region_okved(year)
    ro = ro[ro["okved_code"] == okved]
    reg = q.region_metrics(year)
    map_src = reg[["code", "name", "innov_prod", "kio_region", "pe", "mi", "kbe"]].merge(
        ro[["region_code", "kio", "ipo"]].rename(columns={"region_code": "code"}),
        on="code", how="left")
    map_src["z"] = map_src["kio"]
    mlabel = f"КИО · {okved}"

# ── страна: компактная полоса ──
nat = q.national_totals(year)
kpi_row([
    {"label": "КИО по РФ", "value": _num(nat["kio"]), "color": "blue"},
    {"label": "Инновац. продукция",
     "value": _num((nat["innov_prod"] or 0) / 1e6, "трлн ₽", 2), "color": "green"},
    {"label": "Патенты", "value": _num(nat["patents"], "", 0), "color": "amber"},
    {"label": "Субсидии",
     "value": (_num((nat["subsidy"] or 0) / 1e3, "млрд ₽", 1)
               if nat["subsidy"] else "нет данных"), "color": "violet"},
])

if "sel_region" not in st.session_state:
    st.session_state.sel_region = "Москва"

# ── две колонки: карта | регион ──
col_map, col_reg = st.columns([2, 1])

with col_map:
    mdf = map_src.dropna(subset=["z"]).copy()
    if mdf.empty:
        st.info("Нет данных по выбранному показателю за этот год.")
    else:
        is_volume = (okved == "Все отрасли" and metric == "innov_prod")
        if is_volume:
            zc = np.log10(mdf["z"].clip(lower=1.0))
            lo, hi = float(zc.quantile(0.02)), float(zc.quantile(0.98))
        else:
            zc = mdf["z"]
            lo, hi = float(zc.quantile(0.05)), float(zc.quantile(0.95))
        if hi <= lo:
            hi = float(zc.max()) or 1.0
        hover = []
        for _, r in mdf.iterrows():
            kio_to_show = r['kio'] if okved != "Все отрасли" else r['kio_region']
            hover.append(
                f"<b>{r['name']}</b><br>"
                f"Объём инновац. продукции: <b>{_num((r['innov_prod'] or 0) / 1e3, 'млрд ₽', 1)}</b><br>"
                f"КИО: <b>{_num(kio_to_show)}</b><br>"
                f"ПЭ: <b>{_num(r['pe'], '', 3)}</b><br>"
                f"МИ: <b>{_num(r['mi'], '', 1)}</b><br>"
                f"КБЭ: <b>{_kbe_display(r['kbe'])}</b>")
        line_c = ["#ffffff" if n == st.session_state.sel_region else "#c8d8e8"
                  for n in mdf["name"]]
        line_w = [2.5 if n == st.session_state.sel_region else 0.4
                  for n in mdf["name"]]
        cbar_title = mlabel + ("" if is_volume else "")
        
        fig = go.Figure(go.Choropleth(
            geojson=_geojson(), locations=mdf["name"], featureidkey="properties.name",
            z=zc, zmin=lo, zmax=hi,
            colorscale=[[0, "#dbeafe"], [0.25, "#93c5fd"], [0.5, "#60a5fa"],
                        [0.75, "#2563eb"], [1, "#1e3a5f"]],
            text=hover, hovertemplate="%{text}<extra></extra>",
            marker_line_color=line_c, marker_line_width=line_w,
            colorbar=dict(
                title=dict(text=cbar_title, font=dict(size=10), side="right"), # Название сбоку уменьшает высоту блока
                orientation="h",       
                thickness=10,          # Сделали шкалу чуть тоньше
                len=0.5,               # Сжали по ширине
                x=0.5,                 
                xanchor="center",
                y=0.03,                # ПРАВКА: Приподняли шкалу существенно выше, прямо под контур карты
                yanchor="bottom",      # Привязка по нижнему краю шкалы
                tickfont=dict(size=9)
            ),
        ))
        fig.update_geos(visible=False, showcountries=False, showcoastlines=False,
                        showland=True, landcolor="#eef2f7", showocean=True,
                        oceancolor="#dde8f5", projection_type="mercator",
                        lonaxis_range=[19, 192], lataxis_range=[41, 80])
        
        lay = plotly_layout(height=650) # Оптимизировали высоту холста
        lay["margin"] = dict(l=0, r=0, t=0, b=0) # Полностью убрали нижнее поле холста
        lay["dragmode"] = "pan"
        lay["uirevision"] = "russia_map"
        fig.update_layout(**lay)
        event = st.plotly_chart(fig, use_container_width=True, on_select="rerun",
                                selection_mode="points", key="russia_map",
                                config={"scrollZoom": True, "displayModeBar": False})
        if event and event.selection and event.selection.get("points"):
            clicked = event.selection["points"][0].get("location")
            if clicked and clicked != st.session_state.sel_region:
                st.session_state.sel_region = clicked
                st.rerun()

with col_reg:
    names = map_src["name"].tolist()
    sel = st.session_state.sel_region if st.session_state.sel_region in names else names[0]
    sel = st.selectbox("Регион", names, index=names.index(sel))
    if sel != st.session_state.sel_region:
        st.session_state.sel_region = sel
        st.rerun()
    row = map_src[map_src["name"] == sel].iloc[0]

    reg_kio_val = row["kio"] if okved != "Все отрасли" else row["kio_region"]
    reg_kio_label = f"КИО ({okved})" if okved != "Все отрасли" else "КИО"
    
    kpi_row([{"label": "Объём продукции",
              "value": _num((row["innov_prod"] or 0) / 1e3, "млрд ₽", 1), "color": "blue"},
             {"label": reg_kio_label, "value": _num(reg_kio_val), "color": "green"}])
    kpi_row([{"label": "ПЭ", "value": _num(row["pe"], "", 3), "color": "amber"},
             {"label": "МИ", "value": _num(row["mi"], "", 1), "color": "violet"},
             {"label": "КБЭ", "value": _kbe_display(row["kbe"]), "color": "blue"}])
             
    series = q.region_metric_series(row["code"])
    if not series.empty and series["kio_region"].notna().any():
        ln = go.Figure(go.Scatter(x=series["year"], y=series["kio_region"],
                                  mode="lines+markers", line=dict(color="#2563eb")))
        lay = plotly_layout("Динамика КИО региона", height=230)
        ln.update_layout(**lay)
        st.plotly_chart(ln, use_container_width=True, config={"displayModeBar": False})