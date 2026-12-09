# PSX RiskGuard — Demo Script (Tier 1, roadmap section 12)

A presenter script for the Tier 1 demo, with the **real expected
outcomes on the supplied data** (15 PSX symbols, 2016-12-13 to
2026-12-09). Everything below was actually run end-to-end through the
API on 2026-12-10 (Final Tier 1 hardening run, seeded copy of the
database — see the results table at the end). Outcomes are shown
exactly as the system produces them; nothing has been adjusted to
make the demo look better.

> **One thing to know before you present:** on the real 10-year data
> the demo portfolio's historical maximum drawdown is about **48.6%**,
> which is already above the default policy's 15% drawdown limit
> before any trade is proposed. So some trades below are rejected on
> the drawdown rule as well as (or instead of) the exposure rules in
> the roadmap's arithmetic. Danial reviewed this on 2026-12-10 and
> explicitly decided to **keep the strict default drawdown rule
> as-is**. The plain-language explanation to say out loud is in
> Step 4.

## Before you start

Follow the README setup (place the CSVs in `data/raw/psx_prices/`,
install, ingest, seed), then start the backend and the frontend:

```bash
# terminal 1 — backend on :8000 (venv activated, from the project root)
cd backend && uvicorn app.main:app --port 8000

# terminal 2 — frontend on :5173
cd frontend && npm run dev
```

Open http://localhost:5173. Say:

> "This is PSX RiskGuard, a pre-trade risk firewall for the Pakistan
> Stock Exchange. Every trade here is simulated — the system never
> places a real order and this is not investment advice. Prices are
> the latest closes in our local data store, not live quotes."

## Step 1 — The seeded demo portfolio

Open the **Dashboard** (or Portfolio screen). The seed has built one
portfolio worth exactly **PKR 1,000,000** at the latest closes
(2026-12-09):

| Holding | Sector | Last close (PKR) | Quantity | Value (PKR) | Weight |
|---|---|---|---|---|---|
| OGDC | Oil & Gas | 294.29 | 849.502192 | 250,000 | 25% |
| PPL | Oil & Gas | 207.92 | 961.908426 | 200,000 | 20% |
| MEBL | Banking | 541.88 | 369.085406 | 200,000 | 20% |
| LUCK | Cement | 416.87 | 359.824406 | 150,000 | 15% |
| Cash | — | — | — | 200,000 | 20% |

Quantities are fractional because the seed is value-based (quantity =
target value ÷ latest close — roadmap section 12 note).

Say:

> "One million rupees: a quarter in OGDC, a fifth each in PPL and
> Meezan Bank, 15% in Lucky Cement, and 20% kept as cash."

## Step 2 — Dashboard: exposures and risk

On the Dashboard you should see:

- **Oil & Gas sector exposure: 45%** (OGDC 25% + PPL 20%), Banking
  20%, Cement 15%, cash 20%.
- Risk metrics (all-history lookback, 2016–2026): annualised
  volatility **21.19%**, VaR 95 **1.85%**, CVaR 95 **3.00%**, maximum
  drawdown **48.60%**, risk score **42.9 / 100**.
- Beta vs KSE-100 shows as unavailable — no KSE-100 index file has
  been supplied, and the system refuses to invent one.
- An alert for the drawdown breach (48.60% vs the 15% policy limit).
  That alert is real; it is the subject of Step 4.

The active policy is **version 1**, the roadmap defaults: max
single-stock exposure 30%, max sector exposure 50%, minimum cash 5%,
max VaR 95 5%, max drawdown 15%.

## Step 3 — Propose BUY 150,000 PKR of OGDC → REJECTED

Go to the **Trade Simulator**: stock **OGDC**, side **BUY**, amount by
**value = 150,000 PKR**. Submit.

**Actual outcome: REJECTED** (decision #1, policy version 1), with
three violated rules:

| Rule | Before | After trade | Limit | Result |
|---|---|---|---|---|
| Max stock exposure (OGDC) | 25% | 40% | 30% | FAIL |
| Max sector exposure (Oil & Gas) | 45% | 60% | 50% | FAIL |
| Max drawdown | 48.60% | 58.07% | 15% | FAIL |
| Min cash | 20% | 5% | 5% | PASS (exactly at the limit passes) |
| Max VaR 95 | 1.85% | 2.27% | 5% | PASS |

Say:

> "The firewall recomputed the whole portfolio as if the trade had
> happened. One stock would hit 40% against a 30% limit, and the
> energy sector would hit 60% against a 50% limit — so the trade is
> rejected, and every reason is listed with its exact numbers.
> Nothing was bought; a rejected trade changes nothing."

(The roadmap's arithmetic lists the first two violations; the third,
drawdown, appears because of the standing breach explained in
Step 4.)

## Step 4 — Propose BUY 50,000 PKR of LUCK → REJECTED on drawdown

In the Trade Simulator: stock **LUCK**, side **BUY**, **value =
50,000 PKR**. Submit.

**Actual outcome: REJECTED** (decision #2, policy version 1) — on
**max drawdown alone**: 48.60% → 53.79% against the 15% limit. Every
other rule passes (LUCK 15% → 20% vs 30%; Cement 15% → 20% vs 50%;
cash 20% → 15% vs 5% minimum; VaR 1.85% → 1.99% vs 5%).

> **This is the one place the live demo differs from the roadmap
> document**, which expects this trade to be APPROVED. The roadmap's
> arithmetic assumes the portfolio is not already breaking a rule.
> On the real data it is: over the full 2016–2026 history this
> portfolio once fell about 48.6% from peak to trough, and the
> default policy caps drawdown at 15%.

Say this out loud (plain language):

> "This small trade breaks no exposure limit — but it is still
> rejected, because the portfolio itself is already over the
> drawdown limit from its history. The rule is strict, and we
> decided to keep it strict rather than loosen the rules just to
> make the demo pass. That is the firewall doing its job."

## Step 5 — Decision history and Verify → match

Open **Decision History**. Both decisions are listed, most recent
first (#2 LUCK, then #1 OGDC), each with its policy version and
explanation. Open the OGDC decision (#1) and press **Verify**.

**Actual outcome: `match`** — "recomputed decision and rule results
match the stored record". Say:

> "Every decision is stored with the exact portfolio, policy and
> prices it was based on. Verify re-runs the whole evaluation from
> that stored record — and it reproduces the same decision, so the
> log can be trusted and audited."

## Step 6 — Edit the policy, re-propose OGDC

On the Dashboard, open the **Policy editor**. Change **only** "Max
single-stock exposure" from 30% to **45%** and save.

**Actual outcome:** the API creates **policy version 2** (HTTP 201);
version 1 is kept unchanged in the history — policies are never
edited in place.

Re-propose the Step 3 trade (Trade Simulator: OGDC, BUY, 150,000 PKR).

**Actual outcome: REJECTED** (decision #3, recorded against **policy
version 2**) — but notice what changed: the stock-exposure rule now
**passes** (40% vs the new 45% limit). The trade still fails on the
two rules you did not change: Oil & Gas sector 60% vs 50%, and
drawdown 58.07% vs 15%.

Say:

> "Raising one limit created a brand-new policy version — the old
> one is untouched, and this new decision is stamped with version 2,
> so we can always tell which rules produced which decision. The
> stock rule now passes; the trade is still rejected on the sector
> and drawdown rules, which is exactly what the numbers say."

## Closing line

> "That is Tier 1 end to end: real PSX data, real risk maths, a
> policy firewall that explains every rejection, and a decision log
> that can be re-verified. Trades are simulated, prices are
> last-close, and the known limitations — including the missing
> KSE-100 index and the drawdown behaviour you just saw — are
> written down in docs/limitations.md."

## Results table — the hardening run of 2026-12-10

Run through the API (FastAPI TestClient) against a seeded **copy** of
the real database; the real database file was unchanged afterwards
(md5 verified identical before and after).

| Step | Action | Actual outcome |
|---|---|---|
| 1 | Seed demo portfolio | Total exactly PKR 1,000,000; cash 200,000 (20%); holdings OGDC 250,000 / PPL 200,000 / MEBL 200,000 / LUCK 150,000 at 2026-12-09 closes |
| 2 | Dashboard data (`GET /api/portfolio`, `GET /api/risk/portfolio`) | Oil & Gas 45%, Banking 20%, Cement 15%, cash 20%; vol 21.19%, VaR95 1.85%, CVaR95 3.00%, max drawdown 48.60%, risk score 42.9/100, beta null (no KSE-100) |
| 3 | BUY OGDC, value 150,000 PKR | **REJECTED** (decision 1, policy v1): stock 25%→40% vs 30%, sector 45%→60% vs 50%, drawdown 48.60%→58.07% vs 15%; cash and VaR passed |
| 4 | BUY LUCK, value 50,000 PKR | **REJECTED** (decision 2, policy v1) on MAX_DRAWDOWN alone: 48.60%→53.79% vs 15%; all other rules passed. Roadmap expects APPROVED — deviation accepted by Danial, see Step 4 |
| 5 | History + Verify decision 1 | History listed both decisions (newest first); Verify returned **match** |
| 6 | Policy edit: max_stock_exposure 0.30 → 0.45 only; re-propose OGDC buy | Policy **version 2** created (201), v1 unchanged; re-proposal **REJECTED** (decision 3, policy v2): stock rule now passes, sector (60% vs 50%) and drawdown (58.07% vs 15%) still fail; decision recorded against policy version 2 |
