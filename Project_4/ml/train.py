"""Fit the final demand model on every replayed cutoff and forecast the real 14 days.

Run after backtest.py (the spread is fitted on its out-of-fold predictions):
  python ml/train.py     -> ml/artifacts/forecast.npz  (mean[s,k,d], alpha, alpha_shared, structural, old)
                            ml/artifacts/demand_model.txt (LightGBM booster)
"""

import numpy as np
import pandas as pd

from dataset import FEATURES, FIRST_CUTOFF, P4, Rentals, build, cutoff_rows, to_array
from model import fit, fit_alpha, predict

import sys
sys.path.insert(0, str(P4 / "solution"))
from common import CATS, T, load  # noqa: E402

ART = P4 / "ml" / "artifacts"


def shared_alpha(rows: pd.DataFrame, col: str) -> float:
    """Part of the spread that all categories of a station share on a day: Cov(y_k, y_k') = a mu_k mu_k'.
    Estimated from products of residuals of different categories in the same station, cutoff and day."""
    num = den = 0.0
    for _, g in rows.groupby(["T0", "station", "h"]):
        r, m = (g.y - g[col]).to_numpy(), g[col].to_numpy()
        num += (r.sum() ** 2 - (r**2).sum()) / 2
        den += (m.sum() ** 2 - (m**2).sum()) / 2
    return max(0.0, num / den)


def main():
    D = load()
    R = Rentals(D)
    train = build(R, range(FIRST_CUTOFF, -12))  # every cutoff whose 14 days lie inside the history
    booster = fit(train)
    booster.save_model(str(ART / "demand_model.txt"))
    hz = cutoff_rows(R, 1, with_label=False)
    hz["gbm"] = predict(booster, hz)

    oof = pd.read_csv(ART / "backtest_rows.csv")
    alpha = fit_alpha(oof.y, oof.gbm)
    a_shared = min(shared_alpha(oof, "gbm"), alpha)
    mean, struct = to_array(hz, "gbm"), to_array(hz, "struct")
    assert np.allclose(to_array(hz, "c"), D.c), "bookings on file differ from Level 0"
    np.savez(ART / "forecast.npz", mean=mean, structural=struct, old=D.demand_pooled, old_blend=D.demand_blend,
             alpha=alpha, alpha_shared=a_shared)

    imp = pd.Series(booster.feature_importance("gain"), index=FEATURES)
    print(f"trained on {len(train):,} rows from {train.T0.nunique()} cutoffs; {booster.num_trees()} trees")
    print("feature gain share:", (imp / imp.sum()).round(3).sort_values(ascending=False).head(6).to_dict())
    print(f"spread: alpha = {alpha:.4f} (shared by a station's categories: {a_shared:.4f})")
    print("\nDemand to come over the 14 days, car-days:")
    tab = pd.DataFrame({"old (weekday mean - bookings)": D.demand_pooled.sum(axis=(1, 2)),
                        "structural": struct.sum(axis=(1, 2)), "ML model": mean.sum(axis=(1, 2))},
                       index=[f"{s} {n}" for s, n in zip(D.stations, D.inst.stations.station_name)])
    tab.loc["TOTAL"] = tab.sum()
    print(tab.round(0).to_string())
    by_cat = pd.DataFrame({"old": D.demand_pooled.sum(axis=(0, 2)), "structural": struct.sum(axis=(0, 2)),
                           "ML model": mean.sum(axis=(0, 2))}, index=CATS)
    print(by_cat.round(0).to_string())
    print("mean |ML - old| per cell-day:", round(float(np.abs(mean - D.demand_pooled).mean()), 2))


if __name__ == "__main__":
    main()
