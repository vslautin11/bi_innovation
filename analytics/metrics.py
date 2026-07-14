# -*- coding: utf-8 -*-
"""
Расчёт авторских показателей инновационной активности.

Каждый показатель считается на той единице наблюдения, на которой он
содержательно определён (см. обсуждение уровней в ВКР):

  Уровень регион × ОКВЭД × год:
    КИО  — коэффициент инновационной отдачи = инновац. продукция / затраты
    ИПО  — индекс проседания ОКВЭД = КИО отрасли / средний КИО по РФ × 100 %

  Уровень регион × год:
    ПЭ   — патентная эффективность = патенты / внутренние затраты на НИОКР
    КБЭ  — коэффициент бюджетной эффективности = Δ инновац. продукции / субсидии
    МИ   — мультипликатор инноваций = Δ ВРП / затраты на инновации
    КИО_региона — агрегированный КИО региона (для карты «Обзора»)

ИПО опирается на средний по РФ КИО ЗА ТОТ ЖЕ ГОД; используется медиана как
устойчивая к выбросам мера центра (обосновано в ВКР).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

IPO_THRESHOLD = 70.0   # порог проседания, %

# Порог значимости: КИО не рассчитывается, если синтезированные продукция или
# затраты ниже порога (отношение двух малых оценок неустойчиво). Ячейка получает
# NaN и трактуется как «недостаточно данных», а не искажает анализ выбросом.
SIGNIFICANCE_THRESHOLD = 5.0   # млн руб.


# ─────────── уровень регион × ОКВЭД ───────────

def calc_kio(fact: pd.DataFrame, threshold: float = SIGNIFICANCE_THRESHOLD) -> pd.Series:
    """
    КИО = инновац. продукция / затраты на инновации.
    Ниже порога значимости по любой из величин — NaN.
    """
    prod = fact["innov_prod"]
    cost = fact["innov_cost"]
    significant = (prod >= threshold) & (cost >= threshold)
    kio = prod / cost.replace(0, np.nan)
    return kio.where(significant).rename("kio")


def calc_ipo(fact: pd.DataFrame, kio: pd.Series, center: str = "median") -> pd.Series:
    """
    ИПО = КИО отрасли в регионе / средний КИО по РФ за тот же год × 100 %.
    Эталон — по отрасли и году (насколько отрасль в регионе отстаёт от той же
    отрасли по стране).
    """
    df = fact[["okved_code", "year"]].copy()
    df["kio"] = kio.values
    agg = "median" if center == "median" else "mean"
    ref = df.groupby(["okved_code", "year"])["kio"].transform(agg)
    return (df["kio"] / ref.replace(0, np.nan) * 100).rename("ipo")


def calc_metrics_region_okved(fact: pd.DataFrame) -> pd.DataFrame:
    """Показатели уровня регион × ОКВЭД: КИО, ИПО, признак проседания."""
    out = fact[["region_code", "okved_code", "year"]].copy()
    out["kio"] = calc_kio(fact).values
    out["ipo"] = calc_ipo(fact, out["kio"]).values
    out["sagging"] = out["ipo"] < IPO_THRESHOLD
    return out


# ─────────── уровень регион × год ───────────

def calc_pe(reg: pd.DataFrame) -> pd.Series:
    """ПЭ = выданные патенты / внутренние затраты на НИОКР (региона)."""
    rnd = reg["rnd_cost"].replace(0, np.nan)
    return (reg["patents"] / rnd).rename("pe")


def calc_kbe(reg: pd.DataFrame) -> pd.Series:
    """
    КБЭ = прирост инновационной продукции региона / субсидии региона.
    Прирост — год к году внутри региона; без субсидий — NaN.
    """
    df = reg.sort_values(["region_code", "year"]).copy()
    df["prod_prev"] = df.groupby("region_code")["innov_prod"].shift(1)
    delta = df["innov_prod"] - df["prod_prev"]
    subsidy = df["subsidy"].replace(0, np.nan)
    return (delta / subsidy).rename("kbe")


def calc_mi(reg: pd.DataFrame) -> pd.Series:
    """МИ = прирост ВРП региона / затраты на инновации региона."""
    delta_vrp = reg["vrp"] * reg["vrp_growth"]
    cost = reg["innov_cost"].replace(0, np.nan)
    return (delta_vrp / cost).rename("mi")


def calc_metrics_region(reg: pd.DataFrame) -> pd.DataFrame:
    """
    Показатели уровня региона. reg — витрина региона за годы со столбцами:
    innov_prod, innov_cost, rnd_cost, patents, subsidy, vrp, vrp_growth.
    """
    df = reg.sort_values(["region_code", "year"]).copy()
    out = df[["region_code", "year"]].copy()
    out["pe"] = calc_pe(df).values
    out["kbe"] = calc_kbe(df).values
    out["mi"] = calc_mi(df).values
    out["kio_region"] = (df["innov_prod"] / df["innov_cost"].replace(0, np.nan)).values
    return out


def region_totals_from_fact(fact: pd.DataFrame) -> pd.DataFrame:
    """Сводит витрину регион×ОКВЭД к региональным итогам innov_prod/innov_cost/rnd_cost."""
    return (fact.groupby(["region_code", "year"])[["innov_prod", "innov_cost", "rnd_cost"]]
            .sum().reset_index())
