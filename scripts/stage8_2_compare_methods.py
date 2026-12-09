#!/usr/bin/env python3
"""Stage 8.2 — category-assignment method comparison (analysis only).

Compares three ways of choosing the dominant deviating feature that
names a flagged day's category, over the 720 days the production
Isolation Forest flags on the stored data:

- **baseline** — production behaviour: robust z-scores
  ``(x - median) / (1.4826 * MAD)`` vs the trailing 252
  feature-complete rows ending at t-1 (``deviation_zscores`` in
  ``app.ml.anomaly``).
- **method A (audit R1)** — identical, except ``pv_interaction``'s
  z uses the trailing **std** of the reference window as its scale
  instead of the MAD scale. Category layer only.
- **method B (audit R3)** — rank-based deviation: for each feature,
  the day's absolute deviation from the reference median is ranked
  against the reference rows' own absolute deviations, giving a
  percentile ``d`` in [0, 1]; ``d`` is mapped to a z-equivalent via
  ``Phi^-1(0.5 + d/2)`` so the production combination rule (floor
  and ratio, defined on a z scale) applies unchanged.

All three feed the *same* ``assign_category`` rule; only the
deviation yardstick differs. Flags, scores, percentiles and
severities come from the unmodified production ``score_history``
and are never recomputed differently here.

The independent reference for the agreement measure is deliberately
method-neutral and computed separately from all three variants: for
each flagged day and feature, the percentile of the day's
``|value|`` within the symbol's **full** scored history (all
scorable rows); the reference dominant feature is the argmax of
that percentile. Its limits are stated in
docs/STAGE8_2_REFINEMENT_REPORT.md (it uses the full history,
including days after the flagged day, and treats every feature
symmetrically through |value|; it is a cross-check, not ground
truth).

Usage (from the project root, venv active):

    python scripts/stage8_2_compare_methods.py

Writes /tmp/stage8_2_comparison.json and prints the tables that
appear in docs/STAGE8_2_REFINEMENT_REPORT.md. No market data is
fetched; nothing in the repository or database is modified.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

import numpy as np  # noqa: E402
from scipy.stats import norm  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.models import Stock  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.ml import anomaly  # noqa: E402
from app.ml.volatility import load_price_frame  # noqa: E402

OUT_PATH = Path("/tmp/stage8_2_comparison.json")
COLS = anomaly.ANOMALY_FEATURE_COLUMNS
GROUPS = anomaly._FEATURE_GROUPS
PV = "pv_interaction"

JUMP_DAYS = [
    ("POL", "2018-09-17"), ("PPL", "2018-10-12"), ("PPL", "2019-10-16"),
    ("SYS", "2022-03-31"), ("HUBC", "2022-10-11"), ("LUCK", "2025-04-28"),
    ("SYS", "2025-06-02"), ("UBL", "2025-06-23"),
]


def deviations_for_row(X, i):
    """(z_baseline, z_methodA, z_methodB) dicts for usable row i."""
    ref = X[max(0, i - anomaly.REFERENCE_WINDOW):i]
    med = np.median(ref, axis=0)
    mad = np.median(np.abs(ref - med), axis=0)
    scale = 1.4826 * mad
    std = ref.std(axis=0, ddof=1)
    scale = np.where(scale > 0, scale, std)
    x = X[i]

    z_base = np.zeros(len(COLS))
    np.divide(x - med, scale, out=z_base, where=scale > 0)

    z_a = z_base.copy()
    j = COLS.index(PV)
    if std[j] > 0:
        z_a[j] = (x[j] - med[j]) / std[j]
    # std == 0: keep the production fallback value (scale logic above)

    # Method B: rank the day's |deviation| among the reference rows'
    # own |deviations|, then map the percentile to a z-equivalent.
    ref_dev = np.abs(ref - med)
    day_dev = np.abs(x - med)
    d = (ref_dev <= day_dev).mean(axis=0)
    d = np.minimum(d, 1.0 - 0.5 / len(ref))
    z_b = norm.ppf(0.5 + d / 2.0)

    return (
        {c: float(v) for c, v in zip(COLS, z_base)},
        {c: float(v) for c, v in zip(COLS, z_a)},
        {c: float(v) for c, v in zip(COLS, z_b)},
    )


def dominant(zmap):
    return max(zmap.items(), key=lambda kv: abs(kv[1]))[0]


def main():
    methods = ["baseline", "method_a", "method_b"]
    cat_counts = {m: Counter() for m in methods}
    dom_counts = {m: Counter() for m in methods}
    agree_feature = {m: 0 for m in methods}
    agree_group = {m: 0 for m in methods}
    pv_share_by_symbol = {m: defaultdict(lambda: [0, 0]) for m in methods}
    jump_rows = {}
    n_flagged = 0

    with SessionLocal() as session:
        symbols = sorted(
            session.execute(select(Stock.symbol)).scalars().all())
        for symbol in symbols:
            frame = load_price_frame(session, symbol)
            scored = anomaly.score_history(symbol, frame)
            usable, _, _ = anomaly._prepare(frame)
            X = usable[COLS].to_numpy(dtype=float)
            # independent reference: full-history percentile of |value|
            S = scored[COLS].to_numpy(dtype=float)
            abs_S = np.abs(S)
            flagged_pos = np.flatnonzero(scored["is_anomaly"].to_numpy())
            for pos in flagged_pos:
                n_flagged += 1
                i = pos + anomaly.MIN_REFERENCE_ROWS
                zb, za, zrk = deviations_for_row(X, i)
                ref_pct = (abs_S <= abs_S[pos]).mean(axis=0)
                ref_dom = COLS[int(np.argmax(ref_pct))]
                for m, zmap in (("baseline", zb), ("method_a", za),
                                ("method_b", zrk)):
                    cat = anomaly.assign_category(zmap)
                    cat_counts[m][cat] += 1
                    dom = dominant(zmap)
                    dom_counts[m][dom] += 1
                    if dom == ref_dom:
                        agree_feature[m] += 1
                    if GROUPS[dom] == GROUPS[ref_dom]:
                        agree_group[m] += 1
                    cell = pv_share_by_symbol[m][symbol]
                    cell[1] += 1
                    if cat == "price_volume":
                        cell[0] += 1
                key = (symbol, str(scored["date"].iloc[pos]))
                if key in JUMP_DAYS:
                    jump_rows[key] = {
                        "baseline": anomaly.assign_category(zb),
                        "method_a": anomaly.assign_category(za),
                        "method_b": anomaly.assign_category(zrk),
                    }
            print(symbol, "flagged", len(flagged_pos))

    out = {
        "n_flagged": n_flagged,
        "category_distribution": {m: dict(cat_counts[m]) for m in methods},
        "dominant_feature_distribution": {
            m: dict(dom_counts[m]) for m in methods},
        "agreement_feature_pct": {
            m: 100.0 * agree_feature[m] / n_flagged for m in methods},
        "agreement_group_pct": {
            m: 100.0 * agree_group[m] / n_flagged for m in methods},
        "pv_share_by_symbol": {
            m: {s: {"pv": v[0], "total": v[1],
                    "share": v[0] / v[1]}
                for s, v in sorted(pv_share_by_symbol[m].items())}
            for m in methods},
        "jump_days": {f"{s} {d}": v for (s, d), v in jump_rows.items()},
    }
    OUT_PATH.write_text(json.dumps(out, indent=1))

    for m in methods:
        dist = cat_counts[m]
        print("\n==", m)
        print(" categories:", dict(dist.most_common()))
        print(" price_volume share: %.1f%%" % (
            100.0 * dist["price_volume"] / n_flagged))
        print(" dominant features:", dict(dom_counts[m].most_common()))
        print(" agreement feature %.1f%%  group %.1f%%" % (
            out["agreement_feature_pct"][m], out["agreement_group_pct"][m]))
        shares = [v["share"] for v in out["pv_share_by_symbol"][m].values()]
        print(" per-symbol pv share: min %.2f max %.2f" % (
            min(shares), max(shares)))
    print("\njump days:", json.dumps(out["jump_days"], indent=1))
    print("n_flagged", n_flagged)


if __name__ == "__main__":
    main()
