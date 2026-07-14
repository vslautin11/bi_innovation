# -*- coding: utf-8 -*-
"""
Многокритериальная поддержка принятия решений (МКПР).

Реализует связку, описанную в ВКР:
  1. AHP (метод анализа иерархий, Саати) — определение весов критериев
     по матрице попарных сравнений, с проверкой согласованности суждений (CR).
  2. SAW (взвешенная сумма) — построение рейтинга приоритетности (РППО).
  3. TOPSIS — независимый контрольный рейтинг для проверки устойчивости
     ранжирования; согласованность двух методов подтверждается корреляцией
     Спирмена.

Все критерии объявляются с направлением:
  'benefit' — чем больше, тем выше приоритет;
  'cost'    — чем меньше, тем выше приоритет.

Нормировка выполняется делением на максимум (для benefit) либо минимумом
на значение (для cost). В отличие от min-max она не обнуляет худшую
альтернативу, что важно: отрасль с наименьшим значением критерия не должна
автоматически получать нулевой приоритет и нулевую субсидию.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Случайный индекс согласованности (Random Index) по Саати, для n = 1..10
RANDOM_INDEX = {1: 0.00, 2: 0.00, 3: 0.58, 4: 0.90, 5: 1.12,
                6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}

CR_THRESHOLD = 0.10   # порог допустимой несогласованности суждений


# ─────────────────────────── AHP ────────────────────────────

def build_comparison_matrix(criteria: list[str],
                            judgements: dict[tuple[str, str], float]) -> pd.DataFrame:
    """
    Собирает обратно-симметричную матрицу попарных сравнений.

    judgements: {(i, j): a_ij} — во сколько раз критерий i важнее j
                по шкале Саати (1, 2, ..., 9). Обратные значения
                заполняются автоматически: a_ji = 1 / a_ij.
    """
    n = len(criteria)
    M = pd.DataFrame(np.ones((n, n)), index=criteria, columns=criteria)
    for (i, j), v in judgements.items():
        if i not in criteria or j not in criteria:
            raise KeyError(f"Неизвестный критерий в суждении: {(i, j)}")
        M.loc[i, j] = float(v)
        M.loc[j, i] = 1.0 / float(v)
    return M


def ahp_weights(M: pd.DataFrame, method: str = "eigenvector") -> dict:
    """
    Веса критериев по матрице попарных сравнений.

    method:
      'eigenvector' — главный собственный вектор (классический метод Саати);
      'geometric'   — среднее геометрическое по строкам (устойчивая альтернатива).

    Возвращает веса, lambda_max, индекс согласованности CI,
    отношение согласованности CR и вердикт о приемлемости суждений.
    """
    A = M.values.astype(float)
    n = A.shape[0]
    if not np.allclose(A * A.T, 1.0, atol=1e-8):
        raise ValueError("Матрица не обратно-симметрична: a_ij * a_ji != 1")

    if method == "geometric":
        w = np.prod(A, axis=1) ** (1.0 / n)
        w = w / w.sum()
    else:
        vals, vecs = np.linalg.eig(A)
        k = int(np.argmax(vals.real))
        w = np.abs(vecs[:, k].real)
        w = w / w.sum()

    # lambda_max через согласованное соотношение A·w = lambda·w
    lam = float((A @ w / w).mean())
    ci = (lam - n) / (n - 1) if n > 2 else 0.0
    ri = RANDOM_INDEX.get(n, 1.49)
    cr = ci / ri if ri > 0 else 0.0

    return {
        "weights": pd.Series(w, index=M.index),
        "lambda_max": lam,
        "ci": ci,
        "cr": cr,
        "consistent": bool(cr < CR_THRESHOLD),
        "n": n,
    }


# ─────────────────── Нормировка критериев ───────────────────

def normalize(X: pd.DataFrame, directions: dict[str, str]) -> pd.DataFrame:
    """
    Приводит критерии к сопоставимому виду в диапазоне (0, 1].
    benefit: r = x / max(x);  cost: r = min(x) / x.
    Нули и отрицательные значения у cost-критериев подавляются малой добавкой.
    """
    R = pd.DataFrame(index=X.index, columns=X.columns, dtype=float)
    for c in X.columns:
        x = X[c].astype(float)
        d = directions.get(c, "benefit")
        if d == "benefit":
            m = x.max()
            R[c] = x / m if m > 0 else 0.0
        elif d == "cost":
            xp = x.clip(lower=1e-9)
            R[c] = xp.min() / xp
        else:
            raise ValueError(f"Неизвестное направление критерия: {d}")
    return R


# ─────────────────────────── SAW ────────────────────────────

def saw(X: pd.DataFrame, weights: pd.Series,
        directions: dict[str, str]) -> pd.Series:
    """Взвешенная сумма нормированных критериев — рейтинг РППО."""
    R = normalize(X, directions)
    w = weights.reindex(R.columns)
    return (R * w).sum(axis=1)


# ────────────────────────── TOPSIS ──────────────────────────

def topsis(X: pd.DataFrame, weights: pd.Series,
           directions: dict[str, str]) -> pd.Series:
    """
    Контрольный рейтинг: близость к идеальному решению.
    Использует векторную нормировку (стандарт TOPSIS), независимую от SAW,
    поэтому служит проверкой устойчивости ранжирования.
    """
    A = X.astype(float).values
    norms = np.sqrt((A ** 2).sum(axis=0))
    norms[norms == 0] = 1.0
    R = A / norms
    w = weights.reindex(X.columns).values
    V = R * w

    best, worst = np.zeros(V.shape[1]), np.zeros(V.shape[1])
    for j, c in enumerate(X.columns):
        if directions.get(c, "benefit") == "benefit":
            best[j], worst[j] = V[:, j].max(), V[:, j].min()
        else:
            best[j], worst[j] = V[:, j].min(), V[:, j].max()

    d_best = np.sqrt(((V - best) ** 2).sum(axis=1))
    d_worst = np.sqrt(((V - worst) ** 2).sum(axis=1))
    denom = d_best + d_worst
    denom[denom == 0] = 1e-12
    return pd.Series(d_worst / denom, index=X.index)


def rank_agreement(a: pd.Series, b: pd.Series) -> float:
    """Коэффициент ранговой корреляции Спирмена между двумя рейтингами."""
    ra, rb = a.rank(ascending=False), b.rank(ascending=False)
    n = len(ra)
    if n < 2:
        return 1.0
    d2 = ((ra - rb) ** 2).sum()
    return 1.0 - 6.0 * d2 / (n * (n ** 2 - 1))
