# PSX RiskGuard — Development Roadmap v2 (Stages 7–13)

**Revised:** 2026-12-10, per Danial's final architectural decision.
**Supersedes:** the Tier 2 / Tier 3 sections of the original roadmap
for all work after Stage 6. Stages 0–6 (Tier 1) are complete, tested
(64 backend tests passing), pushed (main @ `edc97c8`), and **frozen**
— no stage below modifies Tier 1 behaviour.

## Scope decision (final)

- **NO BLOCKCHAIN.** Blockchain, Solidity, Hardhat, Ethers.js and
  smart contracts are removed from the roadmap entirely. The
  original roadmap's optional "hash-chained decision log" idea is
  also removed; tamper evidence is already provided by the Tier 1
  append-only decision log + `verify_decision`, which is preserved.
- **Focus, exclusively:** (1) AI-powered volatility forecasting,
  (2) Isolation Forest anomaly detection, (3) portfolio stress
  testing, (4) SHAP explainable AI, (5) portfolio optimization,
  (6) advanced financial risk analytics.
- Repository review (2026-12-10) found **no blockchain-related
  dependency anywhere** in the codebase or manifests — nothing to
  uninstall; the removal is of planned items only.
- **Existing functionality is unaffected:** no working code changes
  are needed for this revision, and each stage below is additive
  (new modules, new endpoints, new UI panels). All 64 Tier 1 tests
  must still pass at the end of every stage.

## Rules that apply to every stage (unchanged from Tier 1)

One stage at a time. Never fabricate data or results. Chronological
train/test splits only, no look-ahead. Every financial/ML function
gets unit tests with hand-computed or independently checkable
expected values. ML output is a **soft warning only** — it can never
reject a trade or override a hard rule. API numbers stay fractions.
Approximations and limitations go into `docs/limitations.md`. Each
stage ends with: all tests run, a build report, and a push after
review.

---

## Stage 7 — AI-powered volatility forecasting
**Focus area 1.**
- Per-symbol volatility forecaster: ML regression (scikit-learn,
  e.g. gradient boosting / random forest) on lagged returns and
  rolling-volatility features, predicting next-period realised
  volatility.
- Honest baselines to beat: historical volatility and EWMA. The
  model is only accepted if it beats the baselines on a chronological
  hold-out; results reported either way (RMSE/MAE per symbol).
- Endpoint: `GET /api/ml/volatility/{symbol}` — forecast + baselines
  + the data window used. Real `model_version` replaces "none-t1"
  for these outputs only.
- Warnings: if forecast volatility breaches a configurable band, the
  trade evaluation gains a **soft warning** (never a rejection).
- Tests: feature builder (no look-ahead — features at day *t* use
  only data ≤ *t*), split correctness, metric calculations on a
  hand-computed series, endpoint contract.

## Stage 8 — Isolation Forest anomaly detection
**Focus area 2.**
- Isolation Forest (scikit-learn) per symbol (or pooled with symbol
  features) over daily returns, volume change and intraday range.
- Outputs anomaly flags + scores for recent days per symbol;
  endpoint `GET /api/ml/anomalies/{symbol}` (and a summary list).
- Honest labelling: there are no ground-truth labels — flags are
  *statistical outliers*, reported as such. Cross-check against the
  known events in our data (the 8 flagged >15% jumps, the 27
  `is_anomaly` rows in Danial's files) and report agreement.
- Trade evaluation gains a soft warning when the traded symbol has a
  recent anomaly flag. Never a rejection.
- Tests: deterministic seed behaviour, score/flag contract, known
  jump days detected or the miss reported honestly.

## Stage 9 — Portfolio stress testing
**Focus area 3.**
- Scenario engine over the current portfolio: (a) uniform market
  shock (e.g. −10% / −20% / −30% applied via each holding's
  sensitivity), (b) sector shock (one sector −25%), (c) historical
  replay — revalue the portfolio through the worst historical
  windows in the data (e.g. the 48.6% drawdown period), (d) single
  stock crash (largest holding −40%).
- Endpoint: `POST /api/risk/stress-test` — per-scenario portfolio
  value, loss fraction, and post-shock exposures vs policy limits.
- No invented sensitivities: shocks are explicit scenario
  assumptions, shown as such. The SBP interest-rate scenario stays
  **out** unless real SBP policy-rate data is supplied.
- Tests: hand-computed shock arithmetic on a toy portfolio, scenario
  definitions pinned, endpoint contract.

## Stage 10 — SHAP explainable AI
**Focus area 4.** Adds one dependency: `shap` (install verified at
stage start).
- SHAP explanations for the Stage 7 volatility model (which features
  drove this forecast) and the Stage 8 anomaly scores where the
  model supports it.
- Endpoints: explanation payloads added to the Stage 7/8 responses
  (top features, contributions) — additive fields only.
- UI: explanation panel in the frontend (see Stage 13 for full UI
  integration; a minimal panel may land here).
- Plain-language rule: every SHAP chart ships with a one-line
  human explanation; no unexplained charts.
- Tests: explanation sums reconcile with model output within
  tolerance on a small case; payload contract.

## Stage 11 — Portfolio optimization
**Focus area 5.**
- Mean–variance optimizer (scipy) over the 15 symbols using the
  Stage 3 covariance machinery: minimum-variance and
  target-return/max-Sharpe-style portfolios, long-only, weights sum
  to 1.
- Constraints mirror the policy world (per-stock and per-sector caps
  are supported inputs, defaulting to the current policy's limits).
- Endpoint: `POST /api/portfolio/optimize` — suggested weights,
  expected volatility/VaR of the suggested portfolio vs the current
  one, computed with the same Tier 1 risk functions.
- **Advisory only:** a suggestion shown to the user. It never
  executes trades and never changes holdings; applying any part of
  it still goes through the normal trade evaluation and hard rules.
- Tests: toy two-asset cases with known optima, constraint
  enforcement (caps never exceeded), weights sum to 1.

## Stage 12 — Advanced financial risk analytics
**Focus area 6.**
- VaR backtesting: rolling VaR95 vs realised losses, exceedance
  counting, and a Kupiec-style coverage check — reported honestly,
  including if the model fails the check.
- Rolling analytics: rolling volatility / VaR / drawdown series,
  correlation matrix + correlation regime shifts, concentration
  (HHI) over time, risk-contribution trends.
- Beta analytics **only if** Danial supplies the KSE-100 file;
  otherwise this part reports unavailable (nothing fabricated).
- Endpoints: `GET /api/risk/analytics/...` (additive), feeding a
  frontend analytics view in Stage 13.
- Tests: exceedance counting on a hand-built series, rolling-window
  correctness, endpoint contracts.

## Stage 13 — Integration, UI completion and final hardening
- Frontend: Volatility view, Anomalies view, Stress Test view,
  Optimizer view, Analytics view — plus SHAP explanation panels and
  soft-warning display in the Trade Simulator.
- End-to-end demo scenario v2 (extends the Tier 1 demo script):
  forecast → anomaly warning → stress test → optimizer suggestion →
  a trade that still gets judged by the hard rules alone.
- Full regression: all Tier 1 tests (64) + all new tests passing;
  fresh-copy rebuild test as in the Tier 1 hardening; README,
  limitations and demo script updated; final report and push.

---

## Explicitly NOT in this roadmap

Blockchain · Solidity · Hardhat · Ethers.js · smart contracts ·
hash-chained decision log · LSTM · XGBoost risk classifier ·
live trading · investment advice · any feature needing data we do
not have (fundamentals, announcements, SBP rates) unless Danial
supplies that data.

## What is needed from Danial

- Nothing to start Stage 7.
- KSE-100 CSV — only if he wants beta (Stage 12 uses it if present).
- Approval at each stage gate, as before: build → test → report →
  push.
