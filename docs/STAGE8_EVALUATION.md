# Stage 8 Evaluation — Isolation Forest Anomaly Detection

**Generated from a real run of `scripts/stage8_evaluate.py`** against
the stored data (15 symbols, 2016-12-13 → 2026-12-09). Machine
output: `docs/stage8_evaluation_results.json`. Model:
`iforest-anom-v1` — per-symbol `sklearn.ensemble.IsolationForest`
(scikit-learn 1.10.0), `n_estimators=200`, `max_samples="auto"`,
`contamination=0.02`, `random_state=42`, on the 10 features of
`docs/STAGE8_PLAN.md` §2. Reproduce with:

```
python scripts/stage8_evaluate.py
```

> **No ground truth exists for this data.** There is no labelled set
> of "true" anomalies, so **precision, recall, F1 and every other
> accuracy figure are impossible to compute, and none is claimed
> anywhere in this report.** What follows is limited to counts,
> rates, distributions, a chronological out-of-sample flag-rate
> check, and factual overlap with three reference event sets found
> in the dataset. `contamination = 0.02` is a chosen operating point
> (flag roughly the 2% most unusual days), not a measured accuracy.

## 1. Anomaly counts by stock (production fit, full history)

The production fit is **in-sample**: each symbol's model is fit on
the same scorable history it scores (the standard way historical
anomaly scans are run; disclosed here, not hidden). The flagged
count is therefore ≈2% of scorable days **by construction of the
contamination quota** — it is not evidence about the market or the
model.

| Symbol | Scorable | Flagged | Flagged % | HIGH | MEDIUM | LOW |
|---|---|---|---|---|---|---|
| DGKC | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| EFERT | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| FFC | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| HBL | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| HUBC | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| LUCK | 2391 | 48 | 2.01% | 11 | 12 | 25 |
| MCB | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| MEBL | 2378 | 48 | 2.02% | 11 | 12 | 25 |
| MLCF | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| OGDC | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| POL | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| PPL | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| SYS | 2383 | 48 | 2.01% | 11 | 12 | 25 |
| TRG | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| UBL | 2396 | 48 | 2.00% | 11 | 12 | 25 |
| **Total** | **35,904** | **720** | **2.01%** | **165** | **180** | **375** |

Category totals across the universe (category is assigned after
flagging, from the dominant robust-z feature — an interpretation
aid, not a model output; see §6 for a skew in this assignment):
`price_volume` 509 · `volume_spike` 92 · `combination` 52 ·
`price_move` 40 · `volatility_spike` 27.

## 2. Frequency over time

| Year | Scorable | Flagged | Flagged % |
|---|---|---|---|
| 2017 | 2718 | 35 | 1.29% |
| 2018 | 3675 | 35 | 0.95% |
| 2019 | 3703 | 20 | 0.54% |
| 2020 | 3765 | 128 | 3.40% |
| 2021 | 3705 | 51 | 1.38% |
| 2022 | 3720 | 47 | 1.26% |
| 2023 | 3690 | 86 | 2.33% |
| 2024 | 3690 | 108 | 2.93% |
| 2025 | 3743 | 111 | 2.97% |
| 2026 | 3495 | 99 | 2.83% |

(2017 is partial — scorable history starts after the warm-up and
reference-window period; 2026 runs to the last stored date,
2026-12-09.) The yearly rates vary because each symbol's 2% quota
is over its **whole** history: years with more extreme days (2020 —
the COVID crash year — at 3.40%) claim more than their share of
each symbol's flags, and calm years (2019, 0.54%) claim fewer.

**Co-occurrence (market-wide days):** 20 dates have ≥5 of the 15
symbols flagged simultaneously. The largest: **2026-04-08 — all 15
symbols** (a broad limit-move day in the data as supplied);
2025-05-12 — 14 symbols; 2026-03-02 — 13 symbols; and the COVID
crash days **2020-03-25 (9 symbols)** and **2020-03-24 (7
symbols)**. Per-symbol models cannot see a market event as one
event; this count is the descriptive counterweight.

## 3. Feature distributions — what the model reacts to

Median feature value on flagged vs unflagged days (pooled across
all symbols, production fit):

| Feature | Flagged median | Unflagged median |
|---|---|---|
| ret | 0.0487 | −0.0006 |
| abs_ret | 0.0683 | 0.0097 |
| hl_range | 0.0628 | 0.0240 |
| roll_vol_21 | 0.4222 | 0.2853 |
| vol_change | 2.4730 | −0.0389 |
| roll_volmean_21 | 1.3949 | 0.9977 |
| ret_z21 | 1.6715 | −0.0701 |
| volume_ratio_21 | 3.1957 | 0.7639 |
| volume_z21 | 2.7876 | −0.3162 |
| pv_interaction | 0.1115 | −0.0002 |

Flagged days are, typically, days with a large absolute move
(median |return| 6.8% vs 1.0%), volume ≈3.2× the trailing 21-day
average, and elevated trailing volatility — consistent with the
screen reacting to genuinely extreme rows of the feature space.
The flagged median return is positive (+4.9%): in this dataset the
most isolable days include broad limit-up days, not only crashes.

## 4. Chronological out-of-sample check

Fit on the first 70% of each symbol's scorable rows only; score the
remaining 30% the fit never saw. The in-sample rate (≈2.00%) is
shown only for contrast — it is ≈ the contamination quota by
construction and is **not** evidence of anything.

| Symbol | Train end | Test rows | OOS flagged | OOS rate | In-sample rate |
|---|---|---|---|---|---|
| DGKC | 2024-01-12 | 719 | 26 | 3.62% | 2.00% |
| EFERT | 2024-01-12 | 719 | 23 | 3.20% | 2.00% |
| FFC | 2024-01-12 | 719 | 59 | 8.21% | 2.00% |
| HBL | 2024-01-12 | 719 | 25 | 3.48% | 2.00% |
| HUBC | 2024-01-12 | 719 | 24 | 3.34% | 2.00% |
| LUCK | 2024-01-08 | 718 | 25 | 3.48% | 2.01% |
| MCB | 2024-01-12 | 719 | 16 | 2.23% | 2.00% |
| MEBL | 2024-01-19 | 714 | 9 | 1.26% | 2.02% |
| MLCF | 2024-01-12 | 719 | 18 | 2.50% | 2.00% |
| OGDC | 2024-01-12 | 719 | 28 | 3.89% | 2.00% |
| POL | 2024-01-12 | 719 | 15 | 2.09% | 2.00% |
| PPL | 2024-01-12 | 719 | 17 | 2.36% | 2.00% |
| SYS | 2024-01-16 | 715 | 23 | 3.22% | 2.01% |
| TRG | 2024-01-12 | 719 | 51 | 7.09% | 2.00% |
| UBL | 2024-01-12 | 719 | 33 | 4.59% | 2.00% |

Out-of-sample flag rates run 1.26%–8.21% against the 2% operating
point: the 2024–2026 period contains more days that look extreme
against a model fit on 2017–2023 than the quota assumes (FFC and
TRG stand out). This is a statement about distribution shift
between the two periods, reported as found — the model was **not**
retuned in response.

## 5. Comparison against known events in this dataset

### 5a. The 8 flagged >15% jump days (Stage 0/2)

These are the closest thing to known positives the dataset has —
and even they are corporate-action artefacts (likely splits/bonus
issues in unadjusted prices), so detection is framed as "the
screen surfaces the known extreme days", never as accuracy.

| Symbol | Date | Return | Flagged | Percentile | Severity | Category |
|---|---|---|---|---|---|---|
| POL | 2018-09-17 | −21.10% | yes | 0.9975 | HIGH | price_move |
| PPL | 2018-10-12 | −15.48% | **no** | 0.9762 | — | — |
| PPL | 2019-10-16 | −15.89% | yes | 0.9883 | LOW | combination |
| SYS | 2022-03-31 | −47.21% | yes | 0.9971 | HIGH | price_volume |
| HUBC | 2022-10-11 | −18.79% | yes | 0.9925 | MEDIUM | combination |
| LUCK | 2025-04-28 | −79.51% | yes | 0.9996 | HIGH | price_volume |
| SYS | 2025-06-02 | −81.00% | yes | 0.9996 | HIGH | price_volume |
| UBL | 2025-06-23 | −50.05% | yes | 0.9996 | HIGH | price_volume |

**7 of 8 flagged.** The miss is stated plainly: PPL 2018-10-12
(−15.48%) scored at the 97.6th percentile of PPL's own history —
extreme, but below PPL's flag threshold, in a period when PPL had
several other large moves competing for its 2% quota.

### 5b. The 27 psxdata `is_anomaly = True` rows (raw CSVs)

**Overlap: 0 of 27.** None of psxdata's flagged rows is flagged by
Stage 8, and none of Stage 8's 720 flags falls on a psxdata-flagged
row. This was verified directly, not assumed: all 27 reference days
are present in the scored history, and their Stage 8 score
percentiles have **median 0.54 (max 0.93)** — under this feature
set they are mostly ordinary days (their daily returns are between
−2.8% and +3.4%). psxdata's flagging method is undocumented, so
this set is a reference cross-check, not ground truth: the honest
conclusion is that psxdata's flag measures something different
from price/volume extremity as defined here, and the two screens
disagree completely on this dataset. Disagreement is reported as
information, not treated as an error in either screen.

### 5c. First trading day after the May 2021 closure (2021-05-17)

Every symbol has an 11-calendar-day gap (2021-05-06 → 2021-05-17).
No rows exist inside the gap, so nothing can be flagged there. Of
the 15 resumption days, **2 are flagged**: OGDC (percentile 0.997)
and LUCK (0.983). The other 13 resumption days scored between the
4th and 93rd percentiles — an 11-day-spanning return is not, by
itself, extreme for most symbols under this screen.

## 6. Limitations and false-positive risks

- **Quota, not evidence.** `contamination = 0.02` guarantees ≈2%
  of days are flagged even in a perfectly calm period. A steady
  background of false alarms is guaranteed by construction; flagged
  days in quiet periods are the expected false-positive population.
  A flag means only "unusual relative to this stock's own history
  under this fit".
- **Scores are not probabilities.** `anomaly_score` is
  `−decision_function` — an unbounded relative ranking. The API and
  the Dashboard say so in every payload (`score_note`), and a flag
  is never described as evidence of fraud, manipulation or any
  wrongdoing.
- **Category skew.** 509 of 720 flags are categorised
  `price_volume`. The category comes from robust z-scores, and
  `pv_interaction`'s trailing-year MAD is very small in calm
  periods, so its z is systematically large on any sizeable move.
  The category is therefore a coarse interpretation aid dominated
  by one feature's deviation scale — the flags themselves come
  from the Isolation Forest, not from the z-scores.
- **Corporate actions dominate the top band.** The unadjusted
  split/bonus jumps (up to SYS −81.00%) are mechanically the most
  extreme rows in the data and sit at the top of the HIGH band.
  They are data artefacts of unadjusted prices (Stage 0 finding),
  not market events.
- **In-sample production fit.** The API's model is fit on the full
  history it scores (§4 is the out-of-sample counterweight). Flags
  are reproducible for a fixed dataset, but after new data is
  ingested and the model refits, historical scores, percentiles
  and occasionally flags can shift.
- **Calendar gaps.** Returns spanning gaps (weekends, the 11-day
  May 2021 closure) are treated as single daily steps — the same
  convention as Stages 2/3/7 — so a resumption day's return is not
  directly comparable to a normal day's.
- **Per-symbol blindness.** A market-wide event appears as many
  individual symbol flags, not one market event; §2's
  co-occurrence count is descriptive only.
- **Volume quirks inherited from the data.** Stage 0 found no
  zero-volume days, so the `vol_change` zero-guard never triggers
  here; raw volume spikes (up to 127.7× median, SYS) flag as
  volume anomalies whether or not they reflect genuine trading
  interest.

## 7. Verdict language used in this report

Counts, rates, distributions, the out-of-sample flag rate, and
factual overlaps with the reference events above — nothing more.
No accuracy, precision or recall claim is made for the Isolation
Forest screen, here or anywhere else in the project.

---

## ADDENDUM — Stage 8.2 category & explanation refinement (2026-12-10)

*This addendum is appended after the fact. Everything above is
the original Stage 8 evaluation and is unchanged; the machine
output (`docs/stage8_evaluation_results.json`) is likewise
unchanged (MD5 `cbbae7ba4e09300c6f4fa80f55ad2877`). §1's counts,
§2's frequencies, §3's distributions, §4's out-of-sample check
and §5's event overlaps all stand exactly as published, because
the model, its scores, the flagged dates, the score percentiles
and the severity classifications are **identical** after the
refinement — verified by a full-output snapshot diff (0 changed
scores, 0 changed percentiles, 0 changed severities, identical
flagged-date sets; full protocol in
`docs/STAGE8_2_REFINEMENT_REPORT.md` §5).*

What Stage 8.2 changed is only the **interpretation layer** Danial
approved from the Stage 8.1 audit (R1/R2/R3): the category
yardstick for `pv_interaction` now uses its trailing std instead
of its MAD scale (**method A**, chosen over the rank-based
method B on measured evidence — comparison, rationale and the
rejected alternative in the refinement report), and the
`pv_interaction` explanation fragment is decomposed into the
day's return % and volume multiple. §6's "Category skew"
limitation described the pre-refinement state; the refined
category distribution over the same 720 flagged days is:

| Category | Stage 8 (original) | Stage 8.2 (refined) |
|---|---|---|
| price_volume | 509 (70.7%) | 31 (4.3%) |
| volume_spike | 92 (12.8%) | 304 (42.2%) |
| price_move | 40 (5.6%) | 238 (33.1%) |
| combination | 52 (7.2%) | 111 (15.4%) |
| volatility_spike | 27 (3.8%) | 36 (5.0%) |

§5a's per-day category column is the original assignment; under
the refined yardstick the flagged jump days read: POL
2018-09-17 price_move (unchanged) · PPL 2019-10-16 price_move ·
SYS 2022-03-31 price_move · HUBC 2022-10-11 price_move · LUCK
2025-04-28 price_volume (unchanged) · SYS 2025-06-02
price_volume (unchanged) · UBL 2025-06-23 price_move. PPL
2018-10-12 remains unflagged — flags never came from the
category layer. No accuracy claim attaches to the refined
categories either; they remain a heuristic reading aid.
