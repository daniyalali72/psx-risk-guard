# Limitations

## Stage 0 (2026-12-10, data supplied by Danial)

- **KSE-100 index data is missing.** Danial's upload contained 15 stock
  CSVs and no index file. Beta, index-relative metrics and KSE-100
  features cannot run until a KSE-100 CSV is supplied in the same format.
  Nothing has been fabricated to fill this gap.
- The data was downloaded by Danial on his own PC with psxdata because
  fetching from this workspace was blocked (PSX portal timeout, then 403).
  Its provenance is psxdata / the PSX data portal, as recorded in
  `data/metadata/sources.md`.
- Large single-day price jumps (8 days >15%, 5 days >20%; worst SYS
  -81.00% on 2025-06-02) are flagged in the data quality report as likely
  splits/bonus issues. No adjustment has been applied yet; Stage 2 must
  detect and record them with `adjusted_flag`.
- Volume spikes >10x median are common in this data (14 of 15 symbols)
  and are flagged, not treated as errors.
- PSX restricts redistribution of its data; the raw files are git-ignored
  and used for a demo only.
- Simulated trading only; no real orders; not investment advice
  (roadmap section 0).

## Stage 1 (2026-12-10)

- Only `GET /health` is implemented. All other backend modules are
  documented stubs for their roadmap stages; the API routes in
  `backend/app/api/` are not wired into the app yet.
- The frontend is a scaffold shell only; the four Tier 1 screens are
  Stage 6.
- Authentication is skipped for the MVP (single demo user), per roadmap
  section 10; this must be stated in the README (it is).
- Pricing in later stages will use the latest available close from the
  local data store — not live quotes.

## Stage 2 (2026-12-10)

- **Returns are stored in a `returns` DB table** (and exported to
  `data/processed/returns.csv` by the ingestion script), computed from
  each symbol's own consecutive rows. A return spanning a flagged
  corporate-action jump (8 days, listed in the data quality report
  addendum) therefore reflects the unadjusted price change, not an
  economic return; later stages must treat those 8 returns with care.
- **No price adjustment for splits/bonus issues.** The 8 flagged jumps
  are recorded, `adjusted_flag` is False everywhere, and no adjustment
  factor is assumed because no reliable adjustment data exists.
- **No forward-filling.** Gaps >10 calendar days are logged in
  `data/metadata/missing_values_report.md` (15 found — one per symbol,
  all 2021-05-06 → 2021-05-17, an 11-day market closure period) and
  left missing; prices are never invented.
- **KSE-100 still missing:** the `index_prices` table is created but
  empty, so beta remains blocked (Stage 3 will have to document or
  defer beta until the index is supplied).
- The raw files' `is_anomaly` column is not stored in the DB (not in
  the roadmap section 4 schema); it remains in the raw CSVs.
- Sector names in `sector_map.csv` are the companies' well-known full
  names; no legal-name verification against PSX listings was performed.

## Stage 3 (2026-12-10)

- **Lookback window: all available history, aligned on common dates.**
  `portfolio_risk_report` aligns the held symbols on the dates every
  one of them has a price/return (inner join) and uses the whole
  aligned history (~10 years; 2,453 common return dates for the demo
  portfolio) rather than a fixed recent window. This is reproducible
  and avoids an arbitrary cut-off, but old market regimes count as
  much as recent ones — volatility, VaR and drawdown are long-run
  historical figures, not current-regime estimates.
- **No fees, no slippage.** Position values and the reconstructed
  portfolio value series ignore transaction costs entirely
  (roadmap section 3).
- **Last-close pricing.** Holdings are valued at each symbol's latest
  available close in the local data store (2026-12-09 for the current
  data) — not live quotes (roadmap section 3).
- **Unadjusted jumps flow into the risk numbers.** The 8 flagged
  corporate-action jumps from Stage 2 are stored as ordinary returns,
  so they inflate the affected symbols' volatility, the covariance
  matrix, VaR/CVaR and max drawdown (e.g. LUCK's −79.51% day on
  2025-04-28 sits inside the demo portfolio's history). No adjustment
  has been applied because no reliable adjustment data exists.
- **Beta against KSE-100 is unavailable.** No index series was ever
  supplied and `index_prices` is empty, so `portfolio_risk_report`
  reports `beta_vs_kse100` as null with an explanatory note. The
  `beta` function itself is implemented and unit-tested with
  synthetic index data; no index data has been fabricated.
- **VaR/CVaR quantile convention is fixed and documented:** NumPy's
  default linear interpolation (method="linear"), stated in
  `app/risk/metrics.py`. CVaR is the mean loss of returns at or
  beyond that quantile. On samples where the 5% quantile is a gain,
  VaR/CVaR come out negative by formula — that means "no loss at that
  level on this sample", and the values are not floored (except
  inside `risk_score`, where negative components clip to 0).
- **Risk score formula (transparent, no hidden magic numbers):**
  score = 100 × [0.25 × min(HHI/0.50, 1) + 0.30 × min(annualised
  vol/0.60, 1) + 0.25 × min(VaR95/0.10, 1) + 0.20 × min(max
  drawdown/0.50, 1)], with each input clipped at 0 from below.
  Thresholds: HHI 0.50 = two equal holdings; 60% annualised vol =
  a very volatile single stock; 10% one-day VaR95 ≈ the PSX daily
  price limit; 50% drawdown = a severe peak-to-trough loss. The score
  is a relative screening device on these stated scales, not a
  calibrated probability of loss.
- **Weights are today's weights held fixed.** Portfolio returns,
  volatility and risk contributions are computed as if the current
  weights (fractions of total value, cash earning zero return) had
  applied across the whole lookback; the historical portfolio did
  not necessarily hold these positions.
- HHI is the sum of squared *stock* exposures (fractions of total
  portfolio value); cash is not counted as a holding in the HHI.

## Stage 4 (2026-12-10)

- **Decision persistence is one locked transaction.** Evaluation,
  decision storage and (for approvals) applying the trade happen in a
  single SQLite transaction opened with `BEGIN IMMEDIATE`, so the
  holdings read at evaluation are the holdings the decision is based
  on, and a concurrent evaluator waits on the write lock instead of
  reading stale holdings. This guarantee is proven by the Stage 4
  tests only for threaded evaluators on one file database with a busy
  timeout; it says nothing about multi-process deployments or other
  databases. SQLite remains a single-writer store.
- **Evaluation alone never mutates anything.** `evaluate_trade` is a
  pure function. Holdings and cash change only inside
  `evaluate_and_persist_decision`, and only when the decision is
  APPROVED. A `trades` row is written for every evaluation (approved
  or rejected) so each decision record can reference its proposed
  trade; a rejected trade's row does not mean it was executed.
- **Value-based seed quantities.** The demo seed stores quantities
  derived from target market values at the latest close (quantity =
  value / latest close, avg_cost = that close; roadmap section 12
  note), so seeded quantities are fractional (e.g. OGDC 849.502192
  shares). Trades in the engine are by share quantity at the latest
  close; a trade may alternatively be specified by PKR value, which
  is converted at the same price.
- **model_version is "none-t1".** Tier 1 has no ML model in the
  decision path. Soft warnings are passed in by callers and stored
  separately from hard-rule results; they can never reject a trade.
  Tier 2 will introduce a real model version.
- **VaR / drawdown rules fail closed without history.** If a policy
  enables `max_var_95` or `max_drawdown` but the caller supplies no
  usable price/return history, the rule is reported `not_evaluated`
  and the trade is rejected. Setting a limit to None disables the
  rule explicitly (reported `skipped`); the pure-arithmetic tests use
  that, as roadmap section 9 allows.
- **The seeded demo portfolio already breaches max_drawdown on the
  real data.** Its reconstructed all-history max drawdown is about
  0.486 (Stage 3), above the default 0.15 limit, because the Stage 3
  lookback is the full 2016-2026 common history including the
  unadjusted jumps. With the default policy, trades that leave that
  drawdown in place are rejected on `max_drawdown` as well as on any
  exposure breach; that is the rules working as written on this
  lookback, not an engine error, and it is why the arithmetic tests
  disable the drawdown rule.
- **Decisions are append-only in application code.** There is no
  update or delete function for decision rows anywhere in the
  codebase; the Stage 4 tamper test writes to a decision row directly
  via SQLAlchemy only to prove `verify_decision` catches it.

## Stage 5 (2026-12-10)

- **The API serves one demo portfolio.** With authentication skipped
  (MVP, roadmap section 10), every portfolio / policy / trade endpoint
  operates on the portfolio named "Demo Portfolio" if it exists, else
  the lowest-id portfolio. There is no per-user isolation; adding
  users would need the auth the roadmap explicitly cuts for the MVP.
- **POST /api/portfolio/holdings is an edit, not a trade.** It sets a
  holding's quantity directly, does not move cash, does not run the
  policy engine and writes no decision record. Cash and holdings can
  therefore be made mutually inconsistent by editing (e.g. setting a
  large quantity without funding it); trade discipline lives only in
  POST /api/trades/evaluate. This keeps the endpoint honest and
  simple, and the frontend (Stage 6) should label it as an edit.
- **Tier 2 endpoints are absent, not stubbed.** Stress-test and the
  ML volatility / anomaly endpoints return 404 until Tier 2 is built;
  no fake ML output is served anywhere.
- **The demo portfolio still breaches max_drawdown on the real
  data** (Stage 4 note): through the API its risk report shows
  max_drawdown ≈ 0.486 against the default 0.15 limit, so the demo
  OGDC buy is rejected on drawdown as well as on both exposure rules.
  The API returns the computed values as they are.

## Stage 6 (2026-12-10)

- **No pre-submit trade preview.** The Stage 5 API has no preview
  endpoint, so the Trade Simulator cannot show post-trade exposures
  before submitting. Submitting evaluates the trade and stores the
  decision; the result screen shows the engine's post-trade values.
  A REJECTED trade changes nothing; an APPROVED trade is applied by
  the API. The UI states this on the simulator screen rather than
  computing a fake preview client-side.
- **Dashboard alerts are derived in the browser.** They compare the
  current risk report with the current policy limits and list recent
  rejected decisions — all from API responses. There is no alerts
  endpoint and no alert is stored; if the API data changes, the
  alerts change with it.
- **Decision detail is limited to what the history endpoint
  returns.** There is no per-decision detail endpoint, so the detail
  view shows the history fields (trade, decision, policy version,
  explanation, data/model versions, timestamps). The stored snapshot
  and full rule JSON are not exposed; Verify re-runs the stored
  decision and compares decision + rule results, and its result
  (match/mismatch with reason) is what the UI shows.
- **On the real data the roadmap section 12 demo does not play out
  exactly as written.** The demo portfolio already breaches
  max_drawdown (Stage 4/5 notes), so through the UI, as through the
  API: the OGDC 150,000 PKR buy is rejected on stock exposure,
  sector exposure AND drawdown, and the LUCK 50,000 PKR buy is
  rejected on drawdown alone (not approved as in the roadmap's
  arithmetic, which assumes the drawdown rule is not breached).
  Raising the stock limit to 0.45 creates policy v2 as in the demo,
  but the OGDC trade still fails the sector and drawdown rules on
  real data. The UI shows the API's actual results, unadjusted.
