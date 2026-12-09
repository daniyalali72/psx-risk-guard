# Stage 8.1 — Anomaly Detection Quality Audit

**Scope:** analysis only. The Stage 8 model, its parameters, Stage 7,
Tier 1, the database and all historical data were **not** modified,
and the Stage 8 evaluation results were preserved byte-for-byte
(checksums in §9). Every finding below is supported by calculations
run against the real stored data through the module's own code
paths (`backend/app/ml/anomaly.py`), with the deviation statistics
additionally recomputed by an independently written implementation
that reproduced the module's z-scores **exactly** (max difference
0.0 across all 15 symbols) before being used as a cross-check.

**No accuracy claim is made anywhere in this audit.** There are no
ground-truth anomaly labels for this dataset, so precision, recall
and similar quantities cannot be computed — for the current model
or for any proposed variant.

**Method note.** All pooled figures cover the 35,904 scorable rows
(15 symbols). "Flagged" always means the production in-sample fit
(720 days, 48 per symbol). Where the audit recomputed the module's
out-of-sample protocol (first-70% fit), it used the module's own
functions and hyperparameters.

---

## Q1. Why does `price_volume` account for 509 of 720 categories?

**Verdict: the skew is real, mechanical, and located in the
deviation yardstick — not in the Isolation Forest.** The category
layer compares features using robust z-scores whose denominators
are trailing median absolute deviations (MADs). `pv_interaction`
is a *product* feature (`ret × volume_ratio_21`) that sits near
zero on calm days and is mechanically large on any day combining a
sizeable move with multiplied volume. Its trailing MAD therefore
measures calm-day noise, and ordinary flagged days score z-values
an order of magnitude larger than any other feature's.

**Evidence.**

Trailing reference scale (1.4826 × MAD, pooled over all scorable
rows), against each feature's own overall dispersion:

| Feature | Median scale | Global std | Scale / std |
|---|---|---|---|
| ret | 0.01456 | 0.02304 | 0.632 |
| abs_ret | 0.00958 | 0.01733 | 0.553 |
| hl_range | 0.01197 | 0.01772 | 0.675 |
| roll_vol_21 | 0.09182 | 0.17412 | 0.527 |
| vol_change | 0.71282 | 11.12782 | 0.064 |
| roll_volmean_21 | 0.37778 | 1.05446 | 0.358 |
| ret_z21 | 0.83939 | 0.99489 | 0.844 |
| volume_ratio_21 | 0.53548 | 0.91681 | 0.584 |
| volume_z21 | 0.70759 | 1.04495 | 0.677 |
| **pv_interaction** | **0.00973** | **0.07042** | **0.138** |

For `pv_interaction` specifically (pooled scorable rows):

- Median value −0.0002; median |pv| 0.0069; 90th percentile of
  |pv| 0.052.
- Median trailing MAD (raw) 0.00656; on **52.6%** of rows the
  trailing scale is below 0.010.
- The trailing **std** of pv is a median **3.94×** its MAD scale —
  pv's distribution is heavy-tailed (mass at ≈0, occasional large
  values), so a MAD yardstick systematically understates the size
  of a typical extreme pv value. No other feature's std/MAD-scale
  ratio is this large in effect, because no other feature is a
  product of two right-tailed quantities.

On the 720 flagged days:

- `pv_interaction` is the dominant |z| feature on **533 days
  (74.0%)**, ahead of `vol_change` (86), `abs_ret` (31) and
  `roll_vol_21` (31). (The category count is 509 rather than 533
  because the plan's combination rule reassigns 24 pv-dominant
  days whose runner-up feature, from a different group, reaches
  90% of the top |z|.)
- Median |z| on flagged days: **pv_interaction 17.99** (p90
  39.22) vs the next-largest, `abs_ret`, at 5.13. On **353 days
  (49.0% of all flags)** pv's z is more than **2×** the runner-up
  feature's z; the median dominance margin when pv leads is
  2.59×.
- The dominance is not confined to giant-move days: of the 533
  pv-dominant days, 131 have |return| < 5% and 20 have |return| <
  3% (median volume ratio on pv-dominant days is 3.38×, median
  |return| 7.09% — a normal flagged day, passed through the
  product, produces pv ≈ 0.24 against a ≈0.0097 yardstick, i.e.
  z ≈ 20 by arithmetic).

**Counterfactual.** Recomputing pv's z with the trailing *std* as
the scale instead of the MAD scale (all rows): the 99th percentile
of |z| falls from 22.00 to 4.65, and the share of rows with
|z| > 10 falls from 4.0% to 0.1%. The skew is a denominator
choice, not a property of the days.

**Conclusion.** The flags come from the Isolation Forest and are
unaffected by this. But the *category* and the *lead explanation
feature* are assigned by a z-competition that `pv_interaction`
wins by construction on roughly three-quarters of flagged days.
`price_volume` at 509/720 overstates how often the price–volume
interaction, as distinct from the move and the volume themselves,
was the story of the day.

---

## Q2. Why are FFC's and TRG's out-of-sample flag rates 8.21% and 7.09%?

**Verdict: two different mechanisms.** FFC underwent a genuine
regime shift in the test period (2024-01-15 → 2026-12-09) —
volatility and volume both rose structurally. TRG's price
behaviour actually *calmed*; its rate is driven mainly by a
volume level break flowing through the volume-normalisation
features — a feature-drift artefact layered on a real volume
change. In both cases the out-of-sample flag rate is doing what
it can only do: measuring distribution shift against a fixed
2017–2023 fit. It is not an accuracy measurement in either
direction.

**FFC — genuine regime shift (train → test):**

| Quantity | Train (≤2024-01-12) | Test | Change |
|---|---|---|---|
| Median daily volume | 601,863 | 1,488,508 | **×2.47** |
| Share of days with |ret| > 5% | 0.4% | 4.0% | **×10** |
| Share of days with |ret| > 3% | 5.5% | 9.9% | ×1.8 |
| Median roll_vol_21 | 0.186 | 0.237 | ×1.28 |
| p90 roll_vol_21 | 0.309 | 0.496 | ×1.61 |
| Median |ret| | 0.0060 | 0.0075 | ×1.24 |

Largest train-vs-test KS distances: `roll_volmean_21` **0.671**,
`roll_vol_21` 0.299, `hl_range` 0.200. Median volume by year tells
the break plainly: 501,544 (2023) → 1,169,325 (2026). The flags
are front-loaded — 34 of 59 in 2024, 18 in 2024Q4 alone —
consistent with a level break near the split point: days after
the break are persistently unlike the training distribution, so
far more than 2% of them fall outside it.

**TRG — volume break + feature drift, calmer prices:**

| Quantity | Train | Test | Change |
|---|---|---|---|
| Median daily volume | 7,163,399 | 3,501,078 | **×0.49** |
| Median |ret| | 0.0200 | 0.0146 | ×0.73 |
| Share of days with |ret| > 3% | 36.3% | 22.1% | ×0.61 |
| Median roll_vol_21 | 0.506 | 0.484 | ×0.96 |
| p95 |pv_interaction| | 0.102 | 0.161 | ×1.58 |

Largest KS distances: `roll_volmean_21` 0.259, `volume_ratio_21`
0.177, `hl_range` 0.155. TRG was the most volatile symbol in the
training period (median |ret| 2.0%, 13.7% of days beyond 5%) and
became calmer — yet flags *rose*, and they are spread evenly
across 2024/2025/2026 (18/17/16), the signature of a persistent
level shift rather than event clusters. The channel is the
normalisers: `roll_volmean_21` divides a 21-day mean volume by
an **expanding all-history mean**, so after a structural halving
of volume its values occupy a range the training fit rarely saw;
`pv_interaction`'s tail simultaneously fattened (p95 +58%)
because volume *ratios* became more variable around the lower
level.

**Controls.** MCB (OOS 2.23%): median volume ×0.93, share >5%
1.5%→2.2%, max KS 0.148. POL (OOS 2.09%): volume ×1.12, prices
calmer, max KS 0.308 on `roll_volmean_21` but small shifts in the
price features. Where neither volume level nor volatility regime
breaks, the OOS rate stays near the 2% operating point — which
isolates the breaks, not the model, as the cause.

**Conclusion.** FFC: mostly genuine regime shift — the test
period really is different in kind. TRG: mostly feature drift
from a real volume level break, amplified by a non-stationary
normaliser (expanding-mean volume). Neither number says anything
about detection quality, and neither was responded to by
retuning — consistent with the Stage 8 evaluation's own framing.

---

## Q3. Are the robust z-score and MAD calculations numerically stable?

**Verdict: numerically stable — with a statistical caveat.** The
arithmetic is guarded correctly and produces no non-finite or
division-by-zero output anywhere on this dataset. The extreme
z *magnitudes* that do occur (up to ±866) are arithmetically
faithful to the feature definitions; the problem they cause is
cross-feature *comparability* (Q1), not numerical error.

**Evidence.**

The implementation (`deviation_zscores` in
`backend/app/ml/anomaly.py`) computes
`z = (x − median) / (1.4826 × MAD)` over the trailing 252 rows
ending at t−1; if the MAD scale is 0 it falls back to the
trailing std; if that is also 0 the z is set to 0 via a masked
`np.divide`. Feature construction replaces ±inf with NaN before
scoring, so such rows drop out rather than propagate.

Measured over all 35,904 scorable rows × 10 features
(359,040 z values):

- Rows with MAD exactly 0: **0** for every feature. The std
  fallback therefore never fires, and the both-zero → z = 0 path
  never fires either. The guards are correct but *dormant* on
  this dataset — they are untested-by-data, not proven-by-data.
- Non-finite z values: **0**. Non-finite anomaly scores: **0**.
- Largest |z| by feature: `vol_change` **866.3** (54 rows > 50,
  22 rows > 100), `pv_interaction` **778.5** (36 rows > 50, 7
  rows > 100), `abs_ret` 83.6, `ret` 55.4, all others ≤ 46.
  These extremes trace to the features' own denominators:
  `vol_change` explodes when the previous day's volume is small,
  and the largest pv z (−778.5, SYS 2025-06-02) is the −81%
  return × 8.28 volume ratio day divided by a ≈0.0086 calm-period
  scale. No rounding or overflow is involved; float64 headroom
  is nowhere near stressed.

**Sensitivity.**

- Removing the 1.4826 consistency factor multiplies *every*
  feature's z by exactly 1.4826 (median pv |z| on flagged days
  17.99 → 26.67) and changes the dominant feature on **0.0%** of
  flagged days — as expected for a uniform rescale, it is a
  no-op for all rankings, categories and explanations.
- Epsilon floors on the scale (max(scale, f × global std)):
  f = 1% and f = 5% change the dominant feature on **0.0%** of
  flagged days; f = 10% changes it on 4.2% and slightly
  *increases* pv dominance (74.0% → 76.9%), because the floor
  binds hardest on `vol_change`, whose global std is
  outlier-inflated. **Floors are not a remedy for the Q1 skew.**

**Conclusion.** Keep the arithmetic as is. The z layer's issue
is that a MAD measured on calm days is not a comparable unit
across a bounded feature (e.g. `hl_range`), a ratio feature and
a product feature — a definitional issue for Q1/Q7, addressed in
the recommendations, not a numerical defect.

---

## Q4. Are corporate-action price jumps dominating the HIGH severity category?

**Verdict: they top the ranking but do not dominate the band by
count.** The very largest scores are the known unadjusted
split/bonus-type jumps, yet they are 5 of 165 HIGH days (3.0%).
HIGH as a whole is mostly large-but-plausible market days
(5–10% moves, usually on heavy volume) — and, notably, severity
barely separates days by move size at all.

**Evidence.**

- Of the 8 known >15% jump days, 5 are HIGH (POL 2018-09-17,
  SYS 2022-03-31, LUCK 2025-04-28, SYS 2025-06-02, UBL
  2025-06-23), 1 is MEDIUM (HUBC 2022-10-11), 1 is LOW (PPL
  2019-10-16) and 1 is unflagged (Q5).
- HIGH composition by |return|: >15% → **5 days (3.0%)**; >10% →
  14 (8.5%); >7.5% → 65 (39.4%); >5% → 132 (80.0%); ≤5% → 33
  days (20.0%).
- The top of the score ranking *is* artefact-heavy: the #1 and
  #2 scores overall are SYS −81.00% (0.1711) and LUCK −79.51%
  (0.1633), and UBL −50.05% is #10 (0.1195). But only 6 of the
  top 30 scores have |return| > 10%; the other 24 are 5–12%
  moves on 4–9× average volume.
- Severity vs move size, median |return|: HIGH 7.46%, MEDIUM
  7.24%, LOW 6.35% (p90: HIGH 10.0%, MEDIUM 10.0%, LOW 9.25%).
  The bands separate *isolation in the 10-feature space*, not
  move magnitude — a HIGH day is not, in general, a bigger move
  than a MEDIUM day.
- Dominant feature within HIGH: `pv_interaction` on 131/165
  (79%), `vol_change` on 27 — the Q1 mechanism operates inside
  the top band too.

**Plausibility statement (labelled as such).** Stage 0
established that the >15% single-day moves in this unadjusted
data are likely splits/bonus issues rather than traded moves.
On that basis, the 5 HIGH days beyond 15% — and plausibly much
of the 14 beyond 10% — are corporate-action/data artefacts
rather than market events: roughly **3–9% of the HIGH band by
count, but ranks #1, #2 and #10 by score**. The remaining ~91%+
of HIGH days are within the range of ordinary (if extreme)
trading. This is a plausibility judgement from the project's
own Stage 0 finding, not a verified classification of any
individual day.

---

## Q5. The 7/8 known jump-day result, and the missed PPL event

**Per-day detail** (production fit; z = robust z vs trailing
252 rows):

| Symbol / date | Return | Flagged | Pct | Sev | Category | Volume ratio | Top |z| features |
|---|---|---|---|---|---|---|---|---|
| POL 2018-09-17 | −21.10% | yes | 0.9975 | HIGH | price_move | 0.71× | abs_ret +24.9, pv −16.9, ret −14.8 |
| PPL 2018-10-12 | −15.48% | **no** | 0.9762 | — | — | 0.51× | abs_ret +20.3, ret −13.0, pv −10.7 |
| PPL 2019-10-16 | −15.89% | yes | 0.9883 | LOW | combination | 1.03× | pv −12.0, abs_ret +11.6, ret −9.2 |
| SYS 2022-03-31 | −47.21% | yes | 0.9971 | HIGH | price_volume | 1.80× | pv −83.6, abs_ret +41.2, ret −29.3 |
| HUBC 2022-10-11 | −18.79% | yes | 0.9925 | MEDIUM | combination | 0.89× | abs_ret +22.0, pv −19.9, ret −15.7 |
| LUCK 2025-04-28 | −79.51% | yes | 0.9996 | HIGH | price_volume | 9.39× | pv −696.3, abs_ret +83.6, ret −52.2 |
| SYS 2025-06-02 | −81.00% | yes | 0.9996 | HIGH | price_volume | 8.28× | pv −778.5, abs_ret +73.9, ret −55.4 |
| UBL 2025-06-23 | −50.05% | yes | 0.9996 | HIGH | price_volume | 3.97× | pv −246.0, abs_ret +49.7, ret −39.2 |

**Were the caught days flagged for the jump or for the volume?**
Both patterns occur. POL 2018-09-17 and HUBC 2022-10-11 were
flagged essentially on price alone (volume ratios 0.71× and
0.89× — at or below average; `abs_ret` is the top or near-top
deviation). SYS 2022-03-31 had only a 1.80× volume ratio; its
top z is the product feature. The three 2025 jumps combined the
jump with genuinely heavy volume (3.97×–9.39×).

**The PPL 2018-10-12 miss — why a −15.48% day scored only at the
97.62nd percentile.**

The obvious hypothesis — "the preceding period was already
volatile, so the move was less unusual in context" — is
**refuted by the data**. PPL's trailing 252-row reference window
(2017-10-04 → 2018-10-11) was calm: return std 1.36%, maximum
|return| 4.75%, **zero** days beyond 5%. The day's own robust
z-scores were large (abs_ret +20.3, ret −13.0, pv −10.7). The
miss is in the Isolation Forest's geometry, not in the deviation
layer:

- It was a **price-only event**: volume ratio 0.51× (volume was
  *half* its 21-day average) and vol_change +0.31, both
  unremarkable. In the 10-dimensional feature space, a day that
  is extreme on the price axis but ordinary on every volume and
  volatility axis is less *isolated* than days moderately unusual
  on several axes at once.
- Quantitatively it was a near miss: score −0.0070 against a
  lowest flagged PPL score of +0.0010 (gap 0.0080); the day
  ranks **57th of 2,396** PPL days by score (top 2.38%) against
  a 48-day flag quota — 9 places short, with only 8 unflagged
  days scoring above it.

**Conclusion.** 7/8 with the eighth a near-miss is a fair
description of the screen's behaviour on these reference days —
but the mechanism matters: the forest rewards *multi-feature*
extremity and systematically under-ranks single-feature extremes,
however large. That is a property to disclose (and, if Danial
wishes, to complement — recommendation R8), not an error.

---

## Q6. Are severity classifications comparable across stocks?

**Verdict: no — by construction, and the absolute differences
are large.** Severity is a percentile *within each symbol's own
score distribution*: every symbol gets exactly 11 HIGH days
regardless of how volatile it is in absolute terms. "HIGH"
means "among the 0.5% most unusual days **for this stock**",
and the absolute event that earns it differs by up to an order
of magnitude across symbols.

**Evidence** (per symbol, over its 11 HIGH days):

| Symbol | Min |ret| on a HIGH day | Median |ret| HIGH | Median HIGH score |
|---|---|---|---|
| DGKC | 6.82% | 7.50% | 0.0639 |
| EFERT | 4.44% | 6.41% | 0.0755 |
| FFC | 2.15% | 9.45% | 0.0865 |
| HBL | 4.99% | 7.50% | 0.0801 |
| HUBC | 5.46% | 7.50% | 0.0923 |
| LUCK | 4.57% | 6.74% | 0.0920 |
| MCB | **0.75%** | 6.63% | 0.0864 |
| MEBL | 1.43% | 9.13% | 0.0863 |
| MLCF | 3.89% | 7.47% | 0.0777 |
| OGDC | 3.66% | 7.27% | 0.0590 |
| POL | 3.34% | 6.22% | 0.0805 |
| PPL | 4.79% | 7.15% | 0.0762 |
| SYS | 1.92% | 7.40% | 0.0761 |
| TRG | **7.43%** | 9.45% | 0.0981 |
| UBL | 1.60% | 5.85% | 0.0790 |

- Median |return| of HIGH days spans 5.85% (UBL) to 9.45%
  (FFC, TRG) — a 1.6× spread.
- The *smallest* move that earned a HIGH spans **0.75% (MCB —
  a HIGH flag on a day that moved less than 1%) to 7.43%
  (TRG)** — a ~10× spread. MCB's calmest HIGH days are
  volume/volatility-pattern events, not price events.
- Even the score scale is not shared: the lowest flagged score
  ranges from 0.0002 (LUCK) to 0.0026 (FFC), a 13× spread, and
  median HIGH scores from 0.0590 (OGDC) to 0.0981 (TRG).

**Implication for the dashboard.** The pooled severity
distribution (HIGH 165 / MEDIUM 180 / LOW 375) counts *relative
ranks*, not comparable events. Presenting per-stock HIGH counts
side by side invites a like-for-like reading the numbers do not
support; the absolute magnitudes (already present in each
record's feature payload) are the only cross-stock common
currency. This is a presentation/labelling issue, not a model
defect — percentile-within-own-history is a defensible design,
provided it is labelled as such wherever severities are
aggregated.

---

## Q7. Do the explanations accurately describe the feature responsible?

**Verdict: the explanations are faithful transcriptions of the
module's own z-ranking — every checkable number in them is
correct — but they inherit Q1's distorted yardstick, and the
single most-used fragment is the least informative one.**

**Method.** Sample: all 33 HIGH days for OGDC, SYS and FFC,
plus 30 further flagged days drawn at random (seed 42) — 63
days. For each, robust z-scores were recomputed from the raw
prices by the audit's independent implementation (validated to
reproduce the module's z exactly, §Q3 method note) and compared
with the module's generated explanation: which feature it names
first, which pair it names, the "robust z" figure it quotes,
and its headline magnitude. (An initial pass reported a spurious
6% agreement; the cause was a capitalisation bug in the audit's
own text parser — the module capitalises the first fragment —
not in the module. The parser was fixed and the pass re-run;
the corrected results follow.)

**Results.**

- First-named feature = independently computed dominant
  feature: **63/63 (100%)**.
- Named pair = independent top-2 set: **63/63 (100%)**.
- Quoted "robust z" values match recomputation to rounding:
  **63/63**.
- Headline magnitudes (return %, volume multiple) in the first
  fragment: **10/10** directly checkable cases match.
- Extended check over **all 533 pv-led flagged days**: the
  quoted `pv_interaction` value matches the day's feature value
  in **533/533**, and its sign agrees with the return's sign in
  **533/533**.

**The systematic caveat.** Accuracy of transcription is not the
same as quality of explanation:

1. Because the z-ranking is pv-dominated (Q1), **52 of the 63
   sampled explanations lead with `pv_interaction`** — the
   fragment that reads "signed price-volume interaction of
   +0.25 (robust z +21.2 vs the trailing year)". That sentence
   is numerically correct and practically opaque: the product
   value does not decompose, so a reader cannot tell whether
   the day was a large move on normal volume or a modest move
   on extreme volume — the two situations the category name
   `price_volume` is meant to evoke. The genuinely informative
   numbers (return %, volume multiple) appear only in the
   *second* fragment, when the corresponding feature happens
   to rank second.
2. The quoted z for pv (median 18.0 on flagged days) reads as
   "18 standard deviations"-style extremity to a non-technical
   reader; it is an artefact of the calm-period MAD denominator
   (Q1/Q3), so explanations systematically *overstate* how
   exceptional the lead feature was relative to the day's other
   features, whose z values (≈3–6) are on a more meaningful
   scale.

**Conclusion.** No explanation in the sample misnames the
dominant feature or misquotes a number. The defect is one level
up: the ranking the explanations transcribe is skewed (Q1), and
the dominant fragment's wording does not unpack the product
into its interpretable parts.

---

## Proposed improvements (NOT implemented)

Ordered by value. None of these has been implemented; each
requires Danial's approval. Items marked **[category layer
only]** cannot change any flag, score or percentile — they
affect categories and explanations only. Nothing here involves
an accuracy claim; expected effects are stated in terms of the
measured quantities above.

- **R1 — Re-scale `pv_interaction` in the deviation layer**
  **[category layer only].** Use the trailing std (or a high
  quantile of trailing |pv|) as pv's z denominator instead of
  the MAD scale. *Expected effect (measured in Q1):* pv |z|
  p99 falls 22.0 → 4.65; pv dominance on flagged days falls
  from 74% toward the level of the other features; category
  distribution rebalances toward the economically primary
  driver. *Risk/effort:* low / small — one feature's scale in
  `deviation_zscores`, plus tests. Flags, scores, severities
  unchanged.
- **R2 — Decompose the pv explanation fragment.** Replace
  "signed price-volume interaction of +0.25" with its factors:
  "return +3.1% on volume 8.1× its 21-day average". *Expected
  effect:* the lead fragment becomes interpretable in the 74%
  of cases where pv leads (until/unless R1 lands). *Risk/
  effort:* minimal / small — wording only, values already
  present in the payload.
- **R3 — Rank-based deviation for category assignment**
  **[category layer only].** Replace (or supplement) MAD
  z-scores with each feature's empirical percentile within its
  own trailing window — bounded in [0, 1] and comparable across
  features by construction, immune to the Q1/Q3 scale problem.
  *Expected effect:* category assignment reflects which feature
  is most unusual *for that feature*, not which has the
  smallest calm-period MAD. *Risk/effort:* low / medium —
  replaces the category yardstick; needs a documented tie-in
  to the existing combination rule.
- **R4 — Anomaly-local volume normaliser.** Add an
  anomaly-module feature using a *trailing* (e.g. 252-day
  median) volume normaliser instead of the expanding all-history
  mean used by `roll_volmean_21`, as a new column local to
  Stage 8 (Stage 7's shared feature definition stays untouched).
  *Expected effect:* reduces the TRG-type OOS drift channel
  (KS 0.259 on `roll_volmean_21`) and the sensitivity of flags
  to decade-scale volume level breaks. *Risk/effort:* medium /
  medium — this one *does* change the model feature set, so
  flags change and the Stage 8 evaluation must be regenerated
  and re-approved; it should not be bundled with R1–R3.
- **R5 — Standing drift disclosure.** Surface the out-of-sample
  flag rate per symbol (already computed by
  `out_of_sample_check`) in the evaluation/dashboard as a
  labelled distribution-shift indicator, with the FFC/TRG
  attribution from Q2 as the worked example. *Expected
  effect:* future regime breaks are visible as drift, not
  mistaken for detection performance. *Risk/effort:* minimal /
  small — presentation only.
- **R6 — Severity labelling.** Wherever severities are
  aggregated across stocks (dashboard distribution, summary
  endpoint), label them "relative to each stock's own history"
  and display the day's absolute |return| and volume multiple
  alongside the band. *Expected effect:* removes the false
  like-for-like reading quantified in Q6. *Risk/effort:*
  minimal / small — copy and display only.
- **R7 — Corporate-action context tag.** For flagged days whose
  |return| exceeds the Stage 0 jump threshold, append a context
  note to the explanation ("move of this size in unadjusted
  prices is consistent with a corporate action — see Stage 0").
  *Expected effect:* the artefact-heavy top of the ranking
  (Q4: ranks #1, #2, #10) carries its caveat with it.
  *Risk/effort:* low / small — display only; flags unchanged;
  wording must stay a plausibility note, not a classification.
- **R8 — Optional complementary univariate screen.** If
  catching single-feature extremes (the PPL pattern, Q5) is
  valued, report a separate, clearly-labelled list of days
  whose `abs_ret` robust z exceeds a stated threshold,
  *alongside* — not merged into — the Isolation Forest flags.
  *Expected effect:* price-only extremes stop being invisible;
  the two screens' different logics stay distinguishable.
  *Risk/effort:* low / medium — additive endpoint/panel;
  merging it into the flag set would be a model change and is
  not recommended.
- **Explicitly not recommended:** epsilon floors on the MAD
  scale and dropping the 1.4826 factor — both measured in Q3
  to be no-ops (or slightly counterproductive) for the Q1
  skew. Nor is any change to `contamination`, severity bands
  or model hyperparameters proposed: no evidence in this audit
  bears on them, and there is no ground truth to tune against.

---

## What was NOT changed

This audit created exactly one file — this document. Analysis
scripts were run from `/tmp` and are not in the repository. The
model, its parameters, all code and tests, Stage 7, Tier 1, the
database and the historical data are untouched, and the Stage 8
evaluation artefacts are byte-identical before and after:

| File | MD5 before | MD5 after |
|---|---|---|
| `docs/stage8_evaluation_results.json` | `cbbae7ba4e09300c6f4fa80f55ad2877` | `cbbae7ba4e09300c6f4fa80f55ad2877` |
| `docs/STAGE8_EVALUATION.md` | `7e3005a52318c9485519384e32f967c1` | `7e3005a52318c9485519384e32f967c1` |
| `backend/app/ml/anomaly.py` | `fda2619dce39f35e7c11a0e876e8d17b` | `fda2619dce39f35e7c11a0e876e8d17b` |
| `docs/STAGE8_PLAN.md` | `ce9209edb1ef48d32f00be6117d1e2bc` | `ce9209edb1ef48d32f00be6117d1e2bc` |

## Regression results

- **Backend test suite:** `100 passed, 1 warning` (33.79s) —
  identical to the pre-audit baseline of 100 passed. No test
  was modified.
- **Frontend production build:** succeeded (`npm run build`,
  built in 942ms; only the pre-existing chunk-size advisory).

## Bottom line

The Stage 8 screen's flags and scores are arithmetically sound
and reproducible, and its explanations quote their numbers
correctly. The audit's substantive findings sit in the
interpretation layer: (1) the category/explanation yardstick
lets one product feature win by construction (Q1, Q7);
(2) out-of-sample flag rates measure regime and feature drift —
genuine for FFC, largely a volume-normaliser artefact for TRG
(Q2); (3) severity bands are per-stock ranks and are not
comparable across stocks (Q6); (4) corporate-action artefacts
top the score ranking without dominating the HIGH band (Q4);
and (5) single-feature extremes are systematically under-ranked
by the forest's geometry (Q5). The deviation arithmetic itself
is numerically stable (Q3). Recommendations R1–R8 are presented
for approval; none has been implemented.
