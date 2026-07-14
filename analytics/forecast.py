# -*- coding: utf-8 -*-
"""
Прогнозирование рядов КИО.

Реализует модель Хольта (двойное экспоненциальное сглаживание) с опциональным
затуханием тренда (damped trend, Gardner & McKenzie) — см. ВКР, формулы 1.16–1.18.

Уравнения:
    уровень:  l_t = α·y_t + (1−α)·(l_{t−1} + φ·b_{t−1})
    тренд:    b_t = β·(l_t − l_{t−1}) + (1−β)·φ·b_{t−1}
    прогноз:  ŷ_{t+h} = l_t + (φ + φ² + … + φ^h)·b_t

При φ = 1 получается классический линейный Хольт; при φ < 1 тренд затухает,
что предотвращает «разгон» экстраполяции на многошаговом горизонте — критично
для коротких рядов (по КИО доступно лишь ~8 годовых точек).

Параметры сглаживания α, β подбираются минимизацией суммы квадратов ошибок
одношагового прогноза на обучающей выборке.

Качество оценивается вне выборки (бэктестинг):
    MAPE — средняя абсолютная процентная ошибка;
    MASE — та же ошибка, нормированная на ошибку наивного прогноза
           (ŷ = последнее значение). MASE < 1 означает, что модель точнее
           наивной; MASE ≥ 1 — не превосходит её.

Наивный прогноз используется как обязательный бенчмарк: на коротком ряде
сложная модель не всегда оправдана, и это проверяется, а не постулируется.

Сценарное моделирование: к прогнозу применяется сценарный коэффициент,
отражающий управленческое воздействие (объём поддержки), — базовый,
оптимистичный, консервативный сценарии.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize


# ──────────────────────── модель Хольта ────────────────────────

def _holt_run(y: np.ndarray, alpha: float, beta: float, phi: float):
    """Прогон сглаживания по ряду. Возвращает уровни, тренды и одношаговые прогнозы."""
    n = len(y)
    level = np.zeros(n)
    trend = np.zeros(n)
    fitted = np.zeros(n)          # одношаговый прогноз ŷ_t на основе данных до t−1

    level[0] = y[0]
    trend[0] = y[1] - y[0] if n > 1 else 0.0
    fitted[0] = y[0]

    for t in range(1, n):
        fitted[t] = level[t - 1] + phi * trend[t - 1]
        level[t] = alpha * y[t] + (1 - alpha) * (level[t - 1] + phi * trend[t - 1])
        trend[t] = beta * (level[t] - level[t - 1]) + (1 - beta) * phi * trend[t - 1]

    return level, trend, fitted


def _sse(params, y, phi, damped):
    a, b = params
    ph = phi if damped else 1.0
    _, _, fitted = _holt_run(y, a, b, ph)
    return np.sum((y[1:] - fitted[1:]) ** 2)


def fit_holt(y: np.ndarray, damped: bool = True, phi: float | None = None) -> dict:
    """
    Подбирает α, β (и φ, если задано) минимизацией SSE одношагового прогноза.

    damped : включить затухание тренда.
    phi    : фиксированное значение затухания; если None и damped=True —
             φ подбирается вместе с α, β в диапазоне [0.80, 0.98].
    """
    y = np.asarray(y, dtype=float)
    if len(y) < 3:
        raise ValueError("Для модели Хольта нужно не менее 3 наблюдений")

    if damped and phi is None:
        # совместный подбор α, β, φ
        def obj(p):
            a, b, ph = p
            _, _, fitted = _holt_run(y, a, b, ph)
            return np.sum((y[1:] - fitted[1:]) ** 2)
        best, res = None, None
        for x0 in [(0.5, 0.1, 0.9), (0.3, 0.05, 0.85), (0.8, 0.2, 0.95)]:
            r = minimize(obj, x0, method="L-BFGS-B",
                         bounds=[(0, 1), (0, 1), (0.80, 0.98)])
            if best is None or r.fun < best:
                best, res = r.fun, r
        alpha, beta, ph = res.x
    else:
        ph = 1.0 if not damped else float(phi)
        best, res = None, None
        for x0 in [(0.5, 0.1), (0.3, 0.05), (0.8, 0.2)]:
            r = minimize(_sse, x0, args=(y, ph, damped), method="L-BFGS-B",
                         bounds=[(0, 1), (0, 1)])
            if best is None or r.fun < best:
                best, res = r.fun, r
        alpha, beta = res.x

    level, trend, fitted = _holt_run(y, alpha, beta, ph)
    return {"alpha": float(alpha), "beta": float(beta), "phi": float(ph),
            "level": level, "trend": trend, "fitted": fitted,
            "last_level": float(level[-1]), "last_trend": float(trend[-1])}


def forecast_holt(y: np.ndarray, horizon: int, damped: bool = True,
                  phi: float | None = None, scenario: float = 0.0) -> np.ndarray:
    """
    Прогноз на horizon шагов вперёд.

    scenario : сценарная корректировка УРОВНЯ прогноза, доля в год.
               Отражает управленческое воздействие (объём поддержки) как
               ожидаемое отклонение от базовой динамики:
                 0.0  — базовый сценарий (только собственная динамика ряда);
                 +0.05 — оптимистичный: поддержка добавляет ~5% к уровню за год
                         (эффект накапливается: +5%, +10%, +15% …);
                 −0.05 — консервативный: сокращение поддержки убавляет уровень.
               Корректировка применяется к результату (уровню КИО), а не к
               тренду, поэтому для растущих и падающих отраслей действует
               одинаково по смыслу: положительный сценарий всегда поднимает
               прогноз, отрицательный — опускает.
    """
    f = fit_holt(y, damped=damped, phi=phi)
    l, b, ph = f["last_level"], f["last_trend"], f["phi"]
    out = np.empty(horizon)
    cum = 0.0
    for h in range(1, horizon + 1):
        cum += ph ** h                       # φ + φ² + … + φ^h
        base = l + cum * b                   # базовый прогноз (собственная динамика)
        out[h - 1] = base * (1.0 + scenario * h)   # сценарная надбавка к уровню
    return out


def forecast_naive(y: np.ndarray, horizon: int) -> np.ndarray:
    """Наивный прогноз: последнее наблюдение повторяется вперёд."""
    return np.full(horizon, float(y[-1]))


# ──────────────────────── метрики качества ────────────────────────

def mape(actual: np.ndarray, pred: np.ndarray) -> float:
    a, p = np.asarray(actual, float), np.asarray(pred, float)
    mask = np.abs(a) > 1e-9
    if not mask.any():
        return np.nan
    return float(np.mean(np.abs((a[mask] - p[mask]) / a[mask])) * 100)


def mase(actual: np.ndarray, pred: np.ndarray, train: np.ndarray) -> float:
    """
    MASE = MAE(прогноз) / MAE(наивный одношаговый на обучающем ряде).
    Знаменатель — средняя абсолютная разность соседних точек обучения.
    """
    a, p = np.asarray(actual, float), np.asarray(pred, float)
    tr = np.asarray(train, float)
    denom = np.mean(np.abs(np.diff(tr)))
    if denom < 1e-12:
        return np.nan
    return float(np.mean(np.abs(a - p)) / denom)


# ──────────────────────── бэктестинг ────────────────────────

def backtest(y: np.ndarray, n_test: int = 3,
             models: tuple[str, ...] = ("holt_damped", "holt", "naive")) -> pd.DataFrame:
    """
    Скользящая проверка вне выборки (rolling origin, одношаговый горизонт).

    На каждом шаге модель обучается на всех данных до момента t и прогнозирует t.
    Последние n_test точек используются как контрольные.
    Возвращает MAPE и MASE по каждой модели.
    """
    y = np.asarray(y, dtype=float)
    n = len(y)
    n_test = min(n_test, n - 3)               # оставляем >= 3 точек на обучение
    if n_test < 1:
        raise ValueError("Ряд слишком короткий для бэктеста")

    rows = []
    for name in models:
        preds, actuals = [], []
        for i in range(n - n_test, n):
            train = y[:i]
            actuals.append(y[i])
            if name == "naive":
                preds.append(forecast_naive(train, 1)[0])
            elif name == "holt":
                preds.append(forecast_holt(train, 1, damped=False)[0])
            elif name == "holt_damped":
                preds.append(forecast_holt(train, 1, damped=True)[0])
            else:
                raise ValueError(f"Неизвестная модель: {name}")
        preds, actuals = np.array(preds), np.array(actuals)
        rows.append({
            "model": name,
            "mape": round(mape(actuals, preds), 4),
            "mase": round(mase(actuals, preds, y[:n - n_test]), 4),
            "n_test": n_test,
        })
    return pd.DataFrame(rows).sort_values("mase").reset_index(drop=True)


def best_model(y: np.ndarray, n_test: int = 3) -> str:
    """Выбирает модель с наименьшим MASE на бэктесте."""
    bt = backtest(y, n_test=n_test)
    return bt.iloc[0]["model"]
