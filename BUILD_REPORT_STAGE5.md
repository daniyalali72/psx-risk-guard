# PSX RiskGuard — Build Report, Stage 5 (API)

Date: 2026-12-10. Stage 5 ONLY, per roadmap sections 1, 3 and 10.
No Stage 6 work (the frontend remains the Stage 1 shell), no network
fetching, nothing pushed to GitHub.

## Acceptance: PASSED

- All 11 Tier 1 endpoints from roadmap section 10 are implemented and
  wired into the app; OpenAPI docs generate at `/docs` /
  `/openapi.json` (asserted by a test).
- Full test suite: **64 passed** (the previous 43 plus 21 new Stage 5
  API tests), 1 pre-existing Starlette deprecation warning. No
  existing test was changed or broken.
- Real-DB smoke run (TestClient against a seeded **copy** of the real
  database; the real file's md5 was identical before and after):
  market, portfolio, risk and the demo OGDC rejection all returned
  the Stage 3/4 real values — see "Smoke run" below.

## Files created / changed

| File | Change |
|---|---|
| `backend/app/api/common.py` | New: `ApiError`, the session dependency (binds to `app.state.session_factory`), demo-portfolio selection, stock / latest-close helpers. Documents the error format. |
| `backend/app/api/market.py` | Implemented: `GET /api/market/stocks`, `GET /api/market/{symbol}`. |
| `backend/app/api/portfolio.py` | Implemented: `GET /api/portfolio`, `POST /api/portfolio/holdings`. |
| `backend/app/api/risk.py` | Implemented: `GET /api/risk/portfolio` (Stage 3 report). |
| `backend/app/api/policies.py` | Implemented: `GET /api/policies`, `POST /api/policies` (new version via Stage 4 helpers). |
| `backend/app/api/trades.py` | Implemented: `POST /api/trades/evaluate` (Stage 4 locked path), `GET /api/trades/history`, `GET /api/trades/{id}/verify`. |
| `backend/app/main.py` | `create_app(db_engine=None)` wires the five routers, registers the error-format handlers, and stores the engine + session factory on `app.state` (default: the configured DB, unchanged behaviour; tests bind a temp DB). CORS was already configured in Stage 1 for `http://localhost:5173` and is now exercised by a test. |
| `backend/tests/test_stage5_api.py` | New: 21 tests (listed below). |
| `scripts/stage5_smoke.py` | New: real-DB smoke run on a copy (seed + endpoints + verify). |
| `README.md` | Build status updated; new API section with the endpoint table, error format, CORS and the Tier 2 absence note. |
| `docs/limitations.md` | Stage 5 section: single-demo-portfolio scope, holdings-edit semantics, Tier 2 absence, the drawdown breach visible through the API. |

## Endpoint list (all live)

| Endpoint | Status |
|---|---|
| `GET /health` | Stage 1, unchanged |
| `GET /api/market/stocks` | Implemented — sector + last close + last date per stock |
| `GET /api/market/{symbol}` | Implemented — `start`/`end` inclusive ISO date params, defaults = full stored range; 404 unknown symbol |
| `GET /api/portfolio` | Implemented — holdings (quantity, avg_cost, last close, value, weight), cash, total value, exposures, sector allocation |
| `POST /api/portfolio/holdings` | Implemented — sets a holding's quantity (see semantics below) |
| `GET /api/risk/portfolio` | Implemented — the Stage 3 `portfolio_risk_report` for the current portfolio, plus portfolio id/name |
| `GET /api/policies` | Implemented — current policy + full version history |
| `POST /api/policies` | Implemented — validates with the Stage 4 `Policy` schema, inserts a NEW version (201), returns it plus schema warnings |
| `POST /api/trades/evaluate` | Implemented — stores the decision via the Stage 4 BEGIN IMMEDIATE path and returns the full structured result incl. `decision_id` |
| `GET /api/trades/history` | Implemented — the demo portfolio's decisions, most recent first, `?limit=` (1–500, default 50) |
| `GET /api/trades/{id}/verify` | Implemented — Stage 4 `verify_decision` result (`match`/`mismatch`); 404 for an unknown id |
| Tier 2 (`/api/risk/stress-test`, `/api/ml/volatility/{symbol}`, `/api/ml/anomalies/{symbol}`) | **Not implemented, deliberately** — left out entirely, no stubbed/fake responses (roadmap marks them Tier 2) |

## Design decisions

- **Error format (one shape, everywhere):**
  `{"error": {"code": <str>, "message": <str>}}`; validation errors
  (422) add a `details` list of `{field, message, type}` inside the
  `error` object. Handlers cover `ApiError` (route-raised 4xx),
  `RequestValidationError`, Starlette HTTP errors (404 →
  code `not_found`), stray `ValueError` (400) and unhandled
  exceptions (500, generic message — no internals leaked). Codes
  used: `unknown_symbol`, `no_price_data`, `no_portfolio`,
  `unknown_decision`, `evaluation_failed`, `validation_error`,
  `not_found`, `bad_request`, `http_error`, `internal_error`.
- **Portfolio selection:** single demo user (roadmap section 10), so
  all portfolio endpoints use the portfolio named "Demo Portfolio",
  else the lowest-id portfolio — one rule, in `app/api/common.py`.
- **Holdings POST semantics:** an *edit*, not a trade — it sets the
  quantity (0 removes the position), never moves cash, never runs the
  policy engine, writes no decision. `avg_cost` defaults to the
  latest close for a new holding and is kept for an existing one
  unless supplied. Validated: symbol must exist (404), quantity
  >= 0 and avg_cost > 0 (422). Documented in the route docstring,
  README and limitations.
- **Trade evaluate:** request is `{symbol, side, quantity}` or
  `{symbol, side, value}` (exactly one of quantity/value, both
  > 0, side BUY|SELL — Pydantic, 422 otherwise). The symbol is
  checked against the stocks table and for price data *before*
  evaluation (404 `unknown_symbol` / `no_price_data`, never a 500);
  evaluation itself runs through the Stage 4 locked path on the
  app's engine, so the stored decision, holdings application and
  history are exactly the Stage 4 behaviour. The endpoint's own
  read session is closed first so it cannot sit on a stale snapshot
  while the locked path writes.
- **Policies POST** reuses the Stage 4 `Policy` schema as the request
  body (fractions in [0, 1], null disables VaR/drawdown) and the
  Stage 4 `create_policy` helper; the response carries the schema's
  non-fatal `policy_warnings()` (e.g. sector limit below stock
  limit).
- **Numbers:** fractions everywhere; the trade result and risk
  report are the Stage 3/4 structures unchanged.

## Tests

Full suite, `backend/` in the project `.venv` (Python 3.12.3,
pytest 9.2.0): **64 passed**, 1 pre-existing Starlette deprecation
warning (httpx/TestClient, from Stage 1).

New Stage 5 tests (21) use a temp file DB with the Stage 4 fixture
pattern (4 demo symbols at a constant close of 100, 40 days, zero
returns; demo-named portfolio OGDC 250k / PPL 200k / MEBL 200k /
LUCK 150k / cash 200k; VaR/drawdown-disabled policy):

- Market: stocks list (sector + last close + last date), price
  history defaults and an explicit 3-day range; unknown symbol 404;
  malformed date 422 — both in the error shape.
- Portfolio: GET holdings/cash/exposures (OGDC weight 0.25, Oil &
  Gas sector 0.45, total 1,000,000); POST edit sets quantity, 0
  removes the holding; unknown symbol 404; negative quantity 422.
- Risk: report totals, zero vol/VaR/drawdown on the constant-price
  fixture, sector exposure, `beta_vs_kse100` null.
- Policies: GET current v1 + history; POST creates v2 visible in
  GET, v1 row unchanged; invalid limits (1.5, −0.1) → 422.
- Trades: BUY 150,000 OGDC by value → REJECTED with
  MAX_STOCK_EXPOSURE + MAX_SECTOR_EXPOSURE, stored, listed in
  history, and `verify` returns `match`; BUY 500 LUCK by quantity →
  APPROVED and applied (LUCK 1,500 → 2,000, cash 200k → 150k);
  unknown symbol 404; negative quantity, both/neither of
  quantity+value, and an invalid side → 422; verify of an unknown
  id → 404; history empty before any trade.
- Cross-cutting: CORS header for the frontend origin, OpenAPI
  generated and listing the endpoints, unknown route → 404 in the
  error shape.

## Smoke run (real data, copy of the real DB)

`scripts/stage5_smoke.py` copied `data/psx_riskguard.db` to
`/tmp/stage5_smoke.db`, seeded the demo portfolio there (the real DB
still has only the Stage 2 tables; the real file's md5 was unchanged
afterwards), and called the API through TestClient:

- `GET /api/market/stocks`: 15 stocks; last closes on 2026-12-09 —
  OGDC 294.29, PPL 207.92, MEBL 541.88, LUCK 416.87, POL 663.27,
  FFC 579.48 (full list in the script output).
- `GET /api/portfolio`: total value exactly 1,000,000.00, cash
  200,000 (fraction 0.20); weights OGDC 0.25 / PPL 0.20 / MEBL 0.20 /
  LUCK 0.15; sector allocation Oil & Gas 0.45, Banking 0.20,
  Cement 0.15.
- `GET /api/risk/portfolio`: annualised vol 0.211878, VaR95
  0.018472, CVaR95 0.029962, max drawdown 0.485984, risk score
  42.90, beta null — identical to the Stage 3 smoke values.
- `POST /api/trades/evaluate` BUY 509.701315 OGDC (≈150,000 PKR at
  the latest close) → **REJECTED**, reasons MAX_STOCK_EXPOSURE
  (0.25 → 0.40 vs 0.30), MAX_SECTOR_EXPOSURE (0.45 → 0.60 vs 0.50),
  MAX_DRAWDOWN (0.4860 → 0.5807 vs 0.15); VaR 0.0185 → 0.0227 vs
  0.05 passed; min cash 0.20 → 0.05 passed (boundary). Stored as
  decision 1; `GET /api/trades/1/verify` → **match**; history lists
  it. The drawdown failure is the known Stage 3/4 caveat (the demo
  portfolio breaches the 0.15 drawdown limit on the full-history
  lookback) — the API returns the real computed values, unadjusted.

## Not done / approximated

- Tier 2 endpoints (stress-test, ML volatility, ML anomalies): not
  implemented and not stubbed — they 404 like any unknown route
  until Tier 2 is built.
- No authentication, per the roadmap MVP (single demo user); the
  README already said so and still does.
- `GET /api/trades/history` is scoped to the demo portfolio, like
  every other portfolio endpoint; decisions made for other
  portfolios (none exist in the MVP) would not be listed.
- The frontend is untouched (Stage 6); the Stage 1 shell does not
  call these endpoints yet.
- Nothing pushed to GitHub — parent agent reviews and pushes.
