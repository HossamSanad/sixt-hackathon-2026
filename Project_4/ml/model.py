"""Demand model: gradient-boosted Poisson regression on top of the pickup-process forecast, plus a learned
spread (negative-binomial dispersion) so the optimiser gets a distribution per cell, not one number.

mean      LightGBM, Poisson objective, started from log(structural forecast) (init_score), so the trees only
          learn what the pickup-rate formula misses: bookings on file, recent pace, station and horizon effects.
spread    Var = mean + alpha x mean^2, alpha fitted by maximum likelihood on out-of-fold predictions.
"""

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy import optimize, stats

from dataset import CATEGORICAL, FEATURES

PARAMS = dict(objective="poisson", learning_rate=0.03, num_leaves=8, min_data_in_leaf=150, lambda_l2=10.0,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, max_cat_to_onehot=16,
              verbosity=-1, seed=7, num_threads=4, deterministic=True)
ROUNDS = 150


def fit(train: pd.DataFrame, rounds: int = ROUNDS, features=FEATURES, offset: bool = True, params=None):
    cats = [c for c in CATEGORICAL if c in features]
    ds = lgb.Dataset(train[features], label=train.y, categorical_feature=cats,
                     init_score=train.log_struct.to_numpy() if offset else None, free_raw_data=False)
    booster = lgb.train(params or PARAMS, ds, num_boost_round=rounds)
    booster.offset = offset
    booster.features = features
    return booster


def predict(booster, df: pd.DataFrame) -> np.ndarray:
    raw = booster.predict(df[booster.features], raw_score=True)
    return np.exp(raw + df.log_struct.to_numpy()) if booster.offset else np.exp(raw)


# ---------------------------------------------------------------- spread
def nb_loglik(y, mu, alpha):
    """Negative binomial with Var = mu + alpha mu^2 (alpha -> 0 is Poisson)."""
    mu = np.maximum(mu, 1e-9)
    if alpha < 1e-8:
        return stats.poisson.logpmf(y, mu)
    r = 1.0 / alpha
    return stats.nbinom.logpmf(y, r, r / (r + mu))


def fit_alpha(y, mu) -> float:
    res = optimize.minimize_scalar(lambda a: -nb_loglik(y, mu, a).sum(), bounds=(0.0, 0.5), method="bounded")
    return float(res.x)


def nb_quantile(q, mu, alpha):
    mu = np.maximum(mu, 1e-9)
    if alpha < 1e-8:
        return stats.poisson.ppf(q, mu)
    r = 1.0 / alpha
    return stats.nbinom.ppf(q, r, r / (r + mu))


# ---------------------------------------------------------------- metrics
def poisson_deviance(y, mu):
    mu = np.maximum(mu, 1e-9)
    t = np.where(y > 0, y * np.log(np.maximum(y, 1e-9) / mu), 0.0)
    return float(2 * np.mean(t - (y - mu)))


def metrics(y, mu, alpha) -> dict:
    lo, hi = nb_quantile(0.1, mu, alpha), nb_quantile(0.9, mu, alpha)
    return dict(mae=float(np.abs(y - mu).mean()), rmse=float(np.sqrt(((y - mu) ** 2).mean())),
                bias=float((mu - y).mean()), deviance=poisson_deviance(y, mu),
                nll=float(-nb_loglik(y, mu, alpha).mean()), cover80=float(((y >= lo) & (y <= hi)).mean()))
