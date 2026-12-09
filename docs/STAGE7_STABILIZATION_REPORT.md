# PSX RiskGuard — Stage 7 Stabilization & Database Verification Report

Date: 2026-12-10. Scope: stabilize Stage 7, fix the real-database
schema gap, verify the real application end to end on the real data,
and audit Stage 7. **Stage 8 was not started. Nothing was pushed to
GitHub** (awaiting Danial's approval of this report). No policy
threshold, risk calculation, or the Stage 7 model was changed; no
market data was fetched.

---

## 1. Investigation findings (Task 1 — before touching anything)

**Models** (`backend/app/db/models.py`) define nine tables:
Stage 2 — `stocks`, `prices`, `index_prices`, `returns`;
Stage 4 — `portfolios`, `holdings`, `policies`, `trades`,
`decisions`.

**Initialization:** there is no migration framework (no Alembic) and
no app-startup table creation. Tables come into existence only where
code calls `Base.metadata.create_all` (SQLAlchemy checkfirst —
creates missing tables, never alters existing ones): the Stage 2
loader (`app/data/loader.py`, `scripts/stage2_ingest.py`), the Stage 4
seed (`app/db/seed.py`, which calls `create_all` before seeding), and
every test fixture (each builds a fresh temp DB with `create_all`).

**Why the real DB was missing the Stage 4 tables:** the real
`data/psx_riskguard.db` was built once, by Stage 2 ingestion, before
Stage 4 existed. Every later Stage 4/5 verification ran the seed
against *copies* or temp databases — which is why everything always
worked there — and nothing ever ran `create_all` (or the seed)
against the real file again. The application code was never broken;
the real database simply predated half the schema.

**Real DB state before the migration** (inspected read-only):
tables `index_prices, prices, returns, stocks` only; row counts
`prices 37,119`, `returns 37,104`, `stocks 15`, `index_prices 0`;
md5 `03a39a15567c5683274efdfdfde5daa1` — identical to the checksum
recorded at the Tier 1 final hardening, i.e. the real DB had not
been written to since.

**Expected portfolio schema** (from the models): `portfolios`
(id, name, cash, created_at), `holdings` (portfolio_id → portfolios,
symbol → stocks, quantity, avg_cost; unique portfolio+symbol),
`policies` (portfolio_id, version, JSON text; unique
portfolio+version; versions immutable), `trades` (portfolio_id,
symbol, side, quantity), `decisions` (trade_id, policy_id, decision,
snapshot/rules/warnings JSON, explanation, data_version,
model_version; append-only).

## 2. Backup (before any change)

- Copied `data/psx_riskguard.db` →
  `data/backups/psx_riskguard_20261209_211043_pre_stage4_migration.db`
- Backup md5 `03a39a15567c5683274efdfdfde5daa1` — identical to the
  original file's checksum at backup time; 7.8 MB.
- Pre-migration row counts recorded: prices 37,119; returns 37,104;
  stocks 15; index_prices 0.

## 3. Migration (`scripts/migrate_stage4_tables.py`)

The script: inspects the live DB, computes which model tables are
missing, creates **only those** from the SQLAlchemy models
(`create_all` with an explicit table list), snapshots every
pre-existing table's row count before and verifies them after, exits
non-zero if any count changed, and is idempotent (a no-missing-tables
run is a verified no-op). It never drops, alters or recreates
anything.

**Run log (first attempt failed safely):** the very first run
crashed on a string-formatting bug in the script's own header print
(SQLAlchemy's `URL` is a namedtuple and broke `%` formatting) —
*before* any DDL executed; the DB md5 was re-verified unchanged
(`03a39a…`) before the fixed script ran. The bug was fixed (f-string)
and the migration re-run:

| | Before | After |
|---|---|---|
| Tables | index_prices, prices, returns, stocks | + decisions, holdings, policies, portfolios, trades (9 total) |
| prices | 37,119 | **37,119** |
| returns | 37,104 | **37,104** |
| stocks | 15 | 15 |
| index_prices | 0 | 0 |

Second run (idempotency check): "Nothing to do: all model tables
already exist (no-op)", exit 0.

**Seed** (`python -m app.db.seed`, run twice — second run a no-op):
demo portfolio id=1 created in the real DB with 4 holdings and
policy version 1. Verified seeded state at 2026-12-09 closes:
OGDC 849.502192 @ 294.29 = 250,000 · PPL 961.908426 @ 207.92 =
200,000 · MEBL 369.085406 @ 541.88 = 200,000 · LUCK 359.824406 @
416.87 = 150,000 · cash 200,000 → **total exactly PKR 1,000,000**.
Policy v1 JSON in the real DB is the original default:
`max_stock_exposure 0.30, max_sector_exposure 0.50, min_cash 0.05,
max_var_95 0.05, max_drawdown 0.15` — unchanged.

## 4. End-to-end verification on the real DB (Task 2)

Real backend (`uvicorn app.main:app`, port 8000) against
`data/psx_riskguard.db`; real HTTP calls; no synthetic data.

| Check | Result |
|---|---|
| `GET /health` | 200 `{"status":"ok"}` |
| `GET /api/market/stocks` | 200 — 15 symbols, last closes dated 2026-12-09 |
| `GET /api/market/OGDC` | 200 — 2,477 price rows from 2016-12-13 |
| `GET /api/portfolio` | 200 — **total_value 1,000,000**, cash 200,000, holdings/weights exactly as seeded |
| `GET /api/risk/portfolio` | 200 — vol **0.21188**, VaR95 **0.018472**, CVaR95 **0.029962**, max drawdown **0.485984**, risk score **42.901**, Oil & Gas **0.45**, HHI 0.165, risk contributions sum ≈ 1, beta null with the honest "no KSE-100 supplied" note — all matching the Tier 1 reference values |
| `GET /api/policies` | 200 — current = version 1, original default thresholds (see §3) |
| `POST /api/trades/evaluate` OGDC BUY PKR 150,000 | 200 — **REJECTED**, reasons `MAX_STOCK_EXPOSURE` (0.25→0.40 vs 0.30), `MAX_SECTOR_EXPOSURE` (Oil & Gas 0.45→0.60 vs 0.50), `MAX_DRAWDOWN` (0.4860→0.5807 vs 0.15); cash and VaR rules passed; stored as **decision_id 1 / trade_id 1**, policy_version 1, model_version "none-t1" |
| `GET /api/trades/history` | 200 — contains decision 1 with the full explanation |
| `GET /api/trades/1/verify` | 200 — **status "match"** (stored REJECTED = recomputed REJECTED) |
| `GET /api/ml/volatility/OGDC` | 200 in ~4.0 s cold — historical vol 0.1299 (LOW), 1d forecast 0.2243 (MEDIUM), 5d 0.2708 (MEDIUM), model "xgboost", version "xgb-vol-v1", full evaluation block (test 1d: model MAE 0.1428 / RMSE 0.2169 vs baseline 0.1675 / 0.2355, beats-baseline true) |
| `GET /api/ml/volatility` (all 15) | 200 in ~14.0 s cold (remaining symbols training) — 15 symbols, each with historical vol, 1d/5d forecasts, classification, model version; payload carries the estimates disclaimer |
| Warm repeat `GET /api/ml/volatility/OGDC` | 200 in **0.041 s** (cache hit) |
| `GET /api/ml/volatility/XXXX` | **404** `{"error":{"code":"unknown_symbol",...}}` — standard error shape |
| Tier 1 after ML calls | `/api/portfolio` still 200 — ML activity does not disturb Tier 1 |
| Frontend (Vite dev server :5173 → proxy → real backend) | App 200; proxied `/health` 200; proxied `/api/portfolio` 200 (total 1,000,000); proxied `/api/ml/volatility/OGDC` 200. **HTTP-level verification only — no headless visual render was performed** (same standard as Stages 5–6) |

**Writes to the real DB during verification — stated honestly:**
the decision log is append-only and evaluation persists by design,
so this run added exactly **one trade row and one decision row**
(trade_id 1, decision_id 1, the OGDC rejection above) plus the
Task 1 seed (1 portfolio, 4 holdings, 1 policy). No other writes
were made; ML endpoints are read-only. Both servers were stopped
afterwards.

## 5. Stage 7 audit (Task 3)

- **Feature calculations — PASS.** Independent hand-check (raw numpy,
  separate code path) on a synthetic 40-day series matched the module
  exactly (12 d.p.) for `ret`, `ret_lag1`, `ret_lag5`,
  `roll_vol_21`, `roll_mean_10`, `hl_range`. Returns use
  `pct_change(fill_method=None)` — missing closes produce NaN rows
  that are dropped, never forward-filled.
- **No look-ahead — PASS.** Mutating every close/volume after day
  *t* left all 18 feature values at *t* bit-identical. Features use
  only positive shifts and backward rolling/expanding windows.
- **Forecast targets — PASS.** `target_1d = |r_{t+1}|·√252`;
  `target_5d = std(r_{t+1..t+5}, ddof=1)·√252`, built from five
  explicit shifted columns and **masked unless all five future
  returns exist** — the development-stage bug (pandas `std` silently
  using <5 returns near the series end) is confirmed fixed: last 4
  rows of `target_5d` are NaN, last row of `target_1d` is NaN, and
  both targets hand-match.
- **Chronological evaluation — PASS.** `chronological_split` returns
  contiguous in-order ranges (70/15/15); there is no shuffling
  anywhere in `evaluation.py`, `features.py` or `volatility.py`
  (no random-split helper exists). The evaluation model trains on
  the train split only; the production model trains on
  train+validation only — the test split is never fitted on.
  Walk-forward folds are expanding-window with contiguous test
  blocks, in chronological order. The beats-baseline verdict
  requires *both* test MAE and test RMSE to be lower.
- **Model caching — PASS, with documented behaviour.** In-process
  dict keyed by symbol + data fingerprint (row count, last date):
  a re-ingest that adds rows or a newer date invalidates; a process
  restart always retrains (nothing is persisted). Measured on the
  real DB: OGDC cold ~4.0 s, warm 0.041 s; all-15 summary ~14.0 s
  cold. (Stage 7 measured 3.8 s / 14.7 s — consistent.)
- **Reproducibility — PASS, exact.** `_XGB_PARAMS` fixes
  `random_state=42` and all hyperparameters. Re-running
  `scripts/stage7_evaluate.py` (~46 s, all 15 symbols × 2 horizons
  incl. walk-forward) regenerated
  `docs/stage7_evaluation_results.json` with the **identical md5**
  (`82adcd720f5b1c36270aaea48d21e5ba`) — byte-for-byte the same
  numbers as Stage 7 reported. Zero drift.
- **Error handling — PASS.** Unknown symbol → 404 with the standard
  error shape (verified live). Insufficient history (< 250 usable
  rows) → 422 `insufficient_history`, and such symbols are omitted
  from the summary (covered by automated tests on a synthetic short
  series; no real symbol is short). Tier 1 modules never import the
  ML module (grep-verified across policy/risk/trades code), and the
  ML router is registered additively — an ML failure cannot take
  down Tier 1 endpoints (portfolio re-checked 200 after ML calls).
  If XGBoost were unimportable, the service would fall back to
  scikit-learn GradientBoosting **with a different model_version
  ("gbr-vol-v1") and model name in every payload** — never silent;
  on this machine XGBoost 3.4.1 is active (`model: "xgboost"`).
- **Dashboard integration — PASS.** The forecast section
  (`VolatilityForecastSection` in `Dashboard.tsx`) fetches
  independently via `api.volatilityForecasts()`, keeps its own
  loading/error state, and on failure renders "Volatility forecasts
  are unavailable right now. The rest of the dashboard is
  unaffected." It is additive; no existing screen was modified
  behaviourally.
- **Bugs found in this audit:** none in the Stage 7 model code. The
  only defect found and fixed was in this stabilization's own new
  migration script (§3). Two pre-existing conventions were
  documented rather than changed (changing them would alter the
  evaluated model): the `vol_change = 0.0` convention when the
  previous day's volume is 0 (never triggers on this data — zero
  zero-volume days), and the coarse cache fingerprint (see
  limitations).

## 6. Test results (Task 4) — vs the 79-test baseline

- **Full backend suite: 84 passed** (79 Stage 7 baseline + 5 new),
  1 pre-existing Starlette/TestClient deprecation warning. No
  existing test changed or removed.
- **New automated integration tests**
  (`backend/tests/test_stabilization_integration.py`, 5 tests): run
  the real app against a **copy** of the real DB (the real file is
  never written by tests) and assert health/market, portfolio total
  1,000,000, risk metrics ≈ Tier 1 reference values, policy v1
  thresholds unchanged, OGDC-buy rejection stored + verified
  "match" on the copy, and ML forecasts (OGDC + all-15 + 404).
  They skip cleanly if the real DB is absent (fresh clone) or
  predates the migration.
- **Frontend production build: succeeded** (`tsc -b && vite build`,
  ~0.8 s; only the pre-existing >500 kB chunk-size warning).
- **Real-DB integration:** the §4 E2E table (live server, real
  data) — all checks passed.

## 7. Limitations (honest list; also appended to docs/limitations.md)

- Forecasts remain estimates over realised-volatility *proxies*;
  performance is period-dependent (POL loses to the baseline on both
  horizons; MEBL at 5 days) — unchanged from Stage 7, and the model
  was deliberately **not** retuned during this stabilization.
- Model cache is per-process, fingerprint-based, and training under
  concurrent cold requests can duplicate work (deterministic result;
  later store wins). Cold-start latency (~4 s/symbol, ~14 s all-15)
  is inherent to train-on-demand with no persisted artefacts.
- `vol_change` uses a 0.0 convention for a zero previous volume
  (untriggered on current data; documented, not changed).
- No migration framework exists; future changes *to existing
  tables* would need a new hand-written migration in the same
  backup-first style (documented in `docs/ARCHITECTURE.md` §7).
- Frontend verification is HTTP-level; no headless visual render.
- Beta remains unavailable (no KSE-100 file) — untouched by this
  stabilization.
- The real DB now legitimately contains the seed and one
  verification decision (id 1); its decision history is therefore
  no longer empty — that is the application working as designed.

## 8. Final state check

Real DB at the end of this stabilization: **prices 37,119**
(unchanged — the headline requirement), returns 37,104, stocks 15,
index_prices 0, portfolios 1, holdings 4, policies 1, trades 1,
decisions 1. Backup preserved at
`data/backups/psx_riskguard_20261209_211043_pre_stage4_migration.db`
(md5 `03a39a…`, the pre-migration state). Evaluation JSON unchanged
(md5 `82adcd…`). All servers stopped.

## 9. Files created / modified

**Created:**
- `scripts/migrate_stage4_tables.py` — the safe migration
- `backend/tests/test_stabilization_integration.py` — 5 real-DB-copy
  integration tests
- `docs/STAGE7_STABILIZATION_REPORT.md` — this report
- `data/backups/psx_riskguard_20261209_211043_pre_stage4_migration.db`
  — pre-migration backup (local only; `data/` is git-ignored)

**Modified:**
- `docs/ARCHITECTURE.md` — new §7 "Database" (full schema now in the
  real DB, migration + backup practice, no-Alembic note); §5
  dependency list corrected to include xgboost
- `docs/limitations.md` — appended "Stage 7 stabilization" section
- `data/psx_riskguard.db` — migration (5 tables created), seed
  (portfolio/policy), 1 E2E decision (local only; git-ignored)

**Not done:** GitHub push (awaiting approval), Stage 8 (not
started), headless visual rendering, any model/threshold/risk-code
change (none was made).
