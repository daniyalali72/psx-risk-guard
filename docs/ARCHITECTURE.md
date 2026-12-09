# PSX RiskGuard — Architecture

**Updated:** 2026-12-10 (scope revision v2)
**Status:** Tier 1 complete and frozen. Stages 7–13 planned in
`docs/ROADMAP_V2.md`. No code was changed by this revision.

---

## 1. Final scope decision — NO BLOCKCHAIN

**PSX RiskGuard does not use blockchain. This is final.**

Removed from all plans, permanently:

- Blockchain of any kind (public, private, or "hash-chained" ledgers
  presented as blockchain)
- Solidity
- Hardhat
- Ethers.js / Web3 libraries
- Smart contracts

**Review finding (2026-12-10):** none of these were ever in the
codebase. The backend is Python-only and the frontend uses only
React + Recharts (see §5). The original roadmap already stated
"there is no blockchain in this project." The only blockchain-adjacent
item anywhere was an *optional, never-built* Tier 3 idea in the
original roadmap — a SHA-256 hash-chained decision log. **That item
is now removed from the plan.** Tamper evidence is already provided
without it: every decision is stored append-only with its exact
inputs, and `verify_decision` re-runs the evaluation and reports
match/mismatch (a tampered record is caught — tested in Stage 4).
That mechanism is preserved unchanged.

## 2. What the project is now focused on

Exclusively:

1. AI-powered volatility forecasting
2. Isolation Forest anomaly detection
3. Portfolio stress testing
4. SHAP explainable AI
5. Portfolio optimization
6. Advanced financial risk analytics

…on top of the preserved Tier 1 pre-trade risk firewall.

## 3. System architecture (as built, Tier 1)

```
Danial's CSVs (15 symbols, 2016–2026, local only)
        │
        ▼
Data layer ── SQLite: stocks · prices · index_prices (empty — no
        │     KSE-100 supplied) · returns · sector map
        ▼
Risk maths ── returns, volatility, covariance, VaR95, CVaR95,
        │     max drawdown, exposures, risk contributions, risk score
        ▼
Policy engine ── versioned hard rules; evaluates the POST-TRADE
        │     portfolio only; APPROVED / REJECTED with reasons
        ▼
Decision log ── append-only; full inputs stored; verify_decision
        │     re-runs and reports match/mismatch (tamper evidence)
        ▼
API (FastAPI) ── 11 Tier 1 endpoints; fractions not percents;
        │     consistent error shape {error:{code,message}}
        ▼
Frontend (React + TS + Vite + Tailwind + Recharts)
          Dashboard · Portfolio · Trade Simulator · Decision History
          · Policy Editor
```

**Planned additions (Stages 7–13)** plug into this without changing
it: an ML layer beside the risk maths (forecasts, anomalies — *soft
warnings only, they can never reject a trade or override a hard
rule*), a stress-testing service beside the policy engine, a SHAP
explanation layer over the ML models, an advisory optimizer, and an
analytics layer over the stored history. New endpoints are additive;
no Tier 1 endpoint changes shape.

## 4. Invariants that Stages 7–13 must not break

- Hard rules reject; ML/statistical output only warns.
- Decisions remain append-only; verify_decision keeps working.
- Policies remain versioned; old versions never change.
- Percentages stay fractions in the API (0.30, not 30).
- VaR / CVaR / drawdown stay positive loss fractions.
- Time-series work uses chronological splits only — no random
  splits, no look-ahead.
- No fabricated data, metrics, or model results — ever. If data is
  missing (e.g. KSE-100), the feature reports unavailable.
- Trades stay simulated; no real orders; no investment advice.
  Optimizer output is a *suggestion shown to the user*, never an
  executed trade.

## 5. Dependencies — current and planned

**Current (verified in repo, 2026-12-10):**
- Backend (`backend/requirements.txt`): fastapi, uvicorn,
  sqlalchemy, pydantic, pandas, numpy, scipy, scikit-learn, pytest,
  httpx
- Frontend (`frontend/package.json`): react, react-dom, recharts
  (+ Vite/Tailwind/TypeScript tooling)

**Blockchain-related dependencies: NONE — none present, none
planned.** No Solidity compiler, no Hardhat, no Ethers.js/Web3, no
smart-contract tooling appears in any manifest or in any plan.

**Planned additions (only when their stage starts, each to be
verified by a real install + test at that stage):**
- Stage 10: `shap` (SHAP explanations)
- Everything else in Stages 7–13 uses libraries already present
  (scikit-learn for Isolation Forest / forecast models, scipy for
  optimization, pandas/numpy throughout).

## 6. Data

- 15 PSX symbols supplied by Danial as CSVs, 2016-12-13 → 2026-12-09,
  37,119 rows; stored locally, git-ignored (PSX licensing).
- KSE-100 index file still missing → beta remains unavailable until
  supplied. No stage in the new plan depends on fabricating it;
  Stage 12 uses it only if it exists.
