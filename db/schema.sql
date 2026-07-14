-- ============================================================================
--  BI-система инновационной активности регионов РФ
--  Схема базы данных (PostgreSQL)
--
--  Слои:
--    1. Справочники      : regions, okved (+ таблицы синонимов)
--    2. Staging (сырьё)  : etl_run, stg_observation — «длинный» формат,
--                          принимает данные ЛЮБОГО источника без правки схемы
--    3. Витрины (факты)  : fact_region_okved, fact_region
--    4. Межотраслевой    : io_flow, io_output, io_matrix_a, io_matrix_full
--    5. Аналитика        : calculated_metrics, ahp_weights, forecast_quality
-- ============================================================================

-- ─── 1. СПРАВОЧНИКИ ─────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS regions (
    code             VARCHAR(255)  PRIMARY KEY,
    name             VARCHAR(255) NOT NULL,
    federal_district VARCHAR(100) NOT NULL
);

CREATE TABLE IF NOT EXISTS okved (
    code    VARCHAR(20)  PRIMARY KEY,
    name    VARCHAR(255) NOT NULL,
    section VARCHAR(255)  NOT NULL
);

-- Синонимы названий из разных источников → единый код.
-- Новое написание региона добавляется в БД, а не в Python-код.
CREATE TABLE IF NOT EXISTS region_alias (
    alias       VARCHAR(255) PRIMARY KEY,
    region_code VARCHAR(255)  NOT NULL REFERENCES regions(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS okved_alias (
    alias      VARCHAR(255) PRIMARY KEY,
    okved_code VARCHAR(20)  NOT NULL REFERENCES okved(code) ON DELETE CASCADE
);


-- ─── 2. STAGING: единый «длинный» формат для всех источников ────────────────

-- Журнал запусков ETL: аудит, диагностика, откат.
CREATE TABLE IF NOT EXISTS etl_run (
    id          SERIAL PRIMARY KEY,
    source      VARCHAR(50) NOT NULL,       -- vavt | rosstat_xlsx | manual_upload
    started_at  TIMESTAMP   NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMP,
    status      VARCHAR(20) NOT NULL DEFAULT 'running',   -- running|success|failed
    rows_loaded INTEGER     DEFAULT 0,
    message     TEXT
);

-- Ключевая таблица: любой парсер приводит свои данные к этому виду.
--   dim_type = 'region'       → заполнен region_code
--   dim_type = 'okved'        → заполнен okved_code
--   dim_type = 'region_okved' → заполнены оба (фактический срез, если появится)
CREATE TABLE IF NOT EXISTS stg_observation (
    id          BIGSERIAL PRIMARY KEY,
    run_id      INTEGER      REFERENCES etl_run(id) ON DELETE SET NULL,
    source      VARCHAR(50)  NOT NULL,
    indicator   VARCHAR(100) NOT NULL,       -- innov_prod | innov_cost | rnd_cost | patents | subsidy | vrp
    dim_type    VARCHAR(20)  NOT NULL,
    region_code VARCHAR(255)  REFERENCES regions(code),
    okved_code  VARCHAR(20)  REFERENCES okved(code),
    year        SMALLINT     NOT NULL,
    value       NUMERIC(20, 4),
    unit        VARCHAR(50),
    loaded_at   TIMESTAMP    NOT NULL DEFAULT NOW(),
    CONSTRAINT stg_dim_chk CHECK (
        (dim_type = 'region'       AND region_code IS NOT NULL AND okved_code IS NULL) OR
        (dim_type = 'okved'        AND okved_code  IS NOT NULL AND region_code IS NULL) OR
        (dim_type = 'region_okved' AND region_code IS NOT NULL AND okved_code IS NOT NULL)
    ),
    CONSTRAINT stg_unique UNIQUE (source, indicator, dim_type, region_code, okved_code, year)
);

CREATE INDEX IF NOT EXISTS idx_stg_lookup ON stg_observation (indicator, dim_type, year);


-- ─── 3. ВИТРИНЫ ─────────────────────────────────────────────────────────────

-- method фиксирует происхождение значения — обязателен для честности выводов:
--   actual       — фактический двумерный срез (при внедрении на уровне Росстата)
--   proportional — синтез пропорциональным распределением
--   ras          — синтез бипропорциональной балансировкой (обе маржи)
CREATE TABLE IF NOT EXISTS fact_region_okved (
    region_code VARCHAR(255) NOT NULL REFERENCES regions(code),
    okved_code  VARCHAR(20) NOT NULL REFERENCES okved(code),
    year        SMALLINT    NOT NULL,
    innov_prod  NUMERIC(18, 4),
    innov_cost  NUMERIC(18, 4),
    rnd_cost    NUMERIC(18, 4),
    patents     NUMERIC(14, 2),
    subsidy     NUMERIC(18, 4),
    method      VARCHAR(20) NOT NULL DEFAULT 'proportional',
    PRIMARY KEY (region_code, okved_code, year)
);

-- ВРП не имеет отраслевого разреза в открытой статистике → отдельная витрина,
-- а не размножение одного значения по всем отраслям.
CREATE TABLE IF NOT EXISTS fact_region (
    region_code VARCHAR(255) NOT NULL REFERENCES regions(code),
    year        SMALLINT    NOT NULL,
    innov_prod  NUMERIC(20, 4),
    innov_cost  NUMERIC(20, 4),
    rnd_cost    NUMERIC(20, 4),
    patents     NUMERIC(14, 2),
    subsidy     NUMERIC(20, 4),
    vrp         NUMERIC(20, 4),
    vrp_growth  NUMERIC(10, 6),
    PRIMARY KEY (region_code, year)
);


-- ─── 4. МЕЖОТРАСЛЕВОЙ БАЛАНС (модель Леонтьева) ─────────────────────────────

-- Потоки из базовых таблиц «затраты-выпуск» Росстата (2016, 2021).
CREATE TABLE IF NOT EXISTS io_flow (
    year       SMALLINT    NOT NULL,
    okved_from VARCHAR(20) NOT NULL REFERENCES okved(code),
    okved_to   VARCHAR(20) NOT NULL REFERENCES okved(code),
    flow       NUMERIC(20, 4),
    PRIMARY KEY (year, okved_from, okved_to)
);

-- Валовой выпуск отрасли — маржа для RAS-актуализации матрицы A.
CREATE TABLE IF NOT EXISTS io_output (
    year       SMALLINT    NOT NULL,
    okved_code VARCHAR(20) NOT NULL REFERENCES okved(code),
    output     NUMERIC(20, 4),
    PRIMARY KEY (year, okved_code)
);

-- Матрица прямых затрат A: a_ij = x_ij / X_j
CREATE TABLE IF NOT EXISTS io_matrix_a (
    year       SMALLINT    NOT NULL,
    okved_from VARCHAR(20) NOT NULL REFERENCES okved(code),
    okved_to   VARCHAR(20) NOT NULL REFERENCES okved(code),
    coef       NUMERIC(14, 8),
    base_year  SMALLINT,
    method     VARCHAR(20) DEFAULT 'direct',     -- direct | ras
    PRIMARY KEY (year, okved_from, okved_to)
);

-- Матрица полных затрат (I − A)^(-1)
CREATE TABLE IF NOT EXISTS io_matrix_full (
    year       SMALLINT    NOT NULL,
    okved_from VARCHAR(20) NOT NULL REFERENCES okved(code),
    okved_to   VARCHAR(20) NOT NULL REFERENCES okved(code),
    coef       NUMERIC(14, 8),
    PRIMARY KEY (year, okved_from, okved_to)
);

-- Отраслевые мультипликаторы = суммы столбцов (I − A)^(-1)
CREATE TABLE IF NOT EXISTS io_multiplier (
    year       SMALLINT    NOT NULL,
    okved_code VARCHAR(20) NOT NULL REFERENCES okved(code),
    multiplier NUMERIC(14, 8),
    PRIMARY KEY (year, okved_code)
);


-- ─── 5. АНАЛИТИКА ───────────────────────────────────────────────────────────

-- Веса критериев по методу анализа иерархий (AHP).
-- CR хранится рядом с весами — доказательство согласованности суждений.
CREATE TABLE IF NOT EXISTS ahp_weights (
    criterion  VARCHAR(50)    PRIMARY KEY,
    weight     NUMERIC(10, 6) NOT NULL,
    lambda_max NUMERIC(10, 6),
    ci         NUMERIC(10, 6),
    cr         NUMERIC(10, 6),
    created_at TIMESTAMP      NOT NULL DEFAULT NOW()
);

-- Показатели уровня «регион × ОКВЭД × год»
CREATE TABLE IF NOT EXISTS calculated_metrics (
    region_code         VARCHAR(255) NOT NULL REFERENCES regions(code),
    okved_code          VARCHAR(20) NOT NULL REFERENCES okved(code),
    year                SMALLINT    NOT NULL,
    kio                 NUMERIC(14, 6),
    pe                  NUMERIC(14, 6),
    ipo                 NUMERIC(14, 4),
    kbe                 NUMERIC(16, 6),
    forecast_kio        NUMERIC(14, 6),
    rppo                NUMERIC(12, 6),
    rppo_topsis         NUMERIC(12, 6),
    support_category    VARCHAR(50),
    recommended_subsidy NUMERIC(18, 4),
    calculated_at       TIMESTAMP   NOT NULL DEFAULT NOW(),
    PRIMARY KEY (region_code, okved_code, year)
);

-- Показатели уровня региона (МИ: ΔВРП существует только на уровне региона)
CREATE TABLE IF NOT EXISTS calculated_metrics_region (
    region_code   VARCHAR(255) NOT NULL REFERENCES regions(code),
    year          SMALLINT    NOT NULL,
    pe            NUMERIC(14, 6),
    kbe           NUMERIC(16, 6),
    mi            NUMERIC(16, 6),
    kio_region    NUMERIC(14, 6),
    calculated_at TIMESTAMP   NOT NULL DEFAULT NOW(),
    PRIMARY KEY (region_code, year)
);

-- Качество прогнозной модели (бэктестинг) — глава о верификации
CREATE TABLE IF NOT EXISTS forecast_quality (
    region_code VARCHAR(255) REFERENCES regions(code),
    okved_code  VARCHAR(20) REFERENCES okved(code),
    model       VARCHAR(30) NOT NULL,        -- holt | holt_damped | naive
    mape        NUMERIC(10, 4),
    mase        NUMERIC(10, 4),
    n_test      SMALLINT,
    PRIMARY KEY (region_code, okved_code, model)
);
