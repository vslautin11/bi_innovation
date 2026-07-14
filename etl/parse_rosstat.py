# -*- coding: utf-8 -*-
"""
Парсеры Excel-файлов Росстата (объём инновационной продукции, затраты на
инновационную деятельность, внутренние затраты на НИОКР) в единый «длинный»
формат staging.

Файлы Росстата устроены единообразно: показатель приводится и по регионам
(один лист), и по видам деятельности (другой лист). Внутри листа несколько
блоков-столбцов (например, «отгружено всего» и «в том числе инновационные
товары»), каждый со своим набором лет. Нужный блок находится по ключевому
слову в подзаголовке, а не по фиксированному номеру столбца, — это устойчиво
к сдвигам разметки между файлами и годами.
"""
from __future__ import annotations

import re
import openpyxl
import pandas as pd

from etl.reference import RegionMatcher, division_to_section


def _clean_year(v) -> int | None:
    """'202211)' → 2022; 2019 → 2019; прочее → None."""
    if v is None:
        return None
    m = re.match(r"(\d{4})", str(v).strip())
    return int(m.group(1)) if m else None


def _find_block_start(ws, header_row: int, keyword: str) -> int | None:
    """Первый столбец блока, чей подзаголовок содержит ключевое слово."""
    key = keyword.lower()
    for c in range(1, ws.max_column + 1):
        v = ws.cell(header_row, c).value
        if v and key in str(v).lower().replace("\n", " "):
            return c
    return None


def _accumulate(acc: dict[int, float], vals: dict[int, float]) -> None:
    """Прибавляет значения по годам к аккумулятору."""
    for y, v in vals.items():
        acc[y] = acc.get(y, 0.0) + v


# Кириллические буквы-омоглифы → латиница (разделы ОКВЭД встречаются в обоих начертаниях)
_CYR2LAT = str.maketrans("АВСЕНКМОРТХУ", "ABCEHKMOPTXY")


def _section_letter(code_s: str) -> str | None:
    """Нормализует букву раздела (латиница/кириллица) к латинскому A..U."""
    s = code_s.strip().upper().translate(_CYR2LAT)
    return s if re.fullmatch(r"[A-U]", s) else None


def _year_columns(ws, year_row: int, start_col: int) -> dict[int, int]:
    """Столбцы года начиная со start_col до первого разрыва/повтора."""
    out: dict[int, int] = {}
    for c in range(start_col, ws.max_column + 1):
        y = _clean_year(ws.cell(year_row, c).value)
        if y is None:
            break
        if y in out:
            break
        out[y] = c
    return out


def _block_or_first_year(ws, header_row: int, keyword: str | None,
                         year_row: int, min_col: int = 2) -> int | None:
    """Начало блока по ключевому слову; если keyword=None — первый столбец с годом."""
    if keyword:
        return _find_block_start(ws, header_row, keyword)
    for c in range(min_col, ws.max_column + 1):
        if _clean_year(ws.cell(year_row, c).value) is not None:
            return c
    return None


def parse_rosstat_indicator(path: str, indicator: str,
                            region_sheet: str, okved_sheet: str,
                            block_keyword: str | None,
                            matcher: RegionMatcher,
                            region_name_col: int = 1,
                            okved_code_col: int = 2,
                            header_row: int = 6,
                            region_year_row: int = 7, okved_year_row: int = 8,
                            years: tuple[int, ...] = tuple(range(2017, 2025)),
                            unit: str = "млн руб.") -> pd.DataFrame:
    """
    Извлекает показатель из файла Росстата в «длинный» формат staging.

    block_keyword : ключевое слово нужного блока столбцов (например, 'инноваци');
                    None — если на листе один блок и годы идут сразу.

    Возвращает DataFrame
        [indicator, dim_type, region_code, okved_code, year, value, unit].
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []

    # ── проекция по регионам ──
    ws = wb[region_sheet]
    start = _block_or_first_year(ws, header_row, block_keyword, region_year_row)
    if start is None:
        raise ValueError(f"{path}/{region_sheet}: блок '{block_keyword}' не найден")
    ycols = _year_columns(ws, region_year_row, start)
    for r in range(region_year_row + 1, ws.max_row + 1):
        name = ws.cell(r, region_name_col).value
        if not name:
            continue
        code = matcher.match(name)
        if code is None:
            continue
        for y in years:
            if y not in ycols:
                continue
            v = ws.cell(r, ycols[y]).value
            if isinstance(v, (int, float)):
                rows.append({"indicator": indicator, "dim_type": "region",
                             "region_code": code, "okved_code": None,
                             "year": y, "value": float(v), "unit": unit})

    # ── проекция по ОКВЭД (строки уровня раздела A..U либо свёртка подразделов) ──
    ws = wb[okved_sheet]
    start = _block_or_first_year(ws, header_row, block_keyword, okved_year_row)
    if start is None:
        raise ValueError(f"{path}/{okved_sheet}: блок '{block_keyword}' не найден")
    ycols = _year_columns(ws, okved_year_row, start)

    section_letter: dict[str, dict[int, float]] = {}    # раздел-буква → {год: значение}
    division_rows: dict[str, dict[int, float]] = {}      # сумма ПОДРАЗДЕЛОВ (NN)
    group_rows: dict[str, dict[int, float]] = {}         # сумма ГРУПП (NN.N…)
    for r in range(okved_year_row + 1, ws.max_row + 1):
        code_raw = ws.cell(r, okved_code_col).value
        if not code_raw:
            continue
        code_s = str(code_raw).strip()
        vals = {y: ws.cell(r, ycols[y]).value for y in years if y in ycols}
        vals = {y: float(v) for y, v in vals.items() if isinstance(v, (int, float))}
        if not vals:
            continue
        letter = _section_letter(code_s)
        if letter:                                                  # строка раздела
            section_letter[letter] = vals
        elif re.fullmatch(r"\d{2}", code_s):                        # подраздел NN
            sec = division_to_section(code_s)
            if sec:
                _accumulate(division_rows.setdefault(sec, {}), vals)
        elif re.match(r"\d{2}\.\d", code_s):                        # группа NN.N
            sec = division_to_section(code_s)
            if sec:
                _accumulate(group_rows.setdefault(sec, {}), vals)

    # Приоритет: строка-раздел → сумма подразделов → сумма групп.
    # Уровни не смешиваются, поэтому двойного счёта нет.
    for sec in set(section_letter) | set(division_rows) | set(group_rows):
        vals = (section_letter.get(sec)
                or division_rows.get(sec)
                or group_rows.get(sec, {}))
        for y, v in vals.items():
            rows.append({"indicator": indicator, "dim_type": "okved",
                         "region_code": None, "okved_code": sec,
                         "year": y, "value": v, "unit": unit})

    wb.close()
    return pd.DataFrame(rows)


def parse_vrp_regional(path: str, matcher, unit: str = "млн руб.",
                       years=tuple(range(2016, 2025))):
    """
    Парсер ВРП/ВДС по регионам из файла Росстата (лист на год: «2.YYYY»,
    столбец A — регион, столбец B — валовая добавленная стоимость, тыс. руб).

    Возвращает «длинный» staging [indicator='vrp', dim_type='region',
    region_code, okved_code=None, year, value(млн руб), unit].
    Заменяет ВРП из vavt: покрывает 2016–2024 в текущих ценах.
    """
    import re as _re
    wb = openpyxl.load_workbook(path, data_only=True)
    rows = []
    for sheet in wb.sheetnames:
        m = _re.search(r"(20\d{2})", sheet)
        if not m:
            continue
        year = int(m.group(1))
        if year not in years:
            continue
        ws = wb[sheet]
        for r in range(1, ws.max_row + 1):
            name = ws.cell(r, 1).value
            val = ws.cell(r, 2).value
            if not name or not isinstance(val, (int, float)):
                continue
            s = str(name).strip()
            # пропускаем агрегаты
            if "Федерация" in s or "федеральный округ" in s.lower():
                continue
            code = matcher.match(s)
            if code is None:
                continue
            rows.append({"indicator": "vrp", "dim_type": "region",
                         "region_code": code, "okved_code": None,
                         "year": year, "value": float(val) / 1000.0, "unit": unit})
    wb.close()
    return pd.DataFrame(rows)
