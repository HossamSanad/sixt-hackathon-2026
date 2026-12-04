"""Training table for the demand model.

The plan needs, for every station, category and horizon day, the *demand to come*: cars on rent from rentals
that are not booked yet on day 1. The history lets us replay that situation: pick any past day T0 as a pretend
"day 1", hide every rental booked on or after T0, and the hidden rentals are the label.

One row = (cutoff T0, station, category, horizon day h = 0..13).
  label     y  = cars on rent on day T0+h from rentals booked on or after T0
  features     = only what was known before T0 (pickup rates so far, bookings on file, recent booking pace)

Day numbers follow solution/common.py: day 1 = first plan day, history = day -55 .. 0.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

P4 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(P4 / "solution"))
from common import CATS, T, load  # noqa: E402

H0 = -55  # first history day
MAX_LEN = 10
FIRST_CUTOFF = -45  # earlier cutoffs miss open rentals picked up before the history window
FEATURES = ["station", "cat", "airport", "h", "wd", "wd0", "log_struct", "log_rate", "n_hist",
            "c", "c_ratio", "book_fut_ratio", "pace7", "pick7", "pick14", "to_come_share"]
CATEGORICAL = ["station", "wd"]


class Rentals:
    """Reservations as flat numpy arrays (pickup, return, booking day; station, category, type index)."""

    def __init__(self, D):
        r = D.res
        self.D = D
        self.S, self.K = len(D.stations), len(CATS)
        self.pd = r.pd.to_numpy()
        self.rd = r.rd.to_numpy()
        self.bd = ((r.booking_date - D.first).dt.days + 1).to_numpy()
        self.s = r.pickup_station_id.map(D.sidx).to_numpy()
        self.k = r.category.map(D.kidx).to_numpy()
        self.airport = np.array([t == "airport" for t in D.stype])
        self.len = self.rd - self.pd + 1
        self.lead = self.pd - self.bd

    def count(self, mask, day_index, n_days):
        out = np.zeros((self.S, self.K, n_days))
        np.add.at(out, (self.s[mask], self.k[mask], day_index[mask]), 1)
        return out


def structural(R: Rentals, T0: int, pool: str = "type") -> dict:
    """Pickup-process forecast from rentals picked up before T0.

    rate[s, k, weekday]  pickups per day: level of the cell x weekday shape shared by the station type
    F_lead[type, j]      P(booked at most j days before pickup)
    S_len[n]             P(rental lasts at least n days)
    mean[s, k, h]        expected demand to come = sum over pickup days j <= h of
                         rate x P(not booked before T0) x P(still on rent on day h)
    """
    S, K = R.S, R.K
    past = R.pd < T0
    n_days = T0 - H0
    picks = R.count(past, R.pd - H0, n_days)  # [s, k, day]
    wd_of = (np.arange(n_days) + H0 - 1) % 7  # weekday 0 = Monday (day 1 is a Monday)
    n_wd = np.array([(wd_of == w).sum() for w in range(7)])
    by_wd = np.stack([picks[:, :, wd_of == w].sum(axis=2) for w in range(7)], axis=2)  # [s, k, wd]
    raw = by_wd / np.maximum(n_wd, 1)
    level = picks.mean(axis=2)  # [s, k] pickups per day
    rate = np.zeros((S, K, 7))
    for a in (True, False):
        idx = np.where(R.airport == a)[0]
        prof = by_wd[idx].sum(axis=(0, 1)) / np.maximum(n_wd, 1)
        prof = prof / prof.mean()
        rate[idx] = level[idx][:, :, None] * prof[None, None, :]
    if pool == "raw":
        rate = raw

    F_lead = np.zeros((2, T))
    for a in (True, False):
        lead = R.lead[past & (R.airport[R.s] == a)]
        F_lead[int(a)] = [(lead <= j).mean() for j in range(T)]
    ln = R.len[past]
    S_len = np.array([(ln >= n).mean() for n in range(1, MAX_LEN + 1)])

    mean = np.zeros((S, K, T))
    total = np.zeros((S, K, T))  # expected cars on rent in total (booked or not), for the committed ratio
    wd_h = (T0 + np.arange(-MAX_LEN, T) - 1) % 7
    for h in range(T):
        for j in range(h - MAX_LEN + 1, h + 1):  # pickup day offset
            alive = S_len[h - j]
            lam = rate[:, :, wd_h[j + MAX_LEN]]
            total[:, :, h] += lam * alive
            if j >= 0:
                mean[:, :, h] += lam * alive * F_lead[R.airport.astype(int), j][:, None]
    return dict(rate=rate, level=level, F_lead=F_lead, S_len=S_len, mean=mean, total=total, n_hist=n_days)


def cutoff_rows(R: Rentals, T0: int, with_label: bool = True) -> pd.DataFrame:
    """All 560 rows of one cutoff."""
    S, K = R.S, R.K
    st = structural(R, T0)
    known = R.bd < T0
    day_idx = np.arange(T)
    c = np.zeros((S, K, T))
    y = np.zeros((S, K, T))
    for h in range(T):
        cover = (R.pd <= T0 + h) & (R.rd >= T0 + h)
        np.add.at(c[:, :, h], (R.s[cover & known], R.k[cover & known]), 1)
        if with_label:
            np.add.at(y[:, :, h], (R.s[cover & ~known], R.k[cover & ~known]), 1)

    def per_cell(mask):
        out = np.zeros((S, K))
        np.add.at(out, (R.s[mask], R.k[mask]), 1)
        return out

    week_rate = st["level"] * 7  # expected pickups per week
    booked_future = per_cell(known & (R.pd >= T0))  # pickups already on the books for the horizon
    exp_booked_future = np.zeros((S, K))
    for j in range(T):
        exp_booked_future += st["rate"][:, :, (T0 + j - 1) % 7] * (1 - st["F_lead"][R.airport.astype(int), j][:, None])
    pace7 = per_cell((R.bd >= T0 - 7) & (R.bd < T0))  # bookings made in the last week, any pickup day
    pick7 = per_cell((R.pd >= T0 - 7) & (R.pd < T0))
    pick14 = per_cell((R.pd >= T0 - 14) & (R.pd < T0))

    s_i, k_i, h_i = np.meshgrid(np.arange(S), np.arange(K), day_idx, indexing="ij")
    eps = 1e-6
    exp_c = np.maximum(st["total"] - st["mean"], 0)
    df = pd.DataFrame(dict(
        T0=T0, station=s_i.ravel(), cat=k_i.ravel(), h=h_i.ravel(),
        airport=R.airport[s_i.ravel()].astype(int),
        wd=(T0 + h_i.ravel() - 1) % 7, wd0=(T0 - 1) % 7,
        struct=st["mean"].ravel(), log_struct=np.log(st["mean"].ravel() + eps),
        log_rate=np.log(st["level"][s_i.ravel(), k_i.ravel()] + eps), n_hist=st["n_hist"],
        c=c.ravel(), c_ratio=((c + 1) / (exp_c + 1)).ravel(),
        book_fut_ratio=((booked_future + 2) / (exp_booked_future + 2))[s_i.ravel(), k_i.ravel()],
        pace7=((pace7 + 2) / (week_rate + 2))[s_i.ravel(), k_i.ravel()],
        pick7=((pick7 + 2) / (week_rate + 2))[s_i.ravel(), k_i.ravel()],
        pick14=((pick14 + 4) / (2 * week_rate + 4))[s_i.ravel(), k_i.ravel()],
        to_come_share=(st["mean"] / np.maximum(st["total"], eps)).ravel(),
        total=st["total"].ravel(),
    ))
    if with_label:
        df["y"] = y.ravel()
    return df


def build(R: Rentals, cutoffs) -> pd.DataFrame:
    return pd.concat([cutoff_rows(R, T0) for T0 in cutoffs], ignore_index=True)


def to_array(df: pd.DataFrame, col: str) -> np.ndarray:
    """Column of one cutoff's 560 rows -> [station, category, day]."""
    S, K = df.station.max() + 1, df.cat.max() + 1
    out = np.zeros((S, K, T))
    out[df.station.to_numpy(), df.cat.to_numpy(), df.h.to_numpy()] = df[col].to_numpy()
    return out


if __name__ == "__main__":
    D = load()
    R = Rentals(D)
    df = build(R, range(FIRST_CUTOFF, -12))
    print(df.shape, "rows; label mean", round(df.y.mean(), 2), "structural mean", round(df.struct.mean(), 2))
    print(df.groupby("h")[["y", "struct", "c"]].mean().round(2).T.to_string())
