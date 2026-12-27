# Strength load: how the coach picks a weight

## What this is
A weight in a strength session is a grounded choice, never a guess. The AI coach follows the order below and stops at the first step for which there is data. VibeSynergy calculates it (`vibesynergy_strength_loads`) and the plan check reports a loaded exercise without a weight or source, with the suggested weight next to it. The numbers are in the `toml` block at the bottom; the code reads them there, so a change here applies at once.

Every loaded exercise in a `[garmin]` block gets `weight=` (`22.5kg` or `bw`) and `src=` (where the weight comes from): `recent`, `older`, `related`, `baseline`, `test`, `max`, `estimate` or `basic`. `src=` does not go to the watch.

## The order
1. **The same exercise, recently** (`recent_weeks`): take the heaviest set of the last time (weight, reps and how hard it felt) and convert it to the goal of this session (reps and reserve) with the table *reps to failure → % 1RM*. How hard it felt comes from the RPE the athlete gave (RPE 8 = 2 reps left). Without an RPE the coach assumes `unknown_rir`. Never more than `max_increase_percent` above the previous weight, also when there are fewer reps now; one step of `round_kg` (barbell: `round_barbell_kg`) is always allowed. A workout followed on the watch gives the weight but not the reps: those then come from the session planned that day. When they are not there either, the set counts as `default_reps` reps and the weight stays the same at most.
2. **The same exercise, longer ago** (up to `history_weeks`): the same, minus `percent_per_period` for every started `period_weeks` outside the recent window, at most `max_percent` in total.
3. **A related exercise**: the exercise library sometimes names a `reference` with a `factor` for an exercise. The weight then comes from that exercise, times the factor, minus `margin_percent` more: on the low side and always an estimate.
4. **No usable history**: no weight. The coach starts at the basics: they ask the athlete for a working weight they know (with reps and how hard it felt) or plan the initial test below. Until there is a baseline, the exercise stays at the basic level (`[basic]`: bodyweight or the lightest weight, technique first).

An athlete's baseline, a stated maximum or a test result counts as history of the same exercise, with its own date. After every session done, the weight and feel of that session become the new starting point (step 1): so the load grows with how it went.

## When the weight stays the same
In a week of a kind in `hold_weeks` (recovery, taper, race) the weight does not go up. When a limit of the athlete asks for care with an exercise, it does not either (`hold_under_limit`). Lower is always fine.

## Weights you can make
A weight is always rounded down to what really fits on the bar or stands in the rack. A barbell carries the same plates on both sides, so its step is twice the smallest plate: `round_barbell_kg` goes with plates of 2.5 kg, which almost every gym has. When the athlete entered another smallest plate, that one counts (5 kg gives steps of 10). Machines and cables keep `round_kg`, dumbbells the weights the athlete has.

## No session without a weight
In every strength session of the coming `plan_weeks` weeks VibeSynergy fills in `weight=` and `src=` itself where they are missing, by the order above, and updates them after every session done. A weight the athlete or the coach wrote stays. When a weight cannot be worked out, `cue` from `[basic]` goes with the exercise: how heavy it should feel. Loaded is an exercise that the exercise library marks so, one listed in `[loaded]`, or one the athlete did with a weight last time.

## The maximum (1RM)
Every loaded exercise has a maximum from which the working weights follow: the weight is the maximum times the % 1RM for the reps plus the session's reserve (the table *reps to failure → % 1RM*), rounded to `round_kg`. The maximum comes, best first, from:
1. **a maximum the athlete knows** (`vibesynergy_strength_baseline_set` with `basis=max`, the weight in kg; no real 1RM attempt needed);
2. **the initial test** below: the set with `target_rir` reps left, converted with the same table (`basis=test`);
3. **an estimate**: from recent sets with the same table, else from a related exercise (step 3), else the basic level (`basis=estimate`, with one line in `note` saying why).
An estimate counts in the plan straight away; the athlete confirms or corrects it with one tap. An estimate never replaces real history.

## What the coach fills in by themselves
If a loaded exercise is in the plan (the coming `plan_weeks` weeks) or was done in the last `done_weeks` weeks, and has no value yet, the coach puts an estimate in (`vibesynergy_strength_baseline_set`, `basis=estimate`, with `note`): from the order above, on the low side. Do not ask the athlete first; they see the estimate in Training → Zones & thresholds → Starting weights and confirm or adjust it.

## Initial test
The initial test is a strength-test session for the most usual loaded exercises (`exercises` in `[test]`; the list is there, not in code). `vibesynergy_strength_loads` with `test=true` gives the session with its `[garmin]` block; the coach plans it, or the athlete starts it from Starting weights. Per exercise: building sets of `target_reps` reps, with `rest_s` rest. Start light (the basic level) and make every set a little heavier (about 10–20%) while it feels easy (4 or more reps left). Stop at the set that feels like `target_rir` reps left, or after `max_sets` sets. That weight, with those reps and that feel, is the baseline; the maximum follows from it with the table, and nobody has to lift a real 1RM. Technique comes first: a set that gets sloppy does not count.

## Why this way
- The reserve-based RPE scale (RPE 10 = no reps left, RPE 9 = one, and so on) is a useful measure of how hard a set is and for adjusting the load day by day (Zourdos 2016; Helms 2016). It is less precise for light sets with many reps left; that is why the coach caps it at `max_rir`.
- Estimating a maximum from a submaximal set works well up to about 10 reps to failure and gets less certain above that (Reynolds 2006). The table follows the usual %1RM table (NSCA, Haff & Triplett 2016) and stops at 15.
- Strength fades slowly without training: little after a few weeks, then gradually more (Mujika & Padilla 2000; Bosquet 2013). The percentages per period are a careful translation of that, not numbers from those studies.
- The factors between related exercises are estimates from practice (grade D) and are deliberately on the low side; the first session adjusts them.

## Grade: C
The scale and the conversion are well grounded (B); the windows, percentages and factors are careful practical choices (C–D).

## Values
The values are in the `toml` block of the Dutch source text, which this English text follows.
