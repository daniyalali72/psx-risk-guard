# PSX RiskGuard

AI-assisted pre-trade risk firewall for the Pakistan Stock Exchange.
An investor holds a simulated portfolio and sets investment rules. Before
a simulated trade, the system recomputes the portfolio, runs risk
analytics, and returns APPROVED or REJECTED with every violated rule
explained.

**Simulated trades only. The system never places real orders and never
gives investment advice.**

Build status: Stage 0 (data) and Stage 1 (setup) complete — see
`STAGE0_REPORT.md` and `BUILD_REPORT_STAGE0_1.md`. Later stages follow
the roadmap one at a time.

## Data

15 PSX symbols (OGDC, PPL, POL, HBL, MEBL, UBL, MCB, LUCK, MLCF, DGKC,
FFC, EFERT, SYS, TRG, HUBC), daily OHLCV 2016-12-13 to 2026-12-09,
downloaded with psxdata and stored under `data/raw/psx_prices/`
(git-ignored; PSX restricts redistribution — demo use only).
**KSE-100 index data has not been supplied yet**; beta and index-relative
features are blocked until it is. See `data/metadata/sources.md`,
`data/metadata/data_quality_report.md` and `docs/limitations.md`.

## Run the backend

```bash
cd psx-riskguard
python3 -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000
# GET http://localhost:8000/health  ->  {"status": "ok"}
```

Configuration is via environment variables (see `.env.example`):
`DATABASE_URL` (default: SQLite file at `data/psx_riskguard.db`),
`CORS_ORIGINS`, `APP_ENV`, `APP_NAME`. No secrets in code.

## Run the tests

```bash
cd backend
pytest
```

## Run the frontend

```bash
cd frontend
npm install
npm run dev        # Vite dev server on http://localhost:5173
```

The dev server proxies `/health` and `/api` to the backend on port 8000.

## Layout

```
data/        raw (git-ignored), processed, metadata (sources, quality report)
backend/     FastAPI app (app/: main, config, db, data, risk, policy, ml, api), tests
frontend/    React + TypeScript + Vite + Tailwind
docs/        limitations.md, evaluation.md, demo_script.md (later stages)
scripts/     Stage 0 fetch + quality-check scripts
```

## Notes

- Percentages in the API are fractions (0.30), not 30. Formatting happens
  only in the UI.
- VaR, CVaR and drawdown are reported as positive loss fractions.
- Authentication is skipped for the MVP (single demo user).
