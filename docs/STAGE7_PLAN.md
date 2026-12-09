# Stage 7 — AI Volatility Forecasting: Implementation Plan

**Written before implementation, 2026-12-10.** Follows
`docs/ROADMAP_V2.md` Stage 7 and Danial's Stage 7 specification.
Tier 1 (Stages 0–6) is frozen: this stage adds a separate ML module,
two additive API endpoints and one additive Dashboard section. It does
not touch the risk engine (`backend/app/risk/`), the policy engine,
policy thresholds, or any decision record. Forecasts **never** enter
trade evaluation in this stage — no soft warnings are added (see §8).

---

## 1. Module design

| File | Role |
|---|---|
| `backend/app/ml/features.py` | Pure feature/target engineering over a per-symbol OHLCV frame (pandas). No DB, no model. |
| `backend/app/ml/volatility.py` | Baseline forecaster, XGBoost training, chronological + walk-forward evaluation, per-symbol forecast service with in-process caching. |
| `backend/app/ml/evaluation.py` | Shared metric helpers (MAE, RMSE) and the chronological split helper — pure functions, reused by the evaluation script. |
| `backend/app/api/ml.py` | FastAPI router: `GET /api/ml/volatility` and `GET /api/ml/volatility/{symbol}`. |
| `scripts/stage7_evaluate.py` | Reproducible evaluation: trains per symbol on the real DB, writes the metrics tables that go into `docs/STAGE7_EVALUATION.md` (JSON + printed markdown). |
| `backend/tests/test_stage7_ml.py` | All Stage 7 tests (§7). |

Data flow: API/service loads a symbol's `prices` rows from SQLite
(oldest first) → `features.build_dataset(frame)` → supervised dataset
(features at day *t*, targets from days *t+1…*) → train/test
evaluation or final training → forecast from the last row.

**Training strategy (chosen): train on demand, cache in-process.**
Models are small (one gradient-boosting regressor per symbol per
horizon; ~2,400 rows each), training takes well under a second per
model, and the data only changes when the Stage 2 loader runs. The
service trains a symbol's two horizon models on first request and
caches the trained bundle (model, metrics, metadata) in a
module-level dict keyed by symbol; the all-symbols endpoint reuses
the same cache. No model files are persisted; a process restart
retrains. This is documented in the evaluation report and README.

## 2. Definitions (targets, baseline, annualisation)

All volatilities are **fractions** (0.25 = 25%), consistent with
Tier 1 (global rule 8). Annualisation is ×√252, exactly as Stage 3's
`annualized_vol` (252 trading days).

- **Daily return** `r_t`: simple return of close, `(P_t − P_{t−1}) / P_{t−1}`
  (same definition as the stored `returns` table / Stage 3).
- **Target, horizon 1 (next-day volatility):**
  `y1_t = |r_{t+1}| × √252` — the annualised absolute next-day return,
  the standard single-day realised-volatility proxy. (A one-day
  "volatility" cannot be a standard deviation of one observation;
  |return| is the conventional unbiased-ish proxy and is what the
  baseline predicts too, so model and baseline are scored on the
  identical target.)
- **Target, horizon 5 (five-trading-day volatility):**
  `y5_t = std(r_{t+1}, …, r_{t+5}, ddof=1) × √252` — annualised sample
  standard deviation of the next five daily returns.
- **Baseline (historical rolling volatility):** the forecast for both
  horizons is the annualised rolling 21-trading-day standard
  deviation of daily returns up to and including day *t*:
  `std(r_{t−20..t}, ddof=1) × √252`. It is the natural "volatility
  tomorrow ≈ volatility lately" forecast and uses only data ≤ *t*.
- **Historical (current) volatility** reported by the API: that same
  21-day rolling volatility at the latest date — directly comparable
  to the forecasts.

## 3. Features (all computed at day *t* from data ≤ *t* only)

| Feature | Definition |
|---|---|
| `ret` | daily return `r_t` |
| `ret_lag1/2/3/5` | `r_{t−1}`, `r_{t−2}`, `r_{t−3}`, `r_{t−5}` |
| `abs_ret` | `|r_t|` |
| `roll_vol_5/10/21` | rolling std of returns (window 5/10/21, ddof=1) × √252 |
| `roll_mean_5/10/21` | rolling mean of returns (window 5/10/21) |
| `hl_range` | `(high_t − low_t) / close_t` |
| `vol_change` | `volume_t / volume_{t−1} − 1` (0 if previous volume is 0) |
| `roll_vol_mean_5/21` | rolling mean of volume (window 5/21) ÷ full-history-to-date volume mean — implemented as rolling mean of volume divided by its own expanding mean up to *t* (no future data) |
| `roll_vol_std_5/21` | rolling std of volume (window 5/21) ÷ expanding mean of volume up to *t* (scale-free) |

Rows with any NaN feature or target are dropped (the first ~26 rows
per symbol are lost to lags/windows; the 5-day target also drops the
last 5 rows). Features are built with pandas `shift`/rolling only —
rolling windows end at *t*, lags look backwards, targets are the only
columns that look forward, and they are never features. A dedicated
no-look-ahead test mutates all data after day *t* and asserts the
feature row at *t* is unchanged.

**Missing data:** gaps in the stored series are *not* filled (Tier 1
rule); rolling windows simply span the stored rows. A symbol whose
usable supervised rows are fewer than `MIN_OBSERVATIONS = 250`
(≈1 trading year) is reported as unavailable with a clean API error
(422, code `insufficient_history`) rather than a fabricated forecast.

## 4. Model

- `xgboost.XGBRegressor`, one model per symbol per horizon
  (15 symbols × 2 horizons = 30 small models).
- Fixed, documented hyperparameters (no per-symbol tuning — tuning on
  the test set would be leakage): `n_estimators=300, max_depth=3,
  learning_rate=0.05, subsample=0.9, colsample_bytree=0.9,
  reg_lambda=1.0, random_state=42, n_jobs=4`.
- Predictions are clipped at 0 (volatility cannot be negative).
- `model_version = "xgb-vol-v1"`. If XGBoost could not be installed
  the fallback is scikit-learn `GradientBoostingRegressor` with
  `model_version = "gbr-vol-v1"` and the substitution reported
  prominently. (Install was verified first: xgboost 3.4.1 imports
  and trains in this environment, so the primary path is used.)

## 5. Evaluation scheme

Per symbol, per horizon, on the supervised dataset ordered by date:

- **Chronological split:** first 70% train, next 15% validation,
  last 15% test. No shuffling anywhere.
- **Walk-forward validation:** expanding window over the whole
  dataset with 5 folds — fold *k* trains on all rows before the
  fold's test block and tests on the next contiguous block
  (test blocks are the last 5 equal chunks of the post-initial
  period; initial train = first 50%). Metrics are averaged over
  folds (mean MAE/RMSE), reported alongside the hold-out numbers.
- **Metrics:** MAE and RMSE of XGBoost vs the rolling-vol baseline,
  computed identically for both, on the **test** split (headline),
  plus validation-split metrics and walk-forward means.
- **Verdict rule:** XGBoost is called superior for a symbol/horizon
  only if its test RMSE *and* MAE are both below the baseline's.
  The evaluation report states the verdict per symbol and overall —
  whatever the numbers say.

The final production model behind the API is trained on
train+validation (the test split stays untouched by it, so the
reported test metrics remain an honest estimate of its skill class;
this choice is stated in the evaluation report).

## 6. API

Conventions follow Stage 5: fractions not percents, error shape
`{"error": {"code", "message"}}`, 404 `unknown_symbol` for an unknown
symbol (reusing `get_stock_or_404`).

`GET /api/ml/volatility/{symbol}` →
```json
{
  "symbol": "OGDC",
  "historical_volatility": 0.31,
  "as_of": "2026-12-09",
  "forecasts": [
    {"horizon_days": 1, "predicted_volatility": 0.28,
     "baseline_volatility": 0.31, "risk_classification": "MEDIUM"},
    {"horizon_days": 5, "predicted_volatility": 0.30,
     "baseline_volatility": 0.31, "risk_classification": "MEDIUM"}
  ],
  "model_version": "xgb-vol-v1",
  "trained_on": {"start": "2016-…", "end": "2026-12-09",
                 "observations": 2400},
  "evaluation": {
    "test": {"model": {"mae": …, "rmse": …},
             "baseline": {"mae": …, "rmse": …}},
    "split": {"train_end": "…", "validation_end": "…", "test_end": "…"}
  },
  "disclaimer": "Volatility forecasts are statistical estimates, not guaranteed future outcomes."
}
```
(Numbers above are illustrative placeholders in this plan only; the
evaluation report and API return real run values.)

`GET /api/ml/volatility` → `{"symbols": [ …one summary object per
symbol (symbol, historical, both horizon predictions + classes,
model_version)… ], "model_version": …, "disclaimer": …}`.

**Risk classification bands (annualised volatility, heuristic —
documented as such, not a policy):** LOW < 0.20 · MEDIUM 0.20–0.35 ·
HIGH > 0.35. Classification is applied to each horizon's predicted
volatility (and the summary shows the 1-day class).

## 7. Test plan (`backend/tests/test_stage7_ml.py`)

1. Feature calculations on a hand-computed small series (returns,
   lags, rolling vol/mean, hl_range, volume features, both targets).
2. No-look-ahead: features at *t* identical after all post-*t* data
   is replaced with garbage.
3. Chronological split: train dates < validation dates < test dates;
   sizes ≈ 70/15/15.
4. Missing data: a frame with a NaN close / dropped rows does not
   crash the builder; affected rows are dropped, not filled.
5. Insufficient history: a synthetic 60-row symbol → service raises
   the documented insufficient-history error; API returns 422 with
   the consistent error shape.
6. Model training on synthetic data (random-walk prices): trains,
   forecast is finite and ≥ 0, output shape/keys as specified.
7. API: known symbol → 200 with all required fields, fractions in
   [0, ~3]; unknown symbol → 404 `unknown_symbol`; all-symbols
   endpoint returns every symbol in the fixture DB.
8. Walk-forward folds are chronological and non-overlapping in test
   blocks.
9. Full regression: all 64 Tier 1 tests + frontend build.

API tests use a synthetic fixture DB (like Stage 5 tests) with
~600 days of seeded random-walk prices for 2 symbols — deterministic
seed, no real market data in tests.

## 8. Integration boundaries (what this stage deliberately does NOT do)

- **No soft warnings in trade evaluation.** The Stage 4 engine's
  warnings list stays exactly as Tier 1 left it; wiring forecasts
  into it would mean touching the frozen policy path. Skipped —
  stated here and in the build report, per Danial's "only if
  trivially safe" instruction.
- Decision records keep `model_version = "none-t1"`; the ML
  endpoints carry their own `model_version` field instead.
- Dashboard: one **additive** section ("Volatility forecasts (Stage 7
  — estimates)") below the existing sections, fed by
  `GET /api/ml/volatility`, with the estimate disclaimer shown.
  Existing sections, layout and data flow are unchanged; if the ML
  endpoint fails, the section shows its own error and the rest of
  the Dashboard still renders (the ML fetch is *not* part of the
  main `Promise.all`).

## 9. Deliverables

`docs/STAGE7_PLAN.md` (this file) · `backend/app/ml/features.py`,
`volatility.py`, `evaluation.py` · `backend/app/api/ml.py` + router
wiring in `main.py` · `xgboost` in `backend/requirements.txt` ·
`scripts/stage7_evaluate.py` · `docs/STAGE7_EVALUATION.md` (real
numbers) · README API section · `docs/limitations.md` additions ·
Dashboard panel + `api.ts` types · `BUILD_REPORT_STAGE7.md`.
