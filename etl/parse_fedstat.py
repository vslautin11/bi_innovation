# -*- coding: utf-8 -*-
"""
Парсер выгрузок fedstat (инвестиции в основной капитал, среднесписочная
численность) в «длинный» формат staging.

Раскладка fedstat: блоки «регион», внутри — годы по строкам (столбцы A—регион,
B—год), а виды деятельности разложены по СТОЛБЦАМ. В шапке (строка 3) названия
ОКВЭД: ЗАГЛАВНЫМИ — разделы, строчными — подгруппы. Берём только столбцы-разделы
и относим их к буквам A..U по названию.

Эти показатели используются как априорная структурная матрица (seed) для
RAS-синтеза среза регион×ОКВЭД, поэтому нужен именно разрез регион×раздел×год.
"""
from __future__ import annotations

import re
import openpyxl
import pandas as pd

from etl.reference import INNOV_SECTIONS, RegionMatcher

# Сопоставление заглавных названий разделов fedstat с буквами ОКВЭД
_SECTION_BY_NAME = [
    ("A", ["СЕЛЬСК", "ЛЕСНОЕ ХОЗЯЙ"]),
    ("B", ["ДОБЫЧА ПОЛЕЗН"]),
    ("C", ["ОБРАБАТЫВАЮЩИЕ"]),
    ("D", ["ЭЛЕКТРИЧЕСК", "ГАЗОМ И ПАРОМ"]),
    ("E", ["ВОДОСНАБЖ"]),
    ("F", ["СТРОИТЕЛЬСТВО"]),
    ("G", ["ТОРГОВЛЯ"]),
    ("H", ["ТРАНСПОРТИРОВ"]),
    ("I", ["ГОСТИНИЦ"]),
    ("J", ["ИНФОРМАЦИИ И СВЯЗИ"]),
    ("K", ["ФИНАНСОВАЯ"]),
    ("L", ["НЕДВИЖИМ"]),
    ("M", ["ПРОФЕССИОНАЛЬНАЯ, НАУЧН"]),
    ("N", ["АДМИНИСТРАТИВНАЯ"]),
    ("O", ["ГОСУДАРСТВЕННОЕ УПРАВЛ"]),
    ("P", ["ОБРАЗОВАНИЕ"]),
    ("Q", ["ЗДРАВООХРАН"]),
    ("R", ["КУЛЬТУР"]),
    ("S", ["ПРОЧИХ ВИДОВ УСЛУГ"]),
    ("T", ["ДОМАШНИХ ХОЗЯЙСТВ"]),
    ("U", ["ЭКСТЕРРИТОРИ"]),
]


def _match_section(name: str) -> str | None:
    up = str(name).upper()
    if up != up.lower() and not any(ch.islower() for ch in str(name)):
        pass  # признак заглавной строки проверяется вызывающим кодом
    for sec, keys in _SECTION_BY_NAME:
        if all(k in up for k in keys):
            return sec
    return None


def _is_section_header(name: str) -> bool:
    """Заглавное название = раздел (в отличие от строчных подгрупп)."""
    s = str(name).strip()
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def parse_fedstat_seed(path: str, indicator: str,
                       matcher: RegionMatcher,
                       sheet: str = "Данные",
                       header_row: int = 3, first_data_row: int = 4,
                       region_col: int = 1, year_col: int = 2,
                       years: tuple[int, ...] = tuple(range(2017, 2025)),
                       unit: str = "") -> pd.DataFrame:
    """
    Извлекает seed-показатель в «длинный» формат (dim_type='region_okved').

    Возвращает DataFrame [indicator, dim_type, region_code, okved_code, year, value, unit].
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet]

    # столбцы-разделы: заглавные названия в шапке → буквы ОКВЭД
    section_cols: dict[int, str] = {}
    for c in range(region_col + 2, ws.max_column + 1):
        name = ws.cell(header_row, c).value
        if name and _is_section_header(name):
            sec = _match_section(name)
            if sec:
                section_cols[c] = sec

    rows: list[dict] = []
    current_region = None
    for r in range(first_data_row, ws.max_row + 1):
        rname = ws.cell(r, region_col).value
        if rname:
            current_region = matcher.match(rname)
        if current_region is None:
            continue
        y = ws.cell(r, year_col).value
        try:
            y = int(str(y).strip()[:4])
        except (TypeError, ValueError):
            continue
        if y not in years:
            continue
        for c, sec in section_cols.items():
            v = ws.cell(r, c).value
            if isinstance(v, (int, float)):
                rows.append({"indicator": indicator, "dim_type": "region_okved",
                             "region_code": current_region, "okved_code": sec,
                             "year": y, "value": float(v), "unit": unit})

    wb.close()
    return pd.DataFrame(rows)
