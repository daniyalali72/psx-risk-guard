# PSX RiskGuard — Build Report, Stage 7: AI Volatility Forecasting

Date: 2026-12-10. Roadmap v2 Stage 7 (Danial's Stage 7 specification).
Plan written first: `docs/STAGE7_PLAN.md`. Evaluation:
`docs/STAGE7_EVALUATION.md` (full numbers, honest verdict).
**Nothing was pushed to GitHub** (parent reviews and pushes). Stage 8
was not started. No market data was fetched; all work used the local
SQLite store. The real database file is untouched (mtime unchanged,
read-only use).

## 1. Architecture changes

Stage 7 is purely additive — a separate ML forecasting module beside
(not inside) the frozen Tier 1 engines:

```
prices (SQLite) ──► app/ml/features.py  (features at t from data ≤ t; targets t+1…)
                ──► app/ml/volatility.py (XGBoost train/evaluate/forecast, in-process cache)
                ──► app/ml/evaluation.py (MAE/RMSE, chronological split, walk-forward folds)
                ──► app/api/ml.py        (GET /api/ml/volatility, GET /api/ml/volatility/{symbol})
                ──► Dashboard section    ("Volatility forecasts (Stage 7 — estimates)")
```

- The risk engine, policy engine, policy thresholds and decision
  records are **unchanged**; `app.ml` is not imported by any of them.
- Forecasts never enter trade evaluation. **No soft warnings were
  added** in this stage (per plan §8: wiring them in would touch the
  frozen Stage 4 warnings path, so it was not "trivially safe").
  Decision `model_version` stays `"none-t1"`; ML responses carry
  their own `model_version = "xgb-vol-v1"`.
- Training strategy: **train on demand, cache in-process** keyed by
  a data fingerprint (row count + last date), so a re-ingest
  invalidates cached models. Cold timing measured on the real DB:
  per-symbol request ≈ 3.8 s first time, ≈ 0.04 s cached;
  all-symbols summary ≈ 14.7 s cold for 15 symbols.

## 2. Model (as specified)

- **XGBoost is used — no fallback substitution.** `xgboost` was added
  to `backend/requirements.txt`, installed into the project venv
  (xgboost 3.4.1), import and real training verified. (One
  environment note: the main venv was missing scikit-learn, which
  XGBoost's sklearn API requires; installing the full
  `requirements.txt` — as the README already instructs — resolved it.
  scikit-learn 1.10.0 is now installed.)
- Features (18): return; lagged returns 1/2/3/5; |return|; rolling
  vol 5/10/21d; rolling mean returns 5/10/21d; high-low range;
  volume change; rolling volume mean/std 5/21d (scale-free).
  Features at day *t* use data ≤ *t* only — enforced by construction
  (shift/rolling/expanding only) and by a mutation test.
  `pct_change(fill_method=None)` is set explicitly so missing closes
  produce NaN rows that are dropped, never silently forward-filled.
- Targets: 1-day `|r_{t+1}|·√252`; 5-day `std(r_{t+1..t+5})·√252`
  (all five returns required — a pandas NaN-skipping subtlety in the
  first draft was caught and fixed during development, with the row
  count hand-verified: 40-row series → exactly 14 usable rows).
- Baseline: rolling 21-day volatility. Fixed hyperparameters for all
  symbols (no per-symbol tuning — that would leak the test period).
- Evaluation: chronological 70/15/15 split + 5-fold expanding
  walk-forward; MAE/RMSE for model and baseline; verdict rule fixed
  in advance (model must win **both** metrics on the test split).

## 3. Results (headline — full report in docs/STAGE7_EVALUATION.md)

- Test split: XGBoost beats the baseline on **14/15 symbols (1-day)**
  and **13/15 (5-day)**; cross-symbol mean RMSE 0.2724 vs 0.3161
  (1d) and 0.2097 vs 0.2465 (5d).
- **Exceptions, reported not hidden:** POL loses on both horizons on
  the test split; MEBL at 5 days wins MAE by 0.0001 but loses RMSE.
  Walk-forward means over the decade favour the model on all 15
  symbols at both horizons — performance is period-dependent.
- Live check (real DB): both endpoints return 200 for all 15 symbols;
  unknown symbol → 404 `unknown_symbol`; forecasts as of 2026-12-09,
  e.g. OGDC historical 0.1299, predicted 0.2243 (1d) / 0.2708 (5d),
  MEDIUM. Risk classes across symbols: 7 LOW, 6 MEDIUM, 2 HIGH
  (MLCF, UBL).

## 4. Files created

- `docs/STAGE7_PLAN.md` — implementation plan (written before code)
- `docs/STAGE7_EVALUATION.md` — evaluation report (real numbers)
- `docs/stage7_evaluation_results.json` — raw evaluation output
- `scripts/stage7_evaluate.py` — reproduces the evaluation
- `backend/app/api/ml.py` — the two endpoints
- `backend/tests/test_stage7_ml.py` — 15 new tests

## 5. Files modified

- `backend/app/ml/features.py` — was a Stage 1 stub; now the feature/
  target builder (documented no-look-ahead contract)
- `backend/app/ml/volatility.py` — was a stub; now the XGBoost
  training/evaluation/forecast service
- `backend/app/ml/evaluation.py` — was a stub; now metric + split
  helpers
- `backend/app/main.py` — registers the ML router; docstring updated
  (stress-test/anomaly endpoints still honestly absent)
- `backend/requirements.txt` — adds `xgboost`
- `frontend/src/api.ts` — `VolatilitySummary` types + client method
- `frontend/src/screens/Dashboard.tsx` — one additive forecast
  section with its own fetch/error state (main Dashboard data flow
  untouched; an ML outage cannot break the existing sections)
- `README.md` — Stage 7 API documentation with a real response
  example, build status, stack and limitations summary updated
- `docs/limitations.md` — Stage 7 limitations section appended

No Tier 1 source file was modified other than `main.py`'s additive
router registration and docstring.

## 6. Test results

- **Backend: 79 passed** (64 Tier 1 + 15 Stage 7), 1 pre-existing
  Starlette warning. Stage 7 tests cover: hand-computed features and
  targets; dataset row accounting; no-look-ahead (future-data
  mutation); missing-data dropping; chronological split sizes/order;
  walk-forward fold structure; metric hand-checks; risk bands;
  insufficient-history error; forecast shape/ranges on synthetic
  data; API 200/404/422 and the all-symbols summary (synthetic
  fixture DB, deterministic seeds).
- **Frontend: `npm run build` succeeds** (zero TypeScript errors).
- **Live smoke (real DB, TestClient):** `/api/ml/volatility/OGDC`
  200 (3.8 s cold, 0.04 s cached), `/api/ml/volatility` 200 with all
  15 symbols (14.7 s cold), unknown symbol 404 with the standard
  error shape, `/health` ok.

## 7. Not done / notes

- **Pre-existing, not a Stage 7 issue:** the main
  `data/psx_riskguard.db` contains only the Stage 2 tables (stocks,
  prices, returns, index_prices) — the Stage 4 portfolio tables were
  only ever created in seeded test/demo copies during Tier 1, so
  `/api/risk/portfolio` against this DB file errors exactly as it
  did before Stage 7. Stage 7 neither caused nor fixed this; all
  Tier 1 tests (which build their own DBs) pass.
- Soft warnings in trade evaluation: deliberately skipped (§1).
- SHAP explanations of the forecasts: Stage 10 by plan, not here.
- Anomaly detection / stress testing: Stages 8/9 — **not started**,
  per instructions.
