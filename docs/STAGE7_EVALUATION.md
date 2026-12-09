# Stage 7 — Volatility Forecasting: Model Evaluation Report

**Run date:** 2026-12-10 · **Model:** XGBoost 3.4.1 (`XGBRegressor`),
`model_version = "xgb-vol-v1"` · **Data:** the real stored PSX data
(15 symbols, 2016-12-13 → 2026-12-09, 37,119 price rows) — no data
was fetched or fabricated. Every number below comes from
`scripts/stage7_evaluate.py` (see §7, Reproduction); the full machine
output is in `docs/stage7_evaluation_results.json`.

XGBoost installed and trained successfully in this environment
(`pip install xgboost` → 3.4.1; verified import + real training runs),
so **no fallback was needed** and no substitution was made.

---

## 1. What is being predicted (definitions)

All volatilities are annualised fractions (×√252, Stage 3 convention).

- **1-day target** `y1_t = |r_{t+1}| × √252` — absolute next-day
  return, the standard one-day realised-volatility proxy.
- **5-day target** `y5_t = std(r_{t+1..t+5}, ddof=1) × √252` —
  standard deviation of the next five daily returns.
- **Baseline** (the thing to beat): rolling 21-trading-day volatility
  up to day *t*, `std(r_{t−20..t}) × √252`, used as the forecast for
  both horizons.
- **Features** (day *t*, data ≤ *t* only): return, lagged returns
  (1/2/3/5), |return|, rolling volatility (5/10/21d), rolling mean
  returns (5/10/21d), high-low range, volume change, rolling volume
  mean/std (5/21d, scale-free). Full list in `docs/STAGE7_PLAN.md`.
- **Model:** one XGBRegressor per symbol per horizon, fixed
  hyperparameters (`n_estimators=300, max_depth=3, learning_rate=0.05,
  subsample=0.9, colsample_bytree=0.9, reg_lambda=1.0,
  random_state=42`) — no per-symbol tuning.
- **Usable rows:** 2,451 per symbol (2,433–2,451 for MEBL/SYS/LUCK)
  after lag/window/target construction, from 2,477 stored rows.

## 2. Evaluation scheme

- **Chronological split (headline):** first 70% train, next 15%
  validation, last 15% test — by date, never shuffled. For most
  symbols: train 2017-01-11 → 2023-12-12 (1,715 rows), validation →
  2025-06-13 (367 rows), **test 2025-06-16 → 2026-12-02 (369 rows)**.
  The metrics model is trained on the train split only.
- **Walk-forward:** expanding window, initial train = first 50%,
  then 5 contiguous test folds; metrics averaged over folds.
- **Verdict rule (fixed in advance):** the model "beats baseline" for
  a symbol/horizon only if **both** test MAE and test RMSE are lower.

## 3. Headline results — chronological test split

### Horizon 1 day

| Symbol | Model MAE | Base MAE | Model RMSE | Base RMSE | Beats baseline |
|---|---|---|---|---|---|
| DGKC | 0.2169 | 0.2620 | 0.3085 | 0.3386 | yes |
| EFERT | 0.1310 | 0.1660 | 0.2060 | 0.2251 | yes |
| FFC | 0.1370 | 0.1859 | 0.2256 | 0.2583 | yes |
| HBL | 0.1780 | 0.2177 | 0.2692 | 0.2838 | yes |
| HUBC | 0.1647 | 0.2016 | 0.2364 | 0.2631 | yes |
| LUCK | 0.1841 | 0.2210 | 0.2578 | 0.2862 | yes |
| MCB | 0.1322 | 0.1659 | 0.2050 | 0.2256 | yes |
| MEBL | 0.1619 | 0.1969 | 0.2311 | 0.2492 | yes |
| MLCF | 0.2337 | 0.2738 | 0.3198 | 0.3442 | yes |
| OGDC | 0.1428 | 0.1675 | 0.2169 | 0.2355 | yes |
| POL | 0.1684 | 0.1533 | 0.2370 | 0.2245 | **no** |
| PPL | 0.1774 | 0.2050 | 0.2458 | 0.2655 | yes |
| SYS | 0.1659 | 0.2806 | 0.2620 | 0.5183 | yes |
| TRG | 0.2830 | 0.3365 | 0.3761 | 0.4211 | yes |
| UBL | 0.1983 | 0.2970 | 0.4881 | 0.6023 | yes |
| **Mean (15 symbols)** | **0.1784** | **0.2220** | **0.2724** | **0.3161** | **14/15** |

### Horizon 5 days

| Symbol | Model MAE | Base MAE | Model RMSE | Base RMSE | Beats baseline |
|---|---|---|---|---|---|
| DGKC | 0.1753 | 0.1989 | 0.2194 | 0.2514 | yes |
| EFERT | 0.1088 | 0.1340 | 0.1519 | 0.1725 | yes |
| FFC | 0.1192 | 0.1410 | 0.1728 | 0.1900 | yes |
| HBL | 0.1348 | 0.1489 | 0.1846 | 0.1914 | yes |
| HUBC | 0.1395 | 0.1421 | 0.1904 | 0.1928 | yes |
| LUCK | 0.1334 | 0.1594 | 0.1826 | 0.2079 | yes |
| MCB | 0.1212 | 0.1340 | 0.1655 | 0.1722 | yes |
| MEBL | 0.1345 | 0.1346 | 0.1783 | 0.1748 | **no** |
| MLCF | 0.1831 | 0.1994 | 0.2292 | 0.2468 | yes |
| OGDC | 0.1166 | 0.1208 | 0.1629 | 0.1660 | yes |
| POL | 0.1541 | 0.1377 | 0.1957 | 0.1893 | **no** |
| PPL | 0.1273 | 0.1341 | 0.1693 | 0.1789 | yes |
| SYS | 0.1540 | 0.2280 | 0.2225 | 0.4794 | yes |
| TRG | 0.2125 | 0.2474 | 0.2694 | 0.3113 | yes |
| UBL | 0.2024 | 0.2796 | 0.4505 | 0.5726 | yes |
| **Mean (15 symbols)** | **0.1478** | **0.1693** | **0.2097** | **0.2465** | **13/15** |

Notes on the exceptions, stated plainly:

- **POL loses on both horizons** on the test split (1d RMSE 0.2370 vs
  baseline 0.2245; 5d RMSE 0.1957 vs 0.1893). For POL the simple
  rolling-volatility baseline was the better forecaster in the test
  period. The API still serves the XGBoost forecast for POL (the
  service is uniform), and its evaluation block shows these numbers.
- **MEBL at 5 days** is a split decision — model MAE is a hair better
  (0.1345 vs 0.1346) but RMSE is worse (0.1783 vs 0.1748) — so by the
  fixed both-metrics rule it counts as **not** beating the baseline.
- SYS and UBL show the largest model gains, driven by the baseline
  doing very badly in the test period (baseline RMSE 0.5183 / 0.6023
  at 1d) — the test window contains the large unadjusted jumps
  flagged in Stage 0, which punish a backward-looking baseline more
  than the model. Treat those two improvements as partly
  event-driven, not pure model skill.

## 4. Walk-forward results (5 expanding folds, mean over folds)

| Symbol | 1d Model MAE/RMSE | 1d Base MAE/RMSE | 5d Model MAE/RMSE | 5d Base MAE/RMSE |
|---|---|---|---|---|
| DGKC | 0.2120/0.2849 | 0.2432/0.3051 | 0.1568/0.1963 | 0.1678/0.2088 |
| EFERT | 0.1376/0.1966 | 0.1715/0.2211 | 0.1087/0.1452 | 0.1291/0.1670 |
| FFC | 0.1362/0.2011 | 0.1651/0.2189 | 0.1179/0.1569 | 0.1233/0.1602 |
| HBL | 0.1714/0.2495 | 0.2093/0.2705 | 0.1282/0.1720 | 0.1500/0.1910 |
| HUBC | 0.1732/0.2581 | 0.2099/0.2764 | 0.1353/0.1867 | 0.1595/0.2111 |
| LUCK | 0.1851/0.3525 | 0.2427/0.4098 | 0.1575/0.2947 | 0.1994/0.3451 |
| MCB | 0.1359/0.2031 | 0.1711/0.2241 | 0.1159/0.1529 | 0.1335/0.1664 |
| MEBL | 0.1521/0.2192 | 0.1859/0.2400 | 0.1250/0.1662 | 0.1318/0.1705 |
| MLCF | 0.2134/0.2856 | 0.2427/0.3011 | 0.1539/0.1969 | 0.1644/0.2045 |
| OGDC | 0.1703/0.2429 | 0.2093/0.2674 | 0.1324/0.1776 | 0.1491/0.1881 |
| POL | 0.1490/0.2190 | 0.1615/0.2252 | 0.1353/0.1767 | 0.1375/0.1882 |
| PPL | 0.1880/0.2617 | 0.2248/0.2847 | 0.1377/0.1807 | 0.1532/0.1938 |
| SYS | 0.2062/0.4323 | 0.2834/0.5116 | 0.1830/0.3661 | 0.2434/0.4449 |
| TRG | 0.2709/0.3527 | 0.3131/0.3827 | 0.2054/0.2515 | 0.2181/0.2713 |
| UBL | 0.1703/0.2962 | 0.2267/0.3399 | 0.1505/0.2431 | 0.1816/0.2736 |
| **Mean** | **0.1781/0.2704** | **0.2174/0.2986** | **0.1429/0.2042** | **0.1628/0.2256** |

In walk-forward averaging the model beats the baseline on **all 15
symbols at both horizons** (both metrics) — including POL and MEBL,
whose *final test window* is where they fall behind. The honest
reading: the model is better on average across the decade, but in
the most recent test period (≈Jun 2025 → Dec 2026) it does not beat
the baseline for every symbol.

## 5. Honest verdict

- **Overall: yes, with exceptions.** On the untouched chronological
  test split, XGBoost beats the rolling-volatility baseline on
  14/15 symbols (1-day) and 13/15 symbols (5-day), and on the
  cross-symbol means by a clear margin (1d RMSE 0.2724 vs 0.3161;
  5d RMSE 0.2097 vs 0.2465).
- **Per symbol:** the claim "XGBoost is superior" is supported for
  every symbol **except POL** (both horizons, test split) and
  **MEBL at 5 days** (RMSE only). For those, the baseline was as good
  or better in the test period, and this report does not claim
  otherwise.
- Absolute errors remain large (test MAE ≈ 0.13–0.28 of annualised
  volatility): daily volatility is inherently noisy, the 1-day target
  is a single absolute return, and these forecasts are **estimates
  with wide uncertainty — not predictions of what will happen**.

## 6. Live forecasts at evaluation time (for the record)

From `GET /api/ml/volatility` against the real DB (as of 2026-12-09,
the last stored date): historical 21-day volatility ranges from
0.0613 (FFC) to 0.4768 (UBL); 1-day predicted volatility ranges from
0.091 (FFC) to 0.877 (UBL); risk classes (on the 1-day forecast):
7 LOW, 6 MEDIUM, 2 HIGH (MLCF, UBL). These are point-in-time outputs
of the API, reproducible by calling the endpoint; they will change
when the data changes.
UBL's 0.88 forecast reflects its recent large moves in the stored
data (including the flagged unadjusted −50% jump in June 2025) and
should be read with §5's caution.

## 7. Reproduction

From the project root with the venv active:

```bash
pip install -r backend/requirements.txt   # includes xgboost
python scripts/stage7_evaluate.py         # rewrites docs/stage7_evaluation_results.json
                                          # and prints the tables in §3
cd backend && pytest tests/test_stage7_ml.py   # Stage 7 unit/API tests
```

The API's per-symbol `evaluation` block is computed by the same code
(`app.ml.volatility.evaluate_dataset`) on the same split, so API
numbers and this report agree by construction; the production
forecast model additionally trains on train+validation (the test
split is never trained on — see `docs/STAGE7_PLAN.md` §5).
