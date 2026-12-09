# PSX RiskGuard — Complete Project Report (Everything Done So Far)

**Date:** 10 December 2026
**Project:** PSX RiskGuard — an AI-assisted pre-trade risk firewall for the Pakistan Stock Exchange
**Built for:** Danial (GitHub: daniyalali72)
**Repository:** https://github.com/daniyalali72/psx-risk-guard (branch: main, latest commit: `edc97c8`)
**Status: Tier 1 is 100% complete, tested and pushed to GitHub.**

---

## 1. What this project is

PSX RiskGuard checks a trade **before** it happens. You have a simulated
portfolio and a set of safety rules (the "policy"). When you propose a
trade, the system builds the portfolio *as it would look after the
trade* and checks every rule:

- If all rules pass → **APPROVED**, and the trade is applied.
- If any rule fails → **REJECTED**, nothing changes, and every broken
  rule is explained in plain numbers.

Every decision is saved permanently with its exact inputs, and any
saved decision can be re-checked later ("Verify") to prove it was not
changed. Trades are **simulated only** — the system never places real
orders and never gives investment advice. There is no blockchain.

The build followed Danial's roadmap document stage by stage, exactly
one stage at a time. Nothing was fabricated: every number in this
report comes from a real run on real data.

---

## 2. How we got here (short history)

1. Danial shared his agent-ready build roadmap (.docx) and asked
   JARVIS to build the project from it.
2. JARVIS first tried to download PSX data automatically. The PSX
   website blocked it (403 error). Danial said: *"Stop — I will
   provide the data myself, you just do the coding."* JARVIS stopped
   and has never fetched market data since.
3. Danial then ran his own script on his side and uploaded **15 CSV
   files** of historical prices. All building used only those files.
4. Stages 0–6 were built, tested and pushed one by one. After Stage 6,
   one demo question was left: the roadmap expected one test trade to
   be APPROVED, but on real data it is REJECTED by the strict
   drawdown rule. Danial decided: **"Keep it as it is — no change."**
5. A final hardening run (fresh-copy test + full demo run) was done,
   and everything was pushed. Tier 1 is finished.

---

## 3. The data (supplied by Danial)

- **15 stocks:** OGDC, PPL, POL, HBL, MEBL, UBL, MCB, LUCK, MLCF,
  DGKC, FFC, EFERT, SYS, TRG, HUBC
- **History:** 13 Dec 2016 → 9 Dec 2026 (about 10 years)
- **Total rows:** 37,119 (each file ~2,459–2,477 rows)
- **Columns:** date, open, high, low, close, volume, is_anomaly
- **Sectors:** Oil & Gas (OGDC, PPL, POL) · Banking (HBL, MEBL, UBL,
  MCB) · Cement (LUCK, MLCF, DGKC) · Fertilizer (FFC, EFERT) ·
  Technology (SYS, TRG) · Power (HUBC)
- **Missing item:** no KSE-100 index file was supplied, so **beta
  cannot be calculated yet**. Nothing was invented to fill this gap.
- The raw CSVs are **not on GitHub** (kept local, PSX licensing) — a
  fresh clone needs the CSVs placed in `data/raw/psx_prices/` first.
  This is written clearly in the README.

---

## 4. What was built, stage by stage

### Stage 0 — Data checking ✅
Every file was verified before any building:
- 0 duplicate dates, 0 missing values, 0 bad (zero/negative) prices,
  0 zero-volume days
- 8 days with price jumps over 15% found (e.g. SYS −81% on
  2025-06-02) — flagged as likely stock splits/bonus issues and
  **left unadjusted**, honestly recorded
- 27 rows marked `is_anomaly=True` in Danial's files
- Report: `STAGE0_REPORT.md`, `data/metadata/data_quality_report.md`

### Stage 1 — Project setup ✅
- Backend: Python + FastAPI, SQLite database, settings from
  environment variables, health check endpoint working
- Frontend: React + TypeScript + Vite + Tailwind scaffold
- README and limitations document started
- Tests at this point: 1 passed; frontend build succeeded

### Stage 2 — Data loading ✅ (commit `596c106`)
- Database tables for stocks, prices, index prices and daily returns
- Loader reads all 15 CSVs; safe to run again (idempotent)
- Missing prices are **never** filled in artificially; the one 11-day
  market closure in May 2021 was logged, not hidden
- Real results: **37,119 prices, 37,104 daily returns, 15 stocks**,
  0 duplicates in the database
- Tests: 7 passed

### Stage 3 — Risk mathematics ✅ (commit `6199622`)
All the risk calculations, each tested against hand-computed answers:
- Daily returns, volatility (annualised), covariance, portfolio
  volatility
- **VaR 95%** and **CVaR 95%** (reported as positive loss numbers)
- Maximum drawdown, stock/sector/cash exposures, risk contribution
  per holding, and a 0–100 **risk score**
- Beta function built and tested on synthetic data, but returns
  "not available" on real data (no KSE-100 file)
- Demo portfolio on real data: volatility **21.2%**, VaR95 **1.85%**,
  CVaR95 **3.0%**, max drawdown **48.6%**, risk score **42.9/100**
- Tests: 26 passed

### Stage 4 — Rules engine + decision log ✅ (commit `80898a2`)
The heart of the system:
- **Default policy:** max 30% in one stock, max 50% in one sector,
  min 5% cash, max VaR95 5%, max drawdown 15%
- Policies are **versioned** — editing creates a new version; old
  versions never change
- Only the *after-trade* portfolio is judged, so a sell that fixes a
  problem can pass
- A buy without enough cash → rejected (`INSUFFICIENT_CASH`); a sell
  of shares you don't have → rejected (`INSUFFICIENT_SHARES`)
- Decisions are **append-only** (cannot be edited or deleted) and
  can be re-verified later; a tampered record is caught
- Safety under pressure: two buys at the same moment — exactly one
  can pass; splitting one big buy into small ones does not cheat the
  rules
- Demo portfolio seeded at exactly **PKR 1,000,000**: OGDC 250,000 ·
  PPL 200,000 · MEBL 200,000 · LUCK 150,000 · cash 200,000
- Key test: BUY PKR 150,000 OGDC → **REJECTED** (stock 25%→40% vs
  30% limit; Oil & Gas sector 45%→60% vs 50% limit; cash rule passed)
- Tests: 43 passed

### Stage 5 — API ✅ (commit `fea5e20`)
All 11 Tier 1 endpoints live and tested:
`GET /health` · `GET /api/market/stocks` · `GET /api/market/{symbol}` ·
`GET /api/portfolio` · `POST /api/portfolio/holdings` ·
`GET /api/risk/portfolio` · `GET /api/policies` · `POST /api/policies` ·
`POST /api/trades/evaluate` · `GET /api/trades/history` ·
`GET /api/trades/{id}/verify`
- Consistent error format, CORS for the frontend, percentages sent
  as fractions (0.30, not 30)
- Tier 2 endpoints were deliberately **not** faked
- Tests: 64 passed

### Stage 6 — Frontend (the screens) ✅ (commit `4076440`)
Four screens + a policy editor, all showing real data:
- **Dashboard** — portfolio value, sector chart, risk gauges, alerts
- **Portfolio** — holdings and exposures
- **Trade Simulator** — propose a trade, get APPROVED/REJECTED with
  reasons (honest note on screen: there is no fake "preview" — a
  submission is a real evaluation, and rejections change nothing)
- **Decision History** — every past decision; one honest gap: the API
  has no per-decision detail endpoint, so stored detail JSON can't
  be shown — reported, not hidden
- "Simulated trades only — not investment advice" shown in header
  and footer
- Frontend build succeeds with zero errors

### Final — Demo run + hardening ✅ (commit `edc97c8`)
- **Fresh-copy test:** the whole project was copied clean (no venv,
  no node_modules, no database) and rebuilt from the README alone:
  install → load data (37,119 prices again) → seed → **64 tests
  passed** → backend up → frontend install/build/dev all working.
  The test caught 3 README mistakes (missing ingest/seed steps) —
  all fixed and re-verified.
- **Full demo scenario run** (on a copy of the database; the real
  one untouched):
  1. Seed = exactly PKR 1,000,000
  2. Dashboard: Oil & Gas 45%, vol 21.19%, VaR95 1.85%, CVaR95 3.0%,
     drawdown 48.6%, risk score 42.90
  3. BUY OGDC 150,000 → **REJECTED** (stock + sector + drawdown)
  4. BUY LUCK 50,000 → **REJECTED on drawdown alone** (see §5)
  5. Decision opened in history → **Verify: match** ✔
  6. Policy edited (stock limit 30%→45%, new version 2) → OGDC trade
     re-proposed → still **REJECTED** (sector + drawdown), correctly
     recorded against policy version 2
- **Demo script written** (`docs/demo_script.md`) — step-by-step
  words Danial can present with, including a plain-language
  explanation of the LUCK rejection
- README and `docs/limitations.md` finalised

---

## 5. The one honest deviation (Danial's decision)

The roadmap's demo script expected *"BUY 50,000 LUCK → APPROVED."*
On the real 10-year data, the demo portfolio's worst historical fall
(max drawdown) is **48.6%**, far above the default **15%** limit — so
the system rejects that trade on the drawdown rule alone. The system
is working exactly as the rules were written; the roadmap's example
simply didn't anticipate how rough the real history is.

Danial was told this three times and on 10 Dec 2026 decided:
**keep the strict rule as-is, no change.** Nothing was adjusted to
make the demo look better.

---

## 6. Test summary

| Stage | Backend tests |
|---|---|
| 1 — Setup | 1 passed |
| 2 — Data loading | 7 passed |
| 3 — Risk maths | 26 passed |
| 4 — Rules engine | 43 passed |
| 5 — API | 64 passed |
| 6 — Frontend | 64 passed + frontend build OK |
| Final hardening | **64 passed** + fresh-copy rebuild OK |

## 7. GitHub commits (all on `main`)

| Commit | What |
|---|---|
| `1c42f04` | Stages 0–1: data verification + project setup |
| `596c106` | Stage 2: data loading |
| `6199622` | Stage 3: risk mathematics |
| `80898a2` | Stage 4: rules engine + decision log |
| `fea5e20` | Stage 5: API |
| `4076440` | Stage 6: frontend |
| `edc97c8` | Final: demo script, README + limitations finalised |

## 8. Known limitations (all documented in the project)

- No KSE-100 data → **beta unavailable** until Danial supplies it
- Prices are last available close from the local data — **not live
  quotes**; no fees or slippage modelled
- 8 large price jumps (likely splits/bonus) flagged, not adjusted
- Raw CSVs are not in the GitHub repo (licensing) — needed locally
  to load data
- Single demo user, no login/authentication (per roadmap MVP scope)
- No machine learning in Tier 1 — by design

## 9. What is NOT done yet (only if Danial wants it)

- **Tier 2:** volatility forecasting, anomaly detection, stress
  testing (warnings only — they can never override the hard rules)
- **Tier 3 (optional in roadmap):** SHAP explanations, hash-chained
  decision log, SBP policy-rate data
- **Demo video:** not recorded (was out of scope)
- **Beta:** waiting only on the KSE-100 CSV from Danial

## 10. Key documents in the repo

- `README.md` — setup, architecture, demo instructions
- `docs/demo_script.md` — the presenter script
- `docs/limitations.md` — every limitation, honestly listed
- `BUILD_REPORT_STAGE0_1.md` … `BUILD_REPORT_STAGE6.md`,
  `BUILD_REPORT_FINAL_TIER1.md` — one verified report per stage
- `data/metadata/` — data sources, dictionary and quality reports
