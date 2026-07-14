# -*- coding: utf-8 -*-
"""
Синтез двумерного среза регион×ОКВЭД×год методом RAS с априорной структурной
матрицей (seed).

Для каждого года:
  вход  — региональные итоги R[r] (проекция по регионам),
          отраслевые итоги I[k] (проекция по ОКВЭД),
          seed-матрица S[r,k] (структура из вспомогательного показателя);
  RAS   — балансирует S так, чтобы суммы по строкам дали R, по столбцам — I;
  выход — оценка X[r,k], согласованная с обеими маржами.

Разные показатели используют РАЗНЫЕ seed (продукция ← инвестиции, затраты ←
численность), поэтому синтезированный КИО = продукция/затраты не вырождается
в произведение регионального и отраслевого эффектов.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from etl.distribute import distribute_biproportional

TARGET_SECTIONS = ["A", "B", "C", "D", "E", "F", "H", "Q"]


def _proj(stg, indicator, dim):
    sub = stg[(stg["indicator"] == indicator) & (stg["dim_type"] == dim)]
    col = "region_code" if dim == "region" else "okved_code"
    return sub[[col, "year", "value"]].rename(columns={"value": "v"})


def synthesize_indicator(stg: pd.DataFrame, indicator: str, seed_indicator: str,
                         sections=TARGET_SECTIONS) -> pd.DataFrame:
    """
    Синтез региона×ОКВЭД для одного показателя по годам через RAS.

    stg            : staging (region-проекция и okved-проекция показателя +
                     region_okved-проекция seed_indicator).
    seed_indicator : показатель-структура (seed_invest / seed_headcount).

    Возвращает DataFrame [region_code, okved_code, year, <indicator>].
    """
    reg = _proj(stg, indicator, "region")
    okv = _proj(stg, indicator, "okved")
    seed = stg[stg["indicator"] == seed_indicator][
        ["region_code", "okved_code", "year", "value"]]

    okv = okv[okv["okved_code"].isin(sections)]
    seed = seed[seed["okved_code"].isin(sections)]

    out = []
    for year in sorted(reg["year"].unique()):
        R = reg[reg["year"] == year].groupby("region_code")["v"].sum()
        I = okv[okv["year"] == year].groupby("okved_code")["v"].sum()
        S = (seed[seed["year"] == year]
             .pivot_table(index="region_code", columns="okved_code",
                          values="value", aggfunc="sum"))
        if R.empty or I.empty or S.empty:
            continue

        # общие регионы (есть и в марже, и в seed) и целевые отрасли
        regions = [r for r in R.index if r in S.index]
        cols = [c for c in sections if c in I.index and c in S.columns]
        if not regions or not cols:
            continue

        R2 = R.reindex(regions).fillna(0)
        I2 = I.reindex(cols).fillna(0)
        S2 = S.reindex(index=regions, columns=cols).fillna(0)
        S2[S2 <= 0] = 1e-9                      # seed строго положителен для RAS

        # регионы без данных в марже исключаем (RAS требует ненулевую сумму строки)
        keep = R2[R2 > 0].index
        if len(keep) == 0:
            continue
        R2, S2 = R2.loc[keep], S2.loc[keep]

        X = distribute_biproportional(R2, I2, seed=S2)
        m = X.reset_index().melt(id_vars="index", var_name="okved_code",
                                 value_name=indicator).rename(columns={"index": "region_code"})
        m["year"] = year
        out.append(m)

    if not out:
        return pd.DataFrame(columns=["region_code", "okved_code", "year", indicator])
    res = pd.concat(out, ignore_index=True)
    res = (res.groupby(["region_code", "okved_code", "year"], as_index=False)[indicator]
           .sum())
    return res


def build_facts(stg: pd.DataFrame,
                seed_map: dict[str, str] | None = None) -> pd.DataFrame:
    """
    Собирает витрину fact_region_okved: синтезирует все базовые показатели
    и объединяет в один DataFrame.

    seed_map : какой seed использовать для каждого показателя
               (по умолчанию: продукция←инвестиции, затраты и НИОКР←численность).
    """
    seed_map = seed_map or {
        "innov_prod": "seed_invest",
        "innov_cost": "seed_headcount",
        "rnd_cost": "seed_headcount",
    }
    frames = []
    for ind, seed in seed_map.items():
        f = synthesize_indicator(stg, ind, seed)
        if not f.empty:
            frames.append(f.set_index(["region_code", "okved_code", "year"]))

    fact = pd.concat(frames, axis=1).reset_index()
    fact["method"] = "ras"
    return fact
