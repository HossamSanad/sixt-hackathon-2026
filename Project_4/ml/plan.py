"""From the trained demand model to planned actions.

  demand model  ->  1,000 futures  ->  value of the n-th car in every cell  ->  mixed-integer plan  ->  polish
  (ml/train.py)     (worlds.py)        (expected-revenue buckets)               (solution/solve.py)    (real rules)

The optimiser and the scorer are the hackathon ones (solution/); what changes is the demand they are fed:
the ML forecast and its fitted spread instead of the weekday mean minus bookings.

python ml/plan.py [--name ml] [--minutes 10] [--polish 15] [--warm path.csv] [--solver highs|cbc]
Writes ml/plans/<name>_model.csv (optimiser output) and ml/plans/<name>.csv (after the polish). Nothing is submitted.
"""

import sys
import time

import numpy as np
import pandas as pd
import pulp

from worlds import P4, load_ml, nb_scenarios, worlds

import solve  # noqa: E402  (solution/ is on the path via worlds)
from common import buckets_expected, check_level0, score  # noqa: E402
from fleetkit import baseline_plan, write_plan  # noqa: E402
from polish import Referee, State, candidates  # noqa: E402
from solve import COLS, build_plan, evaluate, solve_joint, upgrade_values  # noqa: E402

OUT = P4 / "ml" / "plans"


def arg(argv, name, default):
    return argv[argv.index(name) + 1] if name in argv else default


def use_highs(threads: int = 6):
    """HiGHS closes the gap faster than CBC on the joint model and is safe multi-threaded."""
    def _solver(time_limit: int, gap: float, warm_start: bool = False):
        return pulp.HiGHS(msg=False, timeLimit=time_limit, gapRel=gap, warmStart=warm_start, threads=threads)
    solve._solver = _solver


def polish(D, plan0: pd.DataFrame, scenarios, minutes: float, log=print) -> pd.DataFrame:
    """Local search on the real scoring rules (moves from solution/polish.py), judged on `scenarios`."""
    t0 = time.time()
    ref = Referee(D, scenarios)
    st = State(D, plan0)
    flow, cost = st.flow_and_cost(st.tr)
    base = ref.profits(st.add, st.rem, flow, cost)
    assert abs(score(D, plan0, ref.dems[0], ref.bases[0])["profit"] - base[0]) < 1.0
    log(f"   polish start: training mean {base.mean():,.0f} on {len(scenarios)} futures")
    sweep = 0
    while time.time() - t0 < minutes * 60:
        sweep += 1
        best = None
        for label, add, rem, tr in candidates(st):
            flow, cost = st.flow_and_cost(tr)
            p = ref.profits(add, rem, flow, cost)
            if p is None:
                continue
            diff = p - base
            gain, se = diff.mean(), diff.std(ddof=1) / np.sqrt(len(diff))
            if gain > max(2 * se, 250) and (best is None or gain > best[0]):
                best = (gain, se, label, add, rem, tr, p)
        if best is None:
            log(f"   sweep {sweep}: no move passes the test; stop")
            break
        gain, se, label, st.add, st.rem, st.tr, base = best
        log(f"   sweep {sweep}: '{label}' {gain:+,.0f} (se {se:,.0f}) -> {base.mean():,.0f} [{time.time() - t0:.0f}s]")
    return st.to_plan()


def main(argv):
    name = arg(argv, "--name", "ml")
    minutes = float(arg(argv, "--minutes", 10))
    polish_minutes = float(arg(argv, "--polish", 15))
    warm_file = arg(argv, "--warm", None)
    if arg(argv, "--solver", "highs") == "highs":
        use_highs()
    t0 = time.time()
    OUT.mkdir(exist_ok=True)

    print("1. data, Level 0, ML forecast (ml/artifacts/forecast.npz)")
    D = load_ml()
    assert check_level0(D)
    print(f"   demand to come: ML {D.demand.sum():,.0f} car-days (old forecast {D.demand_old.sum():,.0f}), spread alpha {D.alpha:.4f}")

    print("2. value of each extra car, averaged over 1,000 futures drawn from the model")
    buckets = buckets_expected(D, nb_scenarios(D, 1000, seed=1))

    if warm_file:
        print(f"3. start from {warm_file}")
        warm = pd.read_csv(warm_file)
    else:
        print("3. per-category models (start for the joint model)")
        warm = build_plan(D, buckets, time_limit=90)

    print(f"4. joint model with upgrades and trucks, {minutes:g} min")
    plan = solve_joint(D, buckets, time_limit=int(minutes * 60), warm=warm, upgrade_value=upgrade_values(D, warm))
    write_plan(df_plan=plan, path=OUT / f"{name}_model.csv")

    print(f"5. polish on the real rules, {polish_minutes:g} min (300 training futures, seed 555)")
    final = polish(D, plan, nb_scenarios(D, 300, seed=555), polish_minutes)
    write_plan(df_plan=final, path=OUT / f"{name}.csv")

    print("6. check on futures never used above")
    plans = {name: final, f"{name}_model": plan, "start": warm, "hackathon final": pd.read_csv(P4 / "plans" / "final.csv"),
             "baseline": baseline_plan(instance=D.inst), "do-nothing": pd.DataFrame(columns=COLS)}
    for w, sc in worlds(D, 200).items():
        print(f"-- world: {w}")
        df = evaluate(D, plans, sc)
        assert bool(df.set_index("plan").loc[name, "valid"])
    print(f"\nWrote ml/plans/{name}.csv ({len(final)} rows) in {time.time() - t0:.0f}s. Not submitted.")


if __name__ == "__main__":
    main(sys.argv[1:])
