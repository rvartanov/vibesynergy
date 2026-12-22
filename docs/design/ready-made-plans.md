# Ready-made plans without the AI coach (#430)

Status: built with the recommended defaults below (#430). The plan files are described in
[ready-made-plans.md](../plan-methods/ready-made-plans.md).

## Purpose

An install without an AI provider can put a shipped training plan in the calendar.

## Shows by default

Plan → Build a plan offers "Choose a ready-made plan" when no AI coach is set up (and as a
second choice when one is). A short list: goal and distance, number of weeks, days and
hours per week. A plan that does not fit is greyed with the reason (too few weeks until the
race, fewer training days than it needs).

The form asks: start date **or** race date, training days, long-session day. It then shows a
preview: the weeks with hours, and the first week's sessions. "Put in calendar" applies it.

## Behind a tap

- About the plan: method, who it suits, sources.
- A week in the preview opens its sessions.
- After applying: the usual session editing, move and skip; "Remove this plan" with undo.

## Where it lives

Plan → Build a plan. No new tab.

## Data shape

One TOML file per plan in the package (`ready_plans/<id>.toml`), described in
`docs/plan-methods/`:

- head: id, goal, distance, sports, weeks, days needed, method, sources, nl/en texts;
- weeks: phase, kind, hours;
- sessions: week, role (`long`, `key`, `easy`, `strength`), priority, sport, workout JSON
  with relative targets only (see [plan-model.md](plan-model.md)), nl/en cue text.

Applying writes an ordinary plan (`plan`, `plan_week`, `plan_session`) with a marker for
the shipped plan id and file version. No migration when the existing `method` field carries
it. Absolute values follow from the athlete's thresholds at delivery, so zones fit without
extra work. Without a threshold the session shows its effort word (RPE).

Fitting: a race date counts weeks back from the race; a start date counts forward. Roles go
to the athlete's days (long day first, key sessions apart); with fewer days the lowest
priority drops first. Calendar items and races stay as they are; a clash with one, or with a
personal limit, is shown on that week as a note and does not block.

## Build steps

1. Write two or three plans as content, each from a plan method with sources (maintainer
   reads them).
2. File format, loader and a lint test (relative targets, weekly hours, sources present).
3. Fitting in `query/` with tests, preview and apply with undo.
4. Portal list, form and preview; i18n; browser test at phone width; FEATURES.md.

## Open questions

| Question | Recommended default |
|---|---|
| Fitting is deterministic coaching output, which the two-layer rule avoids. Accept it for authored plans? | Yes, as a stated exception: the content is authored, code only places it |
| Which plans first? | Run 10 km (10 weeks), run half marathon (14), ride base (8) |
| Fewer weeks available than the plan has? | Grey it out; never cut weeks |
| An active plan already exists? | Preview shows it is replaced; the old one is kept and can be restored |
