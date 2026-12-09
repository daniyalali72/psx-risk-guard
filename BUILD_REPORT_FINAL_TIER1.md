# PSX RiskGuard — Build Report, Final Tier 1 Hardening

Date: 2026-12-10. Roadmap sections 12 (demo scenario) and 15 (final
stage, **Tier 1 parts only**). Tier 2/3 were not built; no demo video
was recorded (explicitly out of scope). No market data was fetched,
nothing was pushed to GitHub, and **no policy default or risk
lookback was changed** — Danial decided on 2026-12-10 to keep the
strict default drawdown rule as-is, and this run honoured that.

## 1. Clean-clone-style test — PASSED (with one environment failure, fixed)

A fresh copy of the project was made **excluding** `.venv`,
`node_modules`, `frontend/dist`, `__pycache__`, `.pytest_cache`, the
`.db` file, `.git` and the GitHub sync records — i.e. what a fresh
clone contains — **with the 15 raw CSVs copied into
`data/raw/psx_prices/`**. That qualification matters and is now
stated in the README and `docs/limitations.md`: the raw CSVs are
git-ignored (PSX licensing), so a pure GitHub clone has **no data**
and cannot ingest until Danial's CSVs are placed there.

Every step below was run in the fresh copy, in README order:

| Step | Command / action | Real result |
|---|---|---|
| Create venv | `python3 -m venv .venv` (Python 3.12.3) | OK |
| Install backend | `pip install -r backend/requirements.txt` (full requirements, incl. scipy 1.18.1 and scikit-learn 1.10.0 — nothing skipped) | OK, ~50 s including venv creation; all imports verified |
| Ingest | `.venv/bin/python scripts/stage2_ingest.py` | OK, ~8 s: stocks 15, **prices 37,119, returns 37,104, index_prices 0**, 8 flagged jumps, 15 gaps >10 days — identical to the main project |
| Seed | `cd backend && python -m app.db.seed` (venv activated) | OK: "Demo portfolio id=1 with 4 holdings"; re-run is a no-op (idempotent) |
| Backend tests | `cd backend && pytest` | **64 passed**, 1 pre-existing Starlette warning |
| Start backend | `uvicorn app.main:app --port 8000` | OK: `GET /health` → `{"status":"ok"}`; `GET /api/portfolio` → total exactly 1,000,000; risk endpoint returned real values |
| Frontend install | `npm install` (Node v24.22.1, npm 10.9.4) | OK (~9 s) |
| Frontend build | `npm run build` | OK (built in ~1 s; only Vite's >500 kB chunk-size warning) |
| Frontend dev + proxy | `npm run dev` with the fresh backend running | OK: app HTML HTTP 200 on :5173, `/health` and `/api/portfolio` (total 1,000,000) served through the Vite proxy |

**Failure encountered and handled honestly:** the first attempt at
this test placed the fresh copy under `/tmp`, and
`pip install -r backend/requirements.txt` failed with
`OSError: [Errno 28] No space left on device` — `/tmp` on this
machine is a 512 MB tmpfs (82 MB free at the time), too small for a
venv plus the scipy/scikit-learn install. This was an environment
limit, not a project defect. The copy was moved to a scratch
directory on the main disk (`~/workspace/.fresh_test/`, removed
after the run) and the **entire sequence was re-run from scratch**
with the results above. The full, unpinned requirements install —
including the heavy packages — was completed and timed; nothing was
silently skipped.

**README defects found by this test and fixed** (see §4): the old
README's backend section never mentioned ingestion or seeding (a
fresh reader would have started a backend with no data and no
portfolio), it began with a hard-coded `cd psx-riskguard` folder
name, and its layout section still described `docs/demo_script.md`
as a later-stage file. Every command in the rewritten README was
run in the fresh copy, in the form written (activated-venv forms
verified for seed and pytest).

## 2. Demo scenario (roadmap section 12) — run as-is, all 6 steps

Run through the API (FastAPI TestClient) against a **seeded copy**
of the real database with the **default policy (version 1)**. The
real database was never mutated: its md5
(`03a39a15567c5683274efdfdfde5daa1`) was identical before and after
the whole hardening run.

| Step | Actual outcome |
|---|---|
| 1. Seed | Portfolio total exactly **PKR 1,000,000**; cash 200,000 (20%); OGDC 250,000 (qty 849.502192 @ 294.29), PPL 200,000 (961.908426 @ 207.92), MEBL 200,000 (369.085406 @ 541.88), LUCK 150,000 (359.824406 @ 416.87) |
| 2. Dashboard data | Sectors: **Oil & Gas 0.45**, Banking 0.20, Cement 0.15, cash 0.20. Risk: annualised vol **0.2119**, VaR95 **0.0185**, CVaR95 **0.0300**, max drawdown **0.4860**, risk score **42.90**, beta_vs_kse100 **null** (no KSE-100 supplied) |
| 3. BUY OGDC 150,000 PKR | **REJECTED** (decision 1, policy v1) — max_stock_exposure 0.25→0.40 vs 0.30; max_sector_exposure (Oil & Gas) 0.45→0.60 vs 0.50; max_drawdown 0.4860→0.5807 vs 0.15. Min cash (0.20→0.05 vs 0.05) and VaR (→0.0227 vs 0.05) passed |
| 4. BUY LUCK 50,000 PKR | **REJECTED** (decision 2, policy v1) on **MAX_DRAWDOWN alone**: 0.4860→0.5379 vs 0.15; every other rule passed. The roadmap expects APPROVED — the deviation is real, was accepted by Danial with the keep-as-is decision, and is explained in plain language in `docs/demo_script.md`. Nothing was adjusted |
| 5. History + Verify | History returned both decisions, newest first; `GET /api/trades/1/verify` → **match** ("recomputed decision and rule results match the stored record"; stored and recomputed both REJECTED) |
| 6. Policy edit + re-propose | `POST /api/policies` changing **only** `max_stock_exposure` 0.30→0.45 → **201, policy version 2**, v1 unchanged in history. Re-proposed OGDC buy → **REJECTED** (decision 3, recorded against **policy version 2**): the stock rule now passes (0.40 vs 0.45); sector (0.60 vs 0.50) and drawdown (0.5807 vs 0.15) still fail |

`docs/demo_script.md` was written from these results: a presenter
script Danial can follow in the UI, with the real expected outcome
of each step, the exact numbers to point at, and the plain-language
drawdown explanation for Step 4.

## 3. docs/limitations.md — finalised

A consolidated **"Final Tier 1 summary"** section was appended (and
a header note added explaining that the stage-by-stage sections are
historical and the summary supersedes them). It covers, in one
place: data coverage (15 symbols, 2016-12-13 → 2026-12-09, 37,119
rows) and PSX licensing; **raw data not in git** and the
fresh-clone consequence; no fees/slippage; last-close pricing, not
live quotes; **KSE-100 missing → beta unavailable** (nothing
fabricated); the 8 unadjusted jumps; the **drawdown breach and
Danial's 2026-12-10 keep-as-is decision**; **no ML in Tier 1**
(`model_version` "none-t1", empty soft warnings, the raw files'
psxdata-supplied `is_anomaly` column is not a system model output
and is unused; any future anomaly work would have proxy labels
only); simulated trading only; and single demo user / no auth.

## 4. README — final pass

Rewritten and verified against the fresh-copy run (§1):

- **Setup in order:** place the CSVs in `data/raw/psx_prices/` →
  venv + `pip install -r backend/requirements.txt` → ingest
  (`scripts/stage2_ingest.py`) → seed (`python -m app.db.seed`) →
  run backend → tests → frontend install/run. Each step states it
  starts from the project root; no hard-coded clone folder name.
- **Architecture summary** (data → risk → policy → decision log →
  API → UI, with the stage that built each part) and the stack.
- **Data sources + licensing note**, including the explicit
  "raw CSVs are not in this repository" warning and the exact file
  naming/columns ingestion expects.
- **How to run the demo:** points to `docs/demo_script.md`.
- **Known limitations summary** mirroring §3, API table and error
  format kept from Stage 5, layout updated (`demo_script.md` no
  longer described as a later-stage file).
- Build status line updated: Tier 1 complete including final
  hardening; Tier 2/3 not built.

## 5. Files changed (main project)

| File | Change |
|---|---|
| `README.md` | Final pass (§4) |
| `docs/demo_script.md` | **New:** presenter script + results table from the §2 run |
| `docs/limitations.md` | Header note + consolidated Final Tier 1 summary (§3) |
| `BUILD_REPORT_FINAL_TIER1.md` | This report |

No code, policy default, risk function, test or frontend file was
changed in this stage.

## 6. Final verification in the main project

- Backend: `pytest` → **64 passed**, 1 warning (pre-existing
  Starlette `httpx`/TestClient deprecation warning), Python 3.12.3 /
  pytest 9.2.0 in the project venv.
- Frontend: `npm run build` → **succeeded** (`tsc -b && vite build`,
  built in ~1.1 s; JS bundle ~618 kB with Vite's chunk-size warning,
  as in Stage 6).
- Real database untouched throughout: md5
  `03a39a15567c5683274efdfdfde5daa1` before and after (all demo and
  smoke work ran on copies).
- Fresh-copy test (§1): full sequence passed after the `/tmp`
  space failure was diagnosed and the copy relocated; the failure
  and the fix are both reported there, and the scratch copy was
  removed afterwards.

## 7. Not done / out of scope

- **Demo video: not recorded** — explicitly out of scope for this
  stage.
- Tier 2 (volatility forecasting, anomaly detection, stress
  testing) and Tier 3 (hash chain, SHAP, SBP/FX data): not built,
  per the task scope; the roadmap's final-stage items that belong
  to those tiers were not attempted.
- A pure GitHub clone **without** the separately supplied CSVs
  cannot ingest — by design (licensing); documented in README and
  limitations rather than worked around.
- KSE-100 index data is still missing, so beta remains unavailable;
  supplying that one CSV is the only outstanding data item.
- Nothing was pushed to GitHub — the parent agent reviews and
  pushes.
