# Stage 8.2 — Category and Explanation Refinement Report

**Scope:** Danial approved audit recommendations **R1, R2 and R3
only** (docs/STAGE8_1_QUALITY_AUDIT.md). R1 and R3 are two
alternative fixes for the same problem — the category-assignment
yardstick — so they were implemented as competing variants,
measured against each other and against the production baseline,
and **one** was chosen on the evidence (§2–§3). R2 (explanation
decomposition) was implemented as specified (§4). **R4 was not
implemented**: no volume-normalisation change, no model change of
any kind.

**Preservation, verified not just intended (§5):** Isolation
Forest parameters, training data, feature construction, anomaly
scores, flagged dates, score percentiles and severity
classifications are **exactly unchanged** — a full-output snapshot
of all 15 symbols taken before the change diffs against the
regenerated output with **0 changed scores, 0 changed percentiles,
0 changed severities** and identical flagged-date sets. Only
category labels (516 of 720 changed) and explanations (632 of
720 changed) differ. `docs/stage8_evaluation_results.json` is
byte-identical (MD5 `cbbae7ba4e09300c6f4fa80f55ad2877` before and
after).

The only production code modified is
`backend/app/ml/anomaly.py`, and within it only
`deviation_zscores` (the pv scale), `_format_feature` /
`explain_anomaly` (the pv fragment) and docstrings. No frontend
change was needed: the Dashboard renders category keys (unchanged
set) and explanation text verbatim from the API.

---

## 1. Method comparison — setup

Three category-assignment variants, all feeding the **same**
production `assign_category` rule (dominance floor and combination
ratio unchanged); only the deviation yardstick differs.
Implemented in `scripts/stage8_2_compare_methods.py` (analysis
only; it does not alter production behaviour) and run over the
720 flagged days of the production fit.

- **Baseline** — production Stage 8 behaviour: robust z
  `(x − median) / (1.4826 × MAD)` vs the trailing 252
  feature-complete rows ending at t−1, for every feature.
- **Method A (R1)** — identical, except `pv_interaction`'s z uses
  the trailing **std** of the reference window as its scale.
- **Method B (R3)** — rank-based deviation: each feature's
  |x − median| is ranked among the reference rows' own
  |deviations|, giving a percentile d ∈ [0, 1], mapped to a
  z-equivalent via Φ⁻¹(0.5 + d/2) so the production combination
  rule applies unchanged.

**Independent reference** (for the agreement criterion): for each
flagged day and feature, the percentile of the day's |value|
within the symbol's **full** scored history; the reference
dominant feature is the argmax. It is method-neutral in intent
but has two known biases, disclosed here because they bear on
the reading of the agreement numbers:

1. It is itself a *percentile* measure, so it is structurally
   closer to Method B's rank family than to the z family —
   Method B's agreement is flattered by this affinity.
2. `ret` and `abs_ret` have identical |value| percentiles by
   construction (abs_ret ≡ |ret|), and the argmax resolves the
   tie to `ret` — so a method whose dominant feature is
   `abs_ret` can **never** score a feature-level agreement on
   those days, however correct its reading. This is measured,
   not hypothetical: Method A's dominant feature is `abs_ret`
   on 226 days and the reference says `ret` on 141 of them;
   crediting those ties would raise Method A's feature-level
   agreement from 28.2% to **47.8%**. Feature-level agreement
   therefore mechanically penalises Method A; **group-level
   agreement is the fairer criterion** and is weighted
   accordingly in §3.

The reference is a cross-check, not ground truth — no ground
truth exists for this data, and no accuracy claim is made for
any method.

## 2. Method comparison — measured results

### 2a. Category distribution over the 720 flagged days

| Category | Baseline | Method A | Method B |
|---|---|---|---|
| price_volume | **509** | 31 | 4 |
| volume_spike | 92 | **304** | 99 |
| price_move | 40 | 238 | 137 |
| combination | 52 | 111 | **440** |
| volatility_spike | 27 | 36 | 40 |
| **price_volume share** | **70.7%** | **4.3%** | **0.6%** |

(The baseline column reproduces the Stage 8 evaluation's
published distribution exactly — 509/92/52/40/27 — which
validates the comparison script's replication of the production
pipeline.)

### 2b. Dominant feature (argmax deviation, before the combination rule)

| Method | Dominant features |
|---|---|
| Baseline | pv_interaction 533 · vol_change 86 · roll_vol_21 31 · abs_ret 31 · hl_range 20 · roll_volmean_21 16 · volume_ratio_21 3 |
| Method A | abs_ret 226 · vol_change 196 · volume_ratio_21 99 · pv_interaction 65 · hl_range 47 · roll_vol_21 41 · roll_volmean_21 32 · volume_z21 13 · ret_z21 1 |
| Method B | ret 179 · vol_change 95 · roll_vol_21 93 · hl_range 81 · ret_z21 73 · volume_ratio_21 63 · pv_interaction 55 · roll_volmean_21 38 · volume_z21 24 · abs_ret 19 |
| Independent reference | ret 178 · pv_interaction 125 · ret_z21 88 · hl_range 81 · vol_change 81 · volume_z21 59 · volume_ratio_21 50 · roll_vol_21 48 · roll_volmean_21 10 (abs_ret 0 — the tie artefact of §1) |

### 2c. Agreement with the independent reference

| Criterion | Baseline | Method A | Method B |
|---|---|---|---|
| Dominant feature agrees | 31.0% | 28.2% | **51.8%** |
| Dominant group agrees | 37.5% | 64.3% | **67.6%** |

Read with the §1 caveats: Method B's feature-level lead is
substantially explained by the two reference biases (rank-family
affinity; the ret/abs_ret tie — crediting Method A's 141
tie days raises it from 28.2% to a measured **47.8%**, near
Method B's 51.8%, with the residual gap inside what the
rank-affinity bias can account for). At group level, the level
at which categories actually operate, Method A (64.3%) and
Method B (67.6%) are close, and both are far above the
baseline (37.5%).

### 2d. Stability across stocks — price_volume share per symbol

| Method | Min | Max | Reading |
|---|---|---|---|
| Baseline | 50.0% | 83.3% | pv dominates **every** symbol |
| Method A | 0.0% | 10.4% | skew fixed on all 15 symbols |
| Method B | 0.0% | 2.1% | skew fixed on all 15 symbols |

Both candidate methods fix the Q1 skew universe-wide, not just
on average. Full per-symbol before/after counts are in §6.

### 2e. Behaviour on the 8 known jump days

| Day | Return | Baseline | Method A | Method B |
|---|---|---|---|---|
| POL 2018-09-17 | −21.10% | price_move | price_move | price_move |
| PPL 2018-10-12 | −15.48% | *not flagged* | *not flagged* | *not flagged* |
| PPL 2019-10-16 | −15.89% | combination | price_move | price_move |
| SYS 2022-03-31 | −47.21% | price_volume | price_move | price_move |
| HUBC 2022-10-11 | −18.79% | combination | price_move | price_move |
| LUCK 2025-04-28 | −79.51% | price_volume | **price_volume** | price_move |
| SYS 2025-06-02 | −81.00% | price_volume | **price_volume** | price_move |
| UBL 2025-06-23 | −50.05% | price_volume | price_move | price_move |

(PPL 2018-10-12 is unflagged under every variant — flags come
from the Isolation Forest, not the category layer, and do not
move.) The two days Method A keeps as `price_volume` are
precisely the two where the jump genuinely combined with
exceptional volume (LUCK: 9.39× its 21-day average; SYS
2025-06-02: 8.28×). Method B labels all seven flagged jump days
`price_move`, erasing the distinction the category exists to
make on exactly the days where it is most defensible.

## 3. Decision: Method A (std scaling for pv_interaction only)

**Chosen: Method A.** Implemented in `deviation_zscores`: when
the trailing std of `pv_interaction` is positive, its z is
`(x − median) / std`; every other feature keeps the production
MAD yardstick, and the pre-existing MAD=0 → std fallback is
untouched.

Rationale, tied to the measurements:

1. **It targets the audited mechanism, and only it.** The Stage
   8.1 audit (Q1) measured pv's trailing std at a median 3.94×
   its MAD scale — the denominator was the defect. Method A
   replaces exactly that denominator with the yardstick the
   code already used as its own fallback. Nothing else in the
   deviation layer changes.
2. **It fixes the skew everywhere:** price_volume share
   70.7% → 4.3% overall, and 0–10.4% on every individual symbol
   (§2d).
3. **Group-level agreement with the independent reference
   nearly doubles** (37.5% → 64.3%), within 3.3 points of
   Method B's 67.6% — a gap inside the range the §1 reference
   biases can account for.
4. **The category system stays discriminative** (largest
   category 42.2% — volume_spike 304). Method B collapses it:
   **440 of 720 days (61.1%) become `combination`**. The cause
   is structural, not incidental: Method B's z-equivalent
   saturates at Φ⁻¹(0.5 + (1 − 0.5/252)/2) ≈ **3.09**, a hair
   above the production combination floor of 3.0, so the
   runner-up feature is almost always within 90% of the top and
   the combination rule fires almost every time. Adopting B
   would therefore require *also* recalibrating the combination
   floor — a second heuristic change, with no ground truth to
   calibrate against. That is a larger, less defensible change
   than the evidence supports.
5. **Jump-day behaviour is the most faithful of the three**
   (§2e): the two jump days with genuinely exceptional volume
   keep the price_volume label; the price-only jumps read as
   price_move.

**Rejected: Method B (rank-based deviation).** It fixes the pv
skew and scores highest on the (biased, §1) agreement criteria,
but as measured it destroys the category system's usefulness —
61.1% `combination` — and repairing that would mean retuning
the combination rule, i.e. combining/changing more machinery
than Danial approved, on heuristic grounds only. It remains a
reasonable future candidate *if* the combination rule is ever
revisited as its own approved change. The baseline is rejected
on the audit's Q1 evidence directly.

No combination of methods was used: production now runs Method
A alone, exactly as measured in §2.

## 4. R2 — explanation refinement

The `pv_interaction` fragment

> "Signed price-volume interaction of +0.24 (robust z +20.5 vs
> the trailing year)"

is replaced, whenever pv is among the top two deviating
features, by a decomposition into the day's own numbers
(`pv_interaction = ret × volume_ratio_21` by construction, so
both factors are the day's actual feature values):

> "The stock moved +10.0% while trading volume was 2.4x its
> 21-day average (robust z +4.6 vs the trailing year)"

following Danial's example format (price movement in %; volume
relative to its normal level — here the 21-day average the
feature itself uses; the retained robust-z quote now reflects
the Method A scale). The other features' fragments were reviewed
and kept: they already state their quantities directly (return
%, volume multiple, annualised volatility). 152 of the
regenerated explanations contain the decomposed fragment; **0**
contain the old opaque fragment.

Real before/after examples (same symbol, same day, same score
and severity — only the label and text changed):

**OGDC 2026-04-08** (score 0.0398, MEDIUM):
- Before — category `price_volume`: "Signed price-volume
  interaction of +0.24 (robust z +20.5 vs the trailing year);
  absolute daily move of 10.0% (robust z +9.1 vs the trailing
  year)."
- After — category `price_move`: "Absolute daily move of 10.0%
  (robust z +9.1 vs the trailing year); daily return +10.0%
  (robust z +6.3 vs the trailing year)."

**DGKC 2017-04-20** (LOW; category `price_volume` under both):
- Before: "Signed price-volume interaction of +0.16 (robust z
  +23.2 vs the trailing year); volume 4.3x its 21-day average
  (robust z +7.3 vs the trailing year)."
- After: "The stock moved +3.8% while trading volume was 4.3x
  its 21-day average (robust z +9.7 vs the trailing year);
  volume 4.3x its 21-day average (robust z +7.3 vs the trailing
  year)."

(Note the pv z itself changes +23.2 → +9.7: that is the Method
A rescale, and it is the honest value under the chosen
yardstick. A cosmetic side-effect visible in the second
example: when pv leads and `volume_ratio_21` is the runner-up,
the volume multiple appears in both fragments — pre-existing
top-two template behaviour, with both numbers accurate.)

## 5. Preservation verification

Protocol: before any code change, the full anomaly output for
all 15 symbols (date, score, percentile, severity, category,
explanation per flagged day) was snapshotted via the existing
service (`/tmp/stage8_pre_refinement.json`, 720 records). After
implementation it was regenerated through the same service and
diffed field by field:

| Field | Changed |
|---|---|
| Flagged date sets (per symbol) | **0** (identical sets, asserted) |
| anomaly_score | **0** |
| score_percentile | **0** |
| severity | **0** |
| category | 516 of 720 |
| explanation | 632 of 720 |

A live API smoke test (GET-only, real DB) confirmed the same:
OGDC's 48 records matched the post-refinement snapshot field
for field (0 mismatches), and the all-symbol summary totals
were 720 anomalies with severities HIGH 165 / MEDIUM 180 /
LOW 375 — identical to Stage 8 — under the new category
distribution.

Checksums: `docs/stage8_evaluation_results.json` MD5
`cbbae7ba4e09300c6f4fa80f55ad2877` before **and** after;
`docs/STAGE8_EVALUATION.md`'s original content is untouched
(a Stage 8.2 addendum was appended, §7). Stage 7 files, Tier 1
engines and database records were not modified.

## 6. Category distribution — before / after

Overall (720 flagged days):

| Category | Before (Stage 8) | Share | After (Stage 8.2) | Share |
|---|---|---|---|---|
| price_volume | 509 | 70.7% | 31 | 4.3% |
| volume_spike | 92 | 12.8% | 304 | 42.2% |
| price_move | 40 | 5.6% | 238 | 33.1% |
| combination | 52 | 7.2% | 111 | 15.4% |
| volatility_spike | 27 | 3.8% | 36 | 5.0% |

price_volume per symbol (of 48 flagged days each):

| Symbol | Before | After | Symbol | Before | After |
|---|---|---|---|---|---|
| DGKC | 30 | 3 | MLCF | 24 | 1 |
| EFERT | 38 | 1 | OGDC | 32 | 1 |
| FFC | 40 | 2 | POL | 30 | 3 |
| HBL | 35 | 3 | PPL | 33 | 0 |
| HUBC | 36 | 3 | SYS | 33 | 1 |
| LUCK | 29 | 4 | TRG | 38 | 0 |
| MCB | 38 | 2 | UBL | 36 | 5 |
| MEBL | 37 | 2 | **Total** | **509** | **31** |

## 7. Tests and regression

- **New tests** (`backend/tests/test_stage8_2_refinement.py`,
  8 tests): pv z uses the trailing std (with a fixture verified
  to have MAD > 0 and std > 5× the MAD scale — the audit Q1
  configuration, so the MAD fallback cannot be what produces
  the z); other features keep the MAD scale; a category flip
  case where the MAD yardstick would have let pv dominate;
  explanation decomposition (positive move, negative move with
  low volume) including banned-word checks; a **preservation
  test** comparing `score_history`'s scores, flags, percentiles
  and severities against a bare Isolation Forest fit with the
  module's own hyperparameters computed independently in the
  test; category/explanation determinism; and a real-data test
  (skipped when the DB is absent, run against a *copy*) that
  parses the % and × values out of generated explanations for
  OGDC/SYS/DGKC and checks them against independently computed
  `ret` / `volume_ratio_21` for those days — all matched within
  rounding tolerance.
- **Full backend suite: 108 passed** (100 Stage ≤8.1 baseline
  + 8 new), 1 pre-existing warning. **No original Stage 8 test
  assertion was changed**: the Stage 8 category tests feed
  hand-built z-maps directly to `assign_category` (whose rule
  is unchanged), and its explanation test uses ret/hl_range
  fragments (unchanged) — the refinement lives in
  `deviation_zscores` and the pv fragment, which those tests
  do not exercise.
- **Frontend production build: succeeded** (`npm run build`;
  only the pre-existing chunk-size advisory). No frontend code
  changed — the Dashboard already renders the API's category
  keys and explanation text.
- **Live smoke:** §5 (GET-only; no trades or decisions created).

## 8. Files changed

| File | Change |
|---|---|
| `backend/app/ml/anomaly.py` | Method A pv scaling in `deviation_zscores`; decomposed pv explanation fragment; docstrings recording the method, the audit finding, and the labels-only scope |
| `backend/tests/test_stage8_2_refinement.py` | **New** — 8 tests (§7) |
| `scripts/stage8_2_compare_methods.py` | **New** — the §1–§2 comparison; analysis only, no production effect |
| `docs/STAGE8_2_REFINEMENT_REPORT.md` | **New** — this report |
| `docs/STAGE8_EVALUATION.md` | Stage 8.2 **addendum appended**; original content intact |
| `docs/limitations.md` | Stage 8.2 note added to the Stage 8 limitations |
| `README.md` | Stage 8 example payload updated to the refined category/explanation (it quoted the old text verbatim) |

## 9. Limitations and what was deliberately not done

- The category layer remains a **heuristic overlay** on a
  score-only model. Method A makes its yardstick defensible;
  it does not make categories ground truth, and no accuracy
  claim attaches to them (or to the flags) — there are no
  labels to claim accuracy against.
- **R4 was not implemented** (Danial's instruction): the
  expanding all-history volume normaliser behind
  `roll_volmean_21` is unchanged, so the TRG-type out-of-sample
  drift channel (audit Q2) remains exactly as measured.
- **Cross-stock severity comparability is unchanged** (audit
  Q6): severity is still a percentile within each stock's own
  history. Stage 8.2 touched categories and explanations only;
  R5–R8 (drift disclosure, severity labelling, corporate-action
  context tags, a complementary univariate screen) were not
  approved and were not implemented.
- The independent reference used for agreement (§1) is a
  cross-check with disclosed biases, not a validation set;
  Method A's selection rests primarily on the mechanism
  evidence (audit Q1 + §2d/§2e), with agreement as
  corroboration.
- When pv leads and volume_ratio_21 is the runner-up, the
  volume multiple appears in both explanation fragments (§4).
  Both numbers are accurate; the redundancy is cosmetic and
  was left as-is rather than expanding the change surface.
- Results remain fit-relative: after new data is ingested and
  a model refits, scores/flags can shift (Stage 8 limitation,
  unchanged).

**Stage 9 was not started.** This report is presented for
review; nothing has been pushed to GitHub.
