"""Charts for ml/REPORT.md: what the data looks like, how the forecasts compare, what the plan does.

python ml/figures.py     -> ml/figures/*.png   (run after backtest.py, train.py, decision_backtest.py;
                                                the plan charts are skipped until ml/plans/ml.csv exists)
"""

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from dataset import H0, P4, Rentals
from model import fit_alpha, nb_quantile

sys.path.insert(0, str(P4 / "solution"))
from common import CATS, SHARES, T, load, plan_arrays  # noqa: E402

FIG = P4 / "ml" / "figures"
ART = P4 / "ml" / "artifacts"
BLUE, ORANGE, AQUA, YELLOW, GREY, INK, MUTED = "#257de0", "#f47230", "#00b894", "#f2a600", "#b8b8b8", "#191919", "#666666"
CAT_COL = dict(zip(CATS, [BLUE, ORANGE, AQUA, YELLOW]))
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

plt.rcParams.update({
    "font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#cccccc",
    "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.grid": True, "grid.color": "#eeeeee",
    "axes.axisbelow": True, "legend.frameon": False, "figure.dpi": 150, "savefig.bbox": "tight",
    "text.color": INK, "axes.titlecolor": INK,
})


def save(fig, name):
    FIG.mkdir(exist_ok=True)
    fig.savefig(FIG / f"{name}.png")
    plt.close(fig)
    print("wrote", f"ml/figures/{name}.png")


def fig_history(D, R):
    """Cars on rent per day, by station type, with bookings on file continuing into the horizon."""
    air = np.array(R.airport)
    days = np.arange(H0, T + 1)
    load_all = np.zeros((2, len(days)))
    for i, d in enumerate(days):
        cover = (R.pd <= d) & (R.rd >= d)
        for a in (0, 1):
            load_all[a, i] = (cover & (air[R.s] == bool(a))).sum()
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for a, name, col in ((0, "Downtown (8 stations)", BLUE), (1, "Airports (2 stations)", ORANGE)):
        ax.plot(days[days <= 0], load_all[a, days <= 0], color=col, lw=2, label=name)
        ax.plot(days[days >= 0], load_all[a, days >= 0], color=col, lw=2, ls=(0, (2, 2)))
    ax.axvspan(H0, H0 + 10, color="#f3f3f3", zorder=0)
    ax.axvline(0.5, color=MUTED, lw=1)
    ymax = load_all.max()
    ax.set_ylim(0, ymax * 1.3)
    ax.text(H0 + 0.5, ymax * 1.27, "warm-up: rentals picked up\nbefore the window are missing", fontsize=8, color=MUTED, va="top")
    ax.text(1.2, ymax * 1.27, "plan horizon: only bookings\non file (dashed)", fontsize=8, color=MUTED, va="top")
    ax.set(xlabel="day (1 = first plan day, a Monday)", ylabel="cars on rent", title="Cars on rent per day: a stable weekly rhythm, no trend")
    ax.legend(loc="upper center", ncol=2, bbox_to_anchor=(0.5, -0.2))
    save(fig, "01_history")


def fig_weekday(D, R):
    past = R.pd <= 0
    wd = (R.pd - 1) % 7
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.1), sharey=True)
    for ax, a, name, col in ((axes[0], True, "Airports", ORANGE), (axes[1], False, "Downtown", BLUE)):
        sel = past & (np.array(R.airport)[R.s] == a)
        share = np.array([(sel & (wd == w)).sum() for w in range(7)]) / sel.sum()
        ax.bar(WD, share * 100, color=col, width=0.62)
        for i, v in enumerate(share):
            if v == share.max():
                ax.text(i, v * 100 + 0.6, f"{v * 100:.0f} %", ha="center", fontsize=9)
        ax.set_title(f"{name}: share of pickups by weekday")
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("% of the week's pickups")
    save(fig, "02_weekday")


def fig_length_lead(D, R):
    full = (R.pd <= -10)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.1))
    ln = np.bincount(R.len[full], minlength=11)[1:11] / full.sum()
    axes[0].bar(np.arange(1, 11), ln * 100, color=BLUE, width=0.62)
    axes[0].set(title=f"Rental length (mean {R.len[full].mean():.1f} days)", xlabel="days on rent", ylabel="% of rentals", xticks=range(1, 11))
    for a, name, col in ((False, "Downtown", BLUE), (True, "Airports", ORANGE)):
        sel = full & (np.array(R.airport)[R.s] == a)
        cdf = np.array([(R.lead[sel] <= j).mean() for j in range(0, 22)])
        axes[1].plot(range(0, 22), cdf * 100, color=col, lw=2, marker="o", ms=3.5, label=f"{name} (mean {R.lead[sel].mean():.1f} d)")
    axes[1].set(title="How late customers book", xlabel="booked at most this many days before pickup", ylabel="% of rentals", ylim=(0, 100))
    axes[1].legend(loc="lower right")
    for ax in axes:
        ax.grid(axis="x", visible=False)
    save(fig, "03_length_lead")


def fig_dispersion(D, R):
    """Variance against mean of daily pickups per station, category and weekday over the 8 weeks."""
    past = R.pd <= 0
    picks = R.count(past, R.pd - H0, 56).reshape(R.S, R.K, 8, 7)
    m, v = picks.mean(axis=2).ravel(), picks.var(axis=2, ddof=1).ravel()
    keep = m >= 1
    alpha = float(np.load(ART / "forecast.npz")["alpha"])
    xs = np.linspace(1, m.max(), 100)
    fig, ax = plt.subplots(figsize=(5.4, 4))
    ax.scatter(m[keep], v[keep], s=14, color=BLUE, alpha=0.55, lw=0, label="one station x category x weekday")
    ax.plot(xs, xs, color=INK, lw=1.5, label="Poisson: variance = mean")
    ax.plot(xs, xs + alpha * xs**2, color=ORANGE, lw=2, label=f"fitted spread: mean + {alpha:.3f} x mean²")
    ax.set(xscale="log", yscale="log", xlabel="mean pickups per day", ylabel="variance over 8 weeks",
           title="Pickups are close to Poisson,\nwith a little extra spread on busy days")
    ax.legend(loc="upper left", fontsize=8)
    save(fig, "04_dispersion")


def fig_fleet_need(D):
    """Fleet on day 1 against the fleet the ML forecast calls for on the average and on the peak day."""
    fc = np.load(ART / "forecast.npz")
    need = (D.c + fc["mean"]) / D.mu[:, None, None]  # cars needed to serve everything
    fleet = D.f0.sum(axis=1)
    avg, peak = need.sum(axis=1).mean(axis=1), need.sum(axis=1).max(axis=1)
    names = D.inst.stations.station_name.tolist()
    order = np.argsort(fleet - avg)
    y = np.arange(len(order))
    fig, ax = plt.subplots(figsize=(8, 3.8))
    ax.barh(y, fleet[order], color=GREY, height=0.6, label="fleet on day 1")
    ax.scatter(avg[order], y, color=BLUE, s=42, zorder=3, label="needed on an average day")
    ax.scatter(peak[order], y, color=ORANGE, s=42, marker="D", zorder=3, label="needed on the peak day")
    ax.set_yticks(y, [names[i] for i in order])
    ax.set(xlabel="cars", title="Where the cars are and where they are needed")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3)
    save(fig, "05_fleet_vs_need")


def fig_price(D):
    """Revenue of one more car-day in each demand bucket (Appendix C), per station type and category."""
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), sharey=True)
    labels = ["0-60", "60-70", "70-80", "80-90", "90-100"]
    for ax, st in zip(axes, ("airport", "downtown")):
        for k in CATS:
            marg = np.diff(D.g[st, k]) / np.diff(SHARES)
            ax.plot(labels, marg, color=CAT_COL[k], lw=2, marker="o", ms=4, label=k)
        ax.set(title=f"{st.capitalize()}: value of one more car-day", xlabel="% of demand already served")
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("x base price")
    axes[1].text(3.08, 1.2, "midsize rises again:\nnot concave", fontsize=8, color=MUTED, va="top")
    axes[0].legend(ncol=2, loc="upper right", fontsize=8)
    save(fig, "06_price_factors")


def fig_backtest():
    rows = pd.read_csv(ART / "backtest_rows.csv")
    mon = rows[rows.T0.isin([-13, -20])]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.5), gridspec_kw=dict(width_ratios=[1, 1, 1.15]))
    lim = float(max(mon.y.max(), mon.old_pooled.max()))
    for ax, col, name, c in ((axes[0], "old_pooled", "Hackathon forecast", GREY), (axes[1], "gbm", "ML model", BLUE)):
        ax.scatter(mon[col], mon.y, s=6, color=c if col == "gbm" else "#8a8a8a", alpha=0.45, lw=0)
        ax.plot([0, lim], [0, lim], color=INK, lw=1)
        mae = np.abs(mon.y - mon[col]).mean()
        ax.set(title=f"{name}: off by {mae:.2f} cars", xlabel="forecast (cars per cell and day)", xlim=(0, lim), ylim=(0, lim))
    axes[0].set_ylabel("what really happened")
    methods = [("old_pooled", "Hackathon forecast\n(weekday mean − bookings)", GREY), ("gbm_pure", "Trees only", "#9cc4f2"),
               ("structural", "Pickup process", "#6aa6ea"), ("gbm", "ML model\n(pickup process + trees)", BLUE)]
    mae = [np.abs(mon.y - mon[m]).mean() for m, _, _ in methods]
    ax = axes[2]
    ax.barh(range(4), mae, color=[c for _, _, c in methods], height=0.6)
    for i, v in enumerate(mae):
        ax.text(v + 0.06, i, f"{v:.2f}", va="center", fontsize=9)
    alpha = fit_alpha(rows.y, rows.gbm)
    rng = np.random.default_rng(0)
    mu = mon.gbm.to_numpy()
    floor = np.abs(rng.poisson(mu * rng.gamma(1 / alpha, alpha, (300, len(mu)))) - mu).mean()
    ax.axvline(floor, color=INK, lw=1, ls=(0, (3, 2)))
    ax.set_yticks(range(4), [n for _, n, _ in methods], fontsize=8)
    ax.invert_yaxis()
    ax.set(title="Mean error on 2 held-out fortnights", xlabel=f"cars per cell and day (dashed: noise floor {floor:.2f})", xlim=(0, max(mae) * 1.18), ylim=(3.5, -0.5))
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    save(fig, "07_backtest")


def fig_calibration():
    """Share of held-out outcomes inside the model's central prediction intervals."""
    rows = pd.read_csv(ART / "backtest_rows.csv")
    alpha = float(np.load(ART / "forecast.npz")["alpha"])
    levels = np.array([0.5, 0.6, 0.7, 0.8, 0.9, 0.95])
    rng = np.random.default_rng(1)
    got_ml, got_old = [], []
    old = rng.poisson(rows.old_pooled.to_numpy() * rng.lognormal(-0.005, 0.1, (400, len(rows))))
    for lv in levels:
        lo, hi = nb_quantile((1 - lv) / 2, rows.gbm, alpha), nb_quantile(1 - (1 - lv) / 2, rows.gbm, alpha)
        got_ml.append(((rows.y >= lo) & (rows.y <= hi)).mean())
        lo, hi = np.quantile(old, (1 - lv) / 2, axis=0), np.quantile(old, 1 - (1 - lv) / 2, axis=0)
        got_old.append(((rows.y >= lo) & (rows.y <= hi)).mean())
    fig, ax = plt.subplots(figsize=(4.8, 3.8))
    ax.plot(levels * 100, levels * 100, color=INK, lw=1, label="perfectly calibrated")
    ax.plot(levels * 100, np.array(got_ml) * 100, color=BLUE, lw=2, marker="o", ms=5, label="ML model")
    ax.plot(levels * 100, np.array(got_old) * 100, color="#8a8a8a", lw=2, marker="s", ms=5, label="hackathon forecast + its noise model")
    ax.set(xlabel="prediction interval (%)", ylabel="held-out outcomes inside it (%)", title="Are the predicted ranges honest?")
    ax.legend(fontsize=8, loc="upper left")
    save(fig, "08_calibration")


def fig_forecast(D):
    fc = np.load(ART / "forecast.npz")
    days = np.arange(1, T + 1)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    for ax, a, name in ((axes[0], True, "Airports"), (axes[1], False, "Downtown")):
        idx = [i for i, t in enumerate(D.stype) if (t == "airport") == a]
        ax.bar(days, D.c[idx].sum(axis=(0, 1)), color="#dddddd", width=0.7, label="bookings on file")
        ax.plot(days, fc["old"][idx].sum(axis=(0, 1)), color="#8a8a8a", lw=2, marker="s", ms=4, label="demand to come: hackathon forecast")
        ax.plot(days, fc["mean"][idx].sum(axis=(0, 1)), color=BLUE, lw=2, marker="o", ms=4, label="demand to come: ML model")
        ax.set(title=name, xlabel="plan day", xticks=days)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("car-days")
    axes[1].legend(fontsize=8, loc="upper left")
    save(fig, "09_forecast_horizon")


def fig_plan(D):
    path = P4 / "ml" / "plans" / "ml.csv"
    if not path.exists():
        print("skip plan charts: ml/plans/ml.csv not found")
        return
    names = D.inst.stations.station_name.tolist()
    plans = {"hackathon plan": (pd.read_csv(P4 / "plans" / "final.csv"), "#8a8a8a"), "ML plan": (pd.read_csv(path), BLUE)}
    fig, ax = plt.subplots(figsize=(8, 3.8))
    y = np.arange(len(names))
    start = D.f0.sum(axis=1)
    for i, (name, (plan, col)) in enumerate(plans.items()):
        add, rem, flow, _ = plan_arrays(D, plan)
        end = (D.f_dn + np.cumsum(add - rem + flow, axis=2))[:, :, -1].sum(axis=1)
        ax.barh(y + (i - 0.5) * 0.36, end - start, height=0.32, color=col, label=name)
    ax.axvline(0, color=INK, lw=1)
    ax.set_yticks(y, names)
    ax.invert_yaxis()
    ax.set(xlabel="change in station fleet, day 1 to day 14 (cars)", title="What the plans do: empty the over-stocked stations, fill downtown")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower left")
    save(fig, "10_plan_fleet_change")


def main():
    D = load()
    R = Rentals(D)
    fig_history(D, R)
    fig_weekday(D, R)
    fig_length_lead(D, R)
    fig_dispersion(D, R)
    fig_fleet_need(D)
    fig_price(D)
    fig_backtest()
    fig_calibration()
    fig_forecast(D)
    fig_plan(D)


if __name__ == "__main__":
    main()
