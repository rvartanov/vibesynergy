# Ready-made plans

A ready-made plan is authored content: one TOML file per plan in
`src/vibesynergy/ready_plans/<id>.toml`. It goes into the calendar without the AI coach
(Plan → Build a plan).

Ride base and walking and running are goals in the plan form. The 10 km and half marathon plans are
offered only on an install with plan templates off (`VIBESYNERGY_PLAN_TEMPLATES=0`): with them on,
the form makes a plan for the race itself. One that is in the calendar stays and can be undone.

Sessions point to templates of the `workout-method` knowledge-base article, with their
parameters (minutes, repetitions). The templates hold the relative targets, cues and
names, so a plan has no absolute values of its own.

```toml
[plan]
id = "run-10k"            # = file name
version = 1               # raise it when the content changes
sport = "run"             # limits in season-method that the content follows
goal = "10k"
weeks = 10                # the number of [[week]] tables
min_days = 3              # fewer training days: the plan is greyed out
method = "pyramidal"      # plan method the content follows (method-pyramidal.md)
sources = ["method-pyramidal", "season-method"]
name = { nl = "...", en = "..." }
summary = { nl = "...", en = "..." }   # who it suits

[[week]]
phase = "base"
kind = "load"             # load, recovery, taper or race
sessions = [
  { role = "long", priority = 1, template = "run_long", params = { minutes = 50 } },
  { role = "key", priority = 2, template = "run_strides", params = { minutes = 40, reps = 6 } },
  { role = "easy", priority = 3, template = "run_easy", params = { minutes = 35 } },
]
```

`tests/test_ready_plans.py` renders every session with the shipped workout method and checks
the long sessions against the limits in `season-method`.

## Plans with steps

`steps = true` (`run-start`) makes a plan the athlete goes through week by week:

- its sessions go on `min_days` of the training days with at least a day of rest in between;
  without such days, or with a race date, the plan is greyed with the reason;
- after a week's last session Today asks how to go on (`query/ready_steps.py`): `on`, `again`
  or `back`. `again` and `back` are one plan revision that puts the plan down from the next
  week on, so its end moves and undo brings the weeks back; `on` writes nothing in the plan.
  The question goes away on the next week's first training day, and after a choice.
  `again` and `back` replace this plan's own sessions; other training you planned stays. A run
  of yours on a day the plan needs makes way, and the answer says so.

## Fitting

- A race date counts the weeks back from the race; nothing is planned on the race day or
  after it in that week. A start date counts forward. Week 1 starts on a Monday after today.
- With a race ahead (the first A race, else the first one) the form starts at its date. When that
  race is further away than the plan is long, the weeks before the plan's own week 1 repeat its
  first block, up to and with the first recovery week, so the level stays where the plan begins;
  the preview says so.
- One session per training day, highest priority first (lowest number). The long session is
  on the chosen day, the key session as far from it as the days allow.
- Putting a plan in the calendar is one plan revision: from week 1 on it replaces the
  planned sessions (not those of fixed moments or calendar items), and undo brings them back. Its sessions carry
  `origin = "ready:<id>@<version>"`; while such sessions are ahead, the automatic season
  rebuild leaves the plan alone.
- Races, calendar items and limits in force are shown with the week in the preview; nothing
  is moved or blocked.
