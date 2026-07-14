# -*- coding: utf-8 -*-
"""
Парсер субсидий (форма 7а «Гранты, субсидии, конкурсное финансирование»
статнаблюдения 2-наука) в «длинный» формат staging.

Файл за год — книга, где каждый лист назван кодом территории ОКАТО и содержит
разбивку субсидий по ОКВЭД для одного региона. Берём:
  • региональный итог  — строка «Всего по обследуемым видам» (код 101.АГ),
                          столбец 1 «Субсидии на финансовое обеспечение, всего»;
  • разбивку по разделам ОКВЭД (буквенные строки) — для витрины регион×ОКВЭД.

Значения в тысячах рублей → переводим в млн руб. (делим на 1000) для сопоставимости
с объёмом инновационной продукции. Скрытые по конфиденциальности ячейки («…»)
трактуются как отсутствующие, а не как ноль.

Год определяется по имени файла (…п_2022, …п2021 и т. п.).
"""
from __future__ import annotations

import re
import openpyxl
import pandas as pd

from etl.reference import RegionMatcher

TOTAL_CODE = "101.АГ"            # код строки «Всего по обследуемым видам»
VALUE_COL = 3                    # столбец 1 в разметке = 3-й столбец листа (A,B,затем 1)
CODE_COL = 2
NAME_COL = 1
THOUSANDS_TO_MLN = 1e-3

_CYR2LAT = str.maketrans("АВСЕНКМОРТХУ", "ABCEHKMOPTXY")


def _year_from_name(path: str) -> int | None:
    m = re.search(r"(20\d{2})", path)
    return int(m.group(1)) if m else None


def _section(code_s: str) -> str | None:
    s = str(code_s).strip().upper().translate(_CYR2LAT)
    return s if re.fullmatch(r"[A-U]", s) else None


def parse_subsidies(path: str, matcher: RegionMatcher,
                    year: int | None = None, unit: str = "млн руб.") -> pd.DataFrame:
    """
    Извлекает субсидии из файла формы 7а за один год.

    Возвращает DataFrame [indicator='subsidy', dim_type, region_code, okved_code,
    year, value, unit]:
      • dim_type='region'       — итог по региону;
      • dim_type='region_okved' — по разделам ОКВЭД внутри региона.
    """
    year = year or _year_from_name(path)
    if year is None:
        raise ValueError(f"Не удалось определить год из имени файла: {path}")

    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []

    for sheet in wb.sheetnames:
        if not (sheet.isdigit() and len(sheet) == 11):   # только листы-регионы (ОКАТО 11)
            continue
        code = matcher.match(sheet)
        if code is None:
            continue
        ws = wb[sheet]
        for r in range(6, ws.max_row + 1):
            c_code = ws.cell(r, CODE_COL).value
            if c_code is None:
                continue
            c_code = str(c_code).strip()
            v = ws.cell(r, VALUE_COL).value
            if not isinstance(v, (int, float)):
                continue
            val = float(v) * THOUSANDS_TO_MLN

            if c_code == TOTAL_CODE:
                rows.append({"indicator": "subsidy", "dim_type": "region",
                             "region_code": code, "okved_code": None,
                             "year": year, "value": val, "unit": unit})
            else:
                sec = _section(c_code)
                if sec:
                    rows.append({"indicator": "subsidy", "dim_type": "region_okved",
                                 "region_code": code, "okved_code": sec,
                                 "year": year, "value": val, "unit": unit})

    wb.close()
    return pd.DataFrame(rows)


def parse_subsidies_multi(paths: list[str], matcher: RegionMatcher) -> pd.DataFrame:
    """Объединяет субсидии за несколько лет (по одному файлу на год)."""
    frames = [parse_subsidies(p, matcher) for p in paths]
    return pd.concat([f for f in frames if not f.empty], ignore_index=True)
