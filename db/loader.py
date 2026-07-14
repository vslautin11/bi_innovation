# -*- coding: utf-8 -*-
"""
Загрузчик данных в PostgreSQL.

Стратегия — полная пересборка: перед записью целевые таблицы очищаются, затем
данные вставляются заново. Это делает повторный запуск идемпотентным (нет
дублей) и предсказуемым. Порядок очистки/записи учитывает внешние ключи.

Каждый запуск фиксируется в таблице etl_run (источник, время, статус, число
строк) — журнал для аудита и диагностики.
"""
from __future__ import annotations

import pandas as pd
from sqlalchemy import text


def _truncate(engine, tables: list[str]) -> None:
    """Очищает таблицы одним оператором с каскадом (сброс идентификаторов)."""
    if not tables:
        return
    stmt = "TRUNCATE TABLE " + ", ".join(tables) + " RESTART IDENTITY CASCADE"
    with engine.begin() as conn:
        conn.execute(text(stmt))


def load_table(engine, df: pd.DataFrame, table: str,
               columns: list[str] | None = None,
               truncate: bool = True, chunksize: int = 5000) -> int:
    """
    Записывает DataFrame в таблицу (append), опционально предварительно очистив её.
    Возвращает число загруженных строк. Лишние столбцы отбрасываются.
    """
    if df is None or df.empty:
        if truncate:
            _truncate(engine, [table])
        return 0
    cols = columns or [c for c in df.columns if c in _table_columns(engine, table)]
    data = df[cols].where(pd.notnull(df[cols]), None)
    if truncate:
        _truncate(engine, [table])
    data.to_sql(table, engine, if_exists="append", index=False,
                chunksize=chunksize, method="multi")
    return len(data)


def _table_columns(engine, table: str) -> set[str]:
    q = text("SELECT column_name FROM information_schema.columns WHERE table_name=:t")
    with engine.connect() as conn:
        return {r[0] for r in conn.execute(q, {"t": table})}


def start_run(engine, source: str) -> int:
    with engine.begin() as conn:
        r = conn.execute(text(
            "INSERT INTO etl_run (source, status) VALUES (:s, 'running') RETURNING id"),
            {"s": source})
        return int(r.scalar())


def finish_run(engine, run_id: int, status: str, rows: int, message: str = "") -> None:
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE etl_run SET status=:st, rows_loaded=:n, finished_at=NOW(), "
            "message=:m WHERE id=:id"),
            {"st": status, "n": rows, "m": message[:2000], "id": run_id})


def load_reference_regions(engine, ref: pd.DataFrame) -> int:
    """Загружает справочник регионов (code, name, federal_district)."""
    df = ref.rename(columns={"name": "name"}).copy()
    if "federal_district" not in df.columns:
        df["federal_district"] = ""
    return load_table(engine, df, "regions",
                      columns=["code", "name", "federal_district"])


def load_reference_okved(engine, sections: dict[str, str] | None = None) -> int:
    from etl.reference import ALL_SECTIONS
    sections = sections or ALL_SECTIONS
    df = pd.DataFrame([{"code": k, "name": v, "section": k}
                       for k, v in sections.items()])
    return load_table(engine, df, "okved", columns=["code", "name", "section"])
