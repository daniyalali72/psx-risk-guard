# PSX RiskGuard

AI-assisted pre-trade risk firewall for the Pakistan Stock Exchange.
An investor holds a simulated portfolio and sets investment rules. Before
a simulated trade, the system recomputes the portfolio, runs risk
analytics, and returns APPROVED or REJECTED with every violated rule
explained.

**Simulated trades only. The system never places real orders and never
gives investment advice.**

Build status: Stages 0–6 complete (data, setup, ingestion, risk
maths, policy engine, API, frontend) — see the
`BUILD_REPORT_STAGE*.md` files and `STAGE0_REPORT.md`. Tier 1 is
complete; Tier 2 (ML, stress testing) has not been built.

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

The Tier 2 endpoints (`POST /api/risk/stress-test`,
`GET /api/ml/volatility/{symbol}`, `GET /api/ml/anomalies/{symbol}`)
are **not implemented** — they belong to Tier 2 (roadmap section 10)
and are left out entirely rather than stubbed with fake responses.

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
