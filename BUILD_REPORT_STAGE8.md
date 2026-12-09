# Build Report — Stage 8: Isolation Forest Anomaly Detection

**Date:** 2026-12-10 · **Plan:** `docs/STAGE8_PLAN.md` (approved by
Danial with the recommended defaults) · **Evaluation:**
`docs/STAGE8_EVALUATION.md` · **Status:** complete, verified, and
presented for Danial's approval. **Nothing was pushed to GitHub;
Stage 9 was not started.**

Decisions applied (Danial, 2026-12-10): contamination **0.02**;
**no** database persistence (no schema change, no migration, no
backup needed — nothing in the DB was written); trade-evaluation
soft warning **deferred to Stage 13** (policy engine untouched);
default severity percentile bands accepted.

## 1. Architecture

One new ML module, one new API router, one additive Dashboard
section — the Stage 7 pattern throughout:

- `backend/app/ml/anomaly.py` (replaces the Stage 1 stub) builds 4
  new features on top of Stage 7's `build_features` (reusing its 6
  base columns — one place in the codebase computes returns/rolling
  volatility), computes robust deviation z-scores against the
  trailing 252 feature-complete rows ending at *t−1* (min 60),
  fits one `IsolationForest` per symbol
  (`n_estimators=200`, `max_samples="auto"`, `contamination=0.02`,
  `random_state=42`), and enriches flagged days with severity
  (percentile bands HIGH ≥ 0.995 / MEDIUM ≥ 0.990 / LOW below),
  category (from the dominant robust-z feature, mapped to Danial's
  five categories) and a templated explanation. Train-on-demand
  with the Stage 7-style fingerprint cache + lock; nothing
  persisted.
- `backend/app/api/ml_anomalies.py` (new router file, so Stage 7's
  `api/ml.py` is byte-identical): `GET /api/ml/anomalies/{symbol}`
  (limit/start/end/severity filters; summary always full-history)
  and `GET /api/ml/anomalies` (per-symbol counts, totals,
  `by_year`, `recent_anomalies`). Existing conventions: fractions,
  `{"error": {"code", "message"}}`, 404 `unknown_symbol`, 422
  `insufficient_history`. Every payload carries `score_note`:
  scores are **not probabilities** and a flag is not evidence of
  wrongdoing.
- Dashboard: a failure-isolated `AnomalyDetectionSection` below the
  Stage 7 section (own fetch/loading/error state, not in the main
  `Promise.all`) with recent anomalies + explanations, per-stock
  counts, severity distribution (`FractionBars`), and a yearly
  timeline (Recharts `BarChart`).

**No new dependency** (scikit-learn 1.10.0 already present). **No
schema change; no DB records created, modified or deleted.**

## 2. Files created / modified

Created:
- `backend/app/api/ml_anomalies.py`
- `backend/tests/test_stage8_anomalies.py` (16 tests)
- `scripts/stage8_evaluate.py`
- `docs/STAGE8_EVALUATION.md`, `docs/stage8_evaluation_results.json`
- `BUILD_REPORT_STAGE8.md` (this file)

Modified:
- `backend/app/ml/anomaly.py` — stub replaced with the full module
- `backend/app/main.py` — additive only: one import, one
  `include_router` line, and the module docstring updated to match
  (it previously said the anomaly endpoints were not implemented)
- `frontend/src/api.ts` — additive Stage 8 types + `api.anomalySummary()` / `api.anomaliesForSymbol()`
- `frontend/src/screens/Dashboard.tsx` — additive: recharts imports extended, `AnomalyDetectionSection` added and rendered below the Stage 7 section
- `README.md` — Stage 8 API section with a real OGDC example; build status; limitations summary
- `docs/limitations.md` — Stage 8 limitations section appended

**Protected files verified byte-identical before/after (md5):**
`backend/app/ml/features.py` (2b9ad67f…), `backend/app/ml/volatility.py`
(c9301fab…), `backend/app/ml/evaluation.py` (c0e31310…),
`backend/app/api/ml.py` (7f34a1b6…),
`docs/stage7_evaluation_results.json` (82adcd72…). No Tier 1 file
(risk/policy/data/db) was modified.

## 3. Evaluation headline results (honest)

From actually running `scripts/stage8_evaluate.py` on the real
data (full report: `docs/STAGE8_EVALUATION.md`):

- **720 flagged days** — exactly 48 per symbol = 2.00–2.02% of
  scorable days. This is the contamination quota operating as
  configured, **not** a performance result. Severity: HIGH 165,
  MEDIUM 180, LOW 375. Categories: price_volume 509, volume_spike
  92, combination 52, price_move 40, volatility_spike 27 (the
  price_volume dominance is a documented artefact of the
  category-assignment heuristic, not of the flags).
- **Frequency by year** ranges 0.54% (2019) to 3.40% (2020, the
  COVID crash year); 20 co-occurrence days with ≥5 symbols flagged,
  including 2020-03-24/25 and one day (2026-04-08) with all 15.
- **Out-of-sample check** (fit first 70%, score last 30%): flag
  rates 1.26%–8.21% vs the 2% operating point (FFC 8.21%, TRG
  7.09% highest) — distribution shift between periods, reported
  as found; the model was not retuned.
- **Known jump days: 7 of 8 flagged.** The miss is PPL 2018-10-12
  (−15.48%), percentile 0.976 — extreme but below PPL's threshold.
- **psxdata cross-check: 0 of 27 overlap, in both directions.**
  Verified directly: all 27 reference days are in the scored
  history with median score percentile 0.54 — under this feature
  set they are mostly ordinary days. psxdata's method is
  undocumented; the two screens measure different things, and the
  disagreement is reported as information, not error.
- **May 2021 resumption days: 2 of 15 flagged** (OGDC, LUCK).
- **No accuracy claim is made anywhere** — no ground-truth labels
  exist, so precision/recall cannot be computed.

## 4. Tests and verification

- **Backend: 100 passed** (baseline 84 + 16 new Stage 8 tests), 1
  pre-existing warning. The 16 new tests cover: hand-computed
  values for the 4 new features; reused Stage 7 columns identical;
  no-look-ahead future-mutation on features **and** deviation
  z-scores; missing data dropped-not-filled; insufficient history
  → service error and API 422; reproducibility (identical flagged
  dates, scores equal at atol 1e-12, identical summaries);
  flag contract (rate band, score ordering); severity boundaries;
  category assignment incl. both combination rules; explanation
  content + banned-words (no "fraud"/"manipulation"/"insider"/
  "suspicious"/"probability" in any explanation); API 200 contract
  + filters + summary shape + 404.
- **Frontend: `npm run build` succeeds** (only the pre-existing
  Vite chunk-size warning).
- **Live smoke on the real DB** (uvicorn, real HTTP, GETs only):
  - `GET /api/ml/anomalies/OGDC` — 200 in **1.32 s cold**, **0.04 s
    warm**; 48 anomalies; most recent: 2026-04-08, MEDIUM,
    price_volume, score 0.0398, percentile 0.9946 — *"Signed
    price-volume interaction of +0.24 (robust z +20.5 vs the
    trailing year); absolute daily move of 10.0% (robust z +9.1 vs
    the trailing year)."*
  - `GET /api/ml/anomalies` — 200 in **13.8 s cold** (14 uncached
    symbols), **0.78 s warm**; totals (720; HIGH 165 / MEDIUM 180
    / LOW 375) and by-year counts **exactly match**
    `docs/stage8_evaluation_results.json`.
  - Regression: `/api/portfolio`, `/api/risk/portfolio`,
    `/api/trades/history`, `/api/ml/volatility/OGDC` all 200;
    unknown symbol → 404.
  - The smoke created **no** DB records: after the run the real DB
    still holds 37,119 prices, 1 trade, 1 decision (the
    stabilization E2E records) — verified by direct count.
  - No headless visual render of the Dashboard was performed;
    frontend verification is the production build + the API
    contract the section consumes (same standard as Stages 6–7).

## 5. Limitations (summary)

Full text in `docs/limitations.md` (Stage 8 section) and
`docs/STAGE8_EVALUATION.md` §6. Headlines: the 2% flag quota is by
construction (false alarms guaranteed in calm periods); scores are
not probabilities; the category overlay is skewed by
`pv_interaction`'s small calm-period MAD; the production fit is
in-sample (disclosed, with the out-of-sample check as
counterweight); unadjusted corporate-action jumps dominate the
HIGH band; results are fit-relative and can shift after re-ingest;
anomaly flags do not enter trade evaluation (Stage 13 decision).

## 6. Plan/spec notes and remaining issues

- **Test file name:** the plan (§10) named the test file
  `test_stage8_anomaly.py`; it was implemented as
  `test_stage8_anomalies.py` per the Stage 8 task specification.
  No other plan/spec conflict was found.
- **Latency vs plan expectation:** the plan (§6) expected well
  under 1 s per symbol and "a few seconds" for the cold summary.
  Measured: ~1.0–1.3 s per symbol cold and ~14 s for the cold
  all-symbols summary — in line with Stage 7's measured cold
  summary (14.7 s), but slower than the plan's estimate. Warm
  responses are ~0.04 s (per symbol) / ~0.8 s (summary). The
  Dashboard section's independent loading state covers the cold
  case; no optimisation was attempted in this stage.
- **Category skew** (§3/§5 above) is the main known quality issue:
  it affects only the interpretation label, not flags or scores.
  Rebalancing the deviation scale (e.g. a floor on the MAD) would
  change categories and is left as a possible future refinement —
  deliberately not done silently here.
- The out-of-sample flag-rate elevation in 2024–2026 (FFC, TRG)
  is reported, not acted on: no retuning was performed.
- Stage 9 (stress testing) **not started**, per instructions.
