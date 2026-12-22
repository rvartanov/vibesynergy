# Own sleep and recovery analysis (#322)

Status: proposal, not approved. Phase 1 is research; building is decided on its report.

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
