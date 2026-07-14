# -*- coding: utf-8 -*-
"""
Страница «Администрирование данных».

Мониторинг состояния БД: число строк по таблицам, журнал запусков ETL,
просмотр содержимого таблиц. Сброс кэша запросов после пересчёта.
"""
import pandas as pd
import streamlit as st

from db import queries as q
from db.connection import get_engine
from utils.ui import load_css, page_header, sidebar_logo, card_title, kpi_row

st.set_page_config(page_title="Администрирование — BI Инновации РФ", layout="wide")
load_css()
sidebar_logo()

page_header("Администрирование данных",
            "Состояние базы, журнал загрузок, просмотр таблиц",
            badge_text="служебное")

# ── сводка ──
counts = q.table_counts()
total = int(counts["Строк"].sum())
kpi_row([
    {"label": "Всего строк в БД", "value": f"{total:,}".replace(",", " "), "color": "blue"},
    {"label": "Таблиц", "value": str(len(counts)), "color": "green"},
    {"label": "Наблюдений (staging)",
     "value": f"{int(counts.set_index('Таблица').loc['stg_observation','Строк']):,}".replace(",", " "),
     "color": "amber"},
    {"label": "Ячеек показателей",
     "value": f"{int(counts.set_index('Таблица').loc['calculated_metrics','Строк']):,}".replace(",", " "),
     "color": "violet"},
])

left, right = st.columns(2)
with left:
    card_title("Строки по таблицам")
    st.dataframe(counts, hide_index=True, use_container_width=True, height=360)
with right:
    card_title("Журнал загрузок (etl_run)")
    log = q.etl_log(10)
    if log.empty:
        st.info("Журнал пуст.")
    else:
        st.dataframe(log, hide_index=True, use_container_width=True, height=360)

# ── просмотр таблицы ──
card_title("Просмотр таблицы")
tbl = st.selectbox("Таблица", counts["Таблица"].tolist())
n = st.slider("Строк показать", 10, 500, 50, 10)
try:
    preview = pd.read_sql(f"SELECT * FROM {tbl} LIMIT {n}", get_engine())
    st.dataframe(preview, use_container_width=True, height=420)
    st.caption(f"Показано {len(preview)} из {int(counts.set_index('Таблица').loc[tbl,'Строк']):,} строк.".replace(",", " "))
except Exception as e:
    st.error(f"Ошибка чтения таблицы: {e}")

# ── обслуживание ──
card_title("Обслуживание")
st.markdown("Пересбор данных выполняется командой `python run_pipeline.py` в консоли. "
            "После пересбора сбросьте кэш, чтобы страницы показали свежие данные.")
if st.button("Сбросить кэш запросов"):
    q.clear_cache()
    st.success("Кэш сброшен. Обновите страницы.")
