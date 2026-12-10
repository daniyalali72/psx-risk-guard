# PSX RiskGuard — Build Report, Stage 9: Portfolio Stress Testing

Date: 2026-12-10. Roadmap v2 Stage 9 (focus area 3), executed as
Phase 2 of the overnight autonomous mission (Phase 1 released
Stages 8 / 8.1 / 8.2 — see `docs/RELEASE_HISTORY.md`).

**What this is:** a deterministic scenario-analysis engine over the
current portfolio. It answers "what would this portfolio be worth
if prices fell by these stated amounts?" It is **not** a forecast,
makes no predictions, creates no database records, and its results
are never read by the policy engine.

## 1. Architecture / design decisions

- The Stage 1 stub `backend/app/risk/stress.py` was completed in
  place (it was the designated Stage 9 module) rather than adding a
  parallel `stress_testing.py`; the API router is
  `backend/app/api/stress_testing.py`, registered additively in
  `main.py`. One stale docstring line each in `main.py` and
  `api/risk.py` (claiming stress testing was unimplemented) was
  corrected.
- **Valuation is reused, not reimplemented:** positions come from
  the Stage 3 `portfolio_risk_report_from_db` (quantity x latest
  stored close, stored sector map). A missing-price guard in the
  stress DB layer turns "held symbol with no price rows" into a
  clean 422 `missing_price_data` instead of an incidental error.
- **Combination rule:** sequential multiplicative shocks —
  `value x (1 - market) x (1 - sector) x (1 - stock)`, each at most
  once per holding. Spec example verified in tests and live:
  100,000 x 0.90 x 0.95 = 85,500 (a 14.5% decline, not 15%).
- **Metrics honesty:** post-shock exposures are recomputed (pure
  arithmetic). VaR / CVaR / max drawdown are returned as `null`
  with a `metrics_not_recalculated` note — an instantaneous shock
  creates no new return history, so no values are invented.
- **Cash is not shocked** (stated in every scenario's assumptions).
- **No persistence:** no `/api/stress/history` endpoint and no
  schema change. Scenario history would need a justified migration;
  none exists in this stage, so runs are computed and discarded.
- **Sectors are the real stored ones** (Oil & Gas, Banking,
  Cement, Fertilizer, Technology, Power) — the spec's "Energy"
  example maps to the actual "Oil & Gas" classification; nothing
  was invented. A holding with an empty/missing classification is
  grouped under an explicit "Unknown" sector.
- Shock inputs are decline sizes as positive fractions; each
  component must be in [0, 0.95] (typed runs require magnitude in
  (0, 0.95]); violations are 422 in the standard error shape.

## 2. Scenario catalogue (for the demo portfolio: 39 scenarios)

- **Market** (uniform): -5%, -10%, -15%, -20% on every holding.
- **Sector**: -10/-15/-20% for each sector actually held
  (Oil & Gas, Banking, Cement for the demo portfolio).
- **Stock**: -10/-20/-30/-40/-50% for each holding.
- **Combined A**: market -10%, Banking extra -5%, Cement extra -10%.
- **Combined B**: market -15%, Oil & Gas extra -10%, largest
  holding (OGDC) extra -15% — stock resolved dynamically.
- **Historical** (one per holding): replay that stock's worst
  observed peak-to-trough decline as a shock on the holding,
  labelled as an observed individual-stock decline, NOT a
  market-wide event (no KSE-100 history exists; none claimed).
  Plus a custom combined endpoint (`POST /api/stress/combined`).

Endpoints: `GET /api/stress/scenarios`, `GET /api/stress/portfolio`
(baseline + observed historical context), `POST /api/stress/run`,
`POST /api/stress/combined`.

## 3. Live verification on the real database (compute-only)

Real uvicorn against `data/psx_riskguard.db` (demo portfolio,
PKR 1,000,000: OGDC 250k, PPL 200k, MEBL 200k, LUCK 150k, cash 200k):

| Check | Result |
|---|---|
| Catalogue | 200, 39 scenarios, all 5 types present |
| Portfolio baseline | total 1,000,000; Oil & Gas 0.45 / Banking 0.20 / Cement 0.15; observed portfolio max drawdown 0.4860 |
| Market -20% | 1,000,000 → **840,000**; loss **160,000**; loss_fraction **0.16** (holdings 800k → 640k, cash unshocked) — exactly the expected values |
| Oil & Gas -20% | loss **90,000** (45% x 1,000,000 x 0.20); loss_fraction 0.09 |
| Combined A | after 897,500; loss 102,500; fraction 0.1025 |
| Combined B | after 813,062.50; loss 186,937.50; fraction 0.1869 |
| Historical LUCK | worst observed decline 83.57% (peak 2025-04-18 → trough 2025-05-08); replayed loss 125,362.13 |
| Per-stock worst drawdowns | OGDC 63.03% (2017-05-24 → 2022-12-21), PPL 77.10% (2018-06-19 → 2022-10-28), MEBL 48.85%, LUCK 83.57% |
| Tier 1 + ML endpoints | `/api/portfolio`, `/api/risk/portfolio`, `/api/trades/history`, `/api/ml/volatility/OGDC` all 200 |
| Read-only proof | DB counts after all runs: prices 37,119, holdings 4, trades **1**, decisions **1**, policies 1 — unchanged |

Per-stock drawdown windows include the unadjusted jumps flagged in
Stage 0 (LUCK's window contains its -79.5% day) — documented in
`docs/limitations.md`, and each historical scenario's assumptions
state its window dates.

## 4. Tests

- New: `backend/tests/test_stage9_stress.py` — **29 tests**: pure
  hand-computed engine cases (uniform, sector + contribution share,
  stock, the 85,500 multiplicative example, triple-shock single
  application, zero-value and empty portfolios, Unknown-sector
  grouping, invalid shocks, negative quantities, not-recalculated
  metrics, drawdown window), API cases (catalogue, baseline,
  market/sector/stock runs, Combined A arithmetic, custom combined,
  historical replay on a fixture with a known 50% drawdown), error
  cases (unknown scenario 404; not-held symbol/sector 422; invalid
  magnitudes 422; missing price 422) and a read-only proof (trades /
  decisions / holdings counts identical after runs).
- **Full backend suite: 137 passed** (108 Stage 8.2 baseline + 29
  new), 1 pre-existing warning.
- **Frontend production build: succeeds.**
- Two bugs were found and fixed during development, both in new
  Stage 9 code only: unescaped literal `%` characters in two
  %-formatted Combined B strings (every stress call returned 400),
  and a sector slug that produced `oil___gas` instead of
  `oil_gas`. No existing file's behaviour changed.

## 5. Frontend

Independent "Portfolio Stress Testing" section on the Dashboard
(own fetches, own loading/error states, not in the main
`Promise.all`): current portfolio value, cash, observed-drawdown
context, a grouped scenario selector (type + magnitude) with the
selected scenario's assumptions, a Run button with validation/error
display, scenario loss in PKR and %, before/after values,
worst-holding and largest-sector-contribution lines, holding- and
sector-level tables, and a Recharts comparison chart of scenario
losses across the headline predefined scenarios. The section
displays verbatim: "Scenario estimates are hypothetical stress
calculations, not predictions of future market performance." All
wording uses "scenario loss", never "expected loss". Empty
portfolio shows an explicit empty state.

## 6. Files

Created: `backend/app/api/stress_testing.py`,
`backend/tests/test_stage9_stress.py`, `BUILD_REPORT_STAGE9.md`,
`docs/RELEASE_HISTORY.md` (Phase 1).
Modified: `backend/app/risk/stress.py` (stub completed),
`backend/app/main.py` (router registration + docstring),
`backend/app/api/risk.py` (docstring only), `frontend/src/api.ts`
(stress types/functions), `frontend/src/screens/Dashboard.tsx`
(new section), `README.md` (Stage 9 section + status),
`docs/limitations.md` (Stage 9 limitations).

Untouched: all Tier 1 engines, Stage 7 and Stage 8 code and
results (`docs/stage8_evaluation_results.json` md5 verified
unchanged: `cbbae7ba4e09300c6f4fa80f55ad2877`), policy thresholds,
the database and all its records.

## 7. Limitations and remaining issues

See `docs/limitations.md` Stage 9 section. Headlines: uniform shock
is a simplification; no beta-scaled sensitivities (no KSE-100
data); historical scenarios are single-stock observations whose
windows can contain unadjusted corporate-action jumps; VaR/CVaR/
drawdown not recalculated under shocks (by design, returned as
null with a note); cash assumed unshocked; results are not
persisted (no audit trail for stress runs). Nothing in this stage
is blocked; Stages 10–13 were not started.
