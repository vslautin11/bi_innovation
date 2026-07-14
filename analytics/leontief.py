# -*- coding: utf-8 -*-
"""
Парсер базовых таблиц «затраты-выпуск» Росстата и построение модели Леонтьева.

Источник: файлы вида baz_tzv-YYYY.xlsx, лист «Симм ТЗВ» — симметричная таблица
«затраты-выпуск» (продукт × продукт, ОКПД2), публикуется раз в пять лет.

Реализуемые величины (см. ВКР, формула 1.6):
    A = Z · diag(X)^(-1)        — матрица прямых затрат
    L = (I − A)^(-1)            — матрица полных затрат (обратная Леонтьева)
    m_j = Σ_i L[i, j]           — отраслевой мультипликатор (сумма столбца)

Контроль корректности: Росстат публикует на листе «КПЗ» собственные
коэффициенты полных затрат. Рассчитанная матрица L сверяется с ними.
"""
from __future__ import annotations

import numpy as np
import openpyxl
import pandas as pd

# Разметка листа «Симм ТЗВ» (одинакова для 2016 и 2021)
ROW_FIRST_PRODUCT = 5      # первая строка продукта (№ 001)
COL_FIRST_INDUSTRY = 4     # первый столбец отрасли (№ 001)
ROW_HDR_CODE = 3           # строка с кодами ОКПД2 (шапка столбцов)
ROW_HDR_NUM = 4            # строка с номерами отраслей
COL_CODE = 2               # столбец с кодами ОКПД2 (шапка строк)
COL_NAME = 3               # столбец с наименованием


def _find_row(ws, marker: str, col: int = 2, upto: int = 200) -> int:
    """Ищет строку по коду в служебном столбце (например, 'P1')."""
    for r in range(1, min(ws.max_row, upto) + 1):
        v = ws.cell(r, col).value
        if v is not None and str(v).strip() == marker:
            return r
    raise ValueError(f"Не найдена строка с маркером {marker!r}")


def _num(v) -> float:
    """Числовое значение ячейки; прочерки и многоточия → 0."""
    if isinstance(v, (int, float)):
        return float(v)
    return 0.0


def parse_symmetric_table(path: str, sheet: str = "Симм ТЗВ") -> dict:
    """
    Читает симметричную таблицу и возвращает:
        Z       — матрица промежуточного потребления (n × n), DataFrame
        X       — валовой выпуск отраслей (n), Series
        codes   — коды ОКПД2 отраслей
        names   — наименования
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet]

    row_output = _find_row(ws, "P1")            # «Выпуск отраслей в основных ценах»
    row_total = _find_row(ws, "TOTAL")          # «ИТОГО промежуточное потребление»

    # Коды/названия отраслей по шапке столбцов
    codes, names, cols = [], [], []
    c = COL_FIRST_INDUSTRY
    while c <= ws.max_column:
        code = ws.cell(ROW_HDR_CODE, c).value
        if code is None or str(code).strip() in ("TOTAL", ""):
            break
        codes.append(str(code).strip())
        names.append(str(ws.cell(2, c).value or "").strip())
        cols.append(c)
        c += 1
    n = len(cols)

    # Строки продуктов: берём ровно n строк, начиная с первой
    rows = list(range(ROW_FIRST_PRODUCT, ROW_FIRST_PRODUCT + n))
    row_codes = [str(ws.cell(r, COL_CODE).value or "").strip() for r in rows]
    if row_codes != codes:
        mism = [(i, a, b) for i, (a, b) in enumerate(zip(row_codes, codes)) if a != b]
        raise ValueError(f"Строки и столбцы не совпадают, расхождений: {len(mism)}; "
                         f"первое: {mism[:1]}")

    Z = np.array([[_num(ws.cell(r, cc).value) for cc in cols] for r in rows], dtype=float)
    X = np.array([_num(ws.cell(row_output, cc).value) for cc in cols], dtype=float)
    inter = np.array([_num(ws.cell(row_total, cc).value) for cc in cols], dtype=float)
    wb.close()

    return {
        "Z": pd.DataFrame(Z, index=codes, columns=codes),
        "X": pd.Series(X, index=codes),
        "intermediate": pd.Series(inter, index=codes),
        "names": pd.Series(names, index=codes),
        "n": n,
    }


def direct_coefficients(Z: pd.DataFrame, X: pd.Series) -> pd.DataFrame:
    """A = Z · diag(X)^(-1);  a_ij = z_ij / X_j (затраты i на единицу выпуска j)."""
    Xs = X.replace(0, np.nan)
    A = Z.div(Xs, axis=1).fillna(0.0)
    return A


def leontief_inverse(A: pd.DataFrame) -> pd.DataFrame:
    """L = (I − A)^(-1). Проверяется продуктивность матрицы."""
    n = A.shape[0]
    I = np.eye(n)
    M = I - A.values
    # Условие продуктивности Хокинса–Саймона: спектральный радиус A < 1
    rho = np.max(np.abs(np.linalg.eigvals(A.values)))
    if rho >= 1:
        raise ValueError(f"Матрица A непродуктивна: спектральный радиус {rho:.4f} ≥ 1")
    L = np.linalg.inv(M)
    return pd.DataFrame(L, index=A.index, columns=A.columns), rho


def multipliers(L: pd.DataFrame) -> pd.Series:
    """Отраслевой мультипликатор = сумма столбца матрицы полных затрат."""
    return L.sum(axis=0)


def parse_kpz(path: str, sheet: str = "КПЗ") -> pd.DataFrame | None:
    """
    Читает опубликованные Росстатом коэффициенты полных затрат — эталон для сверки.
    Разметка листа отличается от «Симм ТЗВ», поэтому ищем шапку эвристически.
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet]
    # ищем строку заголовка с номерами столбцов 001, 002...
    hdr_row = None
    for r in range(1, 12):
        vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, 8)]
        if "001" in vals:
            hdr_row = r
            break
    if hdr_row is None:
        wb.close()
        return None
    col0 = next(c for c in range(1, 8)
                if str(ws.cell(hdr_row, c).value or "").strip() == "001")
    codes = []
    c = col0
    while c <= ws.max_column:
        v = ws.cell(hdr_row, c).value
        if v is None or not str(v).strip().isdigit():
            break
        codes.append(str(v).strip())
        c += 1
    rows = list(range(hdr_row + 1, hdr_row + 1 + len(codes)))
    M = np.array([[_num(ws.cell(r, cc).value)
                   for cc in range(col0, col0 + len(codes))] for r in rows])
    wb.close()
    return pd.DataFrame(M, index=codes, columns=codes)
