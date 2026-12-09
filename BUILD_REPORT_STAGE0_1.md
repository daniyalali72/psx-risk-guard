# PSX RiskGuard — Build Report, Stages 0–1

Date: 2026-12-10. Built sequentially: Stage 0 finished and tested before
Stage 1 began. Nothing was pushed to GitHub.

## Stage 0 — Data feasibility: ACCEPTED with one unmet item

Data source: Danial downloaded the data himself on his PC with psxdata
(PSX data portal) and uploaded it; the 15 CSVs were already copied
unchanged into `data/raw/psx_prices/`. No network fetching was attempted.

Checks run — `scripts/stage0_quality_checks.py` (rewritten this stage),
real output:

- 15 symbols, 37,119 rows total, every file 2016-12-13 to 2026-12-09
  (~9.99 years; roadmap target was 3 stocks / 3 years — exceeded).
- Duplicate dates: 0. Missing values: 0. Zero/negative prices: 0.
  Zero-volume days: 0 (all symbols).
- Volume spikes >10x median: present in 14/15 symbols (SYS 160, worst
  127.7x median on 2026-01-08; TRG none).
- Large close jumps: 8 days >15%, 5 days >20%. Worst: SYS -81.00%
  (2025-06-02), LUCK -79.51% (2025-04-28), UBL -50.05% (2025-06-23),
  SYS -47.21% (2022-03-31) — flagged as likely splits/bonus, not adjusted.
- `is_anomaly=True`: 27 rows total.
- Full results: `data/metadata/quality_check_results.json` and
  `data/metadata/data_quality_report.md`.

Unmet item: **KSE-100 index was not supplied** and was not fabricated.
Beta and index-relative features are blocked until Danial supplies it.
Documented in `data/metadata/sources.md`,
`data/metadata/data_quality_report.md`, `docs/limitations.md` and
`STAGE0_REPORT.md` (rewritten; the old "blocked" report is superseded).

`.gitignore` covers `data/raw/` (verified: it also now covers `.env`,
`*.db`, `node_modules/`, `frontend/dist/`).

## Stage 1 — Project setup: ACCEPTED

Created:

- Backend structure per roadmap section 2: `backend/app/` with
  `main.py` (FastAPI app, `GET /health` → `{"status": "ok"}`),
  `config.py` (environment variables, no secrets), `db/` (`session.py`
  SQLAlchemy/SQLite engine + `get_db`, `models.py` with the declarative
  Base only, `seed.py` honest stub), and package stubs for `data/`,
  `risk/`, `policy/`, `ml/`, `api/` (market, portfolio, risk, trades,
  policies routers) — each stub states which stage implements it.
- `backend/pyproject.toml` (Python >=3.11, FastAPI/SQLAlchemy/pandas/
  numpy/scipy/scikit-learn, pytest config) and
  `backend/requirements.txt`; `.env.example`.
- `backend/tests/test_health.py`.
- Frontend: real Vite React + TypeScript scaffold (created with
  `npm create vite`), Tailwind CSS v4 wired via `@tailwindcss/vite`,
  `/health` and `/api` proxied to localhost:8000, `App.tsx` replaced
  with an honest Stage 1 shell (no fake numbers or placeholder charts)
  carrying the "simulated trades only" note.
- `README.md` with run instructions (backend, tests, frontend) and the
  MVP no-authentication note; `docs/limitations.md` updated.

Tests and verification — real results:

- pytest (in `backend/`, project `.venv`, Python 3.12.3, pytest 9.2.0):
  **1 passed** (`test_health_returns_ok`), 1 Starlette deprecation
  warning about httpx/TestClient.
- Live backend check: `uvicorn app.main:app --port 8000`, then
  `curl http://localhost:8000/health` returned `{"status":"ok"}` (200).
- Frontend: `npm install` and Tailwind install succeeded;
  `npm run build` succeeded (built in 394ms); `npm run dev` started
  (Vite ready in 398ms) and served HTTP 200 on http://localhost:5173/.

## Not done / approximated

- KSE-100 index: missing (see above) — the only Stage 0 gap.
- DB tables (roadmap section 4), seed data, ingestion/cleaning, risk
  math, policy engine, API routes beyond /health, and the four frontend
  screens are later stages by design; the files exist only as stubs.
- scipy and scikit-learn are listed in requirements for later stages but
  were not installed into this venv (not needed for Stage 1); the README
  install step installs them.
- `scripts/stage0_fetch.py` is a leftover from the blocked 2026-12-09
  run; it is not part of the supplied-data path (Danial's script is
  `scripts/download_psx_danial.py`).
- Nothing pushed to GitHub — parent agent reviews and pushes.
