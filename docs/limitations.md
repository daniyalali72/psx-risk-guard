# Limitations

> The sections below were written stage by stage as the project was
> built; a few describe what was true at that stage (e.g. Stage 1's
> "only /health is implemented"). The **Final Tier 1 summary** at the
> end of this file is the current, consolidated statement and
> supersedes those stage notes wherever they differ.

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

## Final Tier 1 summary (2026-12-10, consolidated)

This is the current state of the finished Tier 1 system; it
supersedes the stage-by-stage notes above where they differ.

- **Data coverage and licensing.** 15 PSX symbols (OGDC, PPL, POL,
  HBL, MEBL, UBL, MCB, LUCK, MLCF, DGKC, FFC, EFERT, SYS, TRG, HUBC),
  daily OHLCV from 2016-12-13 to 2026-12-09 (37,119 rows), downloaded
  by Danial on his own PC with psxdata from the PSX data portal and
  supplied as CSVs. PSX restricts redistribution of its data: the raw
  CSVs are **not in git** (git-ignored), are used for this demo only,
  and must be supplied separately and placed in
  `data/raw/psx_prices/` before ingestion can run — a fresh clone of
  the repository on its own therefore cannot ingest or run the demo
  until those files are placed there (see README).
- **KSE-100 index is missing; beta is unavailable.** No index file
  was ever supplied. The `index_prices` table exists and is empty,
  `beta_vs_kse100` is reported as null with an explanatory note, and
  index-relative features cannot run. The `beta` function itself is
  implemented and unit-tested on synthetic data; no index data has
  been fabricated.
- **Unadjusted price jumps.** 8 single-day moves over 15% (worst:
  SYS -81.00% on 2025-06-02) are flagged as likely splits/bonus
  issues but **not adjusted** (`adjusted_flag` is False everywhere),
  because no reliable adjustment data exists. Those returns flow
  into volatility, VaR/CVaR and drawdown and inflate them.
- **The drawdown breach, and Danial's decision.** The demo
  portfolio's all-history (2016-2026) max drawdown is about 0.486,
  above the default policy's 0.15 `max_drawdown` limit, so under the
  untouched default policy trades are rejected on `max_drawdown` as
  well as on any exposure breach — including the roadmap section 12
  demo's LUCK buy, which is rejected on drawdown alone rather than
  approved as the roadmap's arithmetic expects. On **2026-12-10
  Danial explicitly decided to keep the strict default drawdown rule
  as-is** — no policy default and no risk lookback was changed to
  make the demo pass. `docs/demo_script.md` presents the demo with
  these real outcomes and a plain-language explanation.
- **No fees, no slippage.** All values, trade conversions and the
  reconstructed portfolio history ignore transaction costs.
- **Last-close pricing, not live quotes.** Every price is the latest
  available close in the local data store (2026-12-09 for the
  current data). The system has no live feed; the frozen local data
  is a deliberate design choice so the demo never depends on network
  access.
- **No ML in Tier 1.** Tier 1 contains no machine-learning model at
  all: `model_version` on every decision is the documented constant
  "none-t1", soft warnings are an empty list from the API (the UI
  rendering for them exists but is unexercised), and there are no
  volatility forecasts, anomaly models or stress tests — those are
  Tier 2 and were not built or stubbed with fake output. The
  `is_anomaly` column in the raw CSVs came with psxdata's output; it
  is not a model result of this system, is not stored in the
  database, and is not used in any Tier 1 decision. Any future
  anomaly evaluation (Tier 2) would have only proxy labels, never
  ground truth, per roadmap section 13.
- **Simulated trading only.** The system never places real orders,
  holds no broker connection, and gives no investment advice. The
  frontend states this on every screen.
- **Single demo user; no authentication.** Authentication was
  explicitly cut for the MVP (roadmap sections 0 and 10). Every API
  endpoint operates on the one demo portfolio; there is no per-user
  isolation, and the API must not be exposed publicly as-is.
- **Other standing limitations** (detailed in the stage sections
  above): the risk lookback is the full aligned history with today's
  weights held fixed; SQLite locking guarantees are single-file /
  threaded-evaluator scope only; the holdings endpoint is an edit,
  not a trade; decision detail in the UI is limited to the fields
  the history endpoint returns; the frontend production bundle is a
  single ~618 kB chunk (no code-splitting).

## Stage 7 additions — volatility forecasting limitations (2026-12-10)

The XGBoost volatility forecaster (Stage 7, `docs/STAGE7_PLAN.md`,
results in `docs/STAGE7_EVALUATION.md`) adds these limitations:

- **Forecasts are estimates, not guarantees.** Every API response
  carries the disclaimer, and the Dashboard labels the section
  "estimates". Test-split MAE is roughly 0.13–0.28 of annualised
  volatility — daily volatility is intrinsically noisy and the
  forecast error is large relative to the quantity forecast.
- **Realised-volatility proxies, not true volatility.** The 1-day
  target is a single absolute return (|r| × √252) and the 5-day
  target is the standard deviation of only five returns; both are
  noisy proxies for latent volatility. Model and baseline are scored
  against the same proxies, so the comparison is fair, but neither
  target is "the" volatility.
- **The model does not beat the baseline for every symbol.** On the
  chronological test split XGBoost beats the rolling-21-day baseline
  on 14/15 symbols (1-day) and 13/15 (5-day); **POL loses on both
  horizons and MEBL at 5 days** in the test period. Walk-forward
  averaging over the full decade favours the model on all 15 —
  performance is period-dependent (regime change), and a future
  regime can reverse the ranking again.
- **Training data contains the unadjusted jumps.** The 8 flagged
  >15% single-day moves (likely splits/bonus issues, Stage 0/2) are
  in the training and test data unadjusted, exactly as in Tier 1.
  They inflate targets and features around those dates and flatter
  or punish model and baseline unevenly (notably SYS and UBL, whose
  large test-split "wins" are partly event-driven).
- **Fixed hyperparameters, no per-symbol tuning.** One documented
  XGBoost configuration is used for all symbols/horizons; tuning per
  symbol on the test period would be leakage, so none was done.
  Better per-symbol results are likely possible and are knowingly
  left on the table.
- **Train-on-demand, in-process cache.** Models retrain on the first
  request after a restart or a data change (first per-symbol request
  ~2–4 s; the all-symbols summary ~15 s cold, then cached). No model
  artefacts are persisted or versioned on disk; `model_version`
  ("xgb-vol-v1") identifies the code + configuration, not a stored
  binary.
- **Minimum history.** Symbols with fewer than 250 usable supervised
  rows get a 422 `insufficient_history` response instead of a
  forecast, and are omitted from the all-symbols summary.
- **Forecasts never affect decisions.** The policy engine does not
  read the ML module; trade decisions and their `model_version`
  ("none-t1") are unchanged. The risk-classification bands
  (LOW < 0.20, MEDIUM 0.20–0.35, HIGH > 0.35 annualised) are
  heuristic display labels, not policy limits and not advice.

## Stage 7 stabilization (2026-12-10) — newly confirmed limitations

- **Model cache is per-process and warms up per symbol.** The
  in-process forecast cache lives and dies with the server process:
  after any restart, the first request per symbol retrains (~4 s
  measured for OGDC; ~14 s for a cold all-15 summary), then repeats
  are ~0.04 s. Nothing about the model is persisted between runs;
  reproducibility rests on the fixed seeds/parameters (verified:
  re-running `scripts/stage7_evaluate.py` regenerated
  `docs/stage7_evaluation_results.json` byte-for-byte, md5
  `82adcd720f5b1c36270aaea48d21e5ba`).
- **`vol_change` convention on a zero previous volume.** If a day's
  previous-day volume were 0, the feature is set to 0.0 rather than
  NaN (division is undefined). The real data has zero zero-volume
  days (Stage 0), so this convention never triggers on the current
  dataset; it is recorded here rather than changed, to keep the
  Stage 7 metrics exactly as evaluated.
- **Cache invalidation is coarse.** The cache key is (row count,
  last date) per symbol: a re-ingest that changed historical values
  without changing either would not invalidate a cached forecast
  until restart. Ingestion is append-style in this project, so the
  risk is theoretical; noted for future stages.
- **Concurrent cold requests may duplicate training.** The cache
  check/store is locked, but training happens outside the lock, so
  two simultaneous first requests for the same symbol can both train
  (same deterministic result; the later store wins). Harmless, but
  it means cold-start latency under concurrency is not improved by
  the lock.
- **The real database now contains verification records.** The
  stabilization E2E run seeded the demo portfolio into the real DB
  and evaluated one trade (decision id 1, OGDC BUY PKR 150,000 →
  REJECTED), which is stored in the real decision log by design
  (append-only). Portfolio/risk endpoints require the Stage 4
  tables; a pre-migration database (Stage 2 tables only) still
  cannot serve them — `scripts/migrate_stage4_tables.py` is the
  supported fix, with a backup first.
- **No headless visual render was performed** in the stabilization
  E2E: frontend verification is HTTP-level (app served, API proxied),
  the same standard as Stages 5–6.


## Stage 8 (2026-12-10) — anomaly detection limitations

- **Quota, not evidence.** `contamination = 0.02` instructs the
  Isolation Forest to flag roughly the 2% most unusual days per
  symbol. It does so even in perfectly calm periods, so a steady
  background of false alarms is guaranteed by construction. The
  flagged count (48 per symbol, 720 total on the current data) is
  ≈2% of scorable days *because the quota says so* — it is not a
  finding about the market and not a performance metric.
- **No ground truth, no accuracy claim.** No labelled anomaly set
  exists for this data, so precision/recall/F1 cannot be computed.
  Nothing in the API, the Dashboard, or the docs claims the screen
  is "accurate". The evaluation (`docs/STAGE8_EVALUATION.md`)
  reports counts, rates, distributions, an out-of-sample flag
  rate, and factual overlaps with reference events only.
- **Scores are not probabilities.** `anomaly_score` is
  `−decision_function` — an unbounded relative ranking within one
  symbol's own fit. It is not calibrated and must never be read as
  a probability; a flag is not evidence of fraud, manipulation or
  any wrongdoing. Every API payload carries the `score_note`
  stating this, and the Dashboard prints it.
- **Reference cross-check disagreement (reported, not hidden).**
  None of the 27 psxdata `is_anomaly = True` rows in the raw CSVs
  is flagged by Stage 8, and none of Stage 8's 720 flags coincides
  with one (the reference days' Stage 8 score percentiles have
  median 0.54). psxdata's flagging method is undocumented; the two
  screens evidently measure different things. Of the 8 known >15%
  jump days, 7 are flagged; PPL 2018-10-12 (−15.48%, percentile
  0.976) is not.
- **Category assignment is a heuristic overlay.** The model outputs
  only scores; the category is assigned afterwards from the
  dominant robust-z feature. `pv_interaction`'s trailing-year MAD
  is tiny in calm periods, so its z is systematically large and
  `price_volume` dominates the categories (509 of 720 flags). The
  category is a coarse reading aid, not a model output.
  *(Stage 8.2 refined this — see the Stage 8.2 note below; this
  bullet records the Stage 8 as-built state.)*
- **In-sample production fit.** The API's per-symbol model is fit
  on the full history it scores — the standard way historical
  scans are run, disclosed here and in the evaluation. The
  chronological out-of-sample check (fit first 70%, score last
  30%) found flag rates of 1.26%–8.21% vs the 2% operating point,
  i.e. the 2024–2026 period looks more extreme against a
  2017–2023 fit than the quota assumes. The model was not retuned
  in response.
- **Fit-relative results.** Scores, percentiles and occasionally
  flags can shift after new data is ingested and a model refits.
  Results are reproducible for a fixed dataset (fixed
  `random_state = 42`; a unit test asserts identical flags and
  scores across two runs), not immutable. Nothing is persisted:
  detection is computed on demand and cached in-process only, with
  the same coarse (row count, last date) fingerprint caveat as
  Stage 7's cache.
- **Corporate actions dominate the top band.** The 8 unadjusted
  split/bonus jumps (up to SYS −81.00%) are mechanically the most
  extreme rows in the data and sit at the top of the HIGH severity
  band. They are artefacts of unadjusted prices (Stage 0 finding),
  not market events; explanations describe the numbers only.
- **Calendar gaps.** Returns spanning gaps (weekends, the 11-day
  May 2021 closure) are treated as single daily steps — the same
  convention as Stages 2/3/7 — so resumption-day returns are not
  directly comparable to normal days. Only 2 of the 15 May 2021
  resumption days are flagged (OGDC, LUCK).
- **Per-symbol blindness.** A market-wide event appears as many
  individual symbol flags, not one market event; the evaluation's
  co-occurrence count (20 days with ≥5 symbols flagged, incl.
  2020-03-24/25) is descriptive only.
- **No trade-evaluation integration.** Anomaly flags do not enter
  trade evaluation in this stage — not even as soft warnings.
  Wiring them into the frozen Stage 4 warnings path is deferred
  to Stage 13 (Danial's decision, docs/STAGE8_PLAN.md §13);
  decision records keep `model_version = "none-t1"`.
- **Cold-start latency.** The first anomaly request per symbol
  after a server start fits a model (~1.0–1.3 s measured for OGDC;
  ~14 s for the first all-symbols summary, similar to Stage 7);
  cached repeats are ~0.04 s per symbol. The Dashboard section has
  its own loading state for exactly this, and its failure state is
  isolated from the rest of the Dashboard.

### Stage 8.2 (2026-12-10) — category & explanation refinement

- **Category yardstick refined (method A).** Following the Stage
  8.1 audit (Q1), `pv_interaction`'s deviation z now uses its
  trailing std instead of its MAD scale — the one denominator the
  audit measured as defective (trailing std a median 3.94× the
  MAD scale). The rank-based alternative (R3 / method B) was
  measured and rejected: it collapsed 61.1% of flags into
  `combination` via its saturating z-equivalent, and repairing
  that would have meant retuning the combination rule. Full
  comparison: `docs/STAGE8_2_REFINEMENT_REPORT.md`. The refined
  distribution over the same 720 flags is `price_volume` 31
  (was 509), `volume_spike` 304, `price_move` 238,
  `combination` 111, `volatility_spike` 36. Categories remain a
  heuristic overlay — no accuracy claim attaches to them.
- **Explanations decomposed (R2).** The `pv_interaction`
  fragment no longer quotes the raw product ("signed
  price-volume interaction of +0.24"); it states the day's
  return % and its volume multiple of the 21-day average, both
  computed from the day's own feature values and covered by a
  test that parses them back out and checks them against
  independently computed features. Scores, flags, percentiles
  and severities are byte-for-byte the Stage 8 results
  (snapshot-diff verified, 0 changes).
- **What Stage 8.2 deliberately did NOT fix.** R4 (an
  anomaly-local trailing volume normaliser) was not approved:
  the expanding all-history mean behind `roll_volmean_21` is
  unchanged, so the TRG-type out-of-sample drift channel (audit
  Q2: TRG 7.09% vs the 2% operating point) remains as measured.
  Severity is still a percentile within each stock's own
  history and is **not comparable across stocks** (audit Q6 —
  the smallest HIGH-earning move spans 0.75% to 7.43%); R5–R8
  (drift disclosure, severity labelling, corporate-action
  context tags, a complementary univariate screen for
  price-only extremes like the missed PPL 2018-10-12) were not
  approved and are not implemented. The forest still
  under-ranks single-feature extremes (audit Q5) — unchanged,
  because fixing it would change the model.

## Stage 9 (2026-12-10) — stress testing limitations

- **Uniform shock is a simplification.** The market scenarios apply
  the same percentage fall to every holding. Real stocks do not all
  move together or by the same amount; the scenario is a transparent
  "what if everything fell X%" calculation, not a model of how a
  crash would actually unfold, and it does not claim every stock
  moves exactly with any index.
- **No beta-based sensitivities.** Shocks are not scaled by each
  stock's historical sensitivity to the market, because no KSE-100
  index series exists in this system (beta is unavailable — see
  Stage 3). Inventing sensitivities would be fabrication; if index
  data is ever supplied, beta-scaled shocks could be added as a
  separately labelled advanced analysis, never silently replacing
  the uniform calculation.
- **Historical scenarios are single-stock observations.** Each
  replays one stock's own worst observed peak-to-trough decline as
  a shock on today's holding. They do not establish that a
  market-wide crash of that size happened, and the windows include
  the 8 unadjusted jumps (likely splits/bonus issues) flagged in
  Stage 0 — e.g. LUCK's "worst observed decline" window
  (2025-04-18 to 2025-05-08, -83.6%) contains its -79.5% single-day
  jump of 2025-04-28, so that scenario is closer to a corporate-
  action replay than to a market event. Read the per-scenario
  assumptions, which state the window dates.
- **VaR / CVaR / max drawdown are not recalculated under a shock.**
  They are properties of a historical return series; an
  instantaneous hypothetical price shock creates no new history.
  Results return them as `null` with an explanatory note. Only
  exposures are recomputed post-shock (pure arithmetic on stressed
  values).
- **Cash is assumed unshocked** and keeps its nominal PKR value in
  every scenario (no inflation, FX or bank-risk modelling).
- **No scenario persistence.** Stress runs are computed on read and
  discarded; there is no `/api/stress/history`. Re-running a
  scenario after holdings change gives a different (correct, for
  the new portfolio) result — results are not an audit trail, and
  unlike decisions they are not stored or verifiable after the fact.
- **Sector shocks use the stored sector map only.** A holding whose
  sector classification is missing/empty is grouped under an
  explicit "Unknown" sector; no classification is ever invented.
- **Shock caps.** A single shock component is capped at a 95%
  decline (validation rejects more), and combined shocks are
  multiplicative — so a combined scenario can never produce a
  decline above 100% or negative values, by construction.

## Stage 10 — SHAP explainability limitations

- **Model explanation, not market explanation.** SHAP allocates the
  Stage 7 model's output among its inputs; it does not identify
  real-world causes of volatility, and explanations never feed trade
  approval/rejection.
- **Correlated features.** Return lags, absolute return and rolling
  means/volatilities overlap. Path-dependent Tree SHAP credit
  depends on tree structure and training cover; a correlated feature
  can receive little credit because another feature already splits
  the data, not because it is economically irrelevant.
- **Base-value and method dependence.** Contributions are relative
  to the Tree SHAP base value under `tree_path_dependent` semantics;
  a different explainer semantics (e.g. interventional with a
  background sample) could allocate credit differently. The method
  is named in every payload and never silently substituted.
- **Global sample dependence.** Global importance describes the
  chronological test split for that symbol/horizon (~366–369 rows).
  Rankings differ by symbol, horizon and period; they are not
  universal PSX feature importance.
- **Production training window.** The explained model excludes the
  test split and latest labelled rows by Stage 7 design; the latest
  explained feature row is after the labelled dataset's final row.
  Explanations describe that exact model, not one retrained on all
  data.
- **Forecast error remains.** Explaining a forecast does not make it
  accurate; Stage 7 limitations still apply (noisy realised-vol
  proxies, unadjusted corporate-action jumps, POL underperforming
  its baseline). SHAP values carry no confidence interval and no
  stability guarantee across retraining or data revisions.
- **Clipping.** SHAP reconstructs the raw model output; the
  displayed forecast is floored at zero. Any clipping is disclosed
  (`clipping_applied`), never absorbed into SHAP values. (No
  clipping occurred on the real data at Stage 10 evaluation.)
- **Fallback model not explained.** If XGBoost is unavailable and
  Stage 7 falls back to `gbr-vol-v1`, explanation endpoints return
  503 `explanation_unavailable`; the forecast itself still works.
- **In-process models/cache.** Restarting the backend clears model
  bundles and explanation caches; first request retrains/recomputes
  (~1.4 s median cold per symbol measured). No model artefact is
  persisted. Global payloads are ~270 KB (summary-plot points).
- **Dependency pin.** `shap==0.51.0` (preserves Python 3.11+
  support; pulls numba/llvmlite). Explainer behaviour is verified
  for this version only.
