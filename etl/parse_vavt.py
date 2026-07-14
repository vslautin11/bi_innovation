# -*- coding: utf-8 -*-
"""
Загрузка и разбор показателей портала data.vavt.ru в «длинный» формат staging.

Портал отдаёт данные POST-запросом к аналитическому API (эндпоинт
/vintage/panel). Структура ответа:
    {"observations": {"<регион>": [{"date": "YYYY-...", "obs": "<значение>"}, ...]}}

Параметры показателя (vintage_id, unit_id, p0, p1) определяются один раз через
перехват запроса на странице датасета (DevTools → Network). Ниже прописаны
идентификаторы для патентов и ВРП; расширяется добавлением записи в INDICATORS.

Функция загрузки (fetch_panel) требует сети; разбор (parse_panel) — нет,
поэтому логика разбора тестируется офлайн на образце ответа.
"""
from __future__ import annotations

import json
import re
import pandas as pd

from etl.reference import RegionMatcher

BASE = "https://data.vavt.ru/analytic/api/v1"

# vintage_id / unit_id / p0 пойманы через DevTools на странице датасета
INDICATORS = {
    "patents": {"name": "Выдано патентов на изобретения",
                "vintage_id": 418239, "unit_id": 148,
                "p0": "Выдано патентов на избретения", "p1": "*", "unit": "единиц"},
    "vrp": {"name": "Валовой региональный продукт",
            "vintage_id": 449511, "unit_id": 262,
            "p0": "*", "p1": None, "unit": "млн руб."},
}

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://data.vavt.ru",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/146.0 Safari/537.36"),
}


def fetch_panel(indicator: str) -> dict:
    """Загружает сырой JSON показателя с vavt (требует сети)."""
    import requests
    ind = INDICATORS[indicator]
    payload = {"vintage_id": ind["vintage_id"], "unit_id": ind["unit_id"], "p0": ind["p0"]}
    if ind.get("p1") is not None:
        payload["p1"] = ind["p1"]
    headers = dict(HEADERS)
    headers["Referer"] = (f"https://data.vavt.ru/ru/analytic_sets/dataset/"
                          f"{ind['vintage_id']}/table")
    r = requests.post(f"{BASE}/vintage/panel", headers=headers,
                      data=json.dumps(payload), timeout=120)
    r.raise_for_status()
    return r.json()


def parse_panel(data: dict, indicator: str, matcher: RegionMatcher,
                years: tuple[int, ...] = tuple(range(2017, 2025))) -> pd.DataFrame:
    """
    Разбирает JSON-ответ vavt в «длинный» формат staging (dim_type='region').

    Возвращает DataFrame [indicator, dim_type, region_code, okved_code, year, value, unit].
    Разбор не зависит от сети — тестируется на образце ответа.
    """
    unit = INDICATORS.get(indicator, {}).get("unit", "")
    rows: list[dict] = []
    for region_name, obs_list in data.get("observations", {}).items():
        code = matcher.match(region_name)
        if code is None:
            continue
        for obs in obs_list:
            m = re.match(r"(\d{4})", str(obs.get("date", "")))
            if not m:
                continue
            year = int(m.group(1))
            if year not in years:
                continue
            raw = obs.get("obs", "")
            try:
                val = float(str(raw).replace(",", ".").replace(" ", ""))
            except (TypeError, ValueError):
                continue
            rows.append({"indicator": indicator, "dim_type": "region",
                         "region_code": code, "okved_code": None,
                         "year": year, "value": val, "unit": unit})
    return pd.DataFrame(rows)


def collect_vavt(matcher: RegionMatcher,
                 indicators: tuple[str, ...] = ("patents", "vrp")) -> pd.DataFrame:
    """Полный сбор: загрузка + разбор по списку показателей (требует сети)."""
    frames = []
    for ind in indicators:
        data = fetch_panel(ind)
        frames.append(parse_panel(data, ind, matcher))
    return pd.concat([f for f in frames if not f.empty], ignore_index=True)
