# Plan in VibeSynergy: design

The training plan lives in VibeSynergy as its own model: plan → weeks (note, targets per
sport, phase, kind) → sessions (a workout with steps) plus tests and races. It is the only
plan the pages, the planner and the AI coach read. intervals.icu gets a one-way copy, which
it pushes on to Zwift and other connected services. Races live in VibeSynergy's `race`
table.

## Model

Tables (`store/schema.py`):

- `plan`: id, subject_id, name ("Spring race 2027"), method (for example `friel`), start,
  end, status, `current_version`.
- `plan_version`: plan_id, n, created_at, author, reason, summary. Every write creates a
  version row; the rows below keep the version that last changed them.
- `plan_week`: plan_id, n, monday, phase, kind (`load`/`recovery`/`race`/`taper`), hours,
  note (the week note text).
- `plan_target`: plan_id, week, sport (`ride`/`run`/`swim`/`strength`), time_s, distance_m,
  load.
- `plan_session`: id, plan_id, date, slot (`ride`, `run`, `strength`, `brick-ride`…),
  sport, name, duration_s, distance_m, `workout` (JSON, below), description (the cue text
  for the athlete), status (`planned`/`moved`/`skipped`/`done`), version.
- `plan_revision`: a replan or other change set with its cause, changes and flags, which
  can be reverted.
- `plan_link`: session_id, target (`intervals`/`garmin`), remote_id, remote_version,
  fingerprint, synced_at, last_error. One place for the mirror and delivery state.

### Workout JSON

```json
{"steps": [
  {"kind": "warmup", "duration_s": 900, "target": {"type": "pct_ftp", "low": 50, "high": 65}, "cadence": 90},
  {"kind": "repeat", "times": 4, "steps": [
    {"kind": "work", "duration_s": 360, "target": {"type": "pct_ftp", "low": 75, "high": 85}, "cadence": [50, 60]},
    {"kind": "rest", "duration_s": 180, "target": {"type": "pct_ftp", "low": 55, "high": 55}}
  ]},
  {"kind": "cooldown", "duration_s": 540, "target": {"type": "pct_ftp", "low": 50, "high": 60}}
]}
```

- `kind`: warmup, work, rest, recovery, cooldown, repeat, open (until lap), exercise.
- End: `duration_s`, `distance_m`, `reps` or `until_lap: true`.
- Target types: `pct_ftp`, `pct_lthr`, `hr_zone`, `pace_zone`, `pct_css`, `rpe`
  (Licht/Middel/Zwaar), `none`. Always **relative**: absolute watts, bpm and pace are
  computed at delivery time from the confirmed thresholds (ICU-6).
- `exercise` steps: Garmin category and name, sets, reps or time, side, rest, weight.
- Writers: an exporter to intervals.icu text (`- 6m 75-85% 50-60rpm`, `intensity=rest`,
  `Press lap`) and a Garmin builder. Reader: a parser from intervals.icu text for the import.

## Writes and the intervals.icu copy

- The coach writes to the model with the plan tools (`vibesynergy_plan_session_set`,
  `vibesynergy_plan_session_move`, `vibesynergy_plan_session_skip`,
  `vibesynergy_plan_week_set`, `vibesynergy_plan_target_set`), each with a reason and the
  version it read, and with note, targets and sessions changed together (COACH-5).
- A mirror job pushes each change to intervals.icu through the `icu_plan` writes, with
  `plan_link` as the idempotency record. A repeat run writes nothing. The copy runs only while
  intervals.icu is connected and the copy is switched on (`intervals_icu.plan_copy`); switched
  off, the job removes VibeSynergy's own copies after today.
- `vibesynergy plan import` copies a plan from intervals.icu into the model once
  (`--prefix` for the external_id prefix, `--name`, `--dry-run`); from then on VibeSynergy
  leads it. A plan VibeSynergy already leads is left alone.

## Exports

PDF and Excel of the plan come from the model: overview, weeks, sessions of the next three
weeks, thresholds and zones, and the rules for training without a coach.
