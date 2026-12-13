# PSX RiskGuard — Stage 10 Plan: Explainable AI (SHAP)

**Status:** Phase 1 repository audit and technical plan complete.  
**Implementation status:** Implemented 2026-12-10 after Danial
approved this plan with decisions D1–D4 as recommended
(`shap==0.51.0`, XGBoost-only explanations with 503 for the fallback,
dedicated local/global endpoints, OGDC + 1-day dashboard defaults).
See `BUILD_REPORT_STAGE10.md`, `docs/STAGE10_METHODOLOGY.md` and
`docs/STAGE10_EVALUATION.md`. Release push pending Danial's explicit
approval.

**Baseline:** Stage 9 is complete and released on GitHub `main` at
`8f5c5a091354395be14c0332b1bca8e445ade8ac`, with 137 backend tests
passing and the frontend production build succeeding at release
verification.

---

## 1. Objective and non-objectives

Stage 10 will explain the existing Stage 7 volatility forecasts with
SHAP so a user can see:

1. which exact model input features pushed one selected stock's
   latest 1-day or 5-day forecast up or down relative to the model's
   base value; and
2. which features the same production model relies on most across a
   defined recent evaluation sample.

SHAP values explain **model behaviour**. They do not establish that a
feature caused volatility, will cause volatility, or should cause a
trade. Every API payload and dashboard chart will state this plainly.

Stage 10 will not:

- change Stage 7 features, targets, hyperparameters, training rows,
  forecasts, evaluation metrics or risk bands;
- change Stage 8 anomaly detection, Stage 9 stress testing, Tier 1
  risk maths, policy thresholds or trade decisions;
- connect explanations to trade approval/rejection or soft warnings;
- write to or alter the database/schema;
- explain Stage 8 anomaly scores in this stage (the current Stage 10
  instruction is specifically the Stage 7 volatility model; the older
  roadmap sentence mentioning Stage 8 "where supported" is therefore
  deferred unless Danial explicitly expands scope);
- fabricate explanations when SHAP, the model, or usable features are
  unavailable;
- begin Stage 11.

---

## 2. Phase 1 audit findings

### 2.1 Exact Stage 7 models

Source: `backend/app/ml/volatility.py`.

There is no single global volatility model. Stage 7 trains separate
models for:

- each symbol in the stored universe (15 symbols on the real data);
  and
- each horizon: 1 day and 5 days.

That is up to 30 production models. They are trained on demand and
are not persisted to disk.

For each symbol/horizon, `forecast_for_frame()` currently trains two
models:

1. an **evaluation model**, trained only on the chronological train
   split (first 70% of usable rows), used for validation/test metrics;
   and
2. a **production model**, trained on train + validation (first 85%
   of usable rows), used for the displayed latest forecast.

Stage 10 must explain the **production model only**. Explaining the
evaluation model would explain a different model from the one that
produced the forecast shown to the user.

Production-model details:

| Item | Current implementation |
|---|---|
| Preferred estimator | `xgboost.XGBRegressor` |
| Model name/version | `xgboost` / `xgb-vol-v1` |
| Fallback if XGBoost import fails | scikit-learn `GradientBoostingRegressor`, visibly reported as `gbr-vol-v1` |
| Trees | `n_estimators=300` |
| Depth | `max_depth=3` |
| Learning rate | `0.05` |
| Row subsampling | `subsample=0.9` |
| Column subsampling | `colsample_bytree=0.9` |
| L2 regularisation | `reg_lambda=1.0` |
| Seed | `random_state=42` |
| Threads | `n_jobs=2` |
| 1-day target | `abs(next daily return) * sqrt(252)` |
| 5-day target | `std(next 5 daily returns, ddof=1) * sqrt(252)` |
| Displayed prediction | raw model output clipped at zero: `max(raw_prediction, 0)` |
| Forecast row | latest stored price date's feature row |
| Minimum usable dataset | 250 rows, otherwise `InsufficientHistoryError` |

The chronological split is 70% train / 15% validation / 15% test
(`backend/app/ml/evaluation.py`). On the real 15-symbol data, each
symbol has roughly 2,433–2,451 usable supervised rows, so the
production fit uses roughly 2,067–2,082 rows and the test split has
roughly 366–369 rows. Exact counts will be reported per symbol by
the implementation/evaluation; these audit figures are derived from
the known stored row counts and split rule, not presented as new
model results.

Important date subtlety: the supervised dataset drops the final rows
that lack complete future targets, while the forecast uses the latest
feature row from the full price frame. The latest explained row is
therefore after the labelled dataset's final row. This is existing
Stage 7 behaviour and will be preserved and disclosed through
`as_of`, training-window and global-sample dates.

### 2.2 Exact model inputs

Source: `backend/app/ml/features.py`, `FEATURE_COLUMNS`.

The model receives exactly these 18 features, in this fixed order.
Stage 10 must preserve both names and order and must not rename them
in the API's machine-readable `feature` field. Human labels are an
additional display field only.

| # | Feature | Meaning | Unit |
|---:|---|---|---|
| 1 | `ret` | Latest daily simple return | fraction |
| 2 | `ret_lag1` | Daily return 1 trading day earlier | fraction |
| 3 | `ret_lag2` | Daily return 2 trading days earlier | fraction |
| 4 | `ret_lag3` | Daily return 3 trading days earlier | fraction |
| 5 | `ret_lag5` | Daily return 5 trading days earlier | fraction |
| 6 | `abs_ret` | Absolute latest daily return | fraction |
| 7 | `roll_vol_5` | Annualised std. dev. of latest 5 returns | annualised fraction |
| 8 | `roll_vol_10` | Annualised std. dev. of latest 10 returns | annualised fraction |
| 9 | `roll_vol_21` | Annualised std. dev. of latest 21 returns; also Stage 7 baseline | annualised fraction |
| 10 | `roll_mean_5` | Mean of latest 5 daily returns | fraction/day |
| 11 | `roll_mean_10` | Mean of latest 10 daily returns | fraction/day |
| 12 | `roll_mean_21` | Mean of latest 21 daily returns | fraction/day |
| 13 | `hl_range` | `(high - low) / close` on latest day | fraction |
| 14 | `vol_change` | Latest volume / previous volume - 1 | fraction |
| 15 | `roll_volmean_5` | Mean volume over 5 days / expanding mean volume to date | ratio |
| 16 | `roll_volmean_21` | Mean volume over 21 days / expanding mean volume to date | ratio |
| 17 | `roll_volstd_5` | Std. dev. of volume over 5 days / expanding mean volume | ratio |
| 18 | `roll_volstd_21` | Std. dev. of volume over 21 days / expanding mean volume | ratio |

Naming warning: in `roll_volmean_*` and `roll_volstd_*`, `vol` means
**volume**, not volatility. The dashboard labels must spell this out
(for example, "5-day average volume vs long-run average") so users do
not misread the explanation.

The features are intentionally overlapping and correlated: return
lags, absolute return, rolling means and rolling volatilities share
inputs. SHAP credit among correlated features is model- and
method-dependent; §12 treats this as a first-class limitation.

### 2.3 Existing API and Dashboard integration

Source: `backend/app/api/ml.py`, `backend/app/main.py`,
`frontend/src/api.ts`, `frontend/src/screens/Dashboard.tsx`.

Current endpoints:

- `GET /api/ml/volatility` — summary for all qualifying symbols;
- `GET /api/ml/volatility/{symbol}` — full forecast/evaluation for
  one symbol.

Conventions to preserve:

- volatilities and SHAP contributions are fractions, not percentages;
- errors use `{"error": {"code", "message"}}`;
- unknown symbol: HTTP 404, `unknown_symbol`;
- insufficient usable history: HTTP 422, `insufficient_history`;
- Pydantic response models define the contract;
- ML sections fetch independently and fail in isolation.

The Dashboard's Stage 7 section currently shows all symbols in one
table (historical 21-day volatility, 1-day forecast, 5-day forecast,
1-day risk class). It has no symbol/horizon selector. Stage 10 will
add a separate failure-isolated Explainable AI section immediately
after the volatility section, with its own symbol and horizon
controls. It will not alter the Stage 7 table or make the rest of the
Dashboard depend on SHAP availability.

The frontend already uses React, TypeScript, Tailwind and Recharts.
No new frontend dependency is needed.

### 2.4 Model-retention and caching gap

Current Stage 7 caching stores only the forecast **payload dict** in
process, keyed by symbol and a weak fingerprint:

```python
(len(price_frame), str(last_date))
```

The fitted production models, dataset and latest feature row are
discarded after `forecast_for_frame()` returns. Therefore Stage 10
cannot explain the already-trained production model unless one of
these happens:

1. retrain an identical production model inside the explainability
   module by importing Stage 7 private helpers; or
2. add a small public model-bundle accessor/cache to Stage 7 that
   retains the production models and their exact inputs beside the
   existing forecast payload, without changing forecast logic.

Option 2 is recommended (§5.2). Option 1 duplicates lifecycle logic,
depends on private functions, can retrain unnecessarily, and risks
explaining a model that differs from a cached forecast if data were
corrected without changing row count/last date.

The existing weak fingerprint has the same stale-data weakness: a
historical price correction with unchanged row count and last date
would not invalidate the cache. Stage 10 should strengthen the
shared fingerprint to a deterministic hash of dates and OHLCV values.
That changes cache invalidation only, not features, training or
forecast arithmetic, and it prevents forecast/explanation mismatch.

### 2.5 Prediction-clipping gap

Stage 7 displays `max(raw_prediction, 0)`. Tree SHAP explains the
tree ensemble's raw output before that clipping. If a raw prediction
were negative, the displayed forecast would be zero while
`base_value + sum(SHAP values)` would correctly reconstruct the
negative raw output, not zero.

Stage 10 payloads must therefore carry all of:

- `base_value`;
- `raw_model_output`;
- `predicted_volatility` (the displayed, clipped Stage 7 forecast);
- `clipping_applied` boolean;
- `additivity_error` from the server-side check.

The UI will normally show the displayed forecast. If clipping ever
applies, it must say that SHAP reconstructs the unclipped model
output and Stage 7 then floors the displayed volatility at zero. It
must never silently rescale SHAP values to force them to sum to the
clipped value.

### 2.6 Dependency and environment audit

Current project environment (`.venv`):

| Package | Version |
|---|---:|
| Python | 3.12.3 |
| NumPy | 2.3.5 |
| pandas | 2.3.3 |
| SciPy | 1.18.1 |
| scikit-learn | 1.10.0 |
| XGBoost | 3.4.1 |
| FastAPI | 0.166.0 |
| Pydantic | 2.14.4 |
| SQLAlchemy | 2.1.10 |
| SHAP | not installed |

`backend/requirements.txt` includes XGBoost. Audit finding:
`backend/pyproject.toml` does **not** list XGBoost in project
dependencies, even though Stage 7 requires it for the specified
model. A pyproject-only install could therefore fall back to
`gbr-vol-v1`. Stage 10 should add SHAP to both manifests and, subject
to approval, correct the missing XGBoost declaration in
`pyproject.toml` as a dependency-manifest fix only.

The project currently declares Python `>=3.11` in
`backend/pyproject.toml` and the README. This creates a real SHAP
version choice:

- **SHAP 0.54.1** is the latest version found in the audit and
  requires Python 3.12 or newer. A pip dry-run against the current
  environment resolves cleanly and would add only `shap` and
  `slicer`; existing NumPy/pandas/SciPy/scikit-learn versions satisfy
  its requirements.
- **SHAP 0.51.0** preserves Python 3.11 support. A pip dry-run also
  resolves, but it additionally pulls `numba` and `llvmlite`, making
  installation heavier.

Throwaway compatibility spikes were run outside the repository (no
project files changed, nothing installed into the project `.venv`)
using a synthetic 2,082 × 18 dataset and the exact Stage 7 XGBoost
hyperparameters:

| Check | SHAP 0.54.1 | SHAP 0.51.0 |
|---|---:|---:|
| Import with XGBoost 3.4.1 / NumPy 2.3.5 / pandas 2.3.3 / sklearn 1.10.0 | Pass | Pass |
| TreeExplainer init | ~0.038 s | ~0.040 s |
| Explain 1 row | ~0.030 s first call | ~0.003 s after warm-up in that process |
| Explain 369 rows | ~0.032 s | ~0.035 s |
| Explain 2,082 rows | ~0.213 s | ~0.228 s |
| Output shape | `(rows, 18)` | `(rows, 18)` |
| Max additivity error in spike | `4.17e-07` | `4.17e-07` |
| Peak RSS of whole spike process | ~215 MB | ~272 MB |

These are compatibility/cost indications on synthetic data, not
Stage 10 results. Real per-symbol timing/memory will be measured in
Phase 2 evaluation. The spike confirms the correct explainer class
and output shape; it does not replace implementation tests on the
actual Stage 7 pipeline.

**Recommendation:** preserve the declared Python 3.11+ support and
pin `shap==0.51.0`, unless Danial approves raising the project
minimum to Python 3.12+, in which case pin `shap==0.54.1`. Do not use
an unpinned `shap` requirement: explainer APIs and output shapes have
changed across releases, and reproducibility requires a pin. This is
Decision D1 in §13.

### 2.7 Computational and memory cost estimate

Per production model:

- 300 trees, max depth 3: at most 2,400 leaves / 4,500 nodes;
- 18 features;
- local explanation matrix: `1 × 18` float64 = 144 bytes before
  library overhead;
- global test-split matrix: about `366–369 × 18` float64 ≈ 53 KB;
- even explaining all production-fit rows would be only about
  `2,082 × 18` float64 ≈ 300 KB.

The dominant cold cost is therefore existing model training and
library import, not SHAP arithmetic. The audit spike suggests local
and test-split global explanations are each well under 0.1 s after
imports/model availability on this machine. Phase 2 must still
measure:

- cold first explanation per symbol/horizon (including any model
  training/cache miss);
- warm cached response;
- global computation;
- peak memory for one symbol and for all 15 symbols × 2 horizons if
  every explanation is requested;
- payload sizes.

No all-symbol precomputation will happen at startup or on Dashboard
load. Explanations are computed lazily for the selected
symbol/horizon only.

---

## 3. Recommended SHAP method

Use:

```python
shap.TreeExplainer(
    production_model,
    feature_perturbation="tree_path_dependent",
    model_output="raw",
    feature_names=FEATURE_COLUMNS,
)
```

Rationale:

1. **Correct model family.** TreeExplainer is the exact Tree SHAP
   explainer for XGBoost tree ensembles; KernelExplainer would be an
   unnecessary approximation and much slower.
2. **Raw regression output.** `model_output="raw"` explains the
   annualised-volatility fraction the regressor outputs, matching
   Stage 7 units. Probability/log-loss modes are irrelevant here.
3. **No background-sample invention.** `tree_path_dependent` uses the
   training-cover information recorded in the trees and needs no
   separately chosen background dataset. That makes the method
   deterministic and avoids sampling choices.
4. **Correlated-feature honesty.** The alternative,
   `feature_perturbation="interventional"`, would integrate over a
   background dataset and break feature correlations, creating
   combinations such as mutually inconsistent rolling volatilities.
   It can be useful for a different question, but it is not the
   default v1 semantics. If ever added later, it must be a separately
   labelled method, never silently substituted.
5. **Additivity is checkable.** For every explained row,
   `base_value + sum(shap_values)` must reconstruct the raw model
   output within a stated tolerance, or the explanation is not
   served.

The payload will name the method explicitly:
`explainer: "shap-tree-path-dependent"`, plus `shap_version` and an
internal `explanation_version` (proposed `shap-vol-v1`).

Fallback model rule: if Stage 7 ever reports `gbr-vol-v1` because
XGBoost is unavailable, Stage 10 must not label the explanation as
XGBoost. The implementation will either:

- explain that exact fallback tree model with TreeExplainer only if
  covered by an explicit test, carrying `model`/`model_version`
  through unchanged; or
- return HTTP 503 `explanation_unavailable` for that model.

Recommended v1: support only the verified XGBoost path and return
503 for the fallback, because the Stage 10 objective specifies
explaining XGBoost forecasts and the supported environment includes
XGBoost. This is Decision D2 in §13. Either way, no fabricated or
mislabelled explanation is served.

---

## 4. Explanation semantics

### 4.1 Local explanation

Scope: the latest forecast for one selected symbol and one selected
horizon (1 or 5 days), exactly matching the Stage 7 displayed
forecast for that symbol/horizon.

For each of the 18 features, return:

- exact `feature` name;
- human `label` and short `description`;
- exact `feature_value` supplied to the model;
- signed `shap_value` in annualised-volatility fraction units;
- `direction`: `increases_forecast`, `decreases_forecast`, or
  `negligible` under a documented epsilon;
- `rank` by absolute SHAP value (ties broken by original feature
  order for determinism);
- `share_of_absolute_contribution` =
  `abs(shap_value) / sum(abs(all shap_values))`, labelled as a share
  of total absolute movement from base value, **not** a share of the
  forecast itself.

Return all 18 contributions sorted by absolute value descending. The
Dashboard may emphasise the top 10 visually, but the API remains
complete and auditable.

Plain-language summary will be generated from deterministic templates
using the top positive and negative contributors, for example:

> "Relative to the model's base value, 21-day rolling volatility
> pushed this forecast up by 1.24 volatility points, while the latest
> daily return pushed it down by 0.31 points. These are contributions
> to the model's output, not evidence that either feature caused
> future volatility."

No causal verbs such as "caused", "drove the market", or "because the
stock…" will be used for market outcomes. "Pushed the model output
up/down" is the approved wording.

### 4.2 Global explanation

Scope: the same symbol/horizon production model, explained over the
chronological **test split** rows for that symbol.

Why the test split:

- it is the most recent labelled period in the Stage 7 design;
- the production model was not trained on it, so global behaviour is
  shown out of sample rather than only where the model was fitted;
- it reuses the existing split definition instead of inventing a new
  window;
- at roughly 366–369 rows per real symbol, computation and payload
  size are small.

The payload must state the sample start/end dates and row count, and
that these rows were excluded from production-model training. It
must not describe test-split importance as importance "for all
history" or as a universal property of the stock.

For each feature, return:

- exact name, label and description;
- `mean_absolute_shap` (primary global importance);
- `mean_signed_shap`;
- `median_absolute_shap`;
- `std_shap`;
- `min_shap` / `max_shap`;
- `positive_share` (fraction of sample rows with SHAP > epsilon);
- `importance_share` = feature mean-absolute SHAP divided by the sum
  of all features' mean-absolute SHAP;
- rank by mean-absolute SHAP, deterministic tie-breaking.

Summary-visualisation data: for the top 8 features by global
importance, return deterministic beeswarm/strip points capped at 200
rows. If the sample exceeds 200 rows, select evenly spaced rows by
chronological index (no random sampling) and disclose
`summary_points_sampled_from_rows`. Each point carries date, SHAP
value, exact feature value, and the feature value's percentile within
the global sample for colour scaling. Importance statistics are
always computed on the full global sample, never only on chart
points.

No SHAP interaction values, dependence plots, or per-date historical
explanation browser in v1. Those are possible later additions, not
needed for the stated objective and not to be smuggled into scope.

### 4.3 Units and interpretation

- SHAP values are in the model's output units: annualised volatility
  fractions. `0.01` means one annualised-volatility percentage point.
- The API returns fractions. The Dashboard formats them as signed
  percentage points (for example `+1.24 pts`), not as percent change.
- `base_value` is the Tree SHAP reference value for the explained
  model/method. It will be described as "model base value", not as
  "average market volatility" or "expected volatility" without the
  method qualification.
- Positive means the feature value moved this model's output above
  the base value; negative means below it. It does not mean the
  feature is good/bad, bullish/bearish, or causal.

---

## 5. Backend architecture

### 5.1 New modules

Proposed files:

| File | Purpose |
|---|---|
| `backend/app/ml/explainability.py` | Pure/service layer: feature metadata, local/global SHAP computation, additivity checks, payload assembly, explanation cache |
| `backend/app/api/ml_explainability.py` | Additive FastAPI router and Pydantic response models |
| `backend/tests/test_stage10_shap.py` | Stage 10 unit/API/regression tests |
| `scripts/stage10_evaluate.py` | Reproducible real-data evaluation across symbols/horizons |
| `docs/STAGE10_EVALUATION.md` | Measured results after implementation |
| `docs/STAGE10_METHODOLOGY.md` | Method, semantics, limitations |
| `docs/stage10_evaluation_results.json` | Machine-readable evaluation output |
| `BUILD_REPORT_STAGE10.md` | Final build/release report |

Modified files, kept minimal:

| File | Change |
|---|---|
| `backend/app/ml/volatility.py` | Additive model-bundle accessor/cache and stronger fingerprint only; no feature/target/hyperparameter/training/forecast change |
| `backend/app/main.py` | Register the new router; update module docstring |
| `backend/requirements.txt` | Add pinned SHAP |
| `backend/pyproject.toml` | Add pinned SHAP; add missing XGBoost declaration if approved |
| `frontend/src/api.ts` | Explanation types and client calls |
| `frontend/src/screens/Dashboard.tsx` | Independent Explainable AI section |
| `README.md`, `docs/limitations.md`, `docs/RELEASE_HISTORY.md` | Stage 10 status, endpoints, limitations, release record after verification |

No changes to:

- `backend/app/ml/features.py` or `evaluation.py` logic;
- `backend/app/ml/anomaly.py`;
- `backend/app/risk/*`, `backend/app/policy/*`;
- trade/portfolio/policy API behaviour;
- database models, schema, records or seed data.

### 5.2 Model bundle and shared cache

Add a public, documented bundle accessor in `volatility.py`, conceptually:

```python
@dataclass(frozen=True)
class VolatilityModelBundle:
    symbol: str
    fingerprint: str
    frame: pd.DataFrame
    dataset: pd.DataFrame
    latest_features: pd.DataFrame
    production_models: dict[int, object]
    model_name: str
    model_version: str
    forecast_payload: dict
```

The exact internal representation may differ, but it must guarantee:

1. the explained production model is the same fitted object used for
   the forecast payload in the same bundle;
2. local feature row, dataset splits and forecast all come from the
   same price-frame snapshot/fingerprint;
3. existing `get_forecast()` response shape and values are unchanged;
4. evaluation models are not retained longer than needed;
5. no model/dataset is written to disk or the database.

Refactor rule: extract shared preparation/training code only where
necessary to avoid duplicate training, and prove preservation with
existing Stage 7 tests plus new equality tests on synthetic data
(forecast payload before/after bundle path, feature order, split
dates, model version). If a preservation test fails, stop and report
rather than adjusting Stage 7 behaviour to fit Stage 10.

Fingerprint: deterministic SHA-256 over the ordered dates and OHLCV
values (explicit dtypes/byte representation), plus row count. Hashing
~2.5k rows is negligible. The fingerprint may be exposed in the
explanation payload as provenance; it contains no secret.

Cache bounds:

- model bundles: at most one per symbol; with the current universe
  that is at most 15. If the universe grows, add an explicit LRU cap
  rather than unbounded retention. Proposed cap: 32 symbols.
- explanation payloads: LRU keyed by
  `(symbol, horizon, fingerprint, model_version, explanation_version)`,
  proposed cap 64 entries (local/global counted separately or one
  combined entry per symbol/horizon; implementation must state which).
- failed explanations are not cached as successes.
- cache clear helpers exist for tests, mirroring Stage 7/8.

Concurrency: FastAPI sync endpoints run in a threadpool. Use
double-checked locking so concurrent first requests for the same
symbol/horizon do not train/compute duplicates or observe partial
cache entries. Do not hold a global lock during unrelated symbols'
training if per-symbol locks can avoid it. Cached payloads returned
to callers must not be mutated by the router/frontend serialisation.

### 5.3 Computation flow

```text
GET explanation request
  -> validate symbol (existing get_stock_or_404)
  -> validate horizon in {1, 5}
  -> load price frame once
  -> fingerprint frame
  -> get/build shared Stage 7 model bundle for that fingerprint
  -> select production model for horizon
  -> verify model type/version is explainable
  -> verify X columns == FEATURE_COLUMNS exactly, finite, non-empty
  -> TreeExplainer(tree_path_dependent, raw)
  -> local: explain latest row; global: explain test-split rows
  -> verify shape, feature alignment, finite values, additivity
  -> assemble payload with provenance + interpretation + disclaimer
  -> cache payload; return
```

SHAP import should be lazy inside the explainability service so a
missing/broken SHAP install cannot prevent Tier 1, Stage 7, Stage 8
or Stage 9 endpoints from starting. The explanation endpoint then
returns a clean 503 instead of taking down the app. Tests will still
require SHAP to be installed in the supported environment; lazy
import is failure isolation, not permission to ship without the
dependency.

### 5.4 Validation and failure handling

| Condition | Result |
|---|---|
| Unknown symbol | 404 `unknown_symbol` |
| Horizon not 1 or 5 | 422 `validation_error` |
| Too few usable rows / latest features incomplete | 422 `insufficient_history` |
| SHAP package unavailable | 503 `explanation_unavailable` |
| Fallback/non-XGBoost model under approved v1 rule | 503 `explanation_unavailable`, naming actual model version |
| Model missing/not fitted | 503 `explanation_unavailable` |
| Feature columns/order mismatch, NaN/inf in explained X | 503 `explanation_unavailable` (never reorder silently or fill values) |
| SHAP shape/base-value shape unexpected | 500 `internal_error` via existing handler; log details server-side; serve no explanation |
| Additivity error above tolerance | 500 `internal_error`; serve no explanation |
| Explanation raw output disagrees with bundle forecast raw output above tolerance | 500 `internal_error`; serve no mismatched explanation |

Additivity tolerance: proposed
`max(1e-6, 1e-6 * abs(raw_output))` for unit tests, with the real-data
evaluation reporting the observed maximum. If real XGBoost/SHAP
float behaviour requires a looser bound, Phase 2 must report the
measured errors and justify any change before release; the tolerance
must not be widened silently to make a failing check pass.

---

## 6. API design

Dedicated additive endpoints are recommended instead of embedding
explanations into existing Stage 7 responses. Reasons: existing
response shapes stay byte-for-byte contract-compatible; explanation
cost/failure is isolated; Dashboard can load forecasts even if SHAP
is unavailable; global payloads do not bloat every forecast call.
This supersedes the older roadmap v2 sentence about additive fields
in Stage 7/8 responses, subject to approval (Decision D3).

### 6.1 Local explanation

```http
GET /api/ml/volatility/{symbol}/explanation?horizon_days=1
```

`horizon_days` defaults to `1`; allowed values `1`, `5`.

Response sketch (values illustrative only):

```json
{
  "symbol": "OGDC",
  "horizon_days": 1,
  "as_of": "2026-12-09",
  "model": "xgboost",
  "model_version": "xgb-vol-v1",
  "explainer": "shap-tree-path-dependent",
  "explanation_version": "shap-vol-v1",
  "shap_version": "0.51.0",
  "base_value": 0.24,
  "raw_model_output": 0.31,
  "predicted_volatility": 0.31,
  "clipping_applied": false,
  "additivity_error": 1.2e-07,
  "trained_on": {
    "production_fit_start": "...",
    "production_fit_end": "...",
    "production_fit_rows": 2075,
    "dataset_rows": 2441
  },
  "contributions": [
    {
      "rank": 1,
      "feature": "roll_vol_21",
      "label": "21-day rolling volatility",
      "description": "Annualised standard deviation of the latest 21 daily returns.",
      "feature_value": 0.33,
      "shap_value": 0.041,
      "direction": "increases_forecast",
      "share_of_absolute_contribution": 0.38
    }
  ],
  "interpretation": "Positive values pushed the model output above its base value; negative values pushed it below. SHAP explains model behaviour, not causation.",
  "disclaimer": "Volatility forecasts are statistical estimates based on historical data, not guaranteed future outcomes. SHAP contributions explain the model, not future market causes."
}
```

All 18 contributions are returned. Dates/counts in the real payload
come from the actual bundle; the sketch is not data.

### 6.2 Global explanation

```http
GET /api/ml/volatility/{symbol}/explanation/global?horizon_days=1
```

Response sketch (values illustrative only):

```json
{
  "symbol": "OGDC",
  "horizon_days": 1,
  "as_of": "2026-12-09",
  "model": "xgboost",
  "model_version": "xgb-vol-v1",
  "explainer": "shap-tree-path-dependent",
  "explanation_version": "shap-vol-v1",
  "shap_version": "0.51.0",
  "sample": {
    "kind": "chronological_test_split",
    "start": "...",
    "end": "...",
    "rows": 367,
    "excluded_from_production_training": true
  },
  "base_value": 0.24,
  "mean_raw_model_output": 0.29,
  "max_additivity_error": 3.9e-07,
  "features": [
    {
      "rank": 1,
      "feature": "roll_vol_21",
      "label": "21-day rolling volatility",
      "description": "...",
      "mean_absolute_shap": 0.052,
      "mean_signed_shap": 0.018,
      "median_absolute_shap": 0.041,
      "std_shap": 0.061,
      "min_shap": -0.03,
      "max_shap": 0.21,
      "positive_share": 0.78,
      "importance_share": 0.34
    }
  ],
  "summary_points": [
    {
      "feature": "roll_vol_21",
      "date": "...",
      "shap_value": 0.08,
      "feature_value": 0.41,
      "feature_percentile": 0.92
    }
  ],
  "summary_points_sampled_from_rows": 367,
  "interpretation": "Features are ranked by mean absolute SHAP value on the stated test-split sample. This describes model reliance on that sample, not causation.",
  "disclaimer": "..."
}
```

Route-order note: register explanation routes so they cannot be
captured by `/api/ml/volatility/{symbol}`; the extra path segments
already distinguish them, and API tests will pin both old and new
routes.

No POST body, no user-supplied feature vector, and no arbitrary-date
explanation in v1. That prevents explaining invented inputs and keeps
the endpoint tied to the actual displayed forecast.

---

## 7. Dashboard design

Add `ExplainableAiSection` immediately after
`VolatilityForecastSection` and before anomaly detection.

Controls and states:

- Symbol selector populated from existing `GET /api/market/stocks`.
  Proposed default: `OGDC` if present (largest demo-portfolio
  holding), otherwise the first returned symbol. Decision D4.
- Horizon toggle: `Next day (1d)` / `Next 5 days (5d)`, default 1d.
- Independent loading, empty and failure states. A SHAP failure shows
  only in this section; forecasts, anomalies, stress testing and the
  rest of the Dashboard remain usable.
- Changing symbol/horizon refetches local + global explanations and
  ignores stale responses if the user changes selection quickly.

Display:

1. Header facts: selected symbol, horizon, forecast being explained
   (formatted percent), `as_of`, model/version, base value.
2. One-line interpretation directly under the header:
   "Bars show how each input moved the model's forecast away from its
   base value. This explains the model, not what caused or will cause
   market volatility."
3. Local chart: horizontal diverging bars for top 10 contributions,
   positive and negative in distinct colours with signed labels.
   Colour is never the only encoding.
4. Local table: all 18 features with label, exact feature name,
   feature value (formatted by unit), signed SHAP contribution in
   volatility points, and direction.
5. Global chart: horizontal bars of mean absolute SHAP for top 10
   features, with sample dates/rows stated in the caption.
6. Summary strip/beeswarm for top 8 global features using returned
   summary points; x-axis is SHAP contribution, colour encodes
   feature-value percentile with a legend. If Recharts scatter
   performance/accessibility is poor in implementation testing, fall
   back to the global bar chart plus min/median/max table rather than
   shipping an unreadable chart; report that choice in the build
   report.
7. Global table: rank, feature, mean absolute SHAP, mean signed
   SHAP, importance share, positive share.
8. Method/footer: Tree SHAP path-dependent, raw output, test-split
   global sample, clipping note if applicable, disclaimer.

Accessibility/responsive rules:

- every chart has a table equivalent;
- axis labels include units;
- tooltips show exact feature name and values;
- long feature labels wrap/truncate safely on mobile;
- no unexplained chart (roadmap plain-language rule).

---

## 8. Caching, performance and safeguards

- Lazy computation only: no startup training, no all-symbol
  explanation precompute, no Dashboard request for every symbol.
- One selected symbol/horizon per explanation request.
- Shared model bundle avoids retraining production models solely for
  SHAP when the forecast path has already built the bundle, and vice
  versa.
- Explanation payload cache keyed by data fingerprint and versions;
  data correction invalidates through the stronger fingerprint.
- Bounded caches (proposed 32 model bundles, 64 explanation
  payloads) with LRU eviction.
- Global sample is the natural test split; safeguard cap proposed at
  5,000 explained rows. If future data exceeds it, use a disclosed
  deterministic evenly spaced chronological sample for both
  statistics and points, and state that in the payload. Current real
  data is far below the cap, so v1 statistics use every test row.
- Summary points capped at 200 rows × top 8 features.
- No interaction values (which would be 18 × 18 per row) in v1.
- Validate finite inputs/outputs before caching.
- Measure and report cold/warm timings and payload sizes in
  `docs/STAGE10_EVALUATION.md`; do not claim performance from the
  synthetic audit spike.
- If explanation computation ever becomes slow on real data, the
  correct response is to report measured timings and propose a
  bounded optimisation; not to approximate SHAP silently
  (`approximate=True` is not approved in this plan).

---

## 9. Testing and validation plan

New tests in `backend/tests/test_stage10_shap.py`, plus full-suite
regression. Tests must execute real SHAP on small/synthetic models;
mocking SHAP away entirely would not validate the integration.
Mocks/monkeypatches are appropriate only for failure paths
(missing package/model, corrupted shape) that cannot be produced
honestly otherwise.

### 9.1 Unit tests

- Feature metadata covers exactly `FEATURE_COLUMNS`, same order, no
  duplicates, every label/description non-empty.
- Local explanation on a synthetic Stage 7-style dataset:
  - values shape `(1, 18)` internally / 18 contributions returned;
  - feature-name alignment: contribution `feature` set equals
    `FEATURE_COLUMNS`; values match the exact latest feature row;
  - `base_value + sum(shap_values)` reconstructs raw prediction
    within tolerance;
  - displayed prediction equals Stage 7 clipped prediction;
  - sorting by absolute SHAP descending with deterministic ties;
  - shares sum to 1 when total absolute contribution > 0;
  - repeated computation gives identical values (determinism).
- Global explanation:
  - values shape `(test_rows, 18)`;
  - sample dates/rows match chronological test split;
  - mean-absolute/signed/importance-share statistics recomputed
    independently from the SHAP matrix match payload;
  - importance shares sum to 1;
  - every row additivity within tolerance; max error reported;
  - summary points belong to top-8 features, respect cap, dates and
    percentiles are from the stated sample.
- Clipping case: construct/force a negative raw output through a
  small test model or seam and verify raw vs displayed values and
  `clipping_applied` are reported without rescaling SHAP values.
- Cache behaviour:
  - second identical request does not recompute (counting seam);
  - changed price data/fingerprint recomputes;
  - horizon and symbol keys do not collide;
  - failures are not cached as successes;
  - eviction bound respected if LRU is implemented.
- Missing/unavailable handling:
  - SHAP import failure -> service raises typed unavailable error;
  - missing/unfitted/unsupported model -> typed unavailable error;
  - feature mismatch/NaN -> typed unavailable error, no filling.

### 9.2 API tests

- Local endpoint 200 for known symbol, horizons 1 and 5.
- Global endpoint 200 for known symbol, horizons 1 and 5.
- Unknown symbol -> 404 `unknown_symbol`.
- Short-history symbol -> 422 `insufficient_history`.
- Invalid horizon -> 422 `validation_error`.
- Response contract: required fields, 18 local contributions,
  18 global features, fractions not percentages, disclaimer and
  non-causation interpretation present.
- Existing Stage 7 endpoints still return their prior contract.
- Explanation failure does not break `/health`, Stage 7 forecast,
  Stage 8 anomalies, Stage 9 stress, or trade evaluation endpoints.

### 9.3 Preservation/regression tests

- Full backend suite: baseline 137 tests plus new Stage 10 tests;
  report exact executed count.
- Stage 7 forecast equality on synthetic fixture through bundle path.
- Policy/risk/trade modules contain no import of explainability or
  SHAP (source-scan test or verified grep in build report).
- Database row counts unchanged after explanation requests on a test
  DB copy (read-only behaviour).
- Stage 8 evaluation JSON checksum remains
  `cbbae7ba4e09300c6f4fa80f55ad2877`.
- Frontend production build succeeds.
- Live local verification: start backend/frontend, load Dashboard,
  select at least two symbols and both horizons, verify local/global
  sections render and values match API payloads. State honestly
  whether this was browser-rendered or HTTP/bundle verification.

### 9.4 Real-data evaluation

`scripts/stage10_evaluate.py` will compute, for all 15 symbols ×
2 horizons on the real stored data:

- local forecast, base value, top positive/negative contributors;
- global top features by mean absolute SHAP;
- additivity max error (local and global);
- cold/warm timing and payload size;
- any clipping, unavailable model, or failure, reported plainly.

Results go to `docs/STAGE10_EVALUATION.md` and
`docs/stage10_evaluation_results.json`. No accuracy claim will be
made for SHAP itself; evaluation validates computation, consistency,
coverage and cost. Forecast accuracy remains Stage 7's reported
metrics.

---

## 10. Documentation plan

Create:

- `docs/STAGE10_PLAN.md` — this plan.
- `docs/STAGE10_METHODOLOGY.md` — Tree SHAP semantics,
  path-dependent choice, base value, local/global definitions,
  units, correlated-feature caveat, clipping, reproducibility,
  what SHAP does not prove.
- `docs/STAGE10_EVALUATION.md` — measured real-data results,
  additivity, timings, failures, top-feature summaries.
- `BUILD_REPORT_STAGE10.md` — files changed, exact tests executed,
  frontend build result, live verification, data provenance,
  incomplete/blocked items, commit SHA after authorised push.

Update after implementation/verification:

- `README.md` — Stage 10 status, endpoints, dependency, Python
  version if changed by decision.
- `docs/limitations.md` — SHAP-specific limitations in §12.
- `docs/RELEASE_HISTORY.md` — Stage 10 row with exact test count and
  actual SHA once pushed; before push, do not invent a SHA.

---

## 11. Implementation sequence after approval

1. Record approved decisions D1–D4; install pinned SHAP into the
   project `.venv`; verify import and TreeExplainer smoke test with
   the real Stage 7 model class.
2. Add dependency declarations.
3. Implement shared model-bundle accessor + stronger fingerprint in
   `volatility.py`; run Stage 7 tests immediately to prove
   preservation before building SHAP on top.
4. Implement `explainability.py` local/global computation and cache.
5. Implement API router and register it.
6. Add backend tests; run Stage 10 tests, then full suite.
7. Implement frontend types/client and Dashboard section.
8. Run frontend production build; live-verify app and endpoints.
9. Run real-data evaluation script; write methodology/evaluation
   docs; update README/limitations.
10. Review complete changed-file list; audit for secrets, databases,
    raw CSVs, backups, `.venv`, `node_modules`; verify Stage 8 JSON
    checksum and DB counts.
11. Produce `BUILD_REPORT_STAGE10.md`.
12. Commit/push only after successful verification and Danial's
    explicit authorisation for that push. Report actual SHA.
13. Stop. Do not begin Stage 11.

If any step reveals that preservation cannot be maintained, SHAP is
incompatible, or additivity fails, stop that step, preserve existing
functionality, and report the blocker with evidence instead of
working around it silently.

---

## 12. Limitations and assumptions

- **Model explanation, not market explanation.** SHAP allocates the
  model's output among inputs; it does not identify real-world causes
  of volatility.
- **Correlated features.** Rolling volatilities/means and return lags
  overlap. Path-dependent Tree SHAP credit depends on tree structure
  and training cover; a correlated feature can receive little credit
  because another feature already splits the data, not because it is
  economically irrelevant.
- **Base-value dependence.** Contributions are relative to the Tree
  SHAP base value for this model/method. A different explainer
  semantics (for example interventional with a background sample)
  could allocate credit differently.
- **Global sample dependence.** Global importance describes the
  chronological test split for that symbol/horizon. Rankings can
  differ by symbol, horizon and period; they are not universal PSX
  feature importance.
- **Production training window.** The explained model excludes the
  test split and latest labelled rows by Stage 7 design. Explanations
  therefore describe that exact model, not a model retrained on all
  data.
- **Forecast error remains.** Explaining a forecast does not make it
  accurate. Stage 7 limitations still apply, including noisy
  realised-volatility proxies, POL underperforming the baseline, and
  unadjusted corporate-action jumps in training data.
- **Clipping.** SHAP reconstructs raw output; displayed forecast is
  floored at zero. Any clipping is disclosed, not hidden.
- **No uncertainty interval.** SHAP values are point allocations for
  one fitted model. They carry no confidence interval and do not
  measure explanation stability across retraining/data revisions.
- **In-process models/cache.** Restarting the backend clears bundles
  and explanation caches; first request retrains/recomputes. No model
  artefact is persisted or versioned on disk.
- **Dependency/Python constraint.** SHAP version choice interacts
  with the declared Python minimum (Decision D1). The pinned version
  must be the one tested and reported.
- **Fallback model.** Under recommended v1, explanations are
  unavailable if XGBoost is missing and Stage 7 falls back to
  `gbr-vol-v1`; the forecast itself still works and remains labelled.

Assumptions requiring approval are listed as decisions below; no
other hidden assumption should be introduced during implementation
without reporting it.

---

## 13. Decisions for Danial's review

Approving this plan as written means approving the recommended option
for each decision.

### D1 — SHAP version vs Python minimum

- **Recommended:** pin `shap==0.51.0`, preserve Python 3.11+ support.
  Cost: extra `numba`/`llvmlite` dependencies.
- Alternative: raise project minimum to Python 3.12+ and pin
  `shap==0.54.1`. Cost: README/pyproject support change; anyone on
  Python 3.11 can no longer run the project as documented.

Also approve adding the missing `xgboost` declaration to
`backend/pyproject.toml` (manifest correction only).

### D2 — Fallback model explanations

- **Recommended:** explain XGBoost `xgb-vol-v1` only; if Stage 7
  falls back to `gbr-vol-v1`, explanation endpoints return 503
  `explanation_unavailable` naming the actual model.
- Alternative: also explain the fallback GradientBoosting model with
  TreeExplainer, explicitly labelled, with additional tests.

### D3 — API shape

- **Recommended:** dedicated local/global explanation endpoints;
  existing Stage 7 responses unchanged.
- Alternative: embed explanation fields into Stage 7 responses as the
  older roadmap suggested, accepting larger/slower forecast payloads
  and coupled failure modes.

### D4 — Dashboard defaults

- **Recommended:** Explainable AI section after volatility forecasts;
  default symbol `OGDC` if present, default horizon 1 day; user can
  change both.
- Alternative: default to first alphabetical symbol or require the
  user to select before loading.

### Method choices fixed by this plan unless Danial directs otherwise

- TreeExplainer, `tree_path_dependent`, `model_output="raw"`.
- Production model only; latest forecast only.
- Global sample = chronological test split.
- All 18 local contributions and all 18 global features returned.
- No Stage 8 anomaly explanations, interaction values, arbitrary
  input/date explanations, or trade-decision connection in Stage 10.

---

## 14. Phase 1 completion statement

Phase 1 is complete when this plan is returned for review. The audit
inspected Stage 7 feature/model/evaluation code, the ML API,
Dashboard integration, dependency manifests and current environment;
identified the correct explainer; checked SHAP dependency resolution
and throwaway compatibility/cost spikes outside the repository; and
specified architecture, computation, endpoints, Dashboard, caching,
tests, safeguards, limitations and release steps.

No Stage 10 implementation has begun. The next step is Danial's
review/approval, including Decisions D1–D4.
