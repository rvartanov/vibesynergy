# KB shape of a training method (#252, #253, #254, #268)

One reader (`plan_methods`) for every method article. Keys are English; athlete
text is Dutch with an `en` next to it in the block, and the card in English follows the Dutch
card as a language section (`docs/kb/en/method-<id>.md`, see `docs/kb/README.md`).

## Where it lives

- One KB article per method: slug `method-<id>` (for example `method-polarised`), topic
  `plan-methods`. Body = the Dutch description for the builder card (#252), then **one**
  fenced `toml` block (same convention as `season-method` and `workout-method`; the same
  `_BLOCK` regex and `tomllib` parse can be reused).
- The general `season-method` article stays: `[stability]`, `[events.*]` and the fallback
  `[races.*]`, `[builder]` and `[pattern]`. A method article **overrides** `[races.*]`,
  `[builder]`-values and `[pattern]` for the season it drives. Order of precedence:
  athlete's builder choice > method article > `season-method` > nothing (no code values; #155).
- Shared new workout templates go into the `workout-method` article (its seed,
  `docs/workout-method.md`, holds them); a method's own templates (ids prefixed with the method id,
  for example `maf_run`) live in its own article under `[templates.<id>]` with exactly the
  existing template shape plus `structure` (below). The workout library looks up a template
  id in `workout-method` first, then in the method articles.
- A method whose block misses a **required** table (marked R below) is not offered; the
  builder names what is missing (#253).

## Season method vs sport method (#254)

- `kind = ["season"]`: sets the backbone of the season when it belongs to the **A race**:
  phases, rhythm, taper/recovery per A/B/C, the main intensity distribution, hard days and
  the weekly pattern **in roles** (`easy`, `long`, `key1`, ...).
- `kind = ["sport"]`: for one sport sets the zones, the tests and which template fills each
  role (`[roles.<sport>]`), per phase.
- `kind = ["season", "sport"]`: both (Friel, polarised, 80/20, ...).
- A season method names its default sport methods in `sport_methods`; the athlete can
  change them per sport. `"self"` = the method's own `[roles]`.
- Which goals a method plans as a whole season and which sport it fills both follow from the
  article: a method fills a sport when it has `[roles.<sport>]` for it (itself, or through the
  method `sport_methods` names for that sport). A goal in several sports (a triathlon) needs
  every one of its sports filled; a method that leaves one empty is not offered for that goal,
  and the builder, preview, form and MCP refuse it. A sport method chosen for a sport it has no
  roles for, and a method id the knowledge base does not have, are refused the same way.
- A sport method used under another season method: the season method's phases map to the
  sport method's phases through each phase's `maps_to` (always one of the standard phases
  `base`, `build`, `peak`, `recovery`, `taper`, `race`), so a role lookup always works.

## Race blocks in another sport (#254)

A B or C race in another sport than the A race gets a race block of that sport. Its rules
live in the general `season-method` article, table `[blocks]` (never in code; without it the
build names `blocks` and makes no block). The sport method of a block sport is the
athlete's choice (`sport_methods`), else the one the main method names in `sport_methods`,
else `[blocks.<sport>] method`.

```toml
[blocks]
max_borrow_share = 0.3     # at most this share of a week's hours goes to blocks
taper_share = 0.6          # block sessions in taper and race week, as share of maintenance
hard_gap_days = 2          # days between a hard block session and a main hard session
                           # (when the method has no hard_days.min_gap_h)
[blocks.priority.B]
sharpen = true             # a B race gets sharpening weeks
[blocks.priority.C]
sharpen = false            # a C race: maintenance and its easy days only
[blocks.propose]
c_within_days = 21         # a race without priority this close to the A race: proposed C

[blocks.run]
method = "pyramidal"       # suggested sport method when the main method names none
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "run_easy", long = "run_long", key1 = "run_intervals" }  # no method

[[blocks.run.doses]]       # the first row whose up_to_km covers the race (none: the rest)
name = "halve marathon"
up_to_km = 21.5
maintenance_sessions = 2   # per week before sharpening
maintenance_minutes = 40
sharpen_weeks = 6          # before the B/C taper (races.<P>.taper_weeks)
min_sharpen_weeks = 3      # fewer weeks left: the block does not fit (choices)
sharpen_sessions = 3       # per week while sharpening, long and specific included
long_from_minutes = 60     # the long session over the load weeks of sharpening
long_to_minutes = 105
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 90, min_sharpen_weeks = 2 }
propose = "B"              # the priority VS proposes for such a race without one
```

## Complete weeks: limits and alternative days (#268)

Every week of the season gets the roles of its pattern at once; nothing is left for the AI
coach to fill in later. Two optional parts of a method (and of `season-method`) steer it:

- `[pattern.<sport>.alternatives]`: per role the weekdays to try, in order, when the pattern
  day is not free (a fixed moment of the same sport without doubles, a light day of an
  optional or hard fixed moment, a rest day, or the hard-day spacing). Without it the builder
  takes the nearest free day (the later one on a tie). A day without another session of the
  sport goes first; with doubles allowed (`doubles` setting and the method's
  `[addons.doubles]` not `excludes`) a day with only an easy session of that sport is next,
  at the other time of day than a fixed moment there. A hard session only lands where the
  method's hard days and their spacing still hold. Only when no day fits does it become its
  easier template (or go), named in the revision (flags `incomplete`, `relocated`).
- `[limits.<sport>.<role>]`: `min` and `max` minutes of one session, a number or per week key
  (cycle week kind, `recovery`/`taper`/`race`, phase id, standard phase, `default`), and
  `by_distance.<distance>` on top. Read from `season-method` with the method's own
  `[limits]` over it (variants included). Minutes a session has above its maximum go to the
  sport's other shared sessions below theirs; what none can take leaves the week below its
  hours (flag `limits`). A role without a rule is named (`kb_rule_missing`,
  `limits.<sport>.<role>`); without `[limits]` at all there is no limit (rule `limits`).
- `[limits.<sport>.key]` (#290): the limits of the key sessions (`key1`, `key2`, `key3`)
  that have no table of their own. A key session keeps its own length: it never takes the
  minutes other sessions have above their maximum (those go to the easy and long sessions,
  and what fits nowhere is named). Without a key rule it is never longer than the longest
  session of its sport that week, and the missing rule is named.

A test never shares its day with another session of its sport (it moves to the nearest
day without one). The builder checks every week after the build (`_check_week`): a role of
the week's pattern that is not there as itself, a session outside the limits, a test day
with another session of its sport; what is left is named in the revision.

```toml
[pattern.run.alternatives]
key1 = [3, 2, 4]            # Thursday, then Wednesday, then Friday
long = [5]

[limits.ride.long]          # usually in season-method
min = 60
max = { base = 180, build = 210, peak = 240, recovery = 120, taper = 150, race = 60 }
by_distance.full = { max = { base = 240, build = 300, peak = 330, recovery = 150 } }

[limits.run.key]            # key1, key2 and key3 without their own table
min = 30
max = 100
```

## Long sessions and the split (#285)

Sessions grow to the distance, and the hours per sport come from the knowledge base:

- **`scale` in a workout template** (`workout-method`, or a method's own `[templates.*]`):
  for a template without `minutes`, the parameter that sets its length when the plan asks
  for minutes, with its smallest and largest value: `scale = { param = "reps", min = 3,
  max = 12 }`. A pattern row with a share (`[2, "long", 0.45]`) on such a template is sized
  from the sport's minutes of the week: the largest value whose session is not longer than
  asked. So the swims follow the swim hours. A row without a share, or a template without
  `minutes` or `scale`, keeps the template's own length.
- **A swim `long` role**: `[roles.swim] long = "swim_long"` (long repeats to about the race
  distance) with its own `[limits.swim.long]` per distance, and a pattern for the long
  course with a third swim in build and peak (`[variants.long_course.pattern.swim]`). Swim
  limits are minutes at the plan's pace for a planned swim (2:30 per 100 m).
- **`grow` in `[limits.<sport>.<role>]`** (also inside `by_distance.<distance>`):
  `grow = { weeks = 8, from = 0.8, to = 1.0 }`. In the last `weeks` load weeks before the
  taper of the segment's race the session has at least `from` times that week's `max`,
  rising evenly to `to` times in the last load week. `phases = ["build", "peak"]` counts
  only the load weeks of those phases (standard phases or the method's own ids); one of
  `weeks` and `phases` must be there. The session takes the minutes from the sport's other
  shared sessions (never below their `min`) and from hours the week has left, never from
  another sport, and never more than its sport has that week. A fixed moment that counts
  toward the hours shortens those other sessions first. Recovery, taper and race weeks
  follow their own `max`. Without `grow` a long session is its share of the sport's hours,
  as before.
- **`step` in `grow`** (#290): `grow = { step = 15 }` on the role itself (a `grow` inside
  `by_distance.<distance>` adds its own keys to it): the most minutes the session is
  longer than the longest one before it in the season (so at most this step from one load
  week to the next, also across a phase boundary; a week that was short for another reason
  does not hold the next ones down). With a step the session
  starts growing early enough to reach the `grow` targets in such steps. Without it the
  step has no limit, and the entry names the missing rule
  (`limits.<sport>.long.grow.step`).
- **Where a long session starts** (#290): with "build on recent training" on, a long
  session starts from the long session the athlete does now: per sport the middle value
  of the longest session per week over `[recent] lookback_weeks`. It is not planned below
  that in the first weeks; when the method's maximum or the hours do not allow it, the
  entry says so (`long_start`). A long session under the `grow` targets (too few hours,
  or the step) is named with its weeks (`grow`). Without a recent value the method's own
  build-up sets the start.
- **Long sessions keep building** (#732): the step counts from the longest long session so far
  in the season, also after a B or C race week (a race week does not reset the path). `reach`
  next to `grow` in `[limits.<sport>.long]` is the share of the method maximum the long session
  reaches before the taper: the build-up ends at least there, and the plan audit
  (`long.reaches_max`) checks it. The brick run grows with the phase: `grow` with `phases`
  (no `weeks`) in `[limits.run.brick]` sizes it from `from` to `to` times its `max` over the
  load weeks of those phases (`brick.grows` in the audit). `[brick_pair.<distance>]` holds the long brick of a full
  triathlon as a ride+run pair (BRICK-2): window, count, ride and run minutes, last day before
  the race and the ride templates; `brick.grows` counts only valid pairs. With the KB's `[recent] sport_floor`
  and `sport_floor_weeks`, a sport gets at least that share of its recent weekly minutes in the
  first load weeks, taking the minutes from sports above their own floor; what the hours cannot
  give is named (`recent_floor`, audited as `sport.recent_floor`).
- **`limits_as` on a phase** (#290): `{ id = "volume", maps_to = "base", limits_as = "peak" }`.
  The load weeks of that phase read the session limits of the named standard phase (after
  the phase's own id). For a method whose last phase before the taper maps to the base
  (reverse periodisation), so its long sessions reach the peak's limits there.
- **A long session in recovery weeks only** (#290): when a phase's load weeks have no
  `long` row for a sport, a `long` row in its recovery weeks is planned as an easy session
  (a recovery week never has the phase's only long session).
- **`[split.<sport>]`**: the share of the week's hours per sport for a plan with several
  sports (`[split.triathlon]` with `swim`, `ride` and `run`), `by_distance.<distance>` on
  top. The training method's own `[split]` (its variants included) replaces the season
  method's. A plan with one sport has all the hours. Without a rule that names exactly the
  plan's sports the builder uses its own shares (as it does for `[builder]`).
- A sport method under another season method (CSS for the swims of an 80/20 triathlon) is
  read with its own variants for the plan's sport and distance, so its long-course pattern
  applies there too.

```toml
[split.triathlon]           # season-method
swim = 0.25
ride = 0.4
run = 0.35
by_distance.full = { swim = 0.2, ride = 0.5, run = 0.3 }

[limits.swim.long]          # season-method
min = 40
grow = { step = 10 }        # at most 10 minutes longer per load week
max = { default = 45, race = 30 }
by_distance.full = { max = { default = 100, recovery = 60, taper = 60 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }

[swim_long]                 # workout-method
structure = "swim_sets"
params = { reps = 4, metres = 400 }
scale = { param = "reps", min = 3, max = 12 }
# name, purpose, cue, load, steps as any template
```

## Tables

```toml
# R = required for the method to be offered.

[method]                                   # R
id = "polarised"                           # = slug without "method-"
name = { nl = "Gepolariseerd (Seiler)", en = "Polarised (Seiler)" }
kind = ["season", "sport"]                 # season, sport or both
sports = ["run", "triathlon", "ride", "swim"]   # builder sports it may be offered for
distances = { run = ["5k", "10k", "half", "marathon", "ultra", "custom"], triathlon = ["olympic"] }
no_race = false                            # true: works without a main race (#339, #287);
                                           # only such a method is offered for "No race"
level = ["intermediate", "advanced"]       # beginner, intermediate, advanced
hours = [5, 20]                            # weekly hours it suits (builder warns outside)
evidence = "B"                             # A-D, as kb_article.evidence_grade
sport_methods = { run = "self", ride = "self", swim = "css" }   # season methods only
interpretation = ["..."]                   # keys whose value is VS's reading, not the source

[season]                                   # R for kind season
# Phases in order. weeks = [min, max]. share: part of the weeks that are left after the
# phases with a fixed length (peak, taper, race); shares of the flexible phases add up to 1.
# maps_to: the standard phase that templates' `phases` and other readers understand.
phases = [
  { id = "base",  maps_to = "base",  weeks = [6, 16], share = 0.6 },
  { id = "build", maps_to = "build", weeks = [4, 12], share = 0.4 },
  { id = "peak",  maps_to = "peak",  weeks = [1, 2],  fixed = 2 },
  { id = "taper", maps_to = "taper", weeks = [1, 3] },     # length = taper_weeks
  { id = "race",  maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 8                              # below this the builder warns (too short)

[season.rhythm]                            # R for kind season
options = ["3:1", "2:1"]                   # only these are offered
default = "3:1"
# Recovery week volume = recovery_share × the PLANNED hours of the load week right before it:
#   base:  the last base load week.
#   build: the last build load week.
#   peak:  the peak week (peak_share × max hours) when a recovery week follows it.
# Not the target, the actual hours or the last base/build week; the plan audit counts the same week.
# Reference per phase for the other hours rules (the planned hours, before a B or C race of that
# week cuts them by week_hours_share):
#   base, build: a load week is at most [recent] max_ramp above the load week before it (the
#                rising line, before a week kind's hours_share such as a hit week).
#   peak:        peak_share × the max hours; the ramp does not apply, the share is the method's own.
#   taper:       taper_shares[i] × the max hours; race week: race_share × the max hours.
recovery_share = 0.65
recovery_in = ["base", "build"]            # phase ids with recovery weeks

[races.A]                                  # overrides season-method's [races.A]
taper_weeks = { min = 1, max = 3, default = 2 }
taper_shares = [0.7, 0.5]                  # per taper week, share of the max hours
race_share = 0.4
recovery_weeks = 1
[races.B]
taper_weeks = 1
week_hours_share = 0.8
easy_days_before = 2
easy_days_after = 1
long_share = 0.5                           # long sessions of a B race week keep this share
recovery_days = [{ up_to_minutes = 75, days = 2 }, { days = 5 }]  # by race length
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0
long_share = 1.0
recovery_days = [{ up_to_minutes = 75, days = 1 }, { days = 3 }]

[race_length]                              # season-method: to estimate a race's length
minutes_per_km = { run = 6.0, ride = 2.2, swim = 25.0, triathlon = 3.0 }

[intensity]                                # R for kind season
model = "3zone"                            # 3zone: z1 < LT1/VT1, z2 between, z3 > LT2/VT2
count = "time"                             # time or sessions
# per phase id: the target split; tolerance = how far the week may be off before the
# builder or the daily advice says so.
base  = { z1 = 0.80, z2 = 0.15, z3 = 0.05 }
build = { z1 = 0.80, z2 = 0.05, z3 = 0.15 }
tolerance = 0.05

[intensity_check]                          # optional: how the plan audit reads the split above (#811)
top = "z3"                                 # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions (default: count above)
denominator = "planned"                    # planned: every step of the planned sessions; work: only
                                           # work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this;
                                           # steps without a target take their session's label;
                                           # fixed moments stay out of the share and are shown apart

[variety]                                  # optional (#811)
repeat = true                              # the method repeats its key sessions on purpose

[hard_days]                                # R for kind season
per_week = { base = 1, build = 2, peak = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true                       # a hard run and a hard ride count together (#254)
strength_counts = false                    # heavy strength on a hard day does not add a day
race_counts = true                         # a B/C race or hard test is a hard day
recovery_tests = 1                         # with race_counts: tests allowed in a recovery week

[zones.run]                                # R for kind sport, per sport it fits
basis = ["hr", "pace"]                     # hr, pace, power, rpe, lactate (first = primary)
model = "friel_lthr"                       # id of a zone model (see list below)
threshold = "lthr"                         # threshold it needs: lthr, ftp, css, vdot, maf_hr, ...

[tests.run]                                # optional; per sport
template = "run_test"
every_weeks = [4, 6]                       # [min, max]
when = "recovery"                          # recovery (end of a recovery week), phase_start, fixed

[roles.run]                                # R for kind sport: role -> template, all phases
easy = "run_easy"
long = "run_long"
key1 = "run_intervals"
[roles.run.base]                           # per phase id: overrides for that phase
key1 = "run_strides"

[pattern.run]                              # R for kind season: per sport, per phase id or kind
# rows: [weekday, role-or-template, share] or an inline table for extra fields:
# { day = 1, role = "key1", share = 0.3, slot = "am" }  (slot: am/pm, the time of day of a double; with `[addons.doubles] mode = "includes"` the pair is one hard day)
# weekday 0 = Monday; share = part of that sport's hours; no share = template's own length.
base = [[1, "key1"], [2, "easy", 0.3], [6, "long", 0.45]]

[addons.strength]                          # one table per add-on, see list below
mode = "recommends"                        # includes, recommends, allows, excludes
reason = { nl = "..." }                    # required for excludes; shown greyed out
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_ms"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }
days = [0, 3]
stop_days_before_A = 10

[needs]                                    # what the method needs
gear = { required = ["hr_strap"], optional = ["power_meter"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css"] }
data = []                                  # e.g. ["race_result"] for VDOT

[defaults]                                 # filled into the builder when the method is chosen
rhythm = "3:1"
taper_weeks = 2
doubles = false
strength = true
tests = true
mobility = false
core = false

[adjust]                                   # daily advice and AI coach (keep / ease / skip)
# when: a signal id the daily advice already knows; act: what happens to each load class.
# kb: the KB rule that already says this, so the coach can cite it.
rules = [
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short",   hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "pain",          hard = "skip", moderate = "skip", easy = "ease", kb = [] },
]
missed_key = "drop"                        # drop, move (to the next free easy day), or replace
ease_to = "easier"                         # use the template's `easier`

[templates.maf_run]                        # optional: the method's own templates
structure = "one_step"                     # see structures below
# ... exactly the workout-method template shape (name, purpose, cue, phases, load,
# easier, params, kb_rules, steps)

[triggers.grey_zone]                       # optional: replan triggers (#259), see below
kind = "intensity_drift"
action = "tune"
zone_kind = "hr"
zones = [3]
max_share = 0.10
weeks = 2

[variants.long_course]                     # optional: overrides for some sports/distances
applies = { triathlon = ["middle", "full"] }
# any table above can be repeated here (pattern, intensity, races, ...) and wins
```

## Roles, pattern keys and per-model keys

- **Standard roles** (every season pattern uses only these, so any sport method fits under
  any season method): `easy`, `long`, `recovery`, `steady` (moderate aerobic: Lydiard steady,
  Pfitzinger MLR, Swim Smooth steady), `key1`, `key2`, `key3` (quality sessions in order of
  importance), `brick`. Tests are not a role: `[tests.<sport>]` places them.
- **Role lookup** for a pattern row, in order: the season method's `[roles.<sport>.<phase>]`
  (a season method may force a role per phase, e.g. block's HIT week), the sport method's
  `[roles.<sport>.<phase>]`, its `[roles.<sport>]`, then fallback `key3 → key2 → key1 →
  easy`, `steady → easy`, `recovery → easy`, `long → easy`. A string that is no role but a
  template id is used as is (backward compatible with today's `[pattern]`).
- **Pattern keys** (`[pattern.<sport>]`): a phase id from `season.phases`, a standard week
  kind (`recovery`, `taper`, `race`), or a cycle week kind (`season.phases[].cycle`, e.g.
  `hit_week`, `load`). Lookup order as today: kind for recovery/taper/race, cycle week kind,
  then phase id. Extra key `drop_order` (roles left out first when the hours are too few,
  after strength and tests, as `_sessions` does now).
- **Intensity keys per model**: `3zone` → `z1`, `z2`, `z3`; `8020_7zone` → `low`,
  `moderate_high`, `avoid`, `allow`; `coggan_ftp` → `L1_L2`, `L3_SS`, `L4_plus`;
  `maf_cap` → `below_cap`; `daniels_vdot` → `E`, `M`, `T`, `I`, `R` plus `caps`, `cap_km`;
  `race_pace` → `easy`, `mp`, `faster`; `css` → `easy`, `steady`, `css`.
  `count` = `time`, `sessions` or `volume` (distance).
- **Optional extra keys** used by some methods (a reader may ignore what it does not know,
  but should list it in the lint): `season.extend` (MAF: lengthen base while the test
  improves), `season.hours_curve` (reverse: rising), `season.week_kinds` (block),
  `season.shorten_order` (Lydiard), `season.max_weeks`, `season.skip_phase1_if_trained`,
  phase `priority`/`level`/`cycle`, `zones.*.bounds`/`levels`/`offsets`/`paces`/
  `targets`/`fallback`/`hr_max_pct`/`formula`/`cadence`, `tests.*.needs`/`phases`/
  `expect`/`counts_as_race`, `adjust.drop_first`, `adjust.substitute_run`,
  `adjust.test_regressed`, `adjust.hit_week_abort`, `adjust.missed_week`,
  `adjust.conditions`, `adjust.anaerobic_max_weeks`, `adjust.new_threshold_check`,
  `addons.*.applies` (builder sports it applies to), `addons.*.min_gap_h`.

## Value lists the reader must know

- **Add-ons** (`[addons.<id>]`): `strength`, `core`, `mobility`, `tests`, `doubles`,
  `bricks`, `strides`, `hills`, `lactate_testing`, `low_hr_cap`, `race_pace_blocks`,
  `open_water`. The builder shows `includes` as part of the method (not switchable),
  `recommends` as on by default, `allows` as off by default, `excludes` greyed out with
  `reason`. The #245 preview warns when the athlete turns on an excluded add-on or off an
  included one.
- **Modes**: `includes`, `recommends`, `allows`, `excludes`.
- **Zone models** (`zones.<sport>.model`): `friel_lthr` (7 HR zones on LTHR),
  `coggan_ftp` (7 power levels on FTP), `css` (swim pace around CSS), `seiler_3zone`
  (3 zones on LT1/LT2), `8020_7zone` (1, 2, X, 3, Y, 4, 5 on threshold), `daniels_vdot`
  (E, M, T, I, R paces from VDOT), `maf_cap` (one HR ceiling: 180 formula),
  `lactate` (mmol/L targets), `race_pace` (paces relative to race-pace predictions), `rpe`.
- **Thresholds** (`needs.thresholds`): `lthr`, `ftp`, `css`, `threshold_pace`, `vdot`,
  `maf_hr`, `lt1`, `hr_max`. Existing in VS: lthr, ftp, css (vibesynergy_thresholds).
  New: `vdot` (from a race result or the race predictions), `maf_hr` (180 formula,
  confirmed by the athlete), `lt1`.
- **Gear** (`needs.gear`): `hr_strap`, `power_meter`, `lactate_meter`, `pool`, `track`,
  `hills`, `smart_trainer`.
- **Structures** (`templates.*.structure`; maps to the code's step builders):
  existing: `one_step` (_one_step), `long` (_run_long), `intervals` (_run_intervals:
  warm-up, repeat work/recovery, cool-down, bounds as params), `endurance`
  (_ride_endurance: warm-up, work, cool-down), `brick_ride` (_ride_brick), `force`
  (_ride_force), `test` (_test), `ftp_test` (_ride_ftp_test), `swim_sets`
  (_swim_endurance), `swim_technique`, `css_test`, `strength`, `mobility`.
  New (small): `strides` (easy work, then `reps` x short fast + walk/jog rest),
  `two_part` (warm-up, block A, block B, cool-down: for a long run with a race-pace finish).
- **New step targets** (besides `ftp_pct`, `lthr_pct`, `hr_zone`, `pace_zone`):
  `pace_pct` (% of threshold pace; intervals.icu "% Pace"), `css_offset` (s/100 m vs CSS,
  rendered as pace or pace zone), `race_pace` (`["5k"]`, `["marathon"]`, with
  `offset_s_km`; from VS's race predictions, rendered as `pace_pct`), `daniels_pace`
  (`["T"]`; from VDOT, rendered as `pace_pct`), `hr_cap` (`"maf"`: a ceiling, rendered as an
  HR range up to the cap), `lactate` (`[low, high]` mmol/L: a cue plus a fallback target
  in `fallback`), `rpe` (`[low, high]`: cue only). All stay relative (ICU-6).
- **Signals** (`adjust.rules.when`): `readiness_low`, `hrv_low`, `sleep_short`, `pain`,
  `illness`, `soreness_high`, `hr_drift_high`, `test_regressed`, `lactate_high`,
  `cumulative_fatigue` (the athlete reports heavy legs without a red signal).
- **Actions**: `keep`, `ease` (the `easier` template, or shorter), `skip`, `move`.

## What the code reads, per part of the chain (#253)

| Part | Reads |
|---|---|
| Builder (offer, defaults, greyed out) | `method`, `addons`, `needs`, `defaults`, `season.rhythm.options`, `races.A.taper_weeks` |
| Season engine | `season`, `races`, `pattern`, `hard_days`, `variants`; per sport the sport method's `roles` |
| Workout library | `roles`, `templates`, `zones` (target kinds) |
| Tests | `tests` |
| Daily advice, AI coach, replan prompt | `adjust`, `intensity`, `hard_days`, `method.name` + the article's text |
| Replan triggers (#259) | `triggers` (over the season method's `[triggers]`; a sport method's for its sport only), `roles` (which templates are key or long) |
| Explanation card (#252) | the article text above the block, plus `addons` (what it includes) |

## What the code reads now (#253)

This folder holds the seed texts: one file per knowledge-base article (`method-<id>.md`,
`plan-builder-help.md`). The shared templates of the methods are in the seed of the
`workout-method` article (`docs/workout-method.md`). The articles live in the knowledge base
and change there; the seed sync (`vibesynergy kb sync`, `docs/kb/README.md`) brings a new
seed to an install with a three-way merge and never overwrites the install's own edits. Reader: `src/vibesynergy/query/plan_methods.py`.

Next to the shape above:

- A template in a method article that names no sport in its id (`daniels_t`) says
  `sport = "run"`. Templates of the knowledge base need `structure`, `name`, `cue`, `load`,
  `params` and `steps`; there is no seed for them.
- `[tests.<sport>]` has `day` (weekday, 0 = Monday) and `when`: `recovery` (every recovery
  week), `after_recovery` (the same), `phase_end` (the last load week of a phase) or `fixed`
  (a load week once every `every_weeks[0]` weeks, on a day without a session of that sport).
  `phases` (method phase ids or standard phases) limits the weeks a test may fall in. Two
  tests of a sport are at least `[recent] test_fresh_weeks` (season method) apart, kept
  within `every_weeks` [min, max]; a test done before the plan starts counts. Of the sports
  due in one week the one that waited longest goes first. A test is not on the day of a long
  session or a brick, nor the day after a hard session; the day before it stays easy, and
  there is no strength that day with `stop_days_before_A` running (#290 F9, F10, F17, F21).
- `hard_days.race_counts`: a B/C race and a hard test take one of the week's hard days. In a
  recovery week (`per_week` 0) tests need `recovery_tests` (how many hard days a recovery
  week keeps for them); without it the week has no test and the plan names the missing key.
- Season method `[race_sim]` (#290 F26): `long_share` (the long sessions within
  `within_days` days after a race simulation, a multisport session the athlete or the AI
  coach planned, shrink to this share of their minutes) `test_free_days` and
  `test_free_before` (no test that many days after and before one, #784). Without `long_share` the plan names the missing key and leaves
  the long sessions as they are.
- `[races.B]`/`[races.C]` `easy_days_before`/`easy_days_after`: no long session, key,
  brick, test or other hard session on those days; a long session in a B/C race week is the
  race week's easier one (#290 F22).
- A B race's week loses volume (#290 F30): what cannot stay on its day because of the easy
  days before the race becomes its easier template or goes (named); nothing moves onto the
  week's other days, which stay as full as a normal load day of the phase.
  `[races.<P>] long_share`: the long sessions of that race week keep this share of their
  minutes (0 drops them). Without it the long sessions stay and the plan names the key.
- A B or C race that takes at least as long as the week's long session of its sport is that
  week's long session: the long session is not planned (#290 F31). A race's length is its
  goal time (`extra.goal_time`, H:MM or H:MM:SS), else its distance at season-method
  `[race_length] minutes_per_km.<sport>`; without either the long session stays.
- `[races.<P>] recovery_days` (#290 F32): rows `{ up_to_minutes, days }` (the last row
  without `up_to_minutes` holds for longer races). That many days after a B or C race hold
  no test, key or hard session. Without it only `easy_days_after` holds and the plan names
  the key.
- B and C races steer the rhythm (#730, #783), in `[races.B]` and `[races.C]` (a method may
  override each key): `recovery_week_over_minutes`: a race that takes longer (goal time, else
  distance at `[race_length] minutes_per_km`) makes the week after its week a recovery week
  in the rhythm, at `[builder] recovery_share` of the load week before it, and the rhythm
  counts again from there (a recovery week right behind it goes back to a load week);
  `recovery_week_long_share`: the long session of that week keeps this share of the longest
  long session of its sport so far; `recovery_strength = false`: no strength in the
  `recovery_days` after the race (it goes, named). Only for B: `sharpen_per_sport`: the B
  race's week has at most this many sharpening sessions (key, hard or test) per sport, the
  others become their easier template or go; `heavy_strength_days`: no hard strength session
  this many days before the race, also when they start in the week before; `give_up`: the
  kinds of session that go when the race week holds more than its hours or a day more than a
  normal load day (`easy`, `steady`, `recovery`, `long`, `brick`, `test`, `key`, `strength`,
  `mobility`, `core`), in the order they go; kinds in a nested list go together, the shortest
  first, and a kind that is not listed stays. Without a key the week stays as it was and the plan names
  the key. The plan audit checks it (`rhythm.after_race`, `race.recovery`,
  `week.b_race_shape`).
- One endurance session of a sport a day: a second one moved there joins the first; the long
  one keeps the other's minutes up to the KB's maximum and the other goes, named (#290 F23).
- `[addons.bricks]` has `day` and `phases` (standard phases); the brick fills the `brick` role.
- `[addons.strength]`: `phases` (phase id or standard phase → templates), `per_week`, `place` (where: `hard_day` after the key session on its day, `after_easy`, `rest_day`; a list is an order of preference), `days` (fixed weekdays, used when there is no `place`) and `stop_days_before_A`. Without any of them the season method's `[strength]` decides. A fixed day the athlete does not train becomes another training day, at least two days from the other strength session.
- `[zones.<sport>]`: `targets` and `fallback` map a method's word (`T`, `marathon`, `maf`) to a
  relative target (`{ lthr_pct = [95, 100] }`, `{ pace_pct = [..] }`, `{ hr_zone = [1, 2] }`);
  a step with `daniels_pace`, `race_pace` or `hr_cap` and no target of its own gets it.
- Step fields in a method's own words (shown as a cue, never an absolute value): `rpe`,
  `lactate`, `hr_cap` (with `cap_width`), `css_offset`, `race_pace` (with `offset_s_km` or
  `slower_pct`), `daniels_pace`. `pace_pct` is a target: % of threshold pace (intervals.icu
  "% Pace"); on a Garmin watch a pace range from the threshold pace. Swims keep no pace
  target (#244).
- `season.phases[].cycle` with the rhythm `block`; `season.week_kinds.<kind>`:
  `hard_sessions` (hard days that week), `hours_share` and `kind = "recovery"`.
- `hard_days.per_week` is enforced: a hard session on a day beyond the limit, or closer than
  `min_gap_h` to a kept one, becomes its `easier` template (or goes). Tests, strength (unless
  `strength_counts`), mobility, core and fixed moments do not count.
- A day holds one hard day's session: a key or test session or a hard one (not strength,
  mobility, core or a fixed moment). Where two of any sport share a day, the test stays, then
  the hard one before a moderate one, then the key sessions in order; the other goes to
  another day that fits, else it becomes its `easier` template (or goes), named in the entry.
  With `across_sports = false` this holds per sport. The KB has no key for a hard double (a
  key brick), so none is allowed, with one exception: a method with `[addons.doubles] mode =
  "includes"` whose pattern gives two rows of one sport and day a `slot` (`am`, `pm`) has that
  pair as one hard day, the method's double day. The rows keep their time of day (morning,
  evening) into the plan, and a third hard session of another sport still gives way to it.
- Read but not acted on by the builder (the method is still offered): `season.extend`,
  `season.shorten_order`, `season.skip_phase1_if_trained`, `season.hours_curve` (the hours
  rise anyway), phase `weeks` bounds, `intensity` (shown on the week and given to the AI
  coach, not checked against the sessions), `needs`,
  `stop_days_before_A` of add-ons other than strength, the `[adjust]` keys beyond `rules`, `missed_key` and
  `ease_to`.

## Replan triggers (#259)

Which signals start a plan revision, their thresholds and what each does live in the KB:
the season method (`season-method`) has `[triggers.<id>]` per trigger, and a method article
may override one (only the keys it gives), switch one off (`on = false`) or add its own. A
trigger only a method has fires only for that method. In a plan with several sports, the
triggers of a sport method (Coggan for the bike, CSS for the swim) act on that sport alone
and take over the season's trigger of the same id for that sport. Reader:
`src/vibesynergy/coach_runner/replan_triggers.py`.

Every trigger has `action`: `tune` (the AI coach adjusts inside the horizon), `rerender` (the
planned sessions built again from their templates with the new values; hand edits and
agreements stay) or `replan` (the builder from next Monday). Optional `sports = [...]` limits
it. `kind` names the detector (default: the trigger's id). A trigger with a key missing or
not valid stays off and is named (audit `replan.triggers_off`); so is each of the nine core
triggers the season method lacks.

| Kind | Keys | Fires on |
|---|---|---|
| `partial_week` | (uses `[recent] missed_share`) | last week's done hours below that share of its planned hours (not zero: that is the missed week) |
| `missed_key` | `roles`, `grace_days`, `lookback_days` | a planned session whose template fills one of `roles` in the method, still not done `grace_days` after its day |
| `extra_load` | `lookback_days`; any of `min_load`, `min_hours`, `races` | an unplanned activity with at least that own load or those hours, or an unplanned race |
| `injury_cleared` | `kinds`, `lookback_days` | an injury of those kinds resolved in the window |
| `low_readiness` | `days`, `baseline_days`; any of `hrv_z_below`, `rhr_up_bpm`, `readiness_below` | each of the last `days` days past one of the lines (HRV z-score, resting HR above its mean, readiness score) |
| `new_threshold` | `metrics`, `min_change_pct` | a confirmed threshold (`ftp`, `lthr`, `css`, `threshold_pace`, ...) moved at least that much from the value the plan last followed |
| `fitness_drift` | `weeks`, `margin_pct` | CTL behind or ahead of the plan's curve (planned sessions' load from the real CTL) by that % for `weeks` weeks |
| `race_result` | `priorities`, `lookback_days` | a race of those priorities with an activity of its sport that day |
| `season_end` | `lookback_days` | an A race is over (the notice asks for the next season when no A race follows) |
| `intensity_drift` | `zone_kind`, `zones`, `max_share`, `weeks` | more than that share of the zone time in `zones` for `weeks` weeks |
| `test_trend` | `tests`, `min_gain_pct`, `direction` (`stagnant`, `improving`), `measure` (`speed`, `power`) | the last `tests` tests (purpose test) of a sport gained less than (stagnant) or at least (improving) that % |
| `lactate` | `above_mmol` | off: VibeSynergy has no lactate readings yet (named) |

Each occurrence has a key (a week, a session, a race, a threshold value, the start of a
streak), so it gives at most one revision, through the replan's debounce and daily limit.

