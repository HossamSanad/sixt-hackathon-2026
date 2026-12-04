# A trained demand model for the fleet plan

The hackathon solution fed a hand-made forecast (weekday mean of cars on rent, minus bookings on file) into a
mixed-integer optimiser. This folder replaces that forecast with a model **trained on the reservation history**,
checks it on held-out fortnights, and maps its predictions to planned actions through the same optimiser and
scoring rules.

| | Hackathon plan | ML plan (`ml/plans/ml.csv`) | Difference (paired, 300 futures) |
| --- | --- | --- | --- |
| Forecast error on held-out fortnights (cars per cell and day) | 5.69 | **3.98** | −30 % |
| Mean profit, futures drawn from the ML model | 4,044 k | **4,083 k** | **+38.9 k ± 0.4 k** |
| Mean profit, futures drawn from the hackathon noise model | 4,101 k | **4,109 k** | +7.8 k ± 0.4 k |

All profits are from the local re-implementation of the Appendix A scoring rules (`solution/common.score`), not
the official scorer; the hackathon is over, so the new plan has no official result.

## Is it better than the hackathon solution, and why

Yes, by a modest and measurable amount. The reasoning, step by step:

1. **A plan is only as good as the demand it is built for.** The optimiser decides how many cars each station
   should hold by weighing the revenue of one more car against its holding and transfer cost. That revenue
   depends on how many customers are still to come. A wrong demand picture puts cars in the wrong cells, however
   good the optimiser is.
2. **The hackathon forecast answered the wrong question.** It took the average number of cars on rent on that
   weekday and subtracted the bookings already on file. That assumes a station with many bookings will see few
   further customers. The history says otherwise: late customers arrive at their usual rate whatever is already
   booked. So every random swing in the bookings went straight into the forecast, with the wrong sign.
3. **The new model learns the process that generates demand.** How many customers pick up at each station on each
   weekday, how late they book, how long they keep the car. Demand to come follows from those three. All three
   are learned from the history, and the trees check whether anything else (booking pace, recent level, station
   effects) adds information.
4. **It is tested on data it never saw.** Past fortnights are replayed with everything after the cutoff hidden.
   The error falls from 5.69 to 3.98 cars per cell and day, and 3.92 is the best any forecast can do on this
   data, because the rest is chance.
5. **It knows how uncertain it is.** The old noise model put 69 % of real outcomes inside its 80 % range; the new
   one puts 82 %. The optimiser values the last cars of a cell by the chance they are used, so an honest range
   is what stops it from over- or under-stocking.
6. **The better picture changes the actions, and the actions earn more.** Fewer cars bought (4 instead of 28),
   more cars moved (837 instead of 751), removals shifted between categories. Scored with the challenge's own
   rules on fresh random futures, the new plan is ahead of the submitted one in all six demand worlds tested.

How much better depends on which demand model is closer to the truth: **+39 k (+1.0 %)** if futures behave as
the trained model says, which is the model the held-out test supports, and **+8 k (+0.2 %)** even if they behave
as the hackathon noise model assumed. The hackathon plan was already 31 % above the organisers' baseline, so
what was left to gain was small; the new work takes most of what was left in the forecast.

Two things this does **not** show. The gain is not from "machine learning" in the sense of the trees: they add
nothing over the pickup-process forecast they start from, because this demand is a stationary random process
with no hidden pattern to find. And the new plan improves the hackathon plan rather than replacing it: built
from scratch with the new forecast, the optimiser lands about level with the hackathon plan (section 3, 4).

## 1. What the data looks like

![history](figures/01_history.png)

- **Stationary.** Eight weeks of the same weekly rhythm, no trend. Station levels wobble by roughly ±10 % from
  week to week, and the wobble does not persist (week-to-week autocorrelation −0.14), so last week's level says
  nothing about next week's. Recency-weighted levels did not beat the plain mean.
- **The first 10 history days are incomplete**: rentals picked up before the window are missing, so cars on rent
  are understated there. Pickup counts are not affected, which is one reason to model pickups.

![weekday](figures/02_weekday.png)

- Airports peak on Monday and Thursday, downtown on Friday and Saturday. The shape is shared by all categories
  of a station type.

![length and lead](figures/03_length_lead.png)

- Rental length (mean 3.0 days, at most 10) does not depend on station, category, weekday or week. Revenue per
  car-day does not depend on length, lead time or weekday either, so the base price per station and category is
  simply the historical mean.
- Customers book late: 17–20 % on the pickup day, half within 3 days. Airports book about a day later than
  downtown. This is why most of days 5–14 is still "demand to come" on day 1.

![dispersion](figures/04_dispersion.png)

- Daily pickups are close to Poisson, with extra spread that grows with volume: variance = mean + 0.014 × mean².
  Categories of one station do not move together (shared spread estimated at 0).

![fleet vs need](figures/05_fleet_vs_need.png)

- The imbalance is large and obvious: Marlow Airport, Fairgrounds and Dunmere Airport hold two to three times
  what they need; every other station is short even on an average day.

![price factors](figures/06_price_factors.png)

- The last cars are worth less than the first (0.7–0.9 × base price), and downtown midsize is not concave, which
  the optimiser handles with a concave envelope while the scorer uses the factors as given.

## 2. The model

**Label.** The plan needs the *demand to come*: cars on rent on each of the 14 days from rentals not yet booked
on day 1. The history lets us replay that: take any past day T0 as a pretend day 1, hide every rental booked on
or after T0, and count the hidden rentals per station, category and day. 33 cutoffs × 560 cells = 18,480
labelled rows (`dataset.py`).

**Model** (`model.py`, `train.py`). Gradient-boosted trees (LightGBM, Poisson objective) that start from a
pickup-process forecast and learn corrections to it:

- start: pickup rate of the cell and weekday × P(not booked before day 1) × P(still on rent), summed over pickup
  days. Rates, booking lead times and rental lengths are all estimated from rentals before the cutoff.
- tree features: station, category, horizon day, weekday, bookings on file against their expected level, recent
  booking pace, recent pickups.
- spread: negative binomial, Var = mean + α × mean², α = 0.0139 fitted by maximum likelihood on out-of-fold
  predictions.

**Validation** (`backtest.py`). Rolling origin: the model sees only rentals known before the test cutoff, and
trains only on cutoffs whose 14-day label window ends before it.

![backtest](figures/07_backtest.png)

| Method | Error (2 Monday fortnights) | Error (8 cutoffs) | 80 % interval covers |
| --- | --- | --- | --- |
| Hackathon forecast (weekday mean − bookings) | 5.69 | 5.69 | 69 % |
| Trees only, no pickup-process start | 4.92 | 4.77 | 73 % |
| Pickup process only | 3.96 | 3.83 | 88 % |
| **ML model (pickup process + trees)** | **3.98** | **3.86** | **82 %** |

What this says, plainly:

- The trained model cuts the forecast error by 30 % (paired gain 1.71 ± 0.14 cars).
- **Nearly all of that comes from the pickup-process formulation, not from the trees.** The trees add
  −0.02 ± 0.06 on top of it: no measurable gain. A model at 3.98 against a noise floor of 3.92 has nothing left
  to learn; the data is a stationary random process.
- Why the old forecast was worse: it subtracts the bookings on file from the average load, so the randomness of
  the bookings leaks into the forecast. Demand to come is in fact independent of how many bookings happen to be
  on file. The hackathon write-up's "noise floor of 5.03" was the floor of that formulation, not of the problem.
- The model's ranges are honest, slightly wide; the hackathon noise model's ranges were far too narrow for its
  forecast.

![calibration](figures/08_calibration.png)

**Does a better forecast earn more?** (`decision_backtest.py`) On the two held-out fortnights each forecast
chooses, per cell, the capacity that maximises expected revenue minus holding cost under its own distribution,
and is paid with the demand that really happened:

| Forecast | Realised profit per fortnight | Gap to knowing the demand |
| --- | --- | --- |
| Hackathon forecast | 2,501 k | 474 k |
| ML model | 2,664 k | 311 k |

That is +163 k per fortnight in a stocking decision without network constraints. In the real problem most cells
are constrained by the caps and by transfer cost, so the gain in the plan is smaller (next section).

## 3. From the model to actions

![forecast](figures/09_forecast_horizon.png)

`plan.py`: forecast and spread → 1,000 futures → expected value of the n-th car in every cell → the hackathon
mixed-integer model (adds, removals, transfers, trucks, upgrades; HiGHS instead of CBC) → local-search polish on
the real scoring rules. The totals of the two forecasts are close (11,827 against 11,956 car-days); the cells
differ by 3 cars on average, most on days 1–4 downtown, where the old forecast predicted 140 car-days of new
demand on day 1 and the model predicts 30.

Two runs: from scratch, and started from the hackathon plan. Scored on 300 fresh futures per world, paired
against the hackathon plan (`evaluate.py`, `artifacts/evaluation.csv`):

| World the futures come from | Hackathon plan | ML plan | Difference ± SE | ML plan from scratch |
| --- | --- | --- | --- | --- |
| ML model | 4,044 k | 4,083 k | +38.9 k ± 0.4 k | +4.8 k |
| ML model, demand −10 % | 3,744 k | 3,789 k | +45.1 k ± 0.3 k | +5.7 k |
| ML model, demand +10 % | 4,301 k | 4,330 k | +29.0 k ± 0.4 k | +4.4 k |
| ML model, 3× spread | 4,011 k | 4,047 k | +35.5 k ± 0.4 k | +4.8 k |
| Pickup process only | 4,057 k | 4,091 k | +34.3 k ± 0.4 k | +0.8 k |
| Hackathon forecast + its noise | 4,101 k | 4,109 k | +7.8 k ± 0.4 k | −22.5 k |

The ML plan (`plans/ml.csv`) is the run started from the hackathon plan. It is ahead in every world, including
the one the hackathon plan was tuned on (ahead in 87 % of those draws, 100 % in the others).

![plan](figures/10_plan_fleet_change.png)

What changed in the actions: 4 cars added instead of 28, the same 220 removals but shifted from economy to
compact (54 / 63 instead of 66 / 51), 837 cars transferred instead of 751 (transfer cost 106 k against 91 k),
with 665 leaving in days 1–4. The shape is the same: empty Marlow Airport, Fairgrounds and Dunmere Airport into
the downtown stations.

## 4. Limits

- No official score. The local scorer matched the official one to the cent on the cost lines of the two plans
  submitted during the hackathon, but the new plan was never scored officially.
- The +39 k is measured in futures drawn from the model itself. The backtest supports that world over the
  hackathon one, but the hidden scenarios may differ from both; the +8 k in the hackathon world is the
  conservative figure.
- The from-scratch run is only level with the hackathon plan in the model's worlds and 22 k behind in the
  hackathon world. The gain needs the hackathon plan as a starting point: the solver stops at its time limit with
  a gap, and the plan it starts from matters.
- Two Monday fortnights are a small test set (1,120 cell-days); eight cutoffs give the same ranking.
- Tree hyper-parameters were fixed in advance, not tuned; since the trees add nothing, tuning them is not where
  profit is.

## 5. How to run

```bash
cd Project_4
PYTHON=python3.14 bash setup.sh && . .venv/bin/activate     # now also installs lightgbm, scipy, matplotlib, highspy
python ml/backtest.py             # held-out comparison of the forecasts (10 s)
python ml/train.py                # final model + forecast for the 14 days -> ml/artifacts/
python ml/decision_backtest.py    # profit of each forecast's stocking decisions on held-out fortnights
python ml/plan.py --name ml --minutes 15 --polish 25 --warm plans/final.csv    # -> ml/plans/ml.csv (about 30 min)
python ml/plan.py --name ml_scratch --minutes 15 --polish 25                   # the from-scratch variant
python ml/evaluate.py             # paired scoring in six worlds (about 5 min)
python ml/figures.py              # the charts above
```

The solver runs against a time limit, so another machine can return a slightly different plan.
