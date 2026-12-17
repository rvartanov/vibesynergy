# On track this week: when does a shortfall count

## What this is
The week view (the "This week" tile on Today and Calendar · Week) sets, per sport, what has
been done against what the plan expected so far. This article says when a sport is still "on
track" and when it is "behind". The threshold is here, not in the code, so that it can differ
per sport or per method. Changing it goes through `vibesynergy_kb_propose_change`.

A sport is on track as long as it is behind by at most `behind_min` minutes or `behind_share`
of the expected time, whichever is more generous. Beyond that the row gets the stripe
pattern, the small triangle and a bold figure. Being ahead of schedule gives no warning.

## Shape
- `[default]`: `behind_min` (minutes) and `behind_share` (0 to 1) for every sport.
- `[sports.<sport>]`: the same keys for one sport (`run`, `ride`, `swim`, `strength`,
  `mobility`, `core`, `walk`); what is missing comes from `[default]`.
- `[methods.<method>]` and `[methods.<method>.sports.<sport>]`: a method that is stricter or
  more generous; it goes before the general values.

## Values
An administrator's choice: up to about 15 minutes or 10% behind counts as on track. Not a
research threshold; a readability choice for the week view.

## What counts as planned
The week totals ("N h planned" in the week bar and the Σ row of "plan versus done") are one
number. Per sport the week target (the time the plan names for that sport) minus the optional
sessions ("option", "(optional)") counts, because the target includes them and the athlete may
skip them. If a sport has no target, the mandatory planned sessions count. A fixed
appointment in the calendar (a session you give) is not added on top again.
