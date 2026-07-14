import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st
import pandas as pd
from sqlalchemy import text
from db.connection import get_engine
from analytics.metrics import calculate_all_metrics, save_metrics
from utils.ui import load_css, page_header, sidebar_logo, kpi_row

st.set_page_config(page_title="Администрирование", layout="wide")
load_css()


page_header(
    "Администрирование данных",
    "Управление источниками данных и настройка системы",
)


def get_table_stats() -> pd.DataFrame:
    engine = get_engine()
    tables = ["regions", "okved", "raw_rosstat", "raw_patents",
              "raw_subsidies", "raw_vrp", "calculated_metrics"]
    rows = []
    with engine.connect() as conn:
        for t in tables:
            count = conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            rows.append({"Таблица": t, "Записей": count})
    return pd.DataFrame(rows)


def load_table_preview(table_name: str, limit: int = 100) -> pd.DataFrame:
    engine = get_engine()
    with engine.connect() as conn:
        return pd.read_sql(text(f"SELECT * FROM {table_name} LIMIT :limit"), conn, params={"limit": limit})


def process_uploaded_rosstat(file) -> tuple[int, list[str]]:
    errors = []
    required = {"region_code", "okved_code", "year", "innov_prod", "rnd_cost", "innov_cost"}
    try:
        df = pd.read_excel(file)
    except Exception as e:
        return 0, [f"Ошибка чтения файла: {e}"]
    missing = required - set(df.columns)
    if missing:
        return 0, [f"Отсутствуют колонки: {', '.join(missing)}"]
    if (df["year"].min() < 2000) or (df["year"].max() > 2030):
        errors.append("Предупреждение: подозрительные значения года")
    try:
        df.to_sql("raw_rosstat", get_engine(), if_exists="append", index=False)
    except Exception as e:
        return 0, [f"Ошибка записи в БД: {e}"]
    return len(df), errors


def process_uploaded_patents(file) -> tuple[int, list[str]]:
    required = {"region_code", "okved_code", "year", "patents_issued"}
    try:
        df = pd.read_excel(file)
    except Exception as e:
        return 0, [f"Ошибка чтения файла: {e}"]
    missing = required - set(df.columns)
    if missing:
        return 0, [f"Отсутствуют колонки: {', '.join(missing)}"]
    try:
        df.to_sql("raw_patents", get_engine(), if_exists="append", index=False)
    except Exception as e:
        return 0, [f"Ошибка записи в БД: {e}"]
    return len(df), []


# ── Вкладки ───────────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs([
    "Состояние БД",
    "Загрузка данных",
    "Просмотр таблиц",
    "Управление",
])

# ── Вкладка 1 ─────────────────────────────────────────────────────────────────
with tab1:
    if st.button("Обновить статистику"):
        st.cache_data.clear()

    stats = get_table_stats()

    def get_count(name):
        row = stats[stats["Таблица"] == name]
        return int(row["Записей"].values[0]) if not row.empty else 0

    kpi_row([
        {"label": "Данные Росстата",        "value": f"{get_count('raw_rosstat'):,}",        "color": "blue"},
        {"label": "Патентные данные",        "value": f"{get_count('raw_patents'):,}",         "color": "blue"},
        {"label": "Данные по субсидиям",     "value": f"{get_count('raw_subsidies'):,}",       "color": "blue"},
        {"label": "Рассчитанные показатели", "value": f"{get_count('calculated_metrics'):,}",  "color": "green"},
    ])

    st.markdown("<div style='margin-top:0.75rem'></div>", unsafe_allow_html=True)
    st.markdown('<div class="card-title">Все таблицы</div>', unsafe_allow_html=True)
    st.dataframe(stats, use_container_width=True, hide_index=True)

    st.markdown('<div class="card-title" style="margin-top:0.75rem">Покрытие данных по годам</div>', unsafe_allow_html=True)
    engine = get_engine()
    with engine.connect() as conn:
        coverage = pd.read_sql(text("""
            SELECT year AS "Год",
                   COUNT(DISTINCT region_code) AS "Регионов",
                   COUNT(DISTINCT okved_code)  AS "Отраслей",
                   COUNT(*)                    AS "Записей"
            FROM raw_rosstat
            GROUP BY year ORDER BY year
        """), conn)
    st.dataframe(coverage, use_container_width=True, hide_index=True)

# ── Вкладка 2 ─────────────────────────────────────────────────────────────────
with tab2:
    st.markdown('<div class="card-title">Требования к формату файлов</div>', unsafe_allow_html=True)
    with st.expander("Показать требования"):
        st.markdown("""
        **Данные Росстата** — обязательные колонки:
        `region_code`, `okved_code`, `year`, `innov_prod`, `rnd_cost`, `innov_cost`

        **Патентные данные** — обязательные колонки:
        `region_code`, `okved_code`, `year`, `patents_issued`
        """)

    col_left, col_right = st.columns(2)

    with col_left:
        st.markdown('<div class="card-title">Данные Росстата</div>', unsafe_allow_html=True)
        rosstat_file = st.file_uploader("Файл Excel", type=["xlsx"], key="rosstat_upload")
        if rosstat_file:
            preview = pd.read_excel(rosstat_file)
            st.caption(f"Строк в файле: {len(preview)}")
            st.dataframe(preview.head(5), use_container_width=True)
            if st.button("Загрузить в БД", key="btn_rosstat", type="primary"):
                rosstat_file.seek(0)
                loaded, errors = process_uploaded_rosstat(rosstat_file)
                if loaded:
                    st.success(f"Загружено {loaded} записей")
                for e in errors:
                    st.warning(e)

    with col_right:
        st.markdown('<div class="card-title">Патентные данные</div>', unsafe_allow_html=True)
        patents_file = st.file_uploader("Файл Excel", type=["xlsx"], key="patents_upload")
        if patents_file:
            preview = pd.read_excel(patents_file)
            st.caption(f"Строк в файле: {len(preview)}")
            st.dataframe(preview.head(5), use_container_width=True)
            if st.button("Загрузить в БД", key="btn_patents", type="primary"):
                patents_file.seek(0)
                loaded, errors = process_uploaded_patents(patents_file)
                if loaded:
                    st.success(f"Загружено {loaded} записей")
                for e in errors:
                    st.warning(e)

# ── Вкладка 3 ─────────────────────────────────────────────────────────────────
with tab3:
    table_options = {
        "Регионы":                "regions",
        "Справочник ОКВЭД":       "okved",
        "Данные Росстата":        "raw_rosstat",
        "Патентные данные":       "raw_patents",
        "Данные по субсидиям":    "raw_subsidies",
        "Данные по ВРП":          "raw_vrp",
        "Рассчитанные показатели":"calculated_metrics",
    }

    col_sel, col_limit = st.columns([3, 1])
    with col_sel:
        selected_label = st.selectbox("Таблица", list(table_options.keys()))
    with col_limit:
        row_limit = st.number_input("Строк", min_value=10, max_value=1000, value=100, step=10)

    preview_df = load_table_preview(table_options[selected_label], row_limit)
    st.caption(f"Показано {len(preview_df)} строк — таблица {table_options[selected_label]}")
    st.dataframe(preview_df, use_container_width=True, height=460)

# ── Вкладка 4 ─────────────────────────────────────────────────────────────────
with tab4:
    st.markdown('<div class="card-title">Пересчёт аналитических показателей</div>', unsafe_allow_html=True)
    st.caption("Пересчитывает все авторские показатели на основе текущих данных в БД")

    if st.button("Запустить пересчёт", type="primary"):
        with st.spinner("Считаем показатели..."):
            df_m = calculate_all_metrics()
            save_metrics(df_m)
        st.success(f"Готово. Пересчитано {len(df_m):,} записей.")
        st.cache_data.clear()

    st.divider()

    st.markdown('<div class="card-title">Сброс и перезагрузка тестовых данных</div>', unsafe_allow_html=True)
    st.warning("Это действие удалит все текущие данные и загрузит тестовый набор заново.")

    confirm = st.checkbox("Я понимаю, что все данные будут удалены")
    if st.button("Сбросить и перезагрузить", disabled=not confirm):
        with st.spinner("Выполняем сброс..."):
            from etl.seed_data import seed
            engine = get_engine()
            tables = ["calculated_metrics", "matrix_interindustry", "raw_rosstat",
                      "raw_patents", "raw_subsidies", "raw_vrp", "okved", "regions"]
            with engine.begin() as conn:
                for t in tables:
                    conn.execute(text(f"TRUNCATE TABLE {t} CASCADE"))
            seed()
        st.success("Данные успешно перезагружены")
        st.cache_data.clear()

    st.divider()

    st.markdown('<div class="card-title">Очистка кэша</div>', unsafe_allow_html=True)
    st.caption("Принудительно сбрасывает кэш — данные будут перечитаны из БД")
    if st.button("Очистить кэш"):
        st.cache_data.clear()
        st.success("Кэш очищен")