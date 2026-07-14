# -*- coding: utf-8 -*-
"""
Модель поддержки принятия решений: распределение бюджета поддержки.

Двухэтапная схема, вытекающая из уровней наблюдения показателей:

  Этап 1 (между регионами). К распределению допускаются только регионы,
  нуждающиеся в поддержке — имеющие хотя бы одну проседающую отрасль
  (ИПО < порога). Между допущенными бюджет делится пропорционально их
  эффективности: критерии регионального уровня — КБЭ, МИ, ПЭ — характеризуют
  способность региона превращать бюджетные средства, инновационные затраты и
  исследования в результат. Так сочетаются адресность (поддерживаем нуждающихся)
  и экономическая эффективность (среди нуждающихся — по отдаче). Регион без
  проседающих отраслей поддержку не получает: она ему не требуется.

  Этап 2 (внутри региона, между отраслями). Критерии отраслевого уровня —
  ИПО (глубина проседания), прогноз КИО (динамика), мультипликатор
  Леонтьева (межотраслевой эффект) — формируют РППО, по которому лимит
  региона делится между видами экономической деятельности.

Каждый показатель применяется на той единице наблюдения, на которой он
определён: КБЭ и МИ не различают отрасли внутри региона, а ИПО и
мультипликатор не определены на уровне региона в целом.

Ожидаемый эффект вложения оценивается как
    Э[r, k] = S[r, k] · КБЭ[r] · m[k],
где S — субсидия, КБЭ — отдача бюджетного рубля в регионе,
m — мультипликатор полных затрат отрасли (модель Леонтьева).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from analytics.mcda import ahp_weights, build_comparison_matrix, saw, topsis, rank_agreement

# Суждения по шкале Саати (согласованность проверяется при расчёте)
REGION_JUDGEMENTS = {("КБЭ", "МИ"): 3, ("КБЭ", "ПЭ"): 5, ("МИ", "ПЭ"): 3}
REGION_CRITERIA = ["КБЭ", "МИ", "ПЭ"]
REGION_DIRECTIONS = {"КБЭ": "benefit", "МИ": "benefit", "ПЭ": "benefit"}

OKVED_JUDGEMENTS = {("ИПО", "Прогноз"): 3, ("ИПО", "Мультипликатор"): 2,
                    ("Мультипликатор", "Прогноз"): 2}
OKVED_CRITERIA = ["ИПО", "Прогноз", "Мультипликатор"]
# ИПО и прогноз — cost-критерии: чем ниже, тем острее потребность в поддержке
OKVED_DIRECTIONS = {"ИПО": "cost", "Прогноз": "cost", "Мультипликатор": "benefit"}

IPO_THRESHOLD = 70.0   # порог отнесения отрасли к проседающим, %


def criteria_weights(criteria: list[str], judgements: dict) -> dict:
    """Веса критериев по AHP с проверкой согласованности."""
    M = build_comparison_matrix(criteria, judgements)
    res = ahp_weights(M)
    if not res["consistent"]:
        raise ValueError(f"Суждения несогласованны: CR={res['cr']:.4f} ≥ 0.10")
    return res


def eligible_regions(ipo_by_region: dict[str, pd.Series],
                     threshold: float = IPO_THRESHOLD) -> list[str]:
    """
    Регионы, допущенные к распределению бюджета (вариант B): имеющие хотя бы
    одну проседающую отрасль (ИПО < threshold). Остальные в поддержке не
    нуждаются и в этап 1 не входят.

    ipo_by_region : {код региона: Series ИПО по отраслям}.
    """
    out = []
    for rc, ipo in ipo_by_region.items():
        s = pd.Series(ipo).dropna()
        if len(s) and (s < threshold).any():
            out.append(rc)
    return out


def allocate_regions(reg_metrics: pd.DataFrame, budget: float,
                     scenario: float = 1.0,
                     eligible: list[str] | None = None) -> pd.DataFrame:
    """
    Этап 1: лимиты бюджета по регионам.

    reg_metrics : DataFrame [КБЭ, МИ, ПЭ], индекс — код региона.
    eligible    : список допущенных регионов (вариант B). Если задан, бюджет
                  делится только между ними; недопущенные получают лимит 0.
    scenario    : сценарный коэффициент бюджета.
    """
    w = criteria_weights(REGION_CRITERIA, REGION_JUDGEMENTS)
    X = reg_metrics[REGION_CRITERIA].astype(float)
    if eligible is not None:
        X = X.loc[[r for r in X.index if r in set(eligible)]]
    priority = saw(X, w["weights"], REGION_DIRECTIONS)

    total = budget * scenario
    limit = total * priority / priority.sum()

    out = pd.DataFrame({"приоритет": priority.round(6), "лимит": limit.round(4)})
    out.attrs["cr"] = w["cr"]
    out.attrs["weights"] = w["weights"].to_dict()
    out.attrs["eligible_count"] = len(X)
    return out


def allocate_okveds(okved_metrics: pd.DataFrame, region_limit: float) -> pd.DataFrame:
    """
    Этап 2: распределение лимита региона между отраслями.

    okved_metrics : DataFrame [ИПО, Прогноз, Мультипликатор], индекс — код ОКВЭД.
    """
    w = criteria_weights(OKVED_CRITERIA, OKVED_JUDGEMENTS)
    X = okved_metrics[OKVED_CRITERIA].astype(float)

    # РППО и контрольный рейтинг считаются по ВСЕМ отраслям (для анализа),
    rppo = saw(X, w["weights"], OKVED_DIRECTIONS)
    ctrl = topsis(X, w["weights"], OKVED_DIRECTIONS)

    # …но субсидию получают ТОЛЬКО проседающие отрасли (ИПО < порога), как в ВКР.
    sagging = X["ИПО"] < IPO_THRESHOLD
    rppo_alloc = rppo.where(sagging, 0.0)
    denom = rppo_alloc.sum()
    if denom > 0:
        subsidy = region_limit * rppo_alloc / denom
    else:
        # в регионе нет проседающих отраслей — лимит не распределяется
        subsidy = pd.Series(0.0, index=X.index)

    out = pd.DataFrame({
        "ИПО": X["ИПО"].round(2),
        "РППО": rppo.round(6),
        "РППО_topsis": ctrl.round(6),
        "субсидия": subsidy.round(4),
        "проседает": sagging,
    })
    out.attrs["cr"] = w["cr"]
    out.attrs["rank_agreement"] = rank_agreement(rppo, ctrl)
    out.attrs["weights"] = w["weights"].to_dict()
    return out


def allocate(reg_metrics: pd.DataFrame,
             okved_metrics: dict[str, pd.DataFrame],
             multipliers: pd.Series,
             budget: float,
             scenario: float = 1.0) -> pd.DataFrame:
    """
    Полное двухэтапное распределение.

    okved_metrics : {код региона: DataFrame [ИПО, Прогноз]} — мультипликатор
                    добавляется из общероссийской модели Леонтьева.
    multipliers   : Series мультипликаторов по ОКВЭД (одинаковы для всех регионов).

    Возвращает плоскую таблицу с субсидиями и ожидаемым эффектом.
    """
    regions = allocate_regions(reg_metrics, budget, scenario)

    rows = []
    for r, lim in regions["лимит"].items():
        m = okved_metrics[r].copy()
        m["Мультипликатор"] = multipliers.reindex(m.index)
        if m["Мультипликатор"].isna().any():
            missing = m.index[m["Мультипликатор"].isna()].tolist()
            raise ValueError(f"Нет мультипликатора для ОКВЭД {missing}")

        a = allocate_okveds(m, lim)
        kbe = float(reg_metrics.loc[r, "КБЭ"])
        for k in a.index:
            rows.append({
                "region_code": r,
                "okved_code": k,
                "ИПО": a.loc[k, "ИПО"],
                "РППО": a.loc[k, "РППО"],
                "РППО_topsis": a.loc[k, "РППО_topsis"],
                "проседает": bool(a.loc[k, "проседает"]),
                "субсидия": a.loc[k, "субсидия"],
                # ожидаемый прирост инновационной продукции
                "ожидаемый_эффект": round(
                    a.loc[k, "субсидия"] * kbe * multipliers[k], 4),
            })

    df = pd.DataFrame(rows)
    df.attrs["budget"] = budget * scenario
    df.attrs["cr_region"] = regions.attrs["cr"]
    return df
