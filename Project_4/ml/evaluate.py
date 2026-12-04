"""Score the plans on fresh futures in every world, with paired differences against the hackathon plan.

python ml/evaluate.py [plan.csv ...]     (default: every csv in ml/plans/)  -> ml/artifacts/evaluation.csv
The same futures score every plan (common random numbers), so the difference between two plans is much more
precise than either mean. Seeds here are used nowhere else (bucket futures: 1, polish: 555 and 777).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from worlds import ART, P4, load_ml, nb_scenarios
from common import make_scenarios, plan_arrays, score
from fleetkit import baseline_plan
from solve import COLS

N, SEED = 300, 9001


def main(argv):
    D = load_ml()
    paths = [Path(a) for a in argv] or sorted((P4 / "ml" / "plans").glob("*.csv"))
    plans = {"do-nothing": pd.DataFrame(columns=COLS), "baseline": baseline_plan(instance=D.inst),
             "hackathon": pd.read_csv(P4 / "plans" / "final.csv")}
    plans |= {p.stem: pd.read_csv(p) for p in paths}
    worlds = {
        "ML model": nb_scenarios(D, N, SEED),
        "ML model, demand -10 %": nb_scenarios(D, N, SEED + 1, mean=D.demand * 0.9),
        "ML model, demand +10 %": nb_scenarios(D, N, SEED + 2, mean=D.demand * 1.1),
        "ML model, 3x spread": nb_scenarios(D, N, SEED + 3, alpha=3 * D.alpha),
        "pickup process only": nb_scenarios(D, N, SEED + 4, mean=D.fc["structural"]),
        "hackathon forecast + noise": make_scenarios(D, N, SEED + 5, demand=D.demand_old),
    }
    rows = []
    for w, sc in worlds.items():
        prof = {}
        for name, plan in plans.items():
            arrays = plan_arrays(D, plan)
            res = [score(D, plan, dem, base, arrays) for dem, base in sc]
            assert res[0]["valid"], name
            prof[name] = np.array([r["profit"] for r in res])
        for name, p in prof.items():
            d = p - prof["hackathon"]
            rows.append(dict(world=w, plan=name, mean=p.mean(), se=p.std(ddof=1) / np.sqrt(N),
                             vs_hackathon=d.mean(), vs_se=d.std(ddof=1) / np.sqrt(N), wins=float((d > 0).mean())))
    df = pd.DataFrame(rows)
    df.to_csv(ART / "evaluation.csv", index=False)
    with pd.option_context("display.float_format", "{:,.0f}".format, "display.width", 200):
        for w, g in df.groupby("world", sort=False):
            print(f"-- {w}")
            print(g.drop(columns="world").sort_values("mean", ascending=False).to_string(index=False))
    for name, plan in plans.items():
        r = score(D, plan, D.demand, D.base)
        print(f"{name:18} added {r['added']:4d} removed {r['removed']:4d} transferred {r['transferred']:4d} transfer cost {r['transfer']:,.0f}")


if __name__ == "__main__":
    main(sys.argv[1:])
