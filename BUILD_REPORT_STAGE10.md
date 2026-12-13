# PSX RiskGuard — Build Report, Stage 10: Explainable AI (SHAP)

**Date:** 2026-12-10 · **Plan:** `docs/STAGE10_PLAN.md` (approved with
decisions D1–D4 as recommended) · **Methodology:**
`docs/STAGE10_METHODOLOGY.md` · **Evaluation:**
`docs/STAGE10_EVALUATION.md` (+ `docs/stage10_evaluation_results.json`,
reproducible via `scripts/stage10_evaluate.py`)

**Status: implemented, tested and live-verified locally. NOT pushed
to GitHub — release push awaits Danial's explicit approval.**
Stage 11 not started.

## Decisions as implemented

- **D1:** `shap==0.51.0` pinned in `backend/requirements.txt` and
  `backend/pyproject.toml`; Python `>=3.11` preserved. Missing
  `xgboost` declaration added to `backend/pyproject.toml`.
  Installed and verified in the project venv: shap 0.51.0,
  xgboost 3.4.1, numpy 2.3.5, pandas 2.3.3, scikit-learn 1.10.0,
  numba 0.68.1, llvmlite 0.50.0, Python 3.12.3.
- **D2:** XGBoost-only explanations. Fallback model (`gbr-vol-v1`)
  → HTTP 503 `explanation_unavailable` naming the actual model
  (tested via a forced fallback bundle).
- **D3:** Dedicated endpoints
  `GET /api/ml/volatility/{symbol}/explanation` and
  `.../explanation/global` (`horizon_days` 1|5, default 1).
  Stage 7 response contracts unchanged (pinned by test).
- **D4:** Dashboard Explainable AI section defaults to OGDC (when
  available) and the 1-day horizon.

## Preservation proof (done before SHAP was implemented)

1. Snapshotted complete Stage 7 forecast payloads for all 15
   symbols (both horizons: predicted/historical volatility, risk
   bands, evaluation metrics, splits, model version) via the
   existing service.
2. Performed the shared model-bundle refactor in
   `backend/app/ml/volatility.py` (retained production models +
   dataset + latest row beside the payload; SHA-256 data
   fingerprint replacing the weak `(len, last_date)` cache key;
   LRU bundle cache, per-symbol double-checked locking). No feature,
   target, hyperparameter, training-row or forecast-arithmetic
   change.
3. Regenerated all payloads and diffed field-by-field:
   **0 differing fields** across 15 symbols.
   `docs/stage7_evaluation_results.json` md5
   `82adcd720f5b1c36270aaea48d21e5ba` and
   `docs/stage8_evaluation_results.json` md5
   `cbbae7ba4e09300c6f4fa80f55ad2877` unchanged before/after.
   Stage 7 tests passed immediately after the refactor (15/15)
   before any SHAP code was written.

No Stage 7 regression, SHAP compatibility problem or unexplained
numerical discrepancy occurred; nothing was stopped or worked
around.

## What was built

- `backend/app/ml/explainability.py` — Tree SHAP
  (`tree_path_dependent`, raw output) on the bundle's production
  models; local explanation (all 18 contributions, base/raw/
  displayed values, clipping disclosure, additivity check);
  global explanation over the chronological test split (mean
  |SHAP| ranking, distribution stats, top-8 summary points);
  feature metadata; bounded payload cache keyed by data
  fingerprint; lazy SHAP import for failure isolation.
- `backend/app/api/ml_explainability.py` — additive router,
  Pydantic contracts, standard error shape (404/422/503/500 per
  plan §5.4).
- Frontend: independent, failure-isolated Explainable AI Dashboard
  section (symbol/horizon selectors, local diverging-bar chart +
  18-row table, global importance chart + summary strip plot +
  table, interpretation and not-causation wording). Additive
  `api.ts` types/functions only.
- `scripts/stage10_evaluate.py` — reproducible real-data evaluation.

## Verification (all executed)

- **Backend: 154 tests passed** (137 baseline + 17 new in
  `backend/tests/test_stage10_shap.py`), 1 pre-existing warning.
  New tests run the **real** TreeExplainer on real XGBoost models:
  output dimensions, feature-name alignment, local additivity,
  global additivity + statistics recomputed independently,
  reproducibility, cache identity, clipping disclosure (real model
  trained to negative outputs), fallback 503 (unit + API),
  404/422 paths, Stage 7 contract pinning, policy-module
  import scan. No existing test assertion was changed.
- **Frontend production build: succeeded** (chunk-size warning
  only, pre-existing).
- **Real-data evaluation** (15 symbols × 2 horizons): local
  additivity max error 2.61e-07; global max 1.0e-06; no clipping;
  no failures. Cold local median 1.43 s (incl. training), warm
  ~0.03–0.05 s; global explanation-cold median 0.167 s. Details in
  `docs/STAGE10_EVALUATION.md`.
- **Live smoke (real DB, GET-only):** OGDC local 1d/5d 200
  (1d forecast 0.22429, base 0.2312, top contributor
  `roll_volstd_21` +0.0334, additivity error 5.17e-08), OGDC global
  200, unknown symbol 404 `unknown_symbol`, invalid horizon 422
  `validation_error`; Stage 7 forecast, Stage 8 anomalies,
  Stage 9 stress portfolio, portfolio and risk endpoints all 200.
  DB counts unchanged afterwards: prices 37,119, trades 1,
  decisions 1, portfolios 1.
- **Independence:** no explainability/SHAP imports in policy,
  trades, stress or anomaly modules (grep-verified + source-scan
  test). Database and schema untouched.

## Files created

- `backend/app/ml/explainability.py`
- `backend/app/api/ml_explainability.py`
- `backend/tests/test_stage10_shap.py`
- `scripts/stage10_evaluate.py`
- `docs/STAGE10_EVALUATION.md`, `docs/STAGE10_METHODOLOGY.md`,
  `docs/stage10_evaluation_results.json`
- `BUILD_REPORT_STAGE10.md` (this file)

## Files modified

- `backend/app/ml/volatility.py` — model-bundle accessor/cache +
  stronger fingerprint only (preservation proven above)
- `backend/app/main.py` — router registration + docstring
- `backend/requirements.txt` — `shap==0.51.0`
- `backend/pyproject.toml` — `shap==0.51.0`, missing `xgboost`
- `frontend/src/api.ts`, `frontend/src/screens/Dashboard.tsx`
- `README.md`, `docs/limitations.md`, `docs/RELEASE_HISTORY.md`,
  `docs/STAGE10_PLAN.md` (status line)

Untouched: Stage 7 features/evaluation logic, Stage 8, Stage 9,
Tier 1 risk/policy engines, database records/schema.

## Limitations and remaining issues

See `docs/STAGE10_METHODOLOGY.md` and the Stage 10 section of
`docs/limitations.md`. Headlines: SHAP explains model behaviour,
not causation; correlated features share credit method-dependently;
global rankings describe the test-split sample only; fallback model
is not explained (503 by design); global payloads are ~270 KB;
first explanation per symbol retrains after a backend restart.
No known defects. **Remaining: Danial's approval to push.**
