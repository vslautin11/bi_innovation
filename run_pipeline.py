# -*- coding: utf-8 -*-
"""
Оркестратор конвейера BI-системы.

Одна команда собирает всю базу заново:
    python run_pipeline.py            # полный прогон с записью в PostgreSQL
    python run_pipeline.py --dry-run  # сборка без БД, только отчёт (проверка данных)

Этапы: справочники → парсеры источников → staging → синтез витрин →
показатели → модель Леонтьева → веса AHP → запись в БД.

Логика сборки данных (assemble_*) не зависит от БД и не импортирует SQLAlchemy,
поэтому --dry-run работает даже там, где база не поднята.
"""
from __future__ import annotations

import sys as _sys
try:
    _sys.stdout.reconfigure(encoding="utf-8")
    _sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import sys
import numpy as np
import pandas as pd

from etl import config as C
from etl.reference import (load_region_reference, load_okato_directory_multi,
                           RegionMatcher, INNOV_SECTIONS)
from etl.parse_rosstat import parse_rosstat_indicator
from etl.parse_fedstat import parse_fedstat_seed
from etl.parse_subsidy import parse_subsidies
from etl.synthesize import build_facts, TARGET_SECTIONS
from analytics.metrics import (calc_metrics_region_okved, calc_metrics_region)
from analytics import leontief as leo
from analytics.mcda import build_comparison_matrix, ahp_weights
from analytics.decision import (REGION_CRITERIA, REGION_JUDGEMENTS,
                                OKVED_CRITERIA, OKVED_JUDGEMENTS)


def build_matcher() -> RegionMatcher:
    ref = load_region_reference(C.GEOJSON)
    okato = load_okato_directory_multi([C.path(f) for f in C.SUBSIDY_OKATO_DIRS])
    return RegionMatcher(ref, okato_map=okato), ref


# ─────────────────── сборка staging ───────────────────

def assemble_staging(matcher, report: dict, with_vavt: bool = True) -> pd.DataFrame:
    frames = []

    for ind, fname, rs, os_, block, ry, oy in C.ROSSTAT_INDICATORS:
        df = parse_rosstat_indicator(C.path(fname), ind, rs, os_, block, matcher,
                                     region_year_row=ry, okved_year_row=oy,
                                     years=C.YEARS)
        frames.append(df)
        report[ind] = {"строк": len(df),
                       "регионов": df[df.dim_type == "region"].region_code.nunique(),
                       "разделов": df[df.dim_type == "okved"].okved_code.nunique()}

    for ind, fname in C.FEDSTAT_SEEDS:
        df = parse_fedstat_seed(C.path(fname), ind, matcher, years=C.YEARS)
        frames.append(df)
        report[ind] = {"строк": len(df), "регионов": df.region_code.nunique(),
                       "разделов": df.okved_code.nunique()}

    for fname in C.SUBSIDY_FILES:
        df = parse_subsidies(C.path(fname), matcher)
        frames.append(df)
        yr = df.year.iloc[0] if len(df) else "?"
        report[f"subsidy_{yr}"] = {"строк": len(df),
                                   "регионов": df.region_code.nunique()}

    # ВРП по регионам из файла Росстата (2016–2024, текущие цены) — источник МИ
    from etl.parse_rosstat import parse_vrp_regional
    vrp = parse_vrp_regional(C.path(C.VRP_FILE), matcher)
    frames.append(vrp)
    report["vrp"] = {"строк": len(vrp), "регионов": vrp.region_code.nunique(),
                     "годы": f"{int(vrp.year.min())}–{int(vrp.year.max())}" if len(vrp) else "—"}

    if with_vavt:
        try:
            from etl.parse_vavt import collect_vavt
            df = collect_vavt(matcher, C.VAVT_INDICATORS)
            frames.append(df)
            for ind in C.VAVT_INDICATORS:
                sub = df[df.indicator == ind]
                report[ind] = {"строк": len(sub), "регионов": sub.region_code.nunique()}
        except Exception as e:
            report["vavt"] = {"ОШИБКА": f"{type(e).__name__}: {e} "
                              "(патенты/ВРП не загружены — ПЭ/МИ будут пустыми)"}

    stg = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    stg = stg[["indicator", "dim_type", "region_code", "okved_code",
               "year", "value", "unit"]]
    stg["source"] = stg["indicator"].map(_source_of)

    # Свёртка дублей по ключу уникальности staging: источники с детальным ОКВЭД
    # агрегируются к букве раздела, порождая строки с одинаковым ключом. Значения
    # суммируются (это части одного раздела), unit берётся первым.
    key = ["source", "indicator", "dim_type", "region_code", "okved_code", "year"]
    before = len(stg)
    stg = (stg.groupby(key, dropna=False, as_index=False)
           .agg({"value": "sum", "unit": "first"}))
    report["_dedup"] = {"было": before, "стало": len(stg),
                        "свёрнуто дублей": before - len(stg)}
    return stg


def _source_of(ind: str) -> str:
    if ind.startswith("seed_"):
        return "fedstat"
    if ind == "subsidy":
        return "rosstat_7a"
    if ind == "patents":
        return "vavt"
    return "rosstat"


# ─────────────────── сборка витрин ───────────────────

def assemble_facts(stg: pd.DataFrame):
    """fact_region_okved (синтез RAS) и fact_region (региональные показатели)."""
    fact_ro = build_facts(stg, seed_map=C.SEED_MAP)

    # региональные проекции показателей
    def reg_proj(ind):
        d = stg[(stg.indicator == ind) & (stg.dim_type == "region")]
        return d.groupby(["region_code", "year"])["value"].sum()

    reg = pd.DataFrame(index=pd.MultiIndex.from_frame(
        stg[stg.dim_type == "region"][["region_code", "year"]].drop_duplicates()))
    reg = reg.reset_index()
    for ind in ["innov_prod", "innov_cost", "rnd_cost", "patents", "subsidy", "vrp"]:
        s = reg_proj(ind).rename(ind)
        reg = reg.merge(s, on=["region_code", "year"], how="left")

    # темп прироста ВРП год к году
    reg = reg.sort_values(["region_code", "year"])
    reg["vrp_prev"] = reg.groupby("region_code")["vrp"].shift(1)
    reg["vrp_growth"] = (reg["vrp"] - reg["vrp_prev"]) / reg["vrp_prev"]
    return fact_ro, reg


# ─────────────────── показатели ───────────────────

def assemble_metrics(fact_ro: pd.DataFrame, reg: pd.DataFrame):
    m_ro = calc_metrics_region_okved(fact_ro)
    m_reg = calc_metrics_region(reg)
    return m_ro, m_reg


# ─────────────────── Леонтьев ───────────────────

def assemble_leontief():
    """Матрицы полных затрат и мультипликаторы по разделам ОКВЭД для доступных лет."""
    import re
    from etl.reference import SECTION_RANGES

    def to_sec(code):
        m = re.match(r"\s*(\d{2})", str(code))
        if not m:
            return None
        d = int(m.group(1))
        for s, lo, hi in SECTION_RANGES:
            if lo <= d <= hi:
                return s
        return None

    flows, mults = [], []
    for fname, year in C.IO_TABLES:
        try:
            d = leo.parse_symmetric_table(C.path(fname))
        except Exception:
            continue
        Z, X = d["Z"], d["X"]
        sec = pd.Series({c: to_sec(c) for c in Z.index}).dropna()
        Zs = Z.loc[sec.index, sec.index].T.groupby(sec).sum().T.groupby(sec).sum()
        Xs = X.loc[sec.index].groupby(sec).sum()
        A = leo.direct_coefficients(Zs, Xs)
        L, _ = leo.leontief_inverse(A)
        m = leo.multipliers(L)
        for k, v in m.items():
            mults.append({"year": year, "okved_code": k, "multiplier": round(float(v), 8)})
    return pd.DataFrame(mults)


def assemble_ahp():
    rows = []
    for crit, jud in [(REGION_CRITERIA, REGION_JUDGEMENTS), (OKVED_CRITERIA, OKVED_JUDGEMENTS)]:
        w = ahp_weights(build_comparison_matrix(crit, jud))
        for c in crit:
            rows.append({"criterion": c, "weight": round(float(w["weights"][c]), 6),
                         "lambda_max": round(w["lambda_max"], 6),
                         "ci": round(w["ci"], 6), "cr": round(w["cr"], 6)})
    return pd.DataFrame(rows)


# ─────────────────── отчёт ───────────────────

def print_report(report, stg, fact_ro, reg, m_ro, m_reg, mult, ahp):
    print("\n" + "=" * 64)
    print("ОТЧЁТ О СБОРКЕ ДАННЫХ")
    print("=" * 64)
    print("\n[1] Источники → staging:")
    for k, v in report.items():
        print(f"   {k:16s} {v}")
    print(f"\n   Всего staging-строк: {len(stg)}")
    print(f"\n[2] Витрина регион×ОКВЭД: {len(fact_ro)} ячеек, "
          f"регионов {fact_ro.region_code.nunique()}, "
          f"лет {fact_ro.year.nunique()}")
    print(f"[3] Витрина региона: {len(reg)} строк")
    kio_ok = m_ro.kio.notna().sum()
    print(f"[4] Показатели регион×ОКВЭД: КИО рассчитан {kio_ok}, "
          f"проседающих {int(m_ro.sagging.sum())}")
    for col in ["pe", "kbe", "mi"]:
        print(f"    {col.upper():4s}: {m_reg[col].notna().sum()} значений")
    print(f"[5] Мультипликаторы Леонтьева: {len(mult)} строк "
          f"({sorted(mult.year.unique()) if len(mult) else '—'})")
    print(f"[6] Веса AHP: {len(ahp)} критериев, max CR {ahp.cr.max():.4f}")
    print("=" * 64)


# ─────────────────── запись в БД ───────────────────

def write_to_db(ref, stg, fact_ro, reg, m_ro, m_reg, mult, ahp):
    from db.connection import get_engine, run_schema
    from db import loader as L

    run_schema()
    engine = get_engine()
    run_id = L.start_run(engine, "full_pipeline")
    total = 0
    try:
        L.load_reference_regions(engine, ref)
        L.load_reference_okved(engine)   # все разделы ОКВЭД

        total += L.load_table(engine, stg, "stg_observation")
        # витрины
        fact_ro = fact_ro.assign(method="ras")
        L.load_table(engine, fact_ro, "fact_region_okved")
        L.load_table(engine, reg, "fact_region",
                     columns=["region_code", "year", "innov_prod", "innov_cost",
                              "rnd_cost", "patents", "subsidy", "vrp", "vrp_growth"])
        # показатели
        L.load_table(engine, m_ro, "calculated_metrics",
                     columns=["region_code", "okved_code", "year", "kio", "ipo"])
        L.load_table(engine, m_reg, "calculated_metrics_region",
                     columns=["region_code", "year", "pe", "kbe", "mi", "kio_region"])
        L.load_table(engine, mult, "io_multiplier")
        L.load_table(engine, ahp, "ahp_weights",
                     columns=["criterion", "weight", "lambda_max", "ci", "cr"])
        L.finish_run(engine, run_id, "success", total)
        print(f"\n✓ Запись в БД завершена. staging={total} строк.")
    except Exception as e:
        L.finish_run(engine, run_id, "failed", total, str(e))
        raise


def main(dry_run: bool = False, with_vavt: bool = True):
    matcher, ref = build_matcher()
    report = {}
    print("Сборка staging из источников...")
    stg = assemble_staging(matcher, report, with_vavt=with_vavt)
    fact_ro, reg = assemble_facts(stg)
    m_ro, m_reg = assemble_metrics(fact_ro, reg)
    mult = assemble_leontief()
    ahp = assemble_ahp()
    print_report(report, stg, fact_ro, reg, m_ro, m_reg, mult, ahp)

    if dry_run:
        print("\n[--dry-run] Запись в БД пропущена.")
        return
    write_to_db(ref, stg, fact_ro, reg, m_ro, m_reg, mult, ahp)


if __name__ == "__main__":
    args = set(sys.argv[1:])
    main(dry_run="--dry-run" in args, with_vavt="--no-vavt" not in args)
