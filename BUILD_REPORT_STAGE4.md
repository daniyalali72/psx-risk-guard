# PSX RiskGuard — Build Report, Stage 4 (Policy engine and decision log)

Date: 2026-12-10. Stage 4 ONLY, per roadmap sections 3, 4 and 9. No
Stage 5 work (API route modules remain stubs), no network fetching,
nothing pushed to GitHub.

## Acceptance: PASSED

- All tests pass: **43 passed** in the full suite (the previous 26
  plus 17 new Stage 4 tests), 1 pre-existing Starlette deprecation
  warning. No existing test was changed or broken.
- Every rejection lists every violated rule with exact numbers
  (per-rule current value, post-trade value, limit, passed, excess),
  and the explanation is built only from those computed values — a
  test extracts every number from the OGDC rejection explanation and
  asserts each one appears in the structured result.
- The seed reproduces the demo portfolio from a clean database
  (test) and against a copy of the real Stage 2 database (script run,
  real numbers below).

## Files created / changed

| File | Change |
|---|---|
| `backend/app/db/models.py` | Added Stage 4 tables per roadmap section 4: `Portfolio`, `Holding`, `PolicyRow` (table `policies`), `Trade`, `Decision`, with unique constraints on (portfolio_id, symbol) for holdings and (portfolio_id, version) for policies. Header note updated (it previously said these tables were not built yet). |
| `backend/app/policy/schema.py` | Implemented: Pydantic `Policy` with the roadmap defaults (0.30 / 0.50 / 0.05 / 0.05 / 0.15), all limits validated to [0, 1], `max_var_95` / `max_drawdown` nullable (= rule disabled), sector < stock limit produces a warning, never an error. `DEFAULT_POLICY`. |
| `backend/app/policy/engine.py` | Implemented: pure `evaluate_trade(portfolio, trade, policy, prices, warnings, sector_map=None, returns_df=None)` — see design decisions. |
| `backend/app/policy/decisions.py` | Implemented: policy versioning (`create_policy` / `update_policy` alias, `get_latest_policy`, `get_policy_history`), `evaluate_and_persist_decision` (= `persist_decision`) under BEGIN IMMEDIATE, `verify_decision`, `MODEL_VERSION = "none-t1"`. No update/delete path for decisions. |
| `backend/app/db/seed.py` | Implemented: `seed_demo(session)` + `python -m app.db.seed`. Also creates any missing tables first (a Stage 2-built DB predates the Stage 4 tables — found by the real-DB seed run, see below). |
| `backend/tests/test_stage4_policy.py` | New: 17 tests (listed below). |
| `docs/limitations.md` | Stage 4 section appended: locking scope, apply semantics, value-based seed quantities, model_version meaning, fail-closed VaR/drawdown, the demo portfolio's pre-existing drawdown breach, append-only note. |

## Design decisions

- **Trade representation:** a trade is `{symbol, side}` plus exactly
  one of `quantity` (shares, priced at the trade price) or `value`
  (PKR; implied quantity = value / price). The price is
  `trade["price"]` if given, else the latest close from `prices`
  (a `{symbol: price}` dict, or a wide close-price DataFrame whose
  last row is the latest close and whose history feeds VaR/drawdown).
  Portfolios use the Stage 3 representation: holdings carry `value`
  or `quantity` (+ the price map), sectors on the holding or via
  `sector_map`.
- **Apply semantics:** `evaluate_trade` is pure and mutates nothing.
  Only `evaluate_and_persist_decision` applies a trade, only when
  APPROVED, in the same transaction as the decision row: holding
  quantity adjusted (avg_cost becomes the quantity-weighted average
  on buys; a holding sold to zero is removed) and cash moved by the
  trade value. A `trades` row is written for every evaluation so the
  decision can reference its proposed trade; rejected trades change
  no holdings (tested).
- **Locking:** one connection, `BEGIN IMMEDIATE` before any read,
  all reads/writes through a session bound to that connection,
  commit at the end. Concurrent evaluators serialise on the SQLite
  write lock (engines in the tests set a 30s busy timeout). Split
  orders therefore see the holdings left by earlier approved orders.
- **Sufficiency short-circuit:** INSUFFICIENT_CASH / INSUFFICIENT_SHARES
  reject immediately with only that check in the rule list — the
  post-trade portfolio (negative cash/holding) is meaningless, so no
  other rule is evaluated. Documented in the engine docstring.
- **VaR/drawdown rules:** computed with Stage 3 functions on the
  post-trade portfolio over all available aligned history. Limit
  None → rule `skipped`. Limit set but no usable history → rule
  `not_evaluated`, passed False (fails closed), documented.
  Min-cash boundary passes at exactly the limit (>=), per roadmap.
- **Verification:** `verify_decision` re-runs the engine from the
  snapshot's portfolio, the snapshot's policy JSON and price/return
  history with date <= the stored data version, then compares the
  decision, every rule result (floats to 1e-9) and the explanation.

## Hand-computed cases — verified results

Demo portfolio (value-based, price 1.0): OGDC 250k, PPL 200k,
MEBL 200k, LUCK 150k, cash 200k, total 1,000,000.

- BUY 150,000 OGDC → REJECTED, exactly two failed rules:
  stock exposure 0.25 → 0.40 (limit 0.30, excess 0.10) and Oil & Gas
  sector 0.45 → 0.60 (limit 0.50, excess 0.10); cash 0.20 → 0.05 vs
  min 0.05 PASS (boundary). ✓
- BUY 50,000 LUCK → APPROVED (VaR/drawdown disabled policy). ✓
- BUY 250,000 LUCK (more than the 200,000 cash) → REJECTED,
  INSUFFICIENT_CASH. ✓
- SELL 200,000 LUCK shares (150,000 held) → REJECTED,
  INSUFFICIENT_SHARES. ✓
- SELL reducing a violated exposure: portfolio with OGDC at 0.40 is
  shown over the limit, then SELL 150,000 OGDC → APPROVED, post-trade
  OGDC exposure 0.25. ✓
- Split order (through the locked DB path): the roadmap's sequential
  case is run on a portfolio where OGDC starts at 0.20 (the demo
  portfolio's OGDC is already at 0.25, so an 80,000 buy there cannot
  pass a 0.30 limit — 0.25 + 0.08 = 0.33; the test portfolio keeps
  the same total, sectors and cash and shifts 50,000 of value from
  OGDC to MEBL). Two 80,000 OGDC buys: first APPROVED (0.20 → 0.28,
  sector 0.48, applied), second REJECTED on the updated holdings
  (would be 0.36 / sector 0.56). Holdings afterwards show exactly one
  buy applied; both decisions are in the log in order. ✓
- Concurrency: two threads race the same 80,000 buy through
  `evaluate_and_persist_decision` on a temp file DB → exactly one
  APPROVED, one REJECTED, no errors. This proves the transactional
  behaviour for threaded evaluators on one SQLite file; nothing
  stronger is claimed (see limitations). ✓
- Verify: a stored rejected decision verifies `match`; after the
  test rewrites the stored snapshot's cash to 2,000,000 (a direct
  write no application code path offers), verify returns
  `mismatch`. ✓
- Policy versioning: update creates version 2, the version 1 row's
  JSON is byte-identical afterwards, latest returns v2, history
  returns both. ✓
- Soft warnings: an anomaly warning on an otherwise approvable trade
  leaves it APPROVED and is carried into the result. ✓
- Fail-closed / skipped semantics for the VaR and drawdown rules are
  both tested. ✓

## Seed — real numbers

Test (close 100 fixture): quantities exactly 2,500 / 2,000 / 2,000 /
1,500, cash 200,000, policy v1 with the defaults; re-seeding returns
the same portfolio id and creates no duplicate.

Script run against a **copy** of the real Stage 2 database
(`/tmp/seed_check.db`; the real DB was not mutated):

- Latest closes (2026-12-09): OGDC 294.29, PPL 207.92, MEBL 541.88,
  LUCK 416.87.
- Seeded quantities: OGDC 849.502192, PPL 961.908426,
  MEBL 369.085406, LUCK 359.824406; avg_cost = latest close each;
  cash 200,000; position values exactly 250,000 / 200,000 / 200,000 /
  150,000; **total value exactly 1,000,000.00**. Policy version 1 =
  the defaults. Re-seeding returned the same id.
- First run of this check failed with "no such table: portfolios"
  because the Stage 2-built DB predates the Stage 4 tables; the seed
  now creates missing tables before seeding (also what its docstring
  already promised), and the re-run above is the result.

End-to-end smoke on that seeded copy, default policy (VaR/drawdown
enabled, real history): BUY ~150,000 of OGDC (quantity 150000/294.29)
→ REJECTED with reasons MAX_STOCK_EXPOSURE (0.25 → 0.40 vs 0.30),
MAX_SECTOR_EXPOSURE (0.45 → 0.60 vs 0.50) and MAX_DRAWDOWN
(0.4860 → 0.5807 vs 0.15); VaR 0.0185 → 0.0227 vs 0.05 passed;
min-cash 0.20 → 0.05 passed. `verify_decision` on the stored record
returned **match**. The drawdown failure is genuine: the demo
portfolio's all-history drawdown is already ~0.486 before the trade
(Stage 3 smoke found the same), above the 0.15 default — recorded in
docs/limitations.md.

## Tests

Full suite, `backend/` in the project `.venv` (Python 3.12.3,
pytest 9.2.0): **43 passed**, 1 pre-existing Starlette deprecation
warning (httpx/TestClient, from Stage 1). New Stage 4 tests: 17 —
2 schema, 9 engine (including explanation-number honesty), 1
versioning, 4 decision-log (split order, concurrency, verify
match/mismatch, rejected-trade-no-mutation), 1 seed.

## Not done / approximated

- No API endpoints: `app/api/*` remain Stage 5 stubs, untouched.
- The returns-only drawdown path (when a caller passes `returns_df`
  without a price frame) rebuilds a normalised value series by
  compounding portfolio returns from 1.0; drawdown is a ratio, so
  this is equivalent for that purpose. The DB path always passes the
  real price frame, so this path is a fallback, not the norm.
- avg_cost on sells is left unchanged (remaining shares keep their
  average cost); realised P&L is not tracked anywhere — trades are
  simulated and no stage asks for it.
- The concurrency guarantee is SQLite-specific (BEGIN IMMEDIATE +
  busy timeout) and tested with threads on one file database only.
- Nothing pushed to GitHub — parent agent reviews and pushes.
