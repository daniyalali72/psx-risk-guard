"""ML evaluation helpers (Stage 7) — pure functions, no model, no DB.

Used by :mod:`app.ml.volatility` and ``scripts/stage7_evaluate.py`` so
the API and the reproducible evaluation report compute metrics in
exactly the same way.

Conventions:

- Metrics are computed on volatility *fractions* (0.25 = 25%), the
  same units the models predict (docs/STAGE7_PLAN.md).
- Splits are **chronological only**. Nothing in this module shuffles;
  there is deliberately no random-split helper.
"""
import numpy as np


def mae(actual, predicted) -> float:
    """Mean absolute error. Hand-check: |[1,2]-[1,4]| mean = 1.0."""
    a = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    if a.size == 0:
        raise ValueError("mae of an empty sequence is undefined")
    return float(np.mean(np.abs(a - p)))


def rmse(actual, predicted) -> float:
    """Root mean squared error. Hand-check: [1,2] vs [1,4] -> sqrt(2)."""
    a = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    if a.size == 0:
        raise ValueError("rmse of an empty sequence is undefined")
    return float(np.sqrt(np.mean((a - p) ** 2)))


def chronological_split(n: int, train_frac: float = 0.70,
                        validation_frac: float = 0.15):
    """Contiguous (train, validation, test) index ranges for *n* rows.

    Row order is assumed chronological (oldest first). Returns three
    ``range`` objects covering [0, n) in order with no overlap and no
    shuffling: the first ``train_frac`` of rows are train, the next
    ``validation_frac`` are validation, the remainder are test.
    """
    if n < 3:
        raise ValueError("need at least 3 rows for a chronological split")
    n_train = int(n * train_frac)
    n_val = int(n * validation_frac)
    n_train = max(1, min(n_train, n - 2))
    n_val = max(1, min(n_val, n - n_train - 1))
    return (
        range(0, n_train),
        range(n_train, n_train + n_val),
        range(n_train + n_val, n),
    )


def walk_forward_folds(n: int, n_folds: int = 5,
                       initial_frac: float = 0.50):
    """Expanding-window walk-forward folds over *n* chronological rows.

    The first ``initial_frac`` of rows form the initial training
    window. The remaining rows are divided into ``n_folds`` contiguous,
    non-overlapping test blocks; fold *k* trains on every row before
    its test block (expanding window) and tests on that block. Returns
    a list of ``(train_range, test_range)`` pairs in chronological
    order.
    """
    if n_folds < 1:
        raise ValueError("n_folds must be >= 1")
    initial = int(n * initial_frac)
    if initial < 1 or initial >= n:
        raise ValueError("initial training window must be within the data")
    remaining = n - initial
    block = remaining // n_folds
    if block < 1:
        raise ValueError("not enough rows for the requested folds")
    folds = []
    for k in range(n_folds):
        start = initial + k * block
        end = n if k == n_folds - 1 else start + block
        folds.append((range(0, start), range(start, end)))
    return folds
