# PSX RiskGuard — Build Report, Stage 6 (Frontend)

Date: 2026-12-10. Stage 6 ONLY, per roadmap sections 1, 11 and 12.
No backend behaviour was changed (no API gaps required changes; see
"API gaps" below), no network market data was fetched, nothing was
pushed to GitHub.

## Acceptance: PASSED (with the real-data demo caveat documented)

The four screens, the policy editor, and loading/empty/error states
are built against the real Stage 5 API; the production build
succeeds, and the whole flow was verified live through the Vite
proxy against a seeded **copy** of the real database (see
Verification). The roadmap section 12 demo can be performed from
the UI, but on the real data its outcomes differ from the roadmap's
arithmetic for the known reason: the demo portfolio already
breaches `max_drawdown` (see "Demo scenario on real data").

## Files created / changed

| File | Change |
|---|---|
| `frontend/package.json` / `package-lock.json` | `recharts` ^3.11.3 added via `npm install recharts`. |
| `frontend/src/api.ts` | New: typed API client for every endpoint the UI uses (market stocks, portfolio GET + holdings POST, risk report, policies GET/POST, trades evaluate/history/verify). Parses the API error shape `{"error": {code, message, details?}}` into a plain-language `ApiClientError`; a network failure reports "Cannot reach the API. Is the backend running on port 8000?". Fraction→percent / PKR formatting helpers (UI only, global rule 8). |
| `frontend/src/components.tsx` | New: shared UI — Loading, ErrorBox (with retry), Empty, Stat, Section, DecisionBadge, RuleTable (rule / current / post-trade / limit / PASS-FAIL-skipped), FractionBars (concentration bars with an optional policy-limit marker), soft-warning text renderer. |
| `frontend/src/screens/Dashboard.tsx` | New: Dashboard screen + sector pie chart (Recharts). |
| `frontend/src/screens/PolicyEditor.tsx` | New: policy editor component (used on the Dashboard). |
| `frontend/src/screens/PortfolioScreen.tsx` | New: Portfolio screen with quantity editing. |
| `frontend/src/screens/TradeSimulator.tsx` | New: Trade Simulator screen. |
| `frontend/src/screens/DecisionHistory.tsx` | New: Decision History screen with detail panel + Verify. |
| `frontend/src/App.tsx` | Rewritten: app frame with tab navigation between the four screens, the "Simulated trades only — not investment advice" note in the header (and footer), dark neutral theme. |
| `frontend/src/index.css` | Vite template styles replaced with just the Tailwind v4 import. |
| `frontend/src/App.css` | Deleted (Vite template file; was not imported by the Stage 1 shell and is not used). |
| `README.md` | Build status updated to Stages 0–6 complete. |
| `docs/limitations.md` | Stage 6 section appended (no-preview honesty, derived alerts, history-field detail limit, real-data demo deviation). |

## Screen by screen

### Dashboard — `GET /api/risk/portfolio`, `GET /api/policies`, `GET /api/trades/history?limit=10`
- Stat cards: total value, risk score (/100), VaR 95 (with CVaR),
  annualised volatility (with max drawdown) — all from the risk
  report, fractions formatted as percentages in the UI only.
- Sector allocation: Recharts pie chart of `exposures.sectors`
  plus cash, beside fraction bars; the lookback window, data
  version and the API's `beta_note` are shown under the chart.
- Active alerts: **derived in the browser** (documented in the
  code and on screen): current risk-report values compared with
  the current policy's limits (per-stock exposure, per-sector
  exposure, min cash, VaR, drawdown) plus the latest rejected
  decisions from history. On the real data this honestly surfaces
  the drawdown breach: max drawdown ≈ 48.60% vs the 15% limit, with
  text explaining that default-policy evaluations can therefore
  reject on drawdown as well as exposure rules. No alerts endpoint
  exists and none was invented; with no breaches and no rejections
  the UI shows an explicit "no alerts" empty state.
- Recent decisions: the 5 most recent history rows (trade,
  decision badge, policy version).
- Policy editor (below) is mounted under the dashboard, and the
  dashboard reloads after a policy save so alerts use the new
  version.

### Policy editor — `GET /api/policies`, `POST /api/policies`
- Loads the current policy into five percentage inputs
  (max single-stock exposure, max sector exposure, min cash,
  max VaR 95, max drawdown); VaR and drawdown have a "Rule
  disabled" checkbox that sends `null` (the API's disable
  semantics). Shows the current version number, the history count,
  and an expandable version history with each version's limits.
- Save POSTs the policy; the API creates a **new version** (the
  response's version number and any schema `warnings` are shown to
  the user). Validation/API errors are shown via the shared error
  box. Verified live: raising the stock limit to 45% created
  version 2 with HTTP 201.

### Portfolio — `GET /api/portfolio`, `POST /api/portfolio/holdings`, `GET /api/policies`
- Holdings table: symbol, sector, editable quantity, avg cost,
  last close, value, weight %. Saving a row POSTs
  `{symbol, quantity}` and replaces the table with the API's
  returned portfolio; per-row errors are shown inline. The screen
  labels this an **edit, not a trade** (no cash movement, no
  policy check, no decision record — the Stage 5 semantics), and
  notes quantity 0 removes a holding.
- Sector concentration bars and stock weight bars (FractionBars)
  with amber markers at the current policy's sector / stock
  limits; bars turn red over the limit. Cash shown as a fraction.

### Trade Simulator — `GET /api/market/stocks`, `POST /api/trades/evaluate`
- Stock picker from the API (symbol, sector, name, last stored
  close + date shown), side BUY/SELL, and amount as **value (PKR)
  or quantity (shares)** — exactly the API's evaluate contract
  (exactly one of the two is sent).
- Result: APPROVED/REJECTED badge prominent, trade summary
  (quantity × price = value), decision id, policy version, data
  and model versions, the engine's explanation, reason codes, the
  full per-rule table (rule + subject, current value, post-trade
  value, limit, PASS / FAIL with excess / Skipped / Not evaluated),
  soft warnings if the API returns any (the Tier 1 API returns an
  empty list; the rendering is real but currently unexercised),
  and post-trade stock/sector exposure bars plus post-trade cash
  from the result's `post_trade` object.
- **Preview honesty:** there is no preview endpoint, so there is
  no pre-submit preview. The screen states this plainly:
  submitting evaluates and stores the decision, a REJECTED trade
  changes nothing, an APPROVED trade is applied by the API.
  Nothing is computed client-side that pretends to be the engine.

### Decision History — `GET /api/trades/history?limit=100`, `GET /api/trades/{id}/verify`
- Table: id, time, trade, decision badge, policy version, data
  version. "Detail" opens a panel with every field the history
  endpoint returns (decision/trade/portfolio ids, trade, decision,
  policy version, explanation, data version, model version,
  created_at).
- **API gap (reported, not worked around):** there is no
  per-decision detail endpoint, so the stored snapshot, policy
  JSON and stored rule JSON cannot be shown — the panel says so.
  Verify is the API's mechanism for re-checking a decision, and
  the panel's Verify button calls it and shows match/mismatch
  with the API's reason and the stored vs recomputed decisions.

### States and framing
- Every screen has a loading state, an error state that surfaces
  the API's `{error: {message}}` in plain language (with retry
  where a reload makes sense), and an empty state (no holdings,
  no decisions, no alerts, no stocks). The app frame shows
  "Simulated trades only — not investment advice" in the header
  and footer, plus the note that prices are latest stored closes,
  not live quotes.

## API gaps found
- No per-decision detail endpoint (history fields + verify only) —
  handled as described above; no endpoint was invented and the
  backend was not changed.
- No trade preview endpoint — handled with the honest submit-to-
  evaluate flow described above.
- No alerts endpoint — alerts are derived from API data in the
  browser, derivation documented in code, on screen, and in
  `docs/limitations.md`.
No CORS or config change was needed: the Vite proxy
(`/api`, `/health` → localhost:8000) and the Stage 1/5 CORS setup
already cover the dev flow.

## Verification (real output)
- `npm install recharts`: succeeded (recharts ^3.11.3).
- `npm run build` (`tsc -b && vite build`): **succeeded**, no
  TypeScript errors, no `@ts-ignore` used. Output: `dist/index.html`
  0.46 kB, CSS 15.77 kB, JS 618.20 kB (gzip 181.90 kB); Vite's
  >500 kB chunk-size warning is noted (cosmetic for the MVP; no
  code-splitting was added).
- Backend: full pytest suite **64 passed** (unchanged), 1
  pre-existing Starlette warning.
- Live run: backend started with uvicorn on :8000 bound to a
  seeded copy of the real DB (`/tmp/stage6_smoke.db`, seeded with
  `seed_demo`; the real DB's md5 `03a39a15567c5683274efdfdfde5daa1`
  was identical before and after), frontend with `npm run dev`
  on :5173. Through the proxy (http://localhost:5173):
  - `GET /` → HTTP 200 (app HTML).
  - `GET /health`, `/api/market/stocks`, `/api/portfolio`,
    `/api/risk/portfolio`, `/api/policies`, `/api/trades/history`
    → all HTTP 200 with the real Stage 5 values (portfolio total
    exactly PKR 1,000,000, cash 200,000; policy v1 = the roadmap
    defaults).
  - Demo flow: `POST /api/trades/evaluate` BUY OGDC value
    150,000 → **REJECTED**, reasons MAX_STOCK_EXPOSURE
    (0.25 → 0.40 vs 0.30), MAX_SECTOR_EXPOSURE (Oil & Gas
    0.45 → 0.60 vs 0.50), MAX_DRAWDOWN (0.4860 → 0.5807 vs 0.15);
    VaR and min-cash rules passed; decision_id 1, policy v1.
    `GET /api/trades/1/verify` → **match**. History then listed
    the decision.
  - `POST /api/policies` with stock limit 0.45 → HTTP 201,
    version 2. `POST /api/portfolio/holdings` (add SYS quantity
    10, on the copy) → HTTP 200 with the updated portfolio.
  - Error shape through the proxy: `GET /api/market/XXXX` →
    HTTP 404 `{"error": {"code": "unknown_symbol", ...}}` — the
    shape the UI's error states render.
  - The built bundle (`dist/assets/*.js`) was grep-checked and
    contains all screen components/labels: "Trade Simulator",
    "Decision History", "Policy editor", "Active alerts",
    "Sector allocation", "Verify this decision",
    "Max single-stock exposure", "Simulated trades only".
  - Both servers were stopped after verification.
- Not done: no headless-browser render/screenshot check was run
  (no browser tooling was used); rendering was verified by the
  dev server serving the app, the bundle contents, and every API
  call the UI makes returning 200 through the proxy.

## Demo scenario (roadmap section 12) on real data
Steps 1–3 and 5–6 work from the UI as written (seeded 1,000,000
portfolio, Oil & Gas at 45%, OGDC buy rejected on both exposure
rules, decision opens in history, Verify returns match, policy
edit creates v2). Two outcomes differ from the roadmap's
arithmetic, both because of the already-documented drawdown
breach, and the UI shows the API's real results:
- The OGDC buy is additionally rejected on MAX_DRAWDOWN.
- The LUCK buy of 50,000 PKR is REJECTED on MAX_DRAWDOWN alone
  (the roadmap's APPROVED assumes the drawdown rule is not already
  breached by the standing portfolio).
- Re-proposing the OGDC trade under policy v2 (stock limit 0.45)
  still rejects on sector exposure and drawdown, so the "changed
  outcome" in the roadmap is a changed *rule set* (the stock rule
  passes under v2), not an approval, on this data.

## Not done / approximated
- Tier 2 screens/endpoints (stress testing, ML volatility /
  anomalies): not built — the API does not implement them and no
  fake data is shown.
- Soft-warning rendering in the simulator is implemented but
  unexercised: the Tier 1 API returns an empty warnings list.
- No code-splitting: the production bundle is a single ~618 kB
  chunk (Recharts); acceptable for the MVP demo, flagged by Vite.
- The unused Vite template assets (`src/assets/hero.png`,
  `react.svg`, `vite.svg`) were left in place; nothing references
  them.
- Nothing pushed to GitHub — parent agent reviews and pushes.
