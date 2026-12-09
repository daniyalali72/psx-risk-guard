# Stage 8 — Isolation Forest Anomaly Detection: Implementation Plan

**Written before implementation, 2026-12-10.** Follows
`docs/ROADMAP_V2.md` Stage 8 and Danial's Stage 8 specification.
Tier 1 (Stages 0–6) and Stage 7 are frozen: this stage adds one ML
module, two additive API endpoints and one additive Dashboard
section. It does not touch the risk engine (`backend/app/risk/`),
the policy engine, policy thresholds, any decision record, or the
Stage 7 model/evaluation code. Anomaly flags are **soft information
only** — they never enter trade evaluation in this stage (see §9).

**Status of this document:** plan only. No code has been written
under this plan yet; implementation starts after Danial's approval,
including the decisions listed in §13.

---

## 1. Architecture

| File | Role | New / changed |
|---|---|---|
| `backend/app/ml/anomaly.py` | The whole Stage 8 backend module: anomaly feature construction, Isolation Forest fit/score service with in-process cache, severity/category classification, explanation generation. Replaces the current 1-line Stage 1 stub in that file (the stub exists precisely as this stage's placeholder — it is not working code). | Replaces stub |
| `backend/app/api/ml_anomalies.py` | FastAPI router: `GET /api/ml/anomalies` and `GET /api/ml/anomalies/{symbol}`. A **new file**, deliberately not added to `backend/app/api/ml.py`, so the Stage 7 router file stays byte-identical. | New |
| `backend/app/main.py` | One additive import + one `app.include_router(...)` line for the new router (same wiring pattern Stage 7 used). Nothing else changes. | Additive edit |
| `scripts/stage8_evaluate.py` | Reproducible evaluation (§7), modelled on `scripts/stage7_evaluate.py`. | New |
| `docs/STAGE8_EVALUATION.md` + `docs/stage8_evaluation_results.json` | Evaluation report and its machine output. | New |
| `backend/tests/test_stage8_anomaly.py` | All Stage 8 tests (§10). | New |
| `frontend/src/api.ts` | Additive types (`AnomalyItem`, `AnomalySummary`, …) + `api.anomalySummary()` / `api.anomaliesForSymbol()` methods. | Additive edit |
| `frontend/src/screens/Dashboard.tsx` | One additive `AnomalyDetectionSection` component below the Stage 7 section (§8). | Additive edit |
| `README.md`, `docs/limitations.md` | API documentation for the new endpoints; Stage 8 limitations section. | Additive edits |
| `BUILD_REPORT_STAGE8.md` | Stage build report (files changed, tests, results, remaining issues). | New |

**Read-only inputs (never modified by this stage):**
`backend/app/ml/features.py`, `backend/app/ml/volatility.py`,
`backend/app/ml/evaluation.py`, `backend/app/api/ml.py`, everything
under `backend/app/risk/` and `backend/app/policy/`, and the Stage 7
evaluation artefacts (`docs/STAGE7_EVALUATION.md`,
`docs/stage7_evaluation_results.json`).

**Reuse, not duplication:**

- Price loading: `anomaly.py` imports `load_price_frame(session,
  symbol)` from `app.ml.volatility` — the exact function Stage 7
  uses to read a symbol's `prices` rows (oldest first) from SQLite.
  No new DB access pattern is introduced; the `Price`/`Stock` models
  in `backend/app/db/models.py` are used as-is.
- Base features: anomaly features are built **on top of**
  `features.build_features(frame)` from `app.ml.features`, reusing
  its columns (`ret`, `abs_ret`, `hl_range`, `roll_vol_21`,
  `vol_change`, `roll_volmean_21`) and its no-look-ahead contract,
  and adding the small set of anomaly-specific columns defined in
  §2. There remains exactly one place in the codebase where daily
  returns and rolling volatility are computed.
- API conventions: `get_stock_or_404` and `ApiError` from
  `app.api.common` (404 `unknown_symbol`, consistent
  `{"error": {"code", "message"}}` shape), Pydantic response models
  in the router file, fractions not percentages — all as in
  `backend/app/api/ml.py`.
- Error type: `anomaly.py` defines its own
  `InsufficientHistoryError` mirroring Stage 7's (same message
  format), rather than importing Stage 7's, so the two ML modules
  stay decoupled; the router maps it to 422 `insufficient_history`
  exactly as Stage 7 does.
- **No new dependency:** `scikit-learn` is already in
  `backend/requirements.txt` (Isolation Forest is
  `sklearn.ensemble.IsolationForest`). `requirements.txt` does not
  change.

**Caching (mirrors Stage 7):** training/scoring happens on first
request per symbol and is cached in a module-level dict guarded by
a `threading.Lock`, keyed by symbol with the same data fingerprint
Stage 7 uses — `(len(frame), last date)` — so a re-ingest
invalidates the cache and a process restart retrains. Nothing is
persisted to disk or DB (see §11). A `clear_cache()` function is
provided for tests, as in `volatility.py`.

**Fit protocol (two fits, mirroring Stage 7's evaluation/production
split):**

- *Production fit* (what the API serves): the Isolation Forest is
  fit on **all** scorable rows of the symbol and scores those same
  rows. Isolation Forest is unsupervised — there are no labels to
  leak — but this is an **in-sample** detection: the model has seen
  the days it flags. That is the standard way historical anomaly
  scans are run, and it is disclosed in the evaluation report and
  limitations, not hidden.
- *Evaluation fit* (what `docs/STAGE8_EVALUATION.md` reports for the
  chronological check): fit on the first 70% of scorable rows only
  (using `evaluation.chronological_split` from
  `app.ml.evaluation`), score the remaining 30% **out of sample**,
  and report the out-of-sample flag rate against the contamination
  operating point (§7).

---

## 2. Feature design (all features at day *t* use data ≤ *t* only)

Anomaly features are computed per symbol over the stored daily
OHLCV series. Six columns are reused verbatim from
`features.build_features`; four are new and are computed in
`anomaly.py` with backward-looking operations only (`shift` with
positive lags, rolling windows ending at *t*).

| Feature | Definition | Source |
|---|---|---|
| `ret` | daily simple return `r_t = close_t/close_{t−1} − 1` | Stage 7 (reuse) |
| `abs_ret` | `|r_t|` | Stage 7 (reuse) |
| `hl_range` | `(high_t − low_t) / close_t` | Stage 7 (reuse) |
| `roll_vol_21` | rolling 21-day std of returns × √252 (annualised) | Stage 7 (reuse) |
| `vol_change` | `volume_t / volume_{t−1} − 1` (0 if previous volume is 0; NaN on the first row) | Stage 7 (reuse) |
| `roll_volmean_21` | rolling 21-day mean volume ÷ expanding mean volume to *t* (scale-free volume level) | Stage 7 (reuse) |
| `ret_z21` | `(r_t − roll_mean_21) / (roll_vol_21 / √252)` — today's return in units of the trailing 21-day return std (dimensionless twin of Stage 7's `roll_mean_21`/`roll_vol_21`, which are already computed there) | New |
| `volume_ratio_21` | `volume_t / rolling_mean(volume, 21)` — today's volume as a multiple of its trailing 21-day average | New |
| `volume_z21` | `(volume_t − rolling_mean(volume, 21)) / rolling_std(volume, 21, ddof=1)` | New |
| `pv_interaction` | `r_t × volume_ratio_21` — signed price–volume interaction: a large move on unusually heavy volume scores very differently from the same move on thin volume | New |

The model feature vector is exactly these 10 columns, in this fixed
order, named by a module constant `ANOMALY_FEATURE_COLUMNS` (the
analogue of Stage 7's `FEATURE_COLUMNS`). No scaling is applied:
Isolation Forest splits on raw feature values, so monotone rescaling
cannot change the tree structure; the mixed units are not a problem
for this model class. That is stated here so nobody "fixes" it
later with a scaler that would only add a fit-on-what-data question.

**Deliberately excluded from the model vector:** the calendar gap
`gap_days = (date_t − date_{t−1}).days`. A Friday→Monday gap of 3 is
routine, so the column is mostly calendar noise, and the one real
event it would encode (the 11-day May 2021 closure, §7) occurs once
per symbol — nothing learnable. `gap_days` is still computed and
included in each anomaly's context (and checked in the evaluation),
just not fed to the model.

**Warm-up and insufficient-history rule:**

- Feature-complete rows: a row is usable only when all 10 model
  features are non-NaN. Given the 21-day windows, the first usable
  row is ≈22 price rows into the series (same warm-up as Stage 7).
- Reference-history requirement: category assignment and
  explanations (§4) compare day *t* against the trailing 252
  feature-complete rows **ending at *t−1*** (minimum 60). A row is
  therefore *scorable* only once at least 60 prior usable rows
  exist. On the real data (~2,450 usable rows per symbol) this
  leaves ≈2,390 scorable rows per symbol — the exact counts are
  reported by the evaluation script, not asserted here.
- Minimum: a symbol needs `MIN_SCORABLE_ROWS = 250` scorable rows
  (mirroring Stage 7's `MIN_DATASET_ROWS = 250`, ≈1 trading year)
  or the service raises `InsufficientHistoryError` and the API
  returns **422 `insufficient_history`** — never a fabricated result
  on thin data.
- Missing data is never filled (Tier 1 rule): a NaN close poisons
  the affected returns/windows and those rows drop out, exactly as
  in Stage 7's `build_dataset`.

---

## 3. Model

`sklearn.ensemble.IsolationForest`, **one model per symbol**
(15 models), with fixed hyperparameters — no per-symbol tuning:

| Parameter | Value | Note |
|---|---|---|
| `n_estimators` | 200 | sklearn default is 100; 200 halves the Monte-Carlo wobble in scores for negligible cost at ~2,400 rows |
| `max_samples` | `"auto"` | sklearn semantics: min(256, n_rows) per tree |
| `contamination` | **0.02** (decision for Danial, §13) | the chosen operating point — see below |
| `random_state` | **42** | same seed convention as Stage 7's XGBoost params |
| `n_jobs` | 2 | mirrors Stage 7's `n_jobs=2` |
| `behaviour` / version pinning | — | the installed scikit-learn version is recorded in the evaluation JSON, as Stage 7 recorded XGBoost 3.4.1 |

`model_version = "iforest-anom-v1"`, carried in every payload,
alongside the parameter block (contamination, n_estimators,
random_state, feature list) so any result can be traced to the exact
configuration that produced it.

**Per-symbol, not pooled — justification.** Feature distributions
differ by an order of magnitude across the universe (SYS's return
dispersion vs FFC's, HUBC's volume scale vs TRG's). A pooled model
would need symbol identity as a feature, would let the most
volatile symbols dominate the shared contamination quota (a calm
symbol's genuinely unusual day would never reach the pooled top
2%), and would break the codebase's established pattern — Stage 7
is per-symbol for the same reason. Per-symbol models also make the
score percentile (§4) meaningful: every day is ranked against its
own stock's history. The cost of per-symbol models — they cannot
recognise a *market-wide* event as one event — is handled in the
evaluation by counting co-flagged days (§7), not by pooling.

**Contamination, stated honestly.** `contamination=0.02` is a
**chosen operating point, not a measured accuracy**: it instructs
the model to flag roughly the 2% most unusual days. On ≈2,390
scorable rows per symbol that is ≈48 flagged days per symbol over
~10 years (≈5 per symbol per year, ≈720 across the universe) — a
reviewable alert load for a dashboard. It says nothing about how
many flagged days are "real" anomalies in any ground-truth sense;
no such labels exist (§7). Alternatives (0.01 / 0.05) are put to
Danial in §13.

**Reproducibility.** Fixed `random_state=42`, rows always sorted by
date before fitting (defensive sort, as in
`features.build_features`), fixed feature order. Same data +
same code ⇒ identical flags and scores; a unit test fits twice and
asserts exactly that (§10). Caveat, documented in limitations:
scores are relative to the fit, so after new data is ingested and
the model refits, historical scores/flags can shift slightly. The
fingerprint cache keeps results stable within a process until the
data actually changes.

---

## 4. Output contract per anomaly

For every flagged day, the API returns:

```json
{
  "symbol": "SYS",
  "date": "2025-06-02",
  "anomaly_score": 0.1834,
  "score_percentile": 0.9991,
  "severity": "HIGH",
  "category": "price_move",
  "features": {
    "ret": -0.8100, "abs_ret": 0.8100, "hl_range": 0.0,
    "roll_vol_21": 0.4123, "vol_change": 0.35,
    "roll_volmean_21": 1.02, "ret_z21": -9.4,
    "volume_ratio_21": 1.35, "volume_z21": 0.8,
    "pv_interaction": -1.09
  },
  "context": { "gap_days": 1, "close": 103.40 },
  "explanation": "…"
}
```
(Values above are illustrative placeholders in this plan only,
taken from the known SYS jump day's shape; the API and evaluation
report return real run values.)

- **`anomaly_score`** is defined precisely as
  `−decision_function(x)` from sklearn: the negation of the model's
  average-path-length-based decision value, so **higher = more
  unusual**. It is an unbounded relative ranking score. It is
  **not a probability**, is not calibrated, and must never be
  presented as one — every payload carries a `score_note` field
  saying so (§6), and the Dashboard prints it.
- **`score_percentile`** is the empirical rank of the day's
  `anomaly_score` within that symbol's own scored history
  (fraction of scored days with a lower score, 0–1). It exists so
  severity bands and the UI have a stable, interpretable scale even
  though the raw score has none.
- **`severity`** — heuristic display bands on `score_percentile`,
  documented as heuristics, not risk limits and not policy:
  **HIGH** ≥ 0.995 · **MEDIUM** 0.990–0.995 · **LOW** flagged but
  < 0.990. (With contamination 0.02 the flagged set is roughly the
  top 2% of scores, so LOW ≈ the 98.0–99.0 percentile slice,
  MEDIUM ≈ 99.0–99.5, HIGH ≈ the top 0.5%.) A pure function
  `classify_severity(percentile)` — the analogue of Stage 7's
  `classify_volatility` — with boundary unit tests.
- **`features`** — the day's full 10-feature vector (the
  "triggering feature values" of the spec), as fractions/raw values
  exactly as the model saw them.
- **`category`** — one of the five spec categories, assigned by the
  rule in §5.
- **`explanation`** — a human-readable sentence generated from the
  day's largest deviating features (§5), e.g. *"Daily return
  −18.2% (robust z −6.1 vs the trailing year) with volume 6.3× its
  21-day average."* Explanations describe **what was unusual in the
  numbers only**. The words fraud, manipulation, insider, suspicious
  activity and similar are banned from templates and copy; a unit
  test asserts their absence (§10). The standing disclaimer (§6)
  repeats that a flag is not evidence of wrongdoing.

**Deviation statistics (shared by category + explanation).** For
each model feature, a robust z-score for day *t*:
`z = (x_t − median_ref) / (1.4826 × MAD_ref)`, where the reference
is the trailing 252 feature-complete rows ending at *t−1*
(minimum 60 — the same window that defines scorable rows in §2),
so the day's own value never contaminates its reference. If
MAD_ref = 0, fall back to the reference std; if that is also 0,
z = 0. Using median/MAD rather than mean/std keeps one extreme day
from inflating its own yardstick.

---

## 5. The five required categories — how each is produced

Isolation Forest itself outputs only a score: it flags *days whose
feature combinations are easy to isolate*, not categories. The
category is therefore assigned **after** flagging, from the dominant
deviating feature(s) of that day (largest |robust z|, §4). This is
stated plainly here and in the evaluation report: the category is
an interpretation aid layered on the model's flag, not a model
output.

| # | Spec category | API value | Assigned when the dominant deviating feature is… |
|---|---|---|---|
| 1 | Unusual daily price movements | `price_move` | `ret` or `abs_ret` (equivalently `ret_z21`) |
| 2 | Abnormal trading-volume spikes | `volume_spike` | `vol_change`, `volume_z21` or `volume_ratio_21` |
| 3 | Volatility spikes | `volatility_spike` | `roll_vol_21` (the *level* of trailing volatility jumped, even if today's own return was unremarkable) |
| 4 | Unusual price–volume relationship | `price_volume` | `pv_interaction` (a move whose size is out of line with the volume behind it, in either direction) |
| 5 | Unusual combinations of market features | `combination` | no single feature dominates: max \|z\| < 3.0, **or** the top two deviating features come from different groups with \|z\| within 10% of each other |

The explanation sentence is then templated from the top two
deviating features, with per-feature human formatting: returns as
signed percentages, `volume_ratio_21` as a "× its 21-day average"
multiple, `roll_vol_21` as an annualised percentage, each with its
robust z in parentheses. If the category is `combination`, the
sentence names both contributing features ("no single driver").
Worked shapes (illustrative values only):

- `price_move`: "Daily return −47.2% (robust z −11.3 vs the
  trailing year); intraday range 0.4% of close."
- `volume_spike`: "Volume 8.1× its 21-day average (robust z +7.4)
  on a +1.2% day."
- `combination`: "Jointly unusual day: rolling 21-day volatility at
  58% annualised (robust z +3.1) together with volume 2.9× its
  21-day average (robust z +2.9); no single dominant driver."

---

## 6. API design

New router `backend/app/api/ml_anomalies.py`,
`APIRouter(prefix="/api/ml", tags=["ml"])` — same prefix as the
Stage 7 router; FastAPI composes the two routers, and
`backend/app/api/ml.py` is not edited.

### `GET /api/ml/anomalies/{symbol}`

Query parameters: `limit` (default 20, 1–200 — most recent flagged
days, newest first), `start` / `end` (optional ISO dates,
`YYYY-MM-DD`, filtering flagged days inclusively), `severity`
(optional `LOW`|`MEDIUM`|`HIGH` filter). Invalid values fail through
the existing global validation handler (422 `validation_error`).

Response (Pydantic model, fractions throughout):

```json
{
  "symbol": "SYS",
  "as_of": "2026-12-09",
  "model_version": "iforest-anom-v1",
  "model": "isolation-forest",
  "parameters": {
    "contamination": 0.02, "n_estimators": 200, "random_state": 42,
    "features": ["ret", "abs_ret", "…"]
  },
  "trained_on": {
    "start": "2016-12-13", "end": "2026-12-09",
    "observations": 2477, "scorable_observations": 2390
  },
  "summary": {
    "total_anomalies": 48,
    "by_severity": {"HIGH": 12, "MEDIUM": 12, "LOW": 24},
    "by_category": {"price_move": 20, "volume_spike": 9, "…": 0},
    "first_anomaly_date": "2017-03-14",
    "last_anomaly_date": "2025-06-02"
  },
  "anomalies": [ { …per-anomaly object from §4… } ],
  "score_note": "Anomaly scores are relative outlier rankings from an Isolation Forest fit on this stock's own history. They are not probabilities, and a flag is not evidence of fraud, manipulation or any wrongdoing.",
  "disclaimer": "Anomaly detection is a statistical screen over historical data only. Flags identify days that were unusual relative to the stock's own history; they are not predictions and not investment advice."
}
```

Errors: unknown symbol → **404 `unknown_symbol`** (via
`get_stock_or_404`, before any model work); known symbol below the
250-scorable-row minimum → **422 `insufficient_history`**. The
summary counts always describe the symbol's **full** scored history
(filters and `limit` affect only the `anomalies` list), so the UI
can never show counts that silently depend on a filter.

### `GET /api/ml/anomalies`

Cross-symbol summary for the Dashboard, modelled on Stage 7's
`GET /api/ml/volatility` summary (symbols below the history minimum
are omitted here; their per-symbol endpoint explains why with 422).
Query parameter: `recent_limit` (default 10, 1–50).

```json
{
  "symbols": [
    {"symbol": "SYS", "total_anomalies": 48,
     "by_severity": {"HIGH": 12, "MEDIUM": 12, "LOW": 24},
     "by_category": {"price_move": 20, "…": 0},
     "last_anomaly": {"date": "2025-06-02", "anomaly_score": 0.18,
                       "severity": "HIGH", "category": "price_move"}}
  ],
  "totals": {"anomalies": 720, "by_severity": {"…": 0},
             "by_category": {"…": 0}},
  "by_year": [{"year": 2020, "anomalies": 131}, {"…": 0}],
  "recent_anomalies": [ { …§4 object, across all symbols, newest first… } ],
  "model_version": "iforest-anom-v1",
  "score_note": "…", "disclaimer": "…"
}
```
(`by_year` powers the Dashboard timeline in §8; `totals`/`by_year`
are computed from the same cached per-symbol results — one source
of truth.)

**Latency approach** (expectations, to be measured and reported in
the build report — not promised): an Isolation Forest fit on
≈2,400 × 10 rows is far cheaper than Stage 7's XGBoost fits
(measured there: ~3.8 s cold for one symbol's two models, 14.7 s
cold for all 15 symbols). Expected Stage 8 cold cost is well under
1 s per symbol and a few seconds for the all-symbols summary;
warm (cached) responses are dict lookups. The Dashboard section
shows its own loading state while a cold summary loads, exactly as
the Stage 7 section does.

---

## 7. Evaluation plan (chronological, honest)

`scripts/stage8_evaluate.py` — a structural copy of
`scripts/stage7_evaluate.py` (same `sys.path` setup, `SessionLocal`,
`load_price_frame` import, JSON-out + printed markdown) — writes
`docs/stage8_evaluation_results.json`; `docs/STAGE8_EVALUATION.md`
is written from its real output. Nothing in the evaluation tunes
the model: parameters are fixed in §3 before the script runs, and
whatever it finds is reported.

**Contents:**

1. **Anomaly counts by stock** — per symbol: scorable rows, flagged
   count, flagged % of scorable days, counts by severity and by
   category (production fit, full history).
2. **Frequency over time** — flagged counts and flagged % of that
   year's scorable days, per calendar year 2017–2026, overall and
   per symbol; plus **co-occurrence**: dates on which ≥5 of the 15
   symbols were flagged simultaneously (market-wide stress days —
   e.g. the March 2020 COVID crash period is expected to appear;
   the report lists what actually appears).
3. **Feature distributions** — for each of the 10 model features,
   the median on flagged days vs unflagged days (production fit),
   showing what the model is actually reacting to.
4. **Chronological out-of-sample check** — per §1: fit on the first
   70% of scorable rows (train window ends ≈ Dec 2023 on real
   data), score the last 30%. Report the out-of-sample flag rate
   vs the 2% operating point, and the in-sample rate beside it
   (the in-sample rate is ≈2% *by construction* of `contamination`
   and is labelled as such — it is not evidence of anything).
5. **Comparison against known events in this dataset** — agreement
   reported factually, misses included:
   - **The 8 flagged >15% jump days** (Stage 0/Stage 2, from
     `data/metadata/data_quality_report.md`; all are
     `adjusted_flag = False` rows, i.e. likely splits/bonus issues
     left unadjusted): POL 2018-09-17 (−21.10%), PPL 2018-10-12
     (−15.48%), PPL 2019-10-16 (−15.89%), SYS 2022-03-31 (−47.21%),
     HUBC 2022-10-11 (−18.79%), LUCK 2025-04-28 (−79.51%),
     SYS 2025-06-02 (−81.00%), UBL 2025-06-23 (−50.05%). For each:
     flagged or not, its score percentile, severity and category.
     These are the closest thing to known positives the dataset
     has — and even they are corporate-action artefacts, so the
     report frames detection as "the screen surfaces the known
     extreme days", never as accuracy.
   - **The 27 psxdata `is_anomaly = True` rows** in Danial's raw
     CSVs. Important data fact: that column was **not ingested**
     into the DB (see `data/metadata/data_dictionary.md`), so the
     evaluation script reads it from `data/raw/psx_prices/*.csv`
     directly. psxdata's own flagging method is undocumented, so
     this set is a *reference cross-check, not ground truth*:
     report overlap count both ways (how many of the 27 we flag;
     how many of our flags coincide), and treat disagreement as
     information, not error. If the CSVs are absent (fresh clone —
     they are git-ignored), the script prints that this section is
     skipped and still completes; the JSON records
     `"is_anomaly_crosscheck": null`.
   - **The May 2021 market-closure gap** — every symbol has an
     11-calendar-day gap, 2021-05-06 → 2021-05-17
     (`data/metadata/missing_values_report.md`). No rows exist
     inside the gap, so nothing can be flagged there; the check is
     whether each symbol's **first trading day after resumption**
     is flagged (its "daily" return spans 11 calendar days), and
     the report states the outcome per symbol either way.
6. **False-positive discussion** — written into the evaluation
   report as a first-class section: with `contamination = 0.02`
   the model flags ≈2% of days *by quota*, including in perfectly
   calm periods, so a steady background of false alarms is
   guaranteed by construction; flagged days in quiet periods are
   named as the expected false-positive population. **There are no
   ground-truth labels for this data, so precision, recall and F1
   cannot be computed, and no accuracy claim of any kind is made.**
   The report's verdict language is limited to: counts, rates,
   overlaps with the reference events above, and the out-of-sample
   flag rate.

---

## 8. Frontend plan (additive, failure-isolated)

Exactly the Stage 7 pattern in `frontend/src/screens/Dashboard.tsx`:
a new self-contained `AnomalyDetectionSection` component rendered
**below** `VolatilityForecastSection`, with its own `useState` /
`useEffect` fetch of `api.anomalySummary()` — **not** part of the
Dashboard's main `Promise.all`, so an ML outage shows the section's
own "unavailable" message (`Empty` component) while every existing
section renders normally. Its own loading state uses `Loading`
("Detecting anomalies in stored history…"). Shared building blocks
(`Section`, `Loading`, `Empty`, `pct`) come from
`frontend/src/components.tsx`, unchanged.

Section contents (all from the single summary fetch):

- **Recent anomalies** — table/list from `recent_anomalies`:
  date, symbol, severity badge (same colour convention as the
  Stage 7 risk-class badge: HIGH red, MEDIUM amber, LOW emerald —
  here meaning score percentile, and labelled as such), category
  label, and the **explanation sentence** for each alert.
- **Stock-wise anomaly counts** — per-symbol totals table (symbol,
  total, HIGH/MEDIUM/LOW split, most recent anomaly date).
- **Severity distribution** — totals by severity, shown with the
  existing `FractionBars` component.
- **Historical anomaly timeline** — `by_year` counts as a Recharts
  `BarChart` (Recharts is already a dependency and already used on
  this screen for the sector pie).
- A footnote under the section printing the API's `score_note` and
  disclaimer verbatim — scores are not probabilities; a flag is not
  evidence of wrongdoing.

`frontend/src/api.ts` gains additive types (`AnomalyItem`,
`AnomalySymbolSummary`, `AnomalySummary`) and the two client
methods, following the Stage 7 `VolatilitySummary` block's style.
No existing component, screen or type is modified. The per-symbol
endpoint's full history is API-only in this stage; a dedicated
Anomalies screen remains Stage 13 scope per `docs/ROADMAP_V2.md`.

---

## 9. Integration boundaries (what this stage deliberately does NOT do)

- **No soft warnings in trade evaluation.** `docs/ROADMAP_V2.md`
  Stage 8 mentions a soft warning when a traded symbol has a recent
  anomaly flag, but Danial's Stage 8 specification does not include
  it in the deliverables, and Stage 7 set the precedent: wiring ML
  output into `app.policy` would mean touching the frozen Stage 4
  path. Stage 8 therefore keeps the Stage 4 warnings list exactly
  as Tier 1 left it and decision records keep
  `model_version = "none-t1"`. This divergence from the roadmap
  text is flagged as a decision for Danial in §13 (recommended:
  defer to Stage 13 integration).
- No changes to any Tier 1 or Stage 7 endpoint, payload or test.
- No live data, no data fetching: historical stored data only.
- No persistence of results (see §11).

---

## 10. Testing plan (`backend/tests/test_stage8_anomaly.py`)

Modelled on `backend/tests/test_stage7_ml.py`: hand-computed small
series for feature tests; a synthetic fixture DB (tmp-path SQLite,
`Base.metadata.create_all`, seeded `Stock`/`Price` rows,
`TestClient(create_app(db_engine=engine))`) with two 600-day
deterministic random-walk symbols (enough for the 250-row minimum)
plus one 60-day short symbol for the insufficient-history path. No
real market data in tests.

1. **Feature construction, hand-computed:** on the Stage 7 test
   file's deterministic pattern frame — `volume_ratio_21`,
   `volume_z21`, `ret_z21`, `pv_interaction` values at a chosen
   index checked against independent numpy computation; reused
   Stage 7 columns verified present and identical to
   `features.build_features` output.
2. **No look-ahead (future-mutation, as in Stage 7):** replace all
   rows after day *t* with garbage; assert the anomaly feature row
   at *t* **and** the deviation statistics/category inputs at *t*
   (which use the window ending at *t−1*) are unchanged.
3. **Missing data:** a frame with a NaN close does not crash the
   builder; affected rows drop out (dataset strictly smaller than
   the clean one), nothing is filled.
4. **Insufficient history:** the 60-day synthetic symbol raises
   `InsufficientHistoryError` in the service and returns API
   **422 `insufficient_history`** with the consistent error shape.
5. **Reproducibility:** fit the same fixture frame twice (fresh
   service state via `clear_cache()`), assert identical flagged
   date sets and identical scores (`numpy.testing.assert_allclose`
   with zero tolerance target — exact equality expected under a
   fixed seed; the test asserts allclose at 1e-12 and the build
   report records the observed result).
6. **Flag contract:** on the random-walk fixture, flagged fraction
   is within a sane band around contamination (e.g. 0.5%–4% for
   0.02 — the in-sample rate is near-quota by construction, and the
   test says so in a comment rather than pretending it validates
   accuracy); all scores finite; every flagged row's score is ≥
   every unflagged row's score within the same fit.
7. **Severity bands (pure function):** 0.995 → HIGH, 0.9949 →
   MEDIUM, 0.990 → MEDIUM, 0.9899 → LOW, plus the flagged-percentile
   floor case.
8. **Category assignment (pure function):** synthetic deviation
   vectors — volume features only → `volume_spike`; |return| only →
   `price_move`; `roll_vol_21` only → `volatility_spike`;
   `pv_interaction` only → `price_volume`; two moderate features
   from different groups → `combination`; single feature below
   z = 3.0 → `combination`.
9. **Explanation generation:** for a crafted extreme day, the
   sentence contains the dominant feature's formatted value; and a
   banned-words test asserts no explanation (across the whole
   fixture run) contains "fraud", "manipulation", "insider" or
   "suspicious".
10. **API:** known symbol → 200 with all contract fields (§4/§6),
    `summary.total_anomalies` equals the number of flagged days in
    an unfiltered full-history call; `limit`, `start`/`end` and
    `severity` filters respected; unknown symbol → **404
    `unknown_symbol`**; summary endpoint → 200 containing both long
    fixture symbols and omitting the short one, with `by_year` and
    `recent_anomalies` present; `score_note` mentions "not
    probabilities".
11. **Regression:** the full backend suite — baseline **84 passed**
    (64 Tier 1 + 15 Stage 7 + 5 stabilization) — must stay green
    with the new tests added on top, and `npm run build` must
    succeed. The existing Stage 5/Stage 7 API tests already cover
    portfolio, risk, trade evaluation, decision history and
    volatility endpoints staying functional; they are re-run, not
    rewritten.

---

## 11. Database

**No schema change is needed, and none is planned.** Detection is
computed from the existing `prices` table on demand and held in
the in-process cache; no table is added, altered or written to, no
existing record is modified or deleted, and therefore **no backup
or migration is required for this stage** (the backup-first rule in
`docs/ARCHITECTURE.md` §7 applies to schema/data changes, of which
there are none). Persisting flags/scores to a new table was
considered and is **not** the default: it would freeze scores that
are defined relative to a fit (they legitimately shift when new
data arrives), for no current consumer. If Danial wants persisted
history later, that becomes its own decision (§13) with a
backup-first migration script in the Stage 7 stabilization style.

---

## 12. Implementation sequence (small, independently testable steps)

0. **Pre-flight (read-only):** confirm `sklearn.ensemble.
   IsolationForest` imports in the project venv and note the
   scikit-learn version for the evaluation JSON. No dependency
   changes.
1. **Anomaly features** in `backend/app/ml/anomaly.py`:
   `build_anomaly_features()` (Stage 7 frame in → +4 columns out),
   `ANOMALY_FEATURE_COLUMNS`, scorable-row selection. Tests §10.1–
   10.3 green before moving on.
2. **Pure classification helpers:** robust-z deviation stats,
   `classify_severity()`, `assign_category()`, `explain_anomaly()`
   — all pure functions over a feature row + reference window.
   Tests §10.7–10.9 green.
3. **Fit/score service:** `detect_for_frame()` (fit → scores →
   flags → percentiles → enriched anomaly records),
   `get_anomalies(session, symbol)` with fingerprint cache,
   `InsufficientHistoryError`. Tests §10.4–10.6 green.
4. **Evaluation:** `scripts/stage8_evaluate.py`, run against the
   real DB, then `docs/STAGE8_EVALUATION.md` written from its real
   output (including any missed known-event days, stated plainly).
5. **API:** `backend/app/api/ml_anomalies.py` + additive wiring in
   `main.py`. Tests §10.10 green; manual smoke of both endpoints
   against the real DB (cold and warm timings recorded).
6. **Frontend:** `api.ts` types/methods + `AnomalyDetectionSection`
   in `Dashboard.tsx`; `npm run build` green; dev-server smoke as
   in previous stages (HTTP-level; state honestly if no headless
   visual render is done).
7. **Docs + close-out:** README API section, `docs/limitations.md`
   Stage 8 section, `BUILD_REPORT_STAGE8.md`; full backend suite
   re-run end-to-end; report to Danial and wait for approval.
   **Stage 9 does not start.**

---

## 13. Decisions needed from Danial

Each with the recommended default this plan is written around;
implementation waits for these answers (or for "go with the
defaults").

1. **Contamination (flag quota): 0.02 — recommended.** ≈2% of days
   flagged (≈48/symbol over the decade, ≈5/symbol/year).
   Alternatives: 0.01 (half the alerts; only the most extreme days)
   or 0.05 (≈120/symbol; noisier dashboard, more false alarms).
   This is an alert-volume choice, not an accuracy choice.
2. **Persist anomaly results in the database? No — recommended.**
   Compute on demand + in-process cache; zero schema change, zero
   DB risk (§11). Revisit only if a future stage needs stored
   history.
3. **Soft warning in trade evaluation (roadmap mentions it;
   this stage's spec does not)? Defer — recommended.** Keep the
   frozen Stage 4 warnings path untouched, as Stage 7 did; revisit
   at Stage 13 integration when all ML stages land together (§9).
4. **Severity bands (HIGH ≥ 99.5th percentile, MEDIUM ≥ 99.0th):
   accept defaults — recommended.** They are display heuristics
   only; changing them later is a one-line change with no effect on
   flags or scores.

Decided in this plan without needing Danial's input (rationale
given, reversible): per-symbol models (§3), `random_state = 42`
and `n_estimators = 200` (§3), score = `−decision_function` (§4),
no new dependencies, no schema change by default (§11).

---

## 14. Risks and limitations (to be carried into `docs/limitations.md`)

- **Quota, not evidence:** `contamination` guarantees ≈2% of days
  are flagged even if a period was perfectly calm. A flag means
  "unusual relative to this stock's own history under this fit" —
  nothing more. Scores are **not probabilities** and are never
  described as indicating fraud, manipulation or wrongdoing.
- **No ground truth:** no labelled anomaly set exists for this
  data, so precision/recall/F1 are impossible and **no accuracy
  claim is made anywhere** — in the evaluation report, the API, or
  the UI.
- **Corporate actions will flag:** the 8 unadjusted split/bonus
  jumps (up to SYS −81.00%) are mechanically the most extreme days
  in the data and will dominate the HIGH severity band. They are
  data artefacts of unadjusted prices (Stage 0 finding), not
  market events; explanations describe the numbers only.
- **In-sample production fit:** the API's model is fit on the full
  history it scores (§1). The chronological out-of-sample check in
  the evaluation is the honest counterweight, and both are
  labelled.
- **Fit-relative scores:** after new data is ingested, refitting
  can shift historical scores, percentiles and occasionally flags.
  Results are reproducible for a fixed dataset, not immutable.
- **Calendar gaps:** returns spanning gaps (weekends, the 11-day
  May 2021 closure) are treated as single daily steps — the same
  convention as Stages 2/3/7 — so a resumption day's return is not
  directly comparable to a normal day's.
- **Volume quirks inherited from the data:** Stage 0 found no
  zero-volume days, so `vol_change`'s zero-previous-volume guard
  never triggers on this dataset; volume spikes in the raw data
  (up to 127.7× median, SYS) will flag as volume anomalies whether
  or not they reflect genuine trading interest.
- **Per-symbol blindness:** a market-wide crash appears as many
  individual symbol flags, not one market event; the evaluation's
  co-occurrence count (§7) is descriptive only.
- **Cold-start latency:** the first summary request after a server
  start fits 15 models; the Dashboard section's independent loading
  state exists for exactly this, and measured timings go in the
  build report.

---

## 15. Deliverables checklist (Danial's Stage 8 spec)

- [ ] Working anomaly-detection module — `backend/app/ml/anomaly.py` (§1–§5)
- [ ] API endpoints — `GET /api/ml/anomalies`, `GET /api/ml/anomalies/{symbol}` (§6)
- [ ] Dashboard integration — independent anomaly section (§8)
- [ ] Automated tests — `backend/tests/test_stage8_anomaly.py`; full suite green on the 84-test baseline; frontend build (§10)
- [ ] `docs/STAGE8_PLAN.md` — this document
- [ ] `docs/STAGE8_EVALUATION.md` — from `scripts/stage8_evaluate.py` real output (§7)
- [ ] Updated README and limitations documentation (§12 step 7, §14)
- [ ] Final report — `BUILD_REPORT_STAGE8.md`: files changed, tests run, results, remaining issues
- [ ] Existing portfolio, risk, trade evaluation, decision history and Stage 7 endpoints verified functional (regression suite, §10.11)
- [ ] Stage 9 **not** started; Stage 8 presented for Danial's approval
