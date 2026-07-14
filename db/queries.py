# -*- coding: utf-8 -*-
"""
Запросы к БД для страниц дашборда.

Тонкий слой между PostgreSQL и интерфейсом: каждая функция возвращает готовый
DataFrame и кэшируется Streamlit (повторные обращения не бьют по базе).
SQL вынесен сюда, чтобы страницы не дублировали запросы.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from db.connection import get_engine

# Метрики уровня региона: код в БД → человекочитаемая подпись
REGION_METRICS = {
    "kio_region": "КИО (коэффициент инновационной отдачи)",
    "pe": "ПЭ (патентная эффективность)",
    "mi": "МИ (мультипликатор инноваций)",
    "kbe": "КБЭ (бюджетная эффективность)",
}


@st.cache_data(ttl=600)
def load_regions() -> pd.DataFrame:
    return pd.read_sql("SELECT code, name, federal_district FROM regions "
                       "ORDER BY name", get_engine())


@st.cache_data(ttl=600)
def available_years() -> list[int]:
    df = pd.read_sql("SELECT DISTINCT year FROM calculated_metrics_region "
                     "ORDER BY year", get_engine())
    return df["year"].tolist()


@st.cache_data(ttl=600)
def region_metrics(year: int) -> pd.DataFrame:
    """Показатели уровня региона за год + объём продукции (для карты и карточек)."""
    q = """
        SELECT r.code, r.name, r.federal_district,
               m.kio_region, m.pe, m.kbe, m.mi,
               f.innov_prod
        FROM regions r
        LEFT JOIN calculated_metrics_region m
               ON m.region_code = r.code AND m.year = %(year)s
        LEFT JOIN fact_region f
               ON f.region_code = r.code AND f.year = %(year)s
        ORDER BY r.name
    """
    return pd.read_sql(q, get_engine(), params={"year": year})


@st.cache_data(ttl=600)
def region_metric_series(region_code: str) -> pd.DataFrame:
    """Динамика показателей одного региона по годам."""
    q = """
        SELECT year, kio_region, pe, kbe, mi
        FROM calculated_metrics_region
        WHERE region_code = %(rc)s
        ORDER BY year
    """
    return pd.read_sql(q, get_engine(), params={"rc": region_code})


@st.cache_data(ttl=600)
def region_raw(region_code: str) -> pd.DataFrame:
    """Сырьё региона по годам (продукция, затраты, патенты, субсидии, ВРП)."""
    q = """
        SELECT year, innov_prod, innov_cost, rnd_cost, patents, subsidy, vrp
        FROM fact_region
        WHERE region_code = %(rc)s
        ORDER BY year
    """
    return pd.read_sql(q, get_engine(), params={"rc": region_code})


@st.cache_data(ttl=600)
def national_totals(year: int) -> dict:
    """Сводные показатели по РФ за год для верхних карточек."""
    q = """
        SELECT
          SUM(innov_prod) AS innov_prod,
          SUM(innov_cost) AS innov_cost,
          SUM(patents)    AS patents,
          SUM(subsidy)    AS subsidy
        FROM fact_region WHERE year = %(year)s
    """
    row = pd.read_sql(q, get_engine(), params={"year": year}).iloc[0]
    kio = (row["innov_prod"] / row["innov_cost"]
           if row["innov_cost"] else None)
    return {"innov_prod": row["innov_prod"], "innov_cost": row["innov_cost"],
            "patents": row["patents"], "subsidy": row["subsidy"], "kio": kio}


# ─────────── запросы для страниц «Анализ» и «Решения» ───────────

@st.cache_data(ttl=600)
def metrics_region_okved(year: int) -> pd.DataFrame:
    """КИО, ИПО по региону×ОКВЭД за год + округ (для анализа и модели решений)."""
    q = """
        SELECT m.region_code, r.name AS region_name, r.federal_district,
               m.okved_code, m.kio, m.ipo
        FROM calculated_metrics m
        JOIN regions r ON r.code = m.region_code
        WHERE m.year = %(year)s
    """
    return pd.read_sql(q, get_engine(), params={"year": year})


@st.cache_data(ttl=600)
def kio_series_cell(region_code: str, okved_code: str) -> pd.DataFrame:
    """Ряд КИО одной ячейки регион×ОКВЭД по годам (для прогноза)."""
    q = """
        SELECT year, kio FROM calculated_metrics
        WHERE region_code = %(rc)s AND okved_code = %(ok)s AND kio IS NOT NULL
        ORDER BY year
    """
    return pd.read_sql(q, get_engine(), params={"rc": region_code, "ok": okved_code})


@st.cache_data(ttl=600)
def multipliers(year: int | None = None) -> pd.DataFrame:
    """Отраслевые мультипликаторы Леонтьева (по умолчанию — за последний год)."""
    eng = get_engine()
    if year is None:
        year = pd.read_sql("SELECT MAX(year) y FROM io_multiplier", eng).iloc[0]["y"]
    return pd.read_sql("SELECT okved_code, multiplier FROM io_multiplier "
                       "WHERE year = %(y)s ORDER BY okved_code",
                       eng, params={"y": int(year)}) if year is not None \
        else pd.DataFrame(columns=["okved_code", "multiplier"])


@st.cache_data(ttl=600)
def ahp_weights_table() -> pd.DataFrame:
    return pd.read_sql("SELECT criterion, weight, cr FROM ahp_weights", get_engine())


# ─────────── запросы для страницы «Администрирование» ───────────

@st.cache_data(ttl=60)
def table_counts() -> pd.DataFrame:
    tables = ["regions", "okved", "stg_observation", "fact_region_okved",
              "fact_region", "calculated_metrics", "calculated_metrics_region",
              "io_multiplier", "ahp_weights"]
    eng = get_engine()
    rows = []
    for t in tables:
        n = pd.read_sql(f"SELECT COUNT(*) c FROM {t}", eng).iloc[0]["c"]
        rows.append({"Таблица": t, "Строк": int(n)})
    return pd.DataFrame(rows)


@st.cache_data(ttl=60)
def etl_log(limit: int = 10) -> pd.DataFrame:
    return pd.read_sql(
        "SELECT id, source, status, rows_loaded, started_at, finished_at "
        "FROM etl_run ORDER BY id DESC LIMIT %(n)s",
        get_engine(), params={"n": limit})


def clear_cache():
    """Сброс кэша запросов (после пересчёта данных)."""
    st.cache_data.clear()
