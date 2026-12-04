"""Does the better forecast earn more? A decision-level backtest on the held-out fortnights.

For every held-out cell-day (station, category, day of a past fortnight) each forecast chooses how many cars
to keep free for new demand: the capacity that maximises expected revenue (price factors as given) minus
holding cost under ITS OWN predicted distribution. The choice is then paid out with the demand that really
happened. No network, no transfers: it isolates what the forecast is worth to the decision.

Run after backtest.py:  python ml/decision_backtest.py
"""

import sys

import numpy as np
import pandas as pd

from dataset import P4
from model import fit_alpha

sys.path.insert(0, str(P4 / "solution"))
from common import CATS, SHARES, load  # noqa: E402

ART = P4 / "ml" / "artifacts"
N = 400


def revenue(g, served, dem):
    q = np.divide(served, dem, out=np.zeros_like(served, dtype=float), where=dem > 0)
    return np.interp(q, SHARES, g) * dem


def run(verbose=True):
    D = load()
    rows = pd.read_csv(ART / "backtest_rows.csv")
    rows = rows[rows.T0.isin([-13, -20])].reset_index(drop=True)
    rng = np.random.default_rng(0)
    alpha = fit_alpha(rows.y, rows.gbm)
    out = {m: 0.0 for m in ["old_pooled", "structural", "gbm", "oracle"]}
    cap = {m: 0.0 for m in out}
    for r in rows.itertuples():
        s, k = int(r.station), int(r.cat)
        g, base = D.g[D.stype[s], CATS[k]], D.base[s, k]
        cost = D.hold[k] / D.mu[s]  # a free car-day of capacity needs 1/mu cars in the fleet
        u = rng.random(N)

        def best_capacity(samples):
            xs = np.arange(0, samples.max() + 1)
            val = [base * revenue(g, np.minimum(x, samples), samples).mean() - cost * x for x in xs]
            return xs[int(np.argmax(val))]

        def realised(x):
            y = np.array([r.y], dtype=float)
            return float(base * revenue(g, np.minimum(x, y), y)[0] - cost * x)

        draws = {
            # the hackathon noise model: +-10 % level, then Poisson
            "old_pooled": rng.poisson(r.old_pooled * rng.lognormal(-0.005, 0.1, N)).astype(float),
            "structural": rng.poisson(r.structural * rng.gamma(1 / alpha, alpha, N)).astype(float),
            "gbm": rng.poisson(r.gbm * rng.gamma(1 / alpha, alpha, N)).astype(float),
            "oracle": np.full(N, r.y, dtype=float),
        }
        for m, d in draws.items():
            x = best_capacity(d)
            out[m] += realised(x)
            cap[m] += x
    res = pd.DataFrame({"profit_per_fortnight": pd.Series(out) / 2, "capacity_car_days": pd.Series(cap) / 2})
    res["gap_to_oracle"] = res.profit_per_fortnight.loc["oracle"] - res.profit_per_fortnight
    res.to_csv(ART / "decision_backtest.csv")
    if verbose:
        print(res.round(0).to_string())
    return res


if __name__ == "__main__":
    run()
