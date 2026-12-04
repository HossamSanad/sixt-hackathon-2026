"""Random futures drawn from the demand model, and plan scoring across several 'worlds'.

A world is a way of generating the unknown demand. The hidden scenarios of the challenge are one such world;
we do not know which, so plans are compared in several:
  ml          negative-binomial counts around the ML forecast with the fitted spread (what the backtest supports)
  structural  the same around the pickup-process forecast without the trees
  old         the hackathon world: weekday-mean forecast with its original noise model (solution/common.py)
"""

import sys
from pathlib import Path

import numpy as np

P4 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(P4 / "solution"))
from common import load, make_scenarios  # noqa: E402

ART = P4 / "ml" / "artifacts"


def load_ml():
    """Challenge data with the ML forecast installed as the demand the optimiser plans for."""
    D = load("pooled")
    fc = np.load(ART / "forecast.npz")
    D.fc = fc
    D.demand_old = D.demand_pooled
    D.demand = fc["mean"]
    D.alpha = float(fc["alpha"])
    return D


def nb_scenarios(D, n: int, seed: int, mean=None, alpha=None, base_sigma: float = 0.025):
    """Counts with Var = mean + alpha mean^2 per station, category and day (gamma-mixed Poisson), independent
    across cells (the backtest finds no shared station shock), and the same small base-revenue wobble as the
    hackathon scenarios."""
    rng = np.random.default_rng(seed)
    mean = D.demand if mean is None else mean
    alpha = D.alpha if alpha is None else alpha
    out = []
    for _ in range(n):
        rate = mean * rng.gamma(1.0 / alpha, alpha, mean.shape) if alpha > 1e-8 else mean
        base = D.base * rng.lognormal(-base_sigma**2 / 2, base_sigma, D.base.shape)
        out.append((rng.poisson(rate).astype(float), base))
    return out


def worlds(D, n: int = 200, seed: int = 123) -> dict:
    return {
        "ml": nb_scenarios(D, n, seed),
        "structural": nb_scenarios(D, n, seed + 1, mean=D.fc["structural"]),
        "old": make_scenarios(D, n, seed, demand=D.demand_old),
    }
