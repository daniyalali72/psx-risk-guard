# PSX RiskGuard

AI-assisted pre-trade risk firewall for the Pakistan Stock Exchange.
An investor holds a simulated portfolio and sets investment rules. Before
a simulated trade, the system recomputes the portfolio, runs risk
analytics, and returns APPROVED or REJECTED with every violated rule
explained. Every decision is stored with its exact inputs so it can be
re-run and verified.

**Simulated trades only. The system never places real orders and never
gives investment advice.**

Build status: **Tier 1 complete** (Stages 0–6 plus final hardening —
see the `BUILD_REPORT_STAGE*.md` files, `BUILD_REPORT_FINAL_TIER1.md`
and `STAGE0_REPORT.md`). **Stage 7 (AI volatility forecasting)
complete** — see `BUILD_REPORT_STAGE7.md` and
`docs/STAGE7_EVALUATION.md`. Stages 8–13 have not been built.

**Scope (final, revised 2026-12-10):** there is **no blockchain** in
this project — no Solidity, Hardhat, Ethers.js or smart contracts,
in the code or in any plan. Development continues with Stages 7–13
in `docs/ROADMAP_V2.md` (volatility forecasting, Isolation Forest
anomaly detection, stress testing, SHAP, portfolio optimization,
advanced risk analytics), under the architecture in
`docs/ARCHITECTURE.md`. Tier 1 functionality — including the
append-only decision log and tamper verification — is preserved
unchanged.

## Architecture

A modular monolith: a Python/FastAPI backend over a SQLite database,
and a React frontend. Data flows one way:

```
local price store → risk metrics → policy engine (hard rules)
                  → decision record (append-only, verifiable)
                  → API → 4-screen UI
```

- `backend/app/data/` — loader + cleaning for the raw PSX CSVs
  (Stage 2).
- `backend/app/risk/` — returns, volatility, VaR/CVaR, drawdown,
  exposures, risk contributions, 0–100 risk score (Stage 3).
- `backend/app/policy/` — versioned policies, the trade-evaluation
  engine, and the locked decision log with `verify_decision`
  (Stage 4). Hard rules can reject; soft warnings can only warn —
  trade evaluation still has no ML input (Stage 7 forecasts are
  served separately and never enter decisions), so warnings remain
  an empty list.
- `backend/app/ml/` — XGBoost volatility forecasting (Stage 7):
  feature engineering, chronological + walk-forward evaluation,
  per-symbol forecast service. Deliberately not imported by the
  risk or policy engines.
- `backend/app/api/` — the REST endpoints below (Stage 5; ML
  endpoints added in Stage 7).
- `frontend/` — Dashboard, Portfolio, Trade Simulator and Decision
  History screens, plus a policy editor (Stage 6).

Stack: Python 3.11+, FastAPI, SQLAlchemy, SQLite, pandas, NumPy,
SciPy, scikit-learn, XGBoost (Stage 7), pytest. Frontend: React,
TypeScript, Vite, Tailwind, Recharts.

## Data: sources and licensing

15 PSX symbols (OGDC, PPL, POL, HBL, MEBL, UBL, MCB, LUCK, MLCF, DGKC,
FFC, EFERT, SYS, TRG, HUBC), daily OHLCV 2016-12-13 to 2026-12-09,
downloaded with **psxdata** (PSX data portal) and supplied as CSV
files. See `data/metadata/sources.md` and
`data/metadata/data_quality_report.md`.

**The raw CSVs are not in this repository.** PSX restricts
redistribution of its data, so `data/raw/` is git-ignored and the
files are used for this demo only. A fresh clone therefore cannot
ingest or run the demo until the CSVs are supplied separately and
placed in `data/raw/psx_prices/`, named `<SYMBOL>_historical.csv`
(e.g. `OGDC_historical.csv`) with columns
`date, open, high, low, close, volume, is_anomaly`.

**KSE-100 index data has not been supplied**; the `index_prices`
table stays empty and beta / index-relative features are unavailable
until it is. Nothing has been fabricated to fill that gap. See
`docs/limitations.md`.

## Setup (in order)

All commands below were verified end-to-end on a fresh copy of the
project during the final Tier 1 hardening run (2026-12-10).

### 1. Place the data

Put the 15 supplied CSVs in `data/raw/psx_prices/` (see above).

### 2. Backend: install

```bash
cd <the project folder>          # the folder this README is in
python3 -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -r backend/requirements.txt
```

### 3. Ingest the data into SQLite

```bash
.venv/bin/python scripts/stage2_ingest.py
```

(With the venv activated, `python scripts/stage2_ingest.py` from the
project root is the same thing.) This creates
`data/psx_riskguard.db` and loads 37,119 prices and 37,104 daily
returns for the 15 symbols; it also regenerates
`data/processed/returns.csv` and the data-quality reports. It is
idempotent — re-running gives identical counts.

### 4. Seed the demo portfolio

```bash
cd backend && python -m app.db.seed   # from the project root
```

Creates the PKR 1,000,000 demo portfolio (OGDC 250,000, PPL 200,000,
MEBL 200,000, LUCK 150,000 at the latest closes, plus 200,000 cash)
and the default policy as version 1. Idempotent: re-running does not
duplicate it.

### 5. Run the backend

```bash
cd backend && uvicorn app.main:app --port 8000   # from the project root
# GET http://localhost:8000/health  ->  {"status": "ok"}
# Interactive API docs: http://localhost:8000/docs
```

Configuration is via environment variables (see `.env.example`):
`DATABASE_URL` (default: SQLite file at `data/psx_riskguard.db`),
`CORS_ORIGINS`, `APP_ENV`, `APP_NAME`. No secrets in code.

### 6. Run the tests

```bash
cd backend && pytest   # from the project root

64 tests, covering the hand-computed risk and policy cases, ingestion
and every API endpoint. (Run with the venv from step 2 activated.)

### 7. Frontend: install and run

```bash
cd frontend        # from the project root
npm install
npm run dev        # Vite dev server on http://localhost:5173
npm run build      # production build (type-checks first)
```

The dev server proxies `/health` and `/api` to the backend on
port 8000, so start the backend (step 5) first.

## Run the demo

With the backend and frontend running, follow
**`docs/demo_script.md`** — a step-by-step presenter script for the
roadmap section 12 demo scenario (seed → dashboard → OGDC rejection →
LUCK trade → verify → policy edit), written with the **actual
outcomes on the real data**, including the one place they differ
from the roadmap's arithmetic (the LUCK buy is rejected on the
drawdown rule; see the demo script and `docs/limitations.md`).

## API (Stage 5)

Interactive docs: http://localhost:8000/docs (OpenAPI). All endpoints
operate on the single demo portfolio (the MVP has one demo user;
authentication is skipped — roadmap section 10). Every number is a
fraction, not a percentage.

| Endpoint | Function |
|---|---|
| `GET /health` | Liveness |
| `GET /api/market/stocks` | Stocks with sector and last close |
| `GET /api/market/{symbol}` | Price history (`?start=` / `?end=` ISO dates, inclusive; defaults: full range) |
| `GET /api/portfolio` | Holdings, cash, exposures, sector allocation |
| `POST /api/portfolio/holdings` | Add or edit a holding: sets its quantity (0 removes it). A portfolio edit, not a trade — it does not move cash and creates no decision |
| `GET /api/risk/portfolio` | Full Stage 3 risk report |
| `GET /api/policies` | Current policy and version history |
| `POST /api/policies` | Create/update a policy — always a NEW version, validated to fractions in [0, 1]; `max_var_95` / `max_drawdown` may be null (rule disabled) |
| `POST /api/trades/evaluate` | Evaluate `{symbol, side, quantity}` or `{symbol, side, value}` at the latest close; stores the decision and returns the per-rule result |
| `GET /api/trades/history` | Stored decisions, most recent first (`?limit=`) |
| `GET /api/trades/{id}/verify` | Re-run a stored decision: `match` / `mismatch` |

Errors use one JSON shape everywhere, including validation errors:
`{"error": {"code": "...", "message": "..."}}` (validation errors add
a `details` list). CORS is enabled for the frontend dev origin
(`http://localhost:5173`, configurable via `CORS_ORIGINS`).

The remaining later-stage endpoints (`POST /api/risk/stress-test`,
`GET /api/ml/anomalies/{symbol}`) are **not implemented** — they
belong to Stages 9 and 8 respectively and are left out entirely
rather than stubbed with fake responses.

### ML volatility forecasts (Stage 7)

| Endpoint | Function |
|---|---|
| `GET /api/ml/volatility` | Forecast summary for every symbol: historical (21d) volatility, predicted volatility for the next 1 and 5 trading days, risk classification, model version |
| `GET /api/ml/volatility/{symbol}` | Full forecast for one symbol, including per-horizon evaluation metrics (test/validation MAE & RMSE for the model vs the rolling-volatility baseline), split dates, training window and the estimate disclaimer. 404 for an unknown symbol; 422 `insufficient_history` when a symbol has too little usable history |

The model is XGBoost (`model_version: "xgb-vol-v1"`), one regressor
per symbol per horizon, trained on demand from the stored prices and
cached in-process. Forecasts are **statistical estimates, not
guaranteed future outcomes**, and they never influence trade
decisions — the policy engine does not read them. Risk
classifications use heuristic annualised-volatility bands
(LOW < 0.20, MEDIUM 0.20–0.35, HIGH > 0.35); they are display labels,
not policy limits. Full methodology and honest per-symbol results:
`docs/STAGE7_PLAN.md` and `docs/STAGE7_EVALUATION.md`.

Example (abridged, real values for OGDC at the time of writing):

```json
{
  "symbol": "OGDC",
  "historical_volatility": 0.1299,
  "as_of": "2026-12-09",
  "forecasts": [
    {"horizon_days": 1, "predicted_volatility": 0.2243,
     "baseline_volatility": 0.1299, "risk_classification": "MEDIUM"},
    {"horizon_days": 5, "predicted_volatility": 0.2708,
     "baseline_volatility": 0.1299, "risk_classification": "MEDIUM"}
  ],
  "model_version": "xgb-vol-v1",
  "disclaimer": "Volatility forecasts are statistical estimates based on historical data, not guaranteed future outcomes."
}
```

## Known limitations (summary)

Full details in `docs/limitations.md`. In short:

- Raw data is not in git and must be supplied separately (above);
  PSX licensing restricts it to demo use.
- No KSE-100 index data, so beta is unavailable.
- 8 large single-day price jumps (likely splits/bonus) are flagged,
  not adjusted, and inflate volatility / VaR / drawdown.
- The demo portfolio's all-history max drawdown (~48.6%) breaches
  the default policy's 15% limit, so default-policy trades are also
  rejected on drawdown. This was reviewed and **kept as-is** on
  2026-12-10; no default was loosened to make the demo pass.
- Prices are latest stored closes, not live quotes; no fees or
  slippage are modelled.
- Decisions carry `model_version` "none-t1" — trade evaluation uses
  no ML. Stage 7's XGBoost volatility forecasts live behind their
  own endpoints (`model_version` "xgb-vol-v1") and never influence
  decisions; later-stage features (anomalies, stress tests) are
  absent, not stubbed. Forecast limitations are in
  `docs/limitations.md` and `docs/STAGE7_EVALUATION.md`.
- Single demo user, no authentication — do not expose the API
  publicly as-is.
- Simulated trades only; not investment advice.

## Layout

```
data/        raw (git-ignored, supplied separately), processed, metadata
backend/     FastAPI app (app/: main, config, db, data, risk, policy, ml, api), tests
frontend/    React + TypeScript + Vite + Tailwind (4 screens + policy editor)
docs/        limitations.md, demo_script.md
scripts/     ingestion, quality checks and per-stage smoke/verification scripts
```

## Notes

- Percentages in the API are fractions (0.30), not 30. Formatting happens
  only in the UI.
- VaR, CVaR and drawdown are reported as positive loss fractions.
- Authentication is skipped for the MVP (single demo user).
