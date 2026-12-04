"""Rolling-origin backtest of the demand forecasts on held-out fortnights.

For each test cutoff T0 the models see only rentals known before T0, and training rows come only from cutoffs
whose 14-day label window ends before T0 (no overlap with the test fortnight). Methods:

  old_pooled   the hackathon forecast: weekday mean of cars on rent minus bookings on file (solution/common.py)
  structural   pickup rate x P(not booked yet) x P(still on rent)
  gbm          LightGBM Poisson on top of structural (the model used for planning)
  gbm_pure     LightGBM Poisson without the structural start, raw features only

Run:  python ml/backtest.py            (writes ml/artifacts/backtest.csv and backtest_rows.parquet-like csv)
"""

import sys

import numpy as np
import pandas as pd

from dataset import FEATURES, FIRST_CUTOFF, H0, P4, Rentals, build, cutoff_rows
from model import fit, fit_alpha, metrics, predict

sys.path.insert(0, str(P4 / "solution"))
from common import CATS, T, expected_load, load  # noqa: E402

ART = P4 / "ml" / "artifacts"
TEST_CUTOFFS = [-13, -20]  # Mondays, like the real day 1
EXTRA_CUTOFFS = [-14, -15, -16, -17, -18, -19]  # other weekdays, for a larger test sample
PURE = [f for f in FEATURES if f not in ("log_struct", "to_come_share", "c_ratio", "book_fut_ratio")]


def old_pooled(D, R: Rentals, T0: int, c: np.ndarray) -> np.ndarray:
    """The hackathon forecast replayed at T0: whole weeks of cars on rent before T0 (skipping the first 10
    history days, where rentals picked up before the window are missing), minus bookings on file."""
    S, K = R.S, R.K
    n_weeks = (T0 - (H0 + 10)) // 7
    days = np.arange(T0 - 7 * n_weeks, T0)
    pw = D.load_hist[:, :, days - H0].reshape(S, K, n_weeks, 7)
    first_wd = (days[0] - 1) % 7
    L_wd = np.roll(expected_load(D, pw, "pooled"), first_wd, axis=2)  # index by true weekday
    L = L_wd[:, :, (T0 + np.arange(T) - 1) % 7]
    return np.maximum(0.0, L - c)


def run(verbose=True):
    D = load()
    R = Rentals(D)
    rows, per_fold = [], []
    for T0 in TEST_CUTOFFS + EXTRA_CUTOFFS:
        train = build(R, range(FIRST_CUTOFF, T0 - T + 1))  # label windows end before T0
        test = cutoff_rows(R, T0)
        c = test.c.to_numpy().reshape(R.S, R.K, T)
        test["old_pooled"] = old_pooled(D, R, T0, c).ravel()
        test["structural"] = test.struct
        test["gbm"] = predict(fit(train), test)
        test["gbm_pure"] = predict(fit(train, features=PURE, offset=False, rounds=300), test)
        # spread: fitted on the training block only (in-sample for the trees, so slightly optimistic)
        alphas = dict(old_pooled=None, structural=fit_alpha(train.y, train.struct),
                      gbm=fit_alpha(train.y, predict(fit(train), train)))
        alphas["gbm_pure"] = alphas["gbm"]
        for m in ["old_pooled", "structural", "gbm", "gbm_pure"]:
            a = alphas[m] if alphas[m] is not None else alphas["structural"]
            per_fold.append(dict(T0=T0, method=m, n_train=len(train), alpha=a, **metrics(test.y, test[m], a)))
        rows.append(test)
    folds = pd.DataFrame(per_fold)
    allrows = pd.concat(rows, ignore_index=True)
    ART.mkdir(exist_ok=True)
    folds.to_csv(ART / "backtest_folds.csv", index=False)
    allrows.to_csv(ART / "backtest_rows.csv", index=False)
    if verbose:
        pd.set_option("display.width", 200)
        print("Monday folds (T0 = -13, -20), mean over folds")
        print(folds[folds.T0.isin(TEST_CUTOFFS)].groupby("method").mean(numeric_only=True)
              .drop(columns=["T0", "n_train"]).round(4).to_string())
        print("\nAll 8 test cutoffs")
        print(folds.groupby("method").mean(numeric_only=True).drop(columns=["T0", "n_train"]).round(4).to_string())
        mon = allrows[allrows.T0.isin(TEST_CUTOFFS)]
        d = np.abs(mon.y - mon.old_pooled) - np.abs(mon.y - mon.gbm)
        print(f"\nPaired MAE gain gbm vs old_pooled on Monday folds: {d.mean():.3f} +- {d.std(ddof=1) / np.sqrt(len(d)):.3f} (SE)")
        d = np.abs(mon.y - mon.structural) - np.abs(mon.y - mon.gbm)
        print(f"Paired MAE gain gbm vs structural on Monday folds: {d.mean():.3f} +- {d.std(ddof=1) / np.sqrt(len(d)):.3f} (SE)")
        print("\nMAE by horizon week / station type (Monday folds)")
        mon = mon.assign(week=np.where(mon.h < 7, "days 1-7", "days 8-14"), type=np.where(mon.airport == 1, "airport", "downtown"))
        g = mon.groupby(["type", "week"]).apply(lambda x: pd.Series({m: np.abs(x.y - x[m]).mean() for m in ["old_pooled", "structural", "gbm"]} | {"mean_y": x.y.mean()}), include_groups=False)
        print(g.round(3).to_string())
    return folds, allrows


if __name__ == "__main__":
    run()
