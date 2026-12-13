# PSX RiskGuard — Release History

Every stage was built, tested and verified before its commit.
Test baselines are the full backend suite at that stage; the
frontend production build succeeded at every stage from Stage 6 on.

| Stage | What shipped | Backend tests | Commit |
|---|---|---:|---|
| 0–1 | Data feasibility on Danial's 15 supplied CSVs (37,119 rows verified) + FastAPI/SQLite backend and React frontend scaffold | 1 | `1c42f04c2212e7df99f0f885e1e800aa56925346` |
| 2 | Data ingestion & cleaning into SQLite (37,119 prices, 37,104 returns, sector map) | 7 | `596c1064e08a6deb697263dc2cd4c476218fb412` |
| 3 | Risk maths: volatility, VaR/CVaR, max drawdown, exposures, risk score | 26 | `61996221edef0499c8be9b38d78fd3a3897a7585` |
| 4 | Policy engine (versioned hard rules) + append-only decision log with verify | 43 | `80898a2622ef539785fde49f34b9867f5c971c59` |
| 5 | Tier 1 API (11 endpoints, consistent error shape) | 64 | `fea5e2079e36bc1580d55d269fbc443a2285b076` |
| 6 | Frontend: Dashboard, Portfolio, Trade Simulator, Decision History, Policy Editor | 64 | `4076440ca4bab768f3de13fac22cf20a527a77d6` |
| Tier 1 final | Fresh-copy verification, full demo run, demo script, README/limitations finalised | 64 | `edc97c8efc6d7092ebd52e886a8d4cfe7e1ee291` |
| 7 | XGBoost volatility forecasting (1-day & 5-day), `/api/ml/volatility`, Dashboard panel | 79 | `c938987fdc597ef72a7fa0ba86f90e4632a0a9fc` |
| 7 stabilization | Safe migration adding the 5 Stage 4 tables to the real DB (backup first, prices intact at 37,119), real-DB integration tests, audit | 84 | `bc2a0745c00e7218559af9922351bbc7cbb54fdc` |
| 8 | Isolation Forest anomaly detection, `/api/ml/anomalies`, Dashboard section | 100 | `940d4aee933f5092ff031b3b191594c6ed2b61e9` |
| 8.1 | Anomaly quality audit (analysis only — no code or model changes) | 100 | `bb6ce9d798fc6d8773e491b73f5dbad2634e884b` |
| 8.2 | Category & explanation refinement (R1–R3 only; scores/flags/severities verified unchanged) | 108 | `c8048870cfeae42f12730f7745849e33782d6dd9` |
| 9 | Portfolio stress testing: deterministic scenario engine (market/sector/stock/combined/historical), `/api/stress/...`, Dashboard section | 137 | `8f5c5a091354395be14c0332b1bca8e445ade8ac` |
| 10 | SHAP explainable AI for Stage 7 forecasts: local + global Tree SHAP explanations, `/api/ml/volatility/{symbol}/explanation[/global]`, Dashboard section | 154 | *(implemented locally; pending Danial's release approval — see BUILD_REPORT_STAGE10.md)* |

Standing facts across all releases:

- No blockchain anywhere in the project (final scope decision,
  2026-12-10): no Solidity, Hardhat, Ethers.js or smart contracts.
- Raw price CSVs and the SQLite database are never committed
  (git-ignored, PSX licensing); the database is supplied/built
  locally per the README setup steps.
- `docs/stage8_evaluation_results.json` is the original Stage 8
  evaluation output and is preserved unchanged (md5
  `cbbae7ba4e09300c6f4fa80f55ad2877`).
- ML outputs (Stages 7–8) are warnings/information only and never
  influence trade decisions; stress results (Stage 9) likewise
  never feed trade approval.
