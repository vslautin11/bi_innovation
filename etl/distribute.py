# -*- coding: utf-8 -*-
"""
Движок построения совместного среза «регион × ОКВЭД × год».

Обоснование (см. ВКР, раздел о наборах данных и ETL):
официальная статистика публикует показатели ЛИБО в разрезе регионов
(без отраслей), ЛИБО в разрезе видов деятельности (без регионов).
Двумерный срез «регион × ОКВЭД» в открытом доступе отсутствует, поэтому
он синтезируется методом пропорционального распределения: региональный
итог распределяется между отраслями пропорционально доле каждой отрасли
в соответствующем общероссийском показателе за тот же год.

Формула для показателя m, региона r, отрасли k, года t:

    X[r, k, t] = R[r, t] * ( I[k, t] / Σ_j I[j, t] )

где R[r, t] — региональный итог, I[k, t] — общероссийский отраслевой итог.

Свойство метода: сохраняется РЕГИОНАЛЬНАЯ маржа (Σ_k X[r,k,t] = R[r,t]).
Отраслевая маржа в общем случае не сохраняется — это известное ограничение
простого пропорционального распределения (в ВКР оговорено). Для одновременного
согласования обеих маржей предусмотрен метод RAS (biproportional / IPF),
см. distribute_biproportional().

Единый движок используется для ВСЕХ распределяемых показателей
(объём инновационной продукции, затраты на инновации, затраты на R&D,
субсидии, патенты), чтобы исключить разнобой в методике.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _industry_shares(industry_totals: pd.DataFrame,
                     okved_col: str,
                     year_col: str,
                     value_col: str) -> pd.DataFrame:
    """
    Доли отраслей в общероссийском показателе, по годам.
    Возвращает DataFrame [okved_col, year_col, 'share'], где сумма share
    внутри каждого года равна 1.
    """
    df = industry_totals[[okved_col, year_col, value_col]].copy()
    df[value_col] = df[value_col].fillna(0).clip(lower=0)

    year_totals = df.groupby(year_col)[value_col].transform("sum")
    # если по году сумма 0 — раскладываем равномерно, чтобы не делить на ноль
    n_by_year = df.groupby(year_col)[okved_col].transform("size")
    df["share"] = np.where(
        year_totals > 0,
        df[value_col] / year_totals,
        1.0 / n_by_year,
    )
    return df[[okved_col, year_col, "share"]]


def distribute_proportional(region_totals: pd.DataFrame,
                            industry_totals: pd.DataFrame,
                            value_col: str,
                            region_col: str = "region_code",
                            okved_col: str = "okved_code",
                            year_col: str = "year") -> pd.DataFrame:
    """
    Пропорциональное распределение региональных итогов по отраслям.

    Параметры
    ---------
    region_totals   : DataFrame [region_col, year_col, value_col]
        Итог по региону за год (что даёт региональный источник).
    industry_totals : DataFrame [okved_col, year_col, value_col]
        Общероссийский итог по отрасли за год (веса распределения).
    value_col       : имя столбца со значением показателя.

    Возврат
    -------
    DataFrame [region_col, okved_col, year_col, value_col] — синтезированный
    двумерный срез. Региональная маржа сохраняется точно.
    """
    shares = _industry_shares(industry_totals, okved_col, year_col, value_col)

    reg = region_totals[[region_col, year_col, value_col]].copy()
    reg[value_col] = reg[value_col].fillna(0)

    # декартово произведение регион × отрасль внутри каждого года через merge по году
    joint = reg.merge(shares, on=year_col, how="inner")
    joint[value_col] = (joint[value_col] * joint["share"]).round(4)

    return joint[[region_col, okved_col, year_col, value_col]]


def distribute_biproportional(region_totals: pd.Series,
                              industry_totals: pd.Series,
                              seed: pd.DataFrame | None = None,
                              max_iter: int = 1000,
                              tol: float = 1e-9) -> pd.DataFrame:
    """
    RAS / IPF-балансировка для ОДНОГО года: строит матрицу X[r, k], у которой
    ОДНОВРЕМЕННО совпадают и региональные суммы (region_totals по строкам),
    и отраслевые суммы (industry_totals по столбцам).

    Применять, когда доступны обе маржи и требуется их точное согласование
    (более строгий вариант, чем простое пропорциональное распределение).

    region_totals   : Series, индекс = region_code, значения = итог региона.
    industry_totals : Series, индекс = okved_code, значения = итог отрасли.
    seed            : стартовая матрица (regions × okveds); по умолчанию — единицы.
    """
    r = region_totals.astype(float)
    c = industry_totals.astype(float)

    # согласуем общий контроль: суммы маржей должны совпадать
    total_r, total_c = r.sum(), c.sum()
    if total_r <= 0 or total_c <= 0:
        raise ValueError("Нулевые или отрицательные суммы маржей")
    c = c * (total_r / total_c)  # масштабируем отраслевую маржу под региональную

    regions, okveds = list(r.index), list(c.index)
    if seed is None:
        X = np.ones((len(regions), len(okveds)))
    else:
        X = seed.reindex(index=regions, columns=okveds).fillna(0).values.astype(float)
        X[X <= 0] = 1e-12

    r_vec, c_vec = r.values, c.values
    for _ in range(max_iter):
        # строки → под региональную маржу
        row_sums = X.sum(axis=1)
        X *= (r_vec / np.where(row_sums == 0, 1, row_sums))[:, None]
        # столбцы → под отраслевую маржу
        col_sums = X.sum(axis=0)
        X *= (c_vec / np.where(col_sums == 0, 1, col_sums))[None, :]

        if (np.abs(X.sum(axis=1) - r_vec).max() < tol and
                np.abs(X.sum(axis=0) - c_vec).max() < tol):
            break

    return pd.DataFrame(X, index=regions, columns=okveds).round(4)


def validate_margins(joint: pd.DataFrame,
                     region_totals: pd.DataFrame,
                     value_col: str,
                     region_col: str = "region_code",
                     year_col: str = "year",
                     rtol: float = 1e-6) -> dict:
    """
    Проверка сохранения региональной маржи: Σ_k X[r,k,t] должно равняться R[r,t].
    Возвращает словарь с максимальным относительным отклонением и вердиктом.
    """
    got = (joint.groupby([region_col, year_col])[value_col].sum()
           .rename("got").reset_index())
    exp = region_totals.rename(columns={value_col: "exp"})
    m = got.merge(exp, on=[region_col, year_col], how="left")
    m["exp"] = m["exp"].fillna(0)
    denom = m["exp"].replace(0, np.nan)
    m["rel_err"] = (m["got"] - m["exp"]).abs() / denom
    max_err = float(m["rel_err"].max(skipna=True) or 0.0)
    return {"max_rel_err": max_err, "ok": max_err <= rtol, "n_cells": len(joint)}
