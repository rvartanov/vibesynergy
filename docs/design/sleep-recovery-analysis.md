# Own sleep and recovery analysis (#322)

Status: proposal; own values in the portal (phase 2) and the day's advice without vendor
scores (last section) are not approved. Built: the research
below, 7-night averages of HRV and sleep duration for the AI coach (`averages_7d` in
[`vibesynergy_recovery`](../MCP.md)) and the validation script
(`tools/recovery_validation.py`). Not built: a comparison with performance and anything on
screen.

## Purpose

Decide per measure whether to keep the vendor's score, show an own value beside it, or
replace it.

## Phase 1: a report under `docs/`, no UI

1. **Inventory** per measure: which raw series the store holds (overnight heart rate, HRV
   samples, respiration, SpO2, movement, stage timeline), at what resolution, and which
   scores have no raw data behind them. Taken from the mappers and the schema.
2. **Evidence**: published accuracy of wearable sleep staging against polysomnography and
   of readiness scores, with sources in `docs/SOURCES.md`.
3. **Candidates**: sleep duration and regularity, time awake, overnight resting heart rate
   and HRV against the athlete's own baseline. Each marked "adds information" or "a second
   black box".
4. **Validation**: a script that compares own measures and vendor scores with check-ins and
   performance. The repository holds it with synthetic data; it is run on an install's own
   store, and no results from a person go into the report.

## Shape if phase 2 is approved

- **Shows by default:** the Recovery & sleep page keeps one conclusion line first; an own
  value stands beside the vendor's with a quiet icon and accessible name for its origin.
- **Behind a tap:** how it was computed, the baseline used, the night's raw lines.
- **Where it lives:** Health → Recovery & sleep.
- **Data:** calculated in `query/`; the AI coach explains and weighs, it does not invent
  numbers. `vibesynergy_sleep` and `vibesynergy_recovery` gain own fields;
  `vibesynergy_explain` names the source. Coaching rules go into the knowledge base.

## Build steps (phase 1)

1. Inventory and report skeleton.
2. Literature table with sources.
3. Validation script with a test on synthetic data.
4. Recommendation per measure for the maintainer.

## Open questions

| Question | Recommended default |
|---|---|
| Which measures first? | Sleep duration, regularity, awake time; overnight HRV and resting heart rate against baseline |
| Body battery, stress, readiness? | Vendor only for now |
| Replace or show beside? | Beside; replace only if validation is clearly better |

## Research

### What the store holds

Taken from the Garmin and Withings mappers, the sleep check and the schema; coverage differs
per install and device.

| Series | Where | Resolution |
|---|---|---|
| Sleep start, end, stage totals, score | `sleep_session`, `daily_metric` | per night |
| Stage timeline | `sleep_stage` | segments |
| All-day heart rate | wellness Parquet `hr.sample` | 2 min |
| Sleep heart rate and overnight HRV values | archived sleep payload (`sleepHeartRate`, `hrvData`), read by the sleep check | minutes; HRV per 5 min |
| Overnight HRV average, 5-min high, Garmin's baseline | `daily_metric` `hrv.*` | per night |
| Stress and Body Battery | wellness Parquet | 3 min |
| Respiration, SpO2 | `daily_metric` | per day or night |
| Withings mat or watch: heart rate, breathing rate, RMSSD | wellness Parquet `sleep.*_sample` | within the night |

**RR intervals (beat to beat) are not available for the night.** Garmin delivers HRV as
ready-made values (RMSSD per 5 minutes), and the FIT decoder reads no beat intervals. An own
HRV computation from beats, or own sleep staging from raw signals, is therefore not possible
on this data. The optional `ecg` and `health_snapshots` datasets are short spot recordings,
not nights. Movement data is not read.

### What is already computed

- A personal norm per metric over the previous 60 days with a z-score, leaving out sick days
  and nights the sleep check marks (`query/series.py`), used for HRV, resting heart rate and
  sleep duration.
- A count of consecutive days with HRV below that norm.
- Sleep regularity: the spread of bedtime, wake time and midpoint (`query/views.py`), with an
  advice line when the bedtime varies a lot.

So the own analysis mostly exists for single nights. What is missing is the multi-night
average, and a check of whether any of it says more than the vendor's scores.

### Evidence

- **Sleep staging.** Against polysomnography, six wrist devices reach fair to moderate
  four-stage agreement (kappa 0.21 to 0.53); the Garmin model tested (Vivosmart 4, 25
  people, an older device) scores 0.21, overestimates sleep by about 38 minutes and detects
  about 29 % of wake ([Schyvens et al. 2025](https://doi.org/10.1093/sleepadvances/zpaf021)).
  Stage minutes and time awake are weak numbers to coach on.
- **Overnight HRV.** Against a chest-strap ECG, Garmin Fenix 6 agrees reasonably but below
  the ring and band tested (concordance 0.87, mean error about 10 %; 13 adults, 536 nights in
  total). Its resting heart rate is not comparable, because Garmin's definition does not say
  which window it uses ([Dial et al. 2025](https://doi.org/10.14814/phy2.70527)).
- **Using HRV.** A weekly or 7-day average of ln RMSSD against the athlete's own normal range
  is more useful than one night
  ([Plews et al. 2013](https://doi.org/10.1007/s40279-013-0071-8)). HRV-guided training gives
  a small, not significant gain in fitness and performance over a fixed plan (SMD about 0.2),
  possibly with fewer poor responses (meta-analysis found through PubMed:
  [Manresa-Rocamora et al. 2021](https://doi.org/10.3390/ijerph181910299)). It supports a
  cautious signal, not a verdict.
- **Regularity.** Regular sleep and wake times predict health outcomes, in a large
  observational cohort more strongly than duration
  ([Windred et al. 2024](https://doi.org/10.1093/sleep/zsad253)). This is not evidence about
  training performance.
- **Composite scores** (readiness, Body Battery, sleep score): the research here found no
  independent peer-reviewed validation of Garmin's. Their formulas are not published.

### Recommendation per measure

| Measure | Advice | Why |
|---|---|---|
| Sleep regularity | Keep the own value that exists | From start and end times alone; transparent |
| Sleep duration | Keep Garmin's value and the norm; add a 7-night average | Same measurement, steadier signal |
| Overnight HRV | Keep Garmin's nightly value; add a 7-night ln average against the 60-day range | Published method; no beats to recompute from |
| Resting heart rate | Keep, compared with the own norm as now | A second definition adds little |
| Stages, time awake | Vendor only, marked as estimates | Own staging is impossible, and accuracy is low |
| Sleep score, readiness, Body Battery, stress | Vendor only | An own score would be a second black box |

The AI coach explains and weighs these with the diary and training load; it computes no
number itself.

**First build step.** The validation script with the two averages it needs, without UI or
schema change: pure functions in `query/` for the 7-night ln HRV average with its 60-day
range and the 7-night duration average, leaving out the same days as the existing norm and
returning "not enough nights" below a minimum (at least 3 of 7, as for weekly HRV averages).
Range width and minimums are method values and live in the knowledge base. The script
relates these, the existing single-night values and regularity, and the vendor scores to
check-ins on an install's own store, and is tested with synthetic data. Surfacing in
`vibesynergy_recovery` and the portal follows only if that comparison shows added value.

## Next step: the day's advice without vendor scores

Status: proposal, not approved, not built. The maintainer's rule is that the core and all main
calculations work without data only one brand has. Fitness, form, load, zones and predictions
do. The day's advice (`safety_floor`, `dashboard._verdict`) does not yet:

| The athlete has | The rules' advice today |
|---|---|
| no night measurements, no check-in | amber, "Take it a bit easier", not enough recovery data |
| no night measurements, a check-in with everything good | the same: the check-in does not count |
| good HRV, sleep and resting heart rate, and a vendor readiness score that is low or below its norm | amber, on that score alone |

**Proposal**

1. **The check-in counts as a recovery picture.** With it filled in and no night measurements,
   the level follows the check-in, the load and complaints. The reason says that it rests on
   the athlete's own answers.
2. **Nothing known is not "easier".** Without measurements and check-in the headline says that
   recovery is unknown and asks for the check-in; today's session stays as planned, without a
   green light for extra.
3. **A vendor score supports, it does not decide.** When the night has HRV, sleep or resting
   heart rate of its own, a low readiness score is a note beside the advice and does not
   change the level. Without any of those it counts as it does now, so nobody loses a signal.

**What stays:** every rule on HRV, sleep, resting heart rate, load, illness and complaints, and
the level the AI coach cannot go above. Thresholds stay where they are.

**What the athlete sees:** the same line on the start page and the coach screen, no new screen.

**Check first.** `tools/recovery_validation.py` on the install's own store shows whether the
readiness score says more about the check-in than HRV, sleep and resting heart rate do. If it
clearly does, step 3 is dropped. Steps 1 and 2 do not depend on it.

| Question | Recommended default |
|---|---|
| Does a filled-in check-in alone allow "well recovered"? | Yes, when all answers are good; the reason names the check-in |
| Vendor readiness against own good values? | A note, no change of level |
