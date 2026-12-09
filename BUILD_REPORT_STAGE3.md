# PSX RiskGuard — Build Report, Stage 3 (Risk math)

Date: 2026-12-10. Stage 3 ONLY, per roadmap section 8. No Stage 4 work,
no network fetching, nothing pushed to GitHub.

## Acceptance: PASSED

- All Stage 3 metrics are implemented and unit-tested with the
  roadmap's hand-computed cases; the full test suite passes
  (26 tests: the previous 7 plus 19 new Stage 3 tests).
- `portfolio_risk_report` returns a JSON-serialisable dict with all
  required metrics (verified with `json.dumps` in tests and in a real
  smoke run against the Stage 2 database).
- docs/limitations.md gained a Stage 3 section with the lookback
  window, no-fees and last-close-pricing assumptions, the unadjusted
  jumps caveat, the beta gap, and the full risk-score formula.

## Files created / changed

| File | Change |
|---|---|
| `backend/app/risk/metrics.py` | Fully implemented (was a stub): `daily_returns`, `annualized_vol`, `covariance_matrix`, `portfolio_vol`, `historical_var`, `historical_cvar`, `max_drawdown`, `beta`, `exposures`, `risk_contribution`, `risk_score`, with full docstrings stating the sign convention, the fixed VaR quantile convention, and the annualisation convention. |
| `backend/app/risk/portfolio.py` | Fully implemented (was a stub): pure `portfolio_risk_report(holdings, cash, prices_df, sector_map, returns_df=None)` plus thin DB wrapper `portfolio_risk_report_from_db(session, holdings, cash)` loading stocks/prices/stored returns from the Stage 2 tables. |
| `backend/tests/test_stage3_risk.py` | New: 19 tests, all hand-computed / synthetic (see below). |
| `scripts/stage3_smoke.py` | New: runs the report against the real DB with the roadmap section 12 demo holdings (value-based) and prints JSON. |
| `docs/limitations.md` | Stage 3 section appended (lookback, fees, last-close pricing, unadjusted jumps, beta, VaR convention, risk-score formula, fixed-weights caveat, HHI definition). |

No other modules were modified. `app/risk/stress.py` remains a stub
(Stage 9, Tier 2).

## Conventions fixed and documented (in code docstrings)

- **Sign convention** in every relevant docstring: VaR, CVaR and
  drawdown are positive loss fractions (0.12 = 12% loss); everything
  is a fraction, never a percentage.
- **Annualisation:** covariance matrices are *daily* sample
  covariances (ddof=1). Only `annualized_vol` and `portfolio_vol`
  annualise, each by ×√252 on the standard deviation. A test proves
  single-asset `portfolio_vol` equals `annualized_vol`.
- **VaR quantile convention (fixed):** NumPy default linear
  interpolation (method="linear"). CVaR = −mean of returns at or
  beyond (≤) that quantile, hence CVaR ≥ VaR by construction.
- **Risk score:** 100 × [0.25·min(HHI/0.50,1) + 0.30·min(ann. vol/0.60,1)
  + 0.25·min(VaR95/0.10,1) + 0.20·min(drawdown/0.50,1)], inputs clipped
  at 0. Weights, thresholds and their rationale are in the docstring
  and in docs/limitations.md — no unexplained magic numbers.
- **Lookback:** all available history aligned on the common dates of
  the held symbols (inner join), justified in the portfolio module
  docstring and limitations (reproducible, no arbitrary cut-off; old
  regimes weigh as much as recent ones).

## Hand-computed cases — verified results

- Prices 100, 110, 99 → returns [+0.10, −0.10]. ✓
- Series 100, 120, 90, 110 → max drawdown = 0.25 exactly. ✓
- 100 returns (−0.05 once, 0.01 ninety-nine times): the 5% quantile
  under linear interpolation is at position 0.05·99 = 4.95, between
  two 0.01 values, so quantile = 0.01 and **VaR95 = −0.01** (negative
  by formula — the 5% quantile of this sample is a gain). The CVaR
  tail (returns ≤ 0.01) is the whole sample, mean 0.0094, so
  **CVaR95 = −0.0094**, and CVaR ≥ VaR holds. Both asserted. A second
  loss-tail case (−0.20 once, 0.00 ×19) gives VaR95 = 0.01 and
  CVaR95 = 0.20, also asserted.
- Two-asset, weights 0.5/0.5, annualised vols 0.2/0.2 (daily cov built
  as (0.2/√252)² with the stated correlation): corr 1.0 →
  portfolio vol = 0.2000; corr 0 → 0.14142 (roadmap's ≈0.1414). ✓
- Beta: stock = 2× index returns → beta = 2.0; index vs itself → 1.0.
- Exposures: AAA 300k / BBB 500k / cash 200k → stocks 0.30/0.50,
  sectors 0.30/0.50, cash 0.20, fractions sum to 1.
- Risk score: 0 at all-zero inputs, 100 at all-max inputs, and a
  concentrated volatile portfolio scores strictly higher than a
  diversified calm one.
- Risk contributions: equal weights / equal variances → 0.5/0.5,
  summing to 1.

## Tests

Full suite, `backend/` in the project `.venv` (Python 3.12.3):
**26 passed**, 1 pre-existing Starlette deprecation warning
(httpx/TestClient, from Stage 1). That is the previous 7 (1 health +
6 Stage 2) plus 19 new Stage 3 tests. No existing test was changed
or broken.

## Smoke run against the real DB (not a test expectation)

`scripts/stage3_smoke.py`, demo portfolio by value — OGDC 250,000,
PPL 200,000, MEBL 200,000, LUCK 150,000, cash 200,000 (total
PKR 1,000,000, converted to quantities at the 2026-12-09 closes:
OGDC 294.29, PPL 207.92, MEBL 541.88, LUCK 416.87):

- Exposures: OGDC 0.25, PPL 0.20, MEBL 0.20, LUCK 0.15, cash 0.20;
  sectors Oil & Gas 0.45, Banking 0.20, Cement 0.15 — exactly the
  roadmap section 12 demo values.
- Annualised portfolio vol **0.2119**, VaR95 **0.01847**,
  CVaR95 **0.02996**, max drawdown **0.4860** (over the full
  2016-12-13 → 2026-12-09 common history, 2,453 aligned return
  observations; includes the unadjusted LUCK −79.51% jump day),
  HHI **0.165**, risk score **42.90**.
- Risk contributions: OGDC 0.3349, PPL 0.2941, MEBL 0.1782,
  LUCK 0.1928 (sum = 1.0).
- `beta_vs_kse100`: null, with the documented note (no index data
  supplied; nothing fabricated).

## Not done / approximated

- Beta against the real KSE-100: impossible until Danial supplies an
  index series; implemented and tested synthetically, reported as
  None in the report.
- Portfolio history is reconstructed with today's weights held fixed
  (standard for this kind of report) — stated in limitations.
- The pure report's returns-from-prices path (when `returns_df` is
  omitted) assumes the held symbols share the price frame's dates;
  the DB wrapper always passes the stored, date-aligned returns,
  which is the path used in practice and in the smoke run.
- No policy engine, no API wiring, no stress testing — Stages 4, 5
  and 9 by design.
- Nothing pushed to GitHub — parent agent reviews and pushes.
