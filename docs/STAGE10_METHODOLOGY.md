# Stage 10 Methodology — SHAP Explainability

How Stage 10 explains the Stage 7 XGBoost volatility forecasts, what
the numbers mean, and what they do not prove. Design:
`docs/STAGE10_PLAN.md`; measured results: `docs/STAGE10_EVALUATION.md`.

## What is explained

Exactly one thing: the Stage 7 **production** model for a selected
symbol and horizon (1-day or 5-day) — the fitted XGBoost regressor
(`xgb-vol-v1`, 300 trees, depth 3, trained on the chronological
train+validation rows) that produced the displayed forecast. The
explained model, the explained input row and the displayed forecast
all come from one shared in-process model bundle keyed by a SHA-256
fingerprint of the symbol's stored OHLCV data, so an explanation can
never silently describe a different model or data snapshot from the
forecast next to it. The service additionally verifies that the
clipped raw model output equals the displayed Stage 7 forecast
before serving an explanation.

Inputs are the exact 18 Stage 7 features, in model order, under
their exact machine names (`ret`, `ret_lag1`, …, `roll_volstd_21`).
Human labels are display-only. Beware the naming trap: in
`roll_volmean_*` / `roll_volstd_*`, "vol" means **volume**, not
volatility; dashboard labels spell this out.

## Explainer choice

```python
shap.TreeExplainer(
    production_model,
    feature_perturbation="tree_path_dependent",
    model_output="raw",
    feature_names=FEATURE_COLUMNS,
)
```

with `shap==0.51.0` pinned (Decision D1: preserves the project's
Python 3.11+ support).

- **TreeExplainer** is the exact Tree SHAP explainer for XGBoost
  ensembles — no sampling approximation (KernelExplainer would be
  slower and approximate; `approximate=True` is not used).
- **`model_output="raw"`** explains the annualised-volatility
  fraction the regressor outputs, so SHAP values share the forecast's
  units: 0.01 = one volatility percentage point.
- **`tree_path_dependent`** uses the training-cover information in
  the trees and needs no separately chosen background dataset, making
  results deterministic and reproducible. The alternative
  (`interventional`) integrates over a background sample and breaks
  feature correlations, creating mutually inconsistent feature
  combinations (e.g. rolling volatilities that cannot co-occur); it
  answers a different question and is not silently substituted.

## Local explanation

For the latest forecast row: `base_value` (the Tree SHAP reference
value for this model/method — described as "model base value", not
"average market volatility"), the raw model output, the displayed
(clipped) forecast, and all 18 signed contributions ranked by
absolute value. By construction
`base_value + sum(SHAP) = raw model output`; the server checks this
per request (tolerance `max(1e-6, 1e-6 × |raw|)`) and refuses to
serve an explanation that fails. Stage 7 floors the displayed
forecast at zero; if that clipping ever applies, the payload says so
(`clipping_applied`) and SHAP still reconstructs the unclipped
output — values are never rescaled to force a sum.

`share_of_absolute_contribution` is a feature's share of the total
absolute movement away from the base value — not a share of the
forecast itself.

## Global explanation

The same production model explained over its chronological
**test-split** rows (~366–369 per real symbol): the most recent
labelled period, excluded from production training, so global
behaviour is shown out of sample. Importance is mean |SHAP| per
feature, with mean signed, median |SHAP|, std (sample, ddof=1),
min/max, positive share and importance share. Statistics always use
the full test split; only the summary-plot points are capped (top 8
features × 200 evenly spaced chronological rows, disclosed in the
payload). Rankings describe that symbol/horizon/sample — not all
history and not a universal property of the stock.

## How to interpret

- Positive SHAP: this feature's value moved **the model's output**
  above its base value for this row. Negative: below. Approved
  wording is "pushed the forecast up/down".
- **SHAP explains model behaviour, not causation.** It does not show
  that a feature caused, will cause, or should cause volatility or a
  trade, and explanations never feed trade approval/rejection.
- Features are correlated by construction (return lags, absolute
  return, rolling means/volatilities share inputs). Path-dependent
  Tree SHAP credit among correlated features depends on tree
  structure and training cover; a feature can receive little credit
  because a correlated feature already splits the data — not because
  it is economically irrelevant.
- Contributions are relative to the base value under this method; a
  different explainer semantics could allocate credit differently.
- SHAP values are point allocations for one fitted model, with no
  confidence interval and no stability guarantee across retraining
  or data revisions. Explaining a forecast does not make it
  accurate; Stage 7's limitations (noisy realised-volatility
  proxies, unadjusted corporate-action jumps, POL underperforming
  its baseline) all still apply.

## Availability and failure behaviour

Only the verified XGBoost path is explained (Decision D2). If Stage 7
falls back to the GradientBoosting model (`gbr-vol-v1`) because
XGBoost is unavailable, explanation endpoints return HTTP 503
`explanation_unavailable` naming the actual model — the forecast
itself still works and stays labelled. The same 503 covers a
missing SHAP install (import is lazy, so the rest of the app still
starts), a missing/unfitted model, and feature mismatch or
non-finite inputs (values are never reordered or filled). Unknown
symbol → 404; insufficient history → 422; invalid horizon → 422.
Explanations are read-only: no database writes, no schema change.

## Caching and reproducibility

Model bundles are cached per symbol (LRU, cap 32) keyed by the data
fingerprint; explanation payloads are cached (LRU, cap 64) keyed by
kind/symbol/horizon/fingerprint/model version/explanation version.
Failures are never cached. Restarting the backend clears both
caches; the first request retrains/recomputes. Given the same data
fingerprint, explanations are deterministic (fixed training seed,
exact Tree SHAP, deterministic tie-breaking and summary sampling) —
verified by reproducibility tests and by the evaluation script.
