# Plan templates

Status: steps 0 to 4 of the building order are approved. `query/plan_templates.py` makes the
running templates (5 km, 10 km, 15 km, 10 miles, half marathon and marathon; pyramidal, polarised and 80/20), the
ride templates (time trial, road race and gran fondo; Coggan, pyramidal and Friel) and
`query/triathlon_templates.py` the sprint, Olympic, half and full triathlon (Friel), each in three
sizes and fitted to an athlete; `query/goal_time.py` judges a goal time. Nothing here changes a plan
until the maintainer has seen it.

## Purpose

Every sensible pair of method and goal has a **template**: a complete season, calculated and
checked before anyone uses it. Code fits it to the athlete, so a plan works without an AI. An
AI coach is an extra layer: it chooses between options that are already checked, and explains.

- A **goal profile** says what a race asks: longest session, taper, race work, fuelling, bricks.
- A **method profile** says how the method trains: phases, rhythm, split, sessions, limits.
- The **assembler** joins them, per size (hours a week), into a season.
- The **card** sums the season up per week: hours, easy share, hard days, longest session,
  growth. A template whose card breaks a rule is not used.

All coaching values are data in the knowledge base. Code holds the structure only.

## Definitions

| Term | Meaning |
|---|---|
| Effort | How hard a step is, apart from how it is measured: recovery, easy, steady, race pace, tempo, threshold, hard, fast |
| Measure | What the athlete steers on: pace, heart rate, power or feel |
| Work | Every minute above easy effort, without the recoveries between |
| Easy share | 1 minus work divided by all endurance minutes of the week |
| Hard day | At least 15 minutes at or above threshold, or at least 20 minutes at a race pace above easy. A swim counts from 20 minutes at threshold |
| Long day | A run of 2 hours or more, a ride of 3.5 hours or more. No hard day, but it asks the same room around it |
| Long day with race pace | Both, and it replaces a key session |
| Room between | Counted in hours, also over the week boundary |
| Key session | The session that carries the week's stimulus. It records which stimulus, so a check can find it back in the steps |
| Load, recovery, peak, taper, race week | The kinds a week can have; growth compares load weeks only |
| Longest recent | The longest session of the sport in the last 30 days that was really done |
| Whole plan | Every week holds its obligatory sessions and whole groups, and the season holds what the goal asks |

Order of importance, most first: long session or brick, first key session, minimum frequency per
sport, second key session, first strength session, ordinary easy session, second strength
session, mobility and core, extra easy session. A method may differ. A test moves, and only goes
when there is no place for it.

## Every method by pace, heart rate or power

A template states the effort. The measure is filled in when the workout is made, so another
measure gives the same plan.

1. The athlete chooses per sport: automatic, pace, heart rate or power, and may use one measure
   for easy running and another for intervals.
2. Automatic follows the method's own order (`basis`) and takes the first measure the athlete
   has both the equipment and a threshold for.
3. Without any of these the step goes by feel. A plan is never refused for want of a meter.
4. Heart rate lags. In short repeats feel leads and heart rate is an upper limit at most.
5. A session counts the same load, and makes the same hard day, in each measure. The load comes
   from the effort: worked out from the targets, the same easy run differs by a third between
   pace and heart rate.

| Sport | Pace | Heart rate | Power |
|---|---|---|---|
| Run | yes, on flat ground | yes | yes, with a threshold measured by the same meter |
| Ride | no: wind and slope make speed useless as a target | yes | yes |
| Swim | yes, from CSS | only on request: unreliable in water | does not exist |

Methods that are tied to one measure now: Coggan gets a heart rate and feel form; MAF keeps its
heart rate ceiling and takes the pace or power of the last MAF test as the same ceiling; Daniels
and Hansons get heart rate and run power next to pace; the Norwegian method works on all three
without a lactate meter.

## Which method for which goal

● recommended, ○ possible with an explanation, *part* the method fills its own sport inside
another method's triathlon season, – shown grey with the reason.

| Method | 5 km | 10 km | Half | Marathon | Ultra | Sprint tri | Olympic tri | Half tri | Full tri | Ride | Swim |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Pyramidal | ● | ● | ● | ● | ● | ● | ● | ● | ● | ● gran fondo | – |
| Friel | ○ | ○ | ● | ○ | ○ | ● | ● | ● | ● | ● gran fondo | – |
| 80/20 | ● | ● | ● | ● | – | ● | ● | ● | ○ | – | – |
| Polarised | ● | ● | ○ | ○ | – | ● | ● | ○ | – | ● short races | – |
| Daniels | ● | ● | ● | ● | – | part | part | part | – | – | – |
| Pfitzinger | – | – | ● | ● | – | – | – | – | – | – | – |
| Hansons | – | – | ● | ● | – | – | – | – | – | – | – |
| Lydiard | ○ | ● | ● | ● | ○ | part | part | part | – | – | – |
| MAF | – | – | ○ | ○ | ● | – | – | ○ | ○ | – | – |
| Norwegian | ○ | ● | ● | ○ | – | – | ○ | ○ | – | – | – |
| Coggan | – | – | – | – | – | part | part | part | part | ● all | – |
| CSS | – | – | – | – | – | part | part | part | part | – | ● all |
| Block | – | – | – | – | – | – | – | – | – | ● | – |
| Reverse | – | – | – | ○ | ○ | – | – | ○ | ○ | – | – |
| Stay fit | no race, or a short one for fun | | | | | | | | | | |

### Which pairs have a template

| Method | 5 km | 10 km | 15 km | 10 miles | Half | Marathon | Full tri |
|---|---|---|---|---|---|---|---|
| Pyramidal | yes | yes | yes | yes | yes | yes | |
| Polarised | yes | yes | yes | yes | yes | yes | |
| 80/20 | yes | yes | yes | yes | yes | yes | |
| Friel | | | | | | | yes |

15 km and 10 miles (#1238) are on the half marathon's base: its key sessions (`keys_of`), with race
pace, lengths and amounts of their own between those of 10 km and the half. They are no distances
of the builder. Settings and races keep `distance = "custom"` with the kilometres, and
`plan_builder.named_distance` gives 14.5 up to 15.5 km the name `15k` and from there up to 17 km
`10mi`. So the week calculation, its checks and every plan under way read what they read before. A
plan of the week calculation for one of these distances, recorded as `custom`, stays with it: the
kilometres come from its goal note (`template_season._with_km`). One for 12 km whose race becomes
15 km is another goal. A goal time is judged over the race's own kilometres. The record of a
template plan holds them (`run_km`): from 16 to 17 km race pace is worked out again.

| Method | Time trial | Road race | Gran fondo |
|---|---|---|---|
| Coggan | yes | yes | yes |
| Pyramidal | | | yes |
| Friel | | | yes |

| Method | Swim 750 m | Swim 1500 m | Swim 3800 m | Swim 5 km |
|---|---|---|---|---|
| CSS | yes | yes | yes | yes |

Every other pair is served by the week calculation. These running methods have no template yet:

| Method | Why not |
|---|---|
| Daniels | Its own limits do not fit these goals: a long run of at most 25 to 30% of the week leaves less than the marathon asks in every week under about 500 minutes, and less than the half asks under about 330. Its repetitions (R) have no heart rate and no workout in the app's library, and the limits per session are known from summaries only |
| Lydiard | The lengths of its phases differ per source, there is hardly any research on it, and the hill phase (bounding and springing uphill) has no target in pace, heart rate or power |
| Norwegian | Its core is two threshold sessions on one day, steered by lactate. A template holds one run a day, and the research is on elite runners |
| MAF | Its heart rate ceiling comes from age (180 minus age) and not from a threshold. That formula is not tested in research, and the method leaves no race pace |

A method can have its own race pace in the long run of a goal (`long_race`) and its own test
weeks (`goal_tests`). Else it takes the goal's. `tests/test_run_goals.py` holds the running
pairs to the same rules: from somebody who never ran to an experienced runner, 3 to 7 days and
6 to 40 weeks.

**Riding** goes through the same code as running (`plan_templates.season`), with its own values:

- What a method does otherwise in one sport stands in `[methods.<method>.by_sport.ride]`, and
  the growth and first steps of the sport in `[rules.by_sport.ride]` (`method_of`, `rules_of`).
- Coggan has two key sessions a week, in the base too (`second_base`: tempo next to sweet spot),
  and at least 80% easy riding from 8 hours a week (`easy_share_over`). A second key session is
  left out when the week would lose too much riding by it (`second_week_share`), unless an
  easy ride still fits next to it and the week holds what the goal asks and most of what it
  would hold without (`second_kept_share`). On three rides a week more riding therefore gives
  a longer easy ride and one key session, not less riding. Without a long day of the athlete's
  own, the long ride goes to the other day of the weekend when only that leaves 48 hours around
  two key sessions, also when a size has the second one in its base alone. When hard work has to
  wait, both key sessions get shorter before the second one goes.
- Somebody without hard work behind them starts with two key sessions of tempo or sweet spot,
  also when those weeks fall in the build of a short season (`base_first`).
- An FTP test comes every 8 weeks: a recovery week comes every 4, and two tests are at least 6
  weeks apart (`season-method`).
- Every session works by power, by heart rate and by feel.
- Polarised for short ride races and Block have no template yet. Gravel and mountain bike stay
  with the week calculation: their terrain asks more than the profile of the road.

`tests/test_ride_goals.py` measures the share of each zone against what the method says.

**Swimming** goes through that code too, and adds one thing: metres.

- A swim goal is written in metres (`in_metres`), because a distance asks metres. The season is
  made in minutes, because growth and time are. `for_swimmer` turns the goal into minutes for
  the athlete's own CSS, or for 2:00 per 100 m without one.
- A long or easy swim is a number of minutes in the season and a real workout in the plan: the
  most metres this swimmer swims in that time, from the sizes in `[swim_time.fits]`
  (`in_metres`). So a slower swimmer gets fewer metres and never a longer session than planned.
- What is enough is the longest swim without a stop, in metres, next to the week.
- What was swum counts by its metres when they are known, and not by its time (`_swum`). Only a
  technique session has a margin for drills a watch misses (`drills_missed`).
- Every session works by swim pace and by feel. Heart rate is no measure for a swim here.
- A race in a pool and one in open water have the same template.
- The longest part without a stop grows through the base: with `unbroken` a long swim gets the
  longest parts that follow on what was swum so far (`_unbroken`). In the build the long swim
  goes without a rest, as soon as that is no big jump any more (`jump`).
- A threshold set has a most in minutes too (`set_minutes_max`), for a slow swimmer. Without a pool there is no swim template.

`tests/test_swim_goals.py` holds these for swimmers from 1:20 to 3:20 per 100 m.

### What changes against the current offer

| Pair offered now | Becomes | Why |
|---|---|---|
| Daniels, Lydiard, Coggan or CSS for a whole triathlon | part | A method for one sport cannot carry a season of three |
| Block for running or triathlon | – | The research is almost all in cyclists; a week full of hard running is not defensible |
| Polarised for a full triathlon | – | Race pace lies between the method's easy and hard |
| Pyramidal, Friel, 80/20, polarised for a swim race | – | CSS is made for it |
| 80/20, MAF or Norwegian for a ride race | – | Coggan, pyramidal or Friel fit the ride goals |
| MAF for an Olympic triathlon | – | The race is far above the method's ceiling |
| Super sprint | the sprint profile, shorter | Same demands |
| Trail | the running profile of its duration, with climbing | Terrain is an addition, not another goal |
| Gravel, mountain bike | the ride profile of its duration | Same |
| A distance of the athlete's own | the nearest profile by expected duration; 14.5 to 17 km runs on the 15 km or 10 mile template | No profile per kilometre |

A plan that runs now stays as it is. Until a pair has a template the current builder serves it,
so nothing disappears before its replacement is there.

## The athlete's own start

A template counts back from the race, so a later start means fewer weeks, not a squeezed season.

- **Size** follows the days the athlete has and what they already do, not what they wish.
- **Growth** starts from the longest session of the last 30 days and the usual week of the last
  four. Each load week holds at most 10% (or a few minutes) more than the last four weeks held.
  That holds for every session, not only the long one, and for every kind of week. After a month
  without the sport it starts again at half, with strides first, also when the race is near.
- **The athlete's own answers go first** (`plan_builder.starting_point`): per sport the longest
  session of the last month, a usual week and the most hard work in one session (at most as long as that session, and none without any training). What is not
  answered comes from what was recorded; "I don't know" starts with care. An answer counts for a
  plan that starts within 30 days of it. A plan that is under way keeps the start it had and
  follows what was done.
- **A little is never less than none.** Who does less than the first steps of a beginner
  (`first_long_minutes` and `first_week_minutes` of the sport) starts with those steps, as who
  does nothing does. So a start of ten minutes a week never gives a plan that reads worse than
  a start from zero. Hard work from the first weeks can keep a small week from growing, since each
  week follows on what the one before came out at. A new season from a little training
  (up to two hours a week) that brings less than the one from zero (its outlook, what it reaches of
  the goal, or its training load) therefore begins as calmly as from zero (`_Maker._never_less`):
  from the athlete's own start, or from the first steps when that is still less. The record keeps
  what it was laid out from (`begins_calm`), so it goes on like that; a plan under way keeps its
  weeks.
  A block without a race is compared as a whole, after its hours (`plan_blocks.make`), and only
  with one that has the same strength and light work beside it.
- **From nothing** (`from_nothing` in a season and in its outlook) means that the athlete said,
  or the recordings show, that they do **not do this sport at all**: a zero for the week or for
  the longest session. It is not the same as a start that is not known, which begins with the
  same first steps and says nothing. The plan from nothing is complete and may be followed, but
  its outlook is at best tight, with the sport named: a first season in a sport holds more
  that can go wrong than a sum of minutes shows. It is no reason to refuse. In a triathlon it lapses,
  per sport, when the first session of that sport in the season is done. A running plan is judged
  by how it began, so it holds for the whole plan.
- **Hard work** starts at the rung that follows on what they did. Who did nothing faster starts
  with three weeks of strides. That is asked, not guessed from the data.
- **The long run fits the goal**, not the longest run ever: at most the longest of the size, and at
  most half of the week as it comes out, so that running often and the first strides have a place.
  Who hardly runs builds up from two short runs a week, and a season that stands still is a fault. It gets shorter
  before a load week holds fewer runs than a recovery week.
- **A week that is too small** for its hard work gets less of it: first the second key session
  goes, then repeats; in a sport that promises two a week both get shorter first. The easy share is never what gives.
- **Days**: the hard days keep 48 hours between them on the athlete's own days. Without room for
  a hard day there is none, and the outlook says so. A long day the athlete wishes counts only
  when it is one of those days.
- **Room before the race**: the same 48 hours hold before the race, over the week boundary too, for
  every hard session, long day and strength. A key session moves to a day with room, or goes.
- **Limits** that pause the sport take those days out of the week as it was planned; the next hard
  session waits. What is left gets no longer or harder for it, in that sport or another. Limits on
  exercises keep working in the workout library.
- **Days**: a swim plan keeps to the swim days of the athlete, also when they train on more days.
  Who can train on any day and wishes a day for the long session gets the usual days moved along
  with it (`_around`), so the hard days keep their room.
- **Wishes**: a workout the athlete never wants has a replacement with the same purpose, or is
  named as one the goal cannot do without. Variation swaps a session only for a form with about
  the same work and a similar longest block.
- **Outlook**: on course, tight or not enough, with what is reached and what the goal asks. Weeks
  missed just before the race count against it, whatever was reached before them. It is
  information; the athlete decides.
- **A long race asks weeks, not only length.** A goal can have a least number of weeks, for who
  runs already and for who starts from nothing (`least_weeks`), and its own line between tight
  and not enough (`tight_share`). Under either there is no template, whatever the growth rules
  allow. The marathon has both. **That line is for who begins.** A plan that is under way is
  judged by what the athlete can really do on the day: a goal can have a second, lower line for
  it (`tight_share_under_way`: the marathon from 120 of the 150 minutes, the 5 km from 28 of the
  40). A long brick or a long swim that was done a little shorter (`tight_share` of its length)
  still counts for tight, and so does one of the two long swims; neither counts for enough. What
  is enough can be the fullest week (`minutes`) or, when the source speaks of one, an average
  over some weeks before the race (`average`, `average_weeks`). The marathon's longest run has a
  limit in time, the same for every pace; when that is under half the distance at the athlete's
  own pace, a note with the plan says how far it is and what that means.
- **A holiday gives a new marathon plan a lower line** (`tight_share_holiday`, our own judgement).
  A goal with that line is tried a second time when no size reaches `tight_share`: with the lower
  line, and only when the same season without the holiday does give a plan. So too few hours, a
  limit or a low start never get it. A holiday is an event "not available" of at least four days
  (`races.is_holiday`); a repeating one is part of every week. Nothing else in the season changes:
  the growth, the longest run, the recovery and the taper are what they are with that holiday, and
  three missed weeks in the last eight (`missed_most`) stay too many.
  - The outlook is tight with `because = "holiday"`, and its text has what is reached and what the
    goal asks. The record of the plan keeps those numbers (`tight`) and the holidays (`holidays`),
    from which the season chart and the AI coach (`goal_outlook`) say it. When such a holiday is
    no longer in the calendar and the plan was not made again, they give the numbers without that
    reason. It is no notice.
  - A plan that has not begun is asked the whole question at every rebuild: first the ordinary
    line, then whether the holiday is all that is in the way. Nothing counts from before.
  - Under way, a plan that was tight by a holiday keeps the word, with the numbers of now, as long
    as that holiday is there and the plan is below the line of a new plan, also when it lacks more
    than it did. Below the line of a plan under way the rules for a goal out of reach hold; the
    record keeps the holiday, so the word is back when the plan is tight again. A plan that was
    not stored as tight by a holiday is never called so under way.
  - What is offered with a refusal says when the plan is then only tight by a holiday (`tight`). The
    day that is offered was itself tried. Hours are looked for on the line for a holiday too.
- **From nothing, running starts slowly.** The first weeks (`easy_weeks_from_nothing`) hold no
  strides or other fast work. The outlook says that the plan is for who can run 20 minutes
  without stopping, and names the ready-made plan of walking and running for who cannot.
- **A taper of several weeks goes down step by step**: a goal can give each week before the race
  its own share (`taper_2`, `taper_1`), for the week and for the long run.
- **Goal time**: what the athlete can do now comes with a band; what training adds is a scenario.
  The middle of race pace in the sessions is that of the goal, and for a goal faster than the
  normal scenario that of the normal scenario. Each workout with race pace says which
  (`[goal_time.words]`), with the pace in the athlete's own unit, also when it is steered by heart
  rate, and the sentence with the plan names the same pace. Without a threshold pace the sessions
  keep the heart rate of the method, so a goal slower than that gives no pace beside it. A goal time
  never adds hours. With too little known there is no judgement; an old result never takes the
  place of a recent one. A goal too far above the method's race pace does not set the pace of the
  sessions, and that is said. For a running plan the goal time of the race is read when the plan
  is made; a plan under way keeps the race pace it started with until the athlete changes the
  goal time. Steered by pace, the blocks are a share of the threshold: the workout then names no
  pace of its own, and with another threshold the share is laid again when the plan is made again. A plan stored before race pace followed a goal time keeps its pace in the same way.
  One sentence with the plan says when the goal time is easy (slower than the slow
  end of what the athlete can do now), ambitious or not realistic (faster than the normal
  scenario). The preview says it in its first line, with what is realistic and the two ways on:
  change the goal time, or go on with the plan as it is. "On course for your goal" is only for a
  goal time within reach, or for who has none. A swim time is judged from CSS: the zone the race
  is swum in (`measures.swim.race`) gives what the swimmer can do now. Without CSS, or with one
  older than twelve weeks, without a recent effort, and for a triathlon, a bike race or a trail
  run there is no prediction: the preview then says that the time was not judged, and why.
- **A week's hours target is the sum of its sessions** that count, each sport (and strength) with
  its own part, so the target and the check of it (`plan_week_hours`) count the same. The
  sessions' own lengths are the least the week takes, not the limits per session of the week
  calculation: a week warns only when the athlete puts more in it. That holds from the template's
  first week to its goal; the weeks on to a later race are the week calculation's, with its limits.

A season shorter than the template's own keeps to the same rules: race pace that does not fit in its
long run gets fewer repeats. The check then only names what the length cannot reach.

Not yet: a second main race before the goal, run-walk sessions for who
cannot run ten minutes in one go, a judgement on the goal time of a triathlon, and a screen for any of this.

### The wizard's answers

`GET /api/plan/start-answers?sport=` (`query/start_answers.py`) gives every question of the
wizard a value beforehand, for the owner only (never behind a share link) and not with plan
templates switched off. Without `sport` it is that of the builder's settings. It holds codes
and numbers; the page makes the sentences. Nothing is written.

- Per sport: `longest`, `week` and `quality` in minutes, `sessions` (how many a usual week has),
  `thresholds` by name, and `long_days` (Monday is 0; not for a swim). For all: `training_days`, `hours_max`, `strength`, `limits`.
- Each has a `value`, and in `from` where it comes from:

| `from` | Meaning | Facts with it |
|---|---|---|
| `known` | Recorded training, a stored threshold, a setting or a limit | `basis`, the period, the sessions, the date |
| `estimated` | Worked out from something else, never shown as measured | `basis` (`recordings`, `race`, `threshold`) and what it was worked out from |
| `answered` | The athlete's own answer, for as long as the plan counts it; no value is "I don't know" | `day`, and `recorded` when that differs a lot |
| `unknown` | Nothing to go on | No value |

- The longest session and the week are those the plan calculation uses. A sport that was not
  done is a known zero only when another training was recorded in that period.
- **Differs a lot** is more than the knowledge base lets that length grow in one step.
- **Hard work** is estimated from the recordings of the last 30 days against the threshold of
  that day: the longest time at threshold in one session. Less than makes a session a hard one
  in the knowledge base counts as none (`seen` holds it). "None" needs recordings that show it;
  speed alone does not, and a swim has none, so there it stays unknown.
- **Threshold pace** without a stored one comes from a run marked as a race in the last 12
  weeks, with the formula of the race predictions. A stored threshold that a device or a formula
  set is an estimate too. Other thresholds are never worked out here.
- A setting the athlete never chose is unknown: a default of the builder is no answer.
- **How often faster.** The wizard asks never, now and then or every week (`often`). `faster`
  has what each means in minutes at threshold in one session, from the knowledge base: now and
  then is what makes a session a hard one (`hard_threshold_minutes`), every week the hard work a
  week may begin with (`hard_first_minutes`). Every week is only estimated when each of the last
  four weeks had such a session.
- `steps` has per length how much it may grow in one step, so the page can compare an answer that
  is changed with what was recorded, by the same rule.
- `GET /api/plan/threshold-from-result?metres=&seconds=` gives the threshold pace a run points to,
  an estimate by the formula of the race predictions. `GET /api/plan/threshold-from-test` does so
  for a ride (`watts`, the mean power over the test) and a swim (`long_s` and `short_s`), worked out
  as from a recorded test. `result` per sport says what that test asks in the knowledge base; null
  when it has none.
- An answer in `starting_point` can say two things about its fields, per sport: `days`, the day of
  a field that was said earlier than the others, by which it gets old; and `estimated`, the fields
  that are an estimate the athlete let stand. The season starts from an estimate too, but nothing
  calls it the athlete's own answer, and the next time it is worked out again. `sessions` helps the
  athlete choose their days and tells the AI coach; the season does not read it.

### The wizard

`js/plan_wizard.js` stands on its own: no account, no archive and no request. The page hands it
the answers it starts with and the functions that keep the outcome or a threshold.

- Who answers that a usual week is 0 minutes is not asked for the longest session, faster work or a
  threshold: those follow from it, and the summary shows them to change.
- It asks only what is unknown, one question a screen; with every answer known it opens on the
  summary, where each line can be changed. A missing threshold, long day or strength choice alone
  is no reason to ask: the summary shows it.
- "I don't know" (or an empty field) is an answer: the season then starts with care.
- The outcome holds the athlete's own answers, an earlier one with its own day, and the estimates
  they let stand, marked as such. A recorded length that was not changed is left out, so the plan
  reads it itself. A setting that was cleared is null.
- An estimate becomes the athlete's own answer when they change it, or open its line and keep it.
  Keeping it, or giving the same answer, keeps the minutes that were seen.
- What is typed is kept from the first key on, per question, so a reload, a new login or
  "Previous" loses nothing. "Cancel" leaves the answer as it was.
- A threshold is saved at its own button. One worked out from a result is stored as an estimate.
  A ride or a swim has that only where the knowledge base has a test for it.

### The form

`js/plan_form.js` (Plan → Build a plan, not with the switch off) puts the wizard between the goal
and the way the plan is made. `GET /api/plan/form` has the goals and methods, each with a code
when there is no template for it (`query/plan_start.py`).

- Both ways send the same settings: `builder`, `starting_point` with `again` (the Monday the
  season starts), the days, the hours and strength. "Directly" goes through the preview and one
  commit; the AI coach reads the answers in words, with the request not to ask them again.
- Only what the athlete changed goes along: `long_days` per sport (put over the day preferences as
  they are when it is saved) and `cleared`, the settings they took back.
- On a plan under way nothing is chosen beforehand between starting again and going on.
- **`again`** makes a plan that began before that Monday start anew from the answers. It counts
  once: the build that follows takes it out of the settings, and so does applying the AI coach's
  plan. That plan leaves a record too (`by: coach`), so a later change of a setting goes on with it
  by the week calculation and no new season takes its place.
- **Only answers** (a `starting_point` without `again` on a plan that is under way) are kept and
  build nothing, so lighter weeks that wait are not stored with them. The preview and the reply
  have `answers_only`.
- **Undo** puts the settings back as well, unless they were changed since, also after going on with
  a plan and for the plan of the AI coach. The revision keeps them for that; no page, feed or tool
  shows them.
- The preview has `template`: the start, what the goal asks, the outlook, whether the season is
  new, and in words why no template fits. `first_weeks` has the sessions of the first weeks of a new
  season, and `unchanged` says that carrying it out would store nothing: then only "Go back" is
  there. When only settings change, the button keeps those and says nothing of the calendar. The season chart has one place in it
  (`data-season-chart`), and one at the end of the form, where it is read after the page; the
  form goes on when the chart does not load.
- **When the goal is out of reach** the preview has `stays.no_time`: what is lacking, `short` (what
  there is too little of by what does work: `time`, `days`, `hours`, or `mix` when it is not one of
  them alone; the heading and its sentence name that), `from` (a race on that day works), `shorter` (the distance that works on this day, with the fields of such
  a race, or for a ride its `kind`, which the form offers to choose there), `too_far` (only when a
  race a year later does not help either and the start is why, not an event or a limit) and
  `first_steps` (the walk and run plan, for who starts running from nothing). The form
  shows these as choices, none before the others, and makes nothing by itself. A later day or a
  shorter distance opens the race sheet with that filled in: the athlete looks and saves, and the
  form goes on with the same answers. "Make a plan anyway" sends `short_of_goal` along.
- **When something else keeps a template from being used** the preview has `stays.blocked`: what,
  in words, and `leave_out`, the setting that leaves it out (none when a plan cannot do without,
  such as too few hours). An event is called by its own name. With too few hours it has `more.hours`, how many the goal needs, really
  tried, and the form offers to make the plan with that many. The form offers that, or the week calculation knowingly (`builder` taken
  back, and the answers about the start with it). A plan under way that goes on is not replaced.
- **The AI coach** gets the request after the same check of the time, with the same choices. What
  a template cannot hold is no obstacle there: the coach plans around it. "Make a plan anyway"
  tells the coach that the athlete knows the plan stays short.
- **A ride asks what kind of race it is**: a time trial, a road race or a gran fondo. The distance
  does not decide that. `GET plan/form` gives a ride its `kinds`, each with its own methods, and the
  first choice: what the athlete chose before, else what the name of the race says, else the class
  of its kilometres (`[plan_bands.ride]` of `race-formats`). The form sends it as `distance`, which
  only a ride takes. With the switch off it is not read.
- **One way of counting.** The preview counts its weeks and hours as the chart does: from the first
  week to the race, a week off included, and the workouts of the plan itself. What the athlete's
  fixed trainings take on top is said beside it. Core and mobility are in the totals of a block;
  in a plan for a race, whose hours do not hold them, the line says how much they add. The list
  per week in the preview has the hours of the chart's bars (`season_chart.week_states`), and the
  week's heading in the calendar has that total too.
- **The first method** of a goal is the one the knowledge base recommends for it (`first_choice`
  in `[goals.*]`), unless the athlete chose another or has a plan for that goal.
- **For who starts out** the season chart begins with hours in the form, and says what load is
  when it is chosen. With several sports the thresholds are folded per sport, one open at a time.
- The walk and run plan opens below the goals with the training days that were answered. The
  answers stay for when the athlete comes back to the race. The preview of a plan that starts from
  nothing has the same button (`template.first_steps`).

### A block without a race

Who has no goal race chooses "Stay fit" or "Keep or build a base" in the form, and the sport. That
makes a block of twelve weeks: the base of the method in its own rhythm with a test in the last
week, and no build, peak, taper or race pace (`query/plan_blocks.py`). There is no second engine:
`[blocks]` in the article `plan-templates` lends the block to the templates as a goal, with the
sizes and key sessions they have.

| Goal | Running | Riding | Swimming | The test |
|---|---|---|---|---|
| Stay fit | Stay fit | Stay fit | Stay fit | `run_test`, `ride_ftp_test` or `swim_css_test` |
| A base | pyramidal, 80/20, polarised | Coggan, Friel, pyramidal | CSS | the same |

- **Every other method is grey**, with the reason. A triathlon has no block: its weeks follow from
  the race. The ready-made ride base and the walk and run start stay in the form.
- **In the settings** a block is a goal without a race: `goal: {none: true, block: "fit",
  until: "<Sunday>"}` with `sport`. `until` is set by the server. The plan's key holds it, so every
  block is a plan of its own.
- **No week is above the athlete's most hours without a word.** A block has no goal that asks for
  more, so what the method adds by itself stays within them. What does not fit goes in this order:
  the method's own core and mobility, strength from two sessions to one, and then the sport gets
  less than is useful or than the athlete does now. The outlook says what went. Few hours are never
  refused: the smallest block says which weeks are over them. Core and mobility the athlete switched
  on follow what the hours cover (`plan_week_hours`): when a week is longer than the hours with
  them, the outlook says how many minutes come on top. The chart in the preview names
  the heaviest week with everything in it.
- **More hours never give less training.** The largest week that fits is not always the block with
  the most training: a smaller size is taken as soon as it fits, while with fewer hours a larger
  one was made to fit, and whole workouts can fill a smaller week better. So a new block is also
  laid out for fewer hours, a quarter of an hour at a time, with the same strength and light work
  beside it. When one of those has more minutes of its sport and its outlook is no worse, that is
  the block (`plan_blocks._fullest`). A block under way stays as it was made. Strength that comes
  back with more hours can still take minutes of the sport: that is the order above.
- **The AI coach** reads the settings as the block is made from them: the method's own core and
  mobility, less what the hours left no room for, whether the plan holds a test, and no
  distance, course or taper. Of a plan for a race it reads the taper the template gave it.
- **The test** is left out when tests are off in the settings, or when the last week is too small
  for it. The plan then says so.
- **Its end is shown**: a note on the last day in the calendar, a mark in the season chart, and a
  sentence in the preview. Nothing is planned after it: what an earlier plan still has after that
  day goes, as below.
- **What an earlier plan has left** after the last day of a new one (`plan_builder.merge`, for every
  builder) is taken out with its weeks and goals after a block, and after a plan for a race when the
  race it led to is gone from the calendar. The preview says how many
  workouts that are and from which day, and an undo brings them back. Races stay, and so does what
  the athlete or the AI coach agreed on. Is that later race still there, then the season
  goes on to it: its workouts are planned again, and the preview says so and names each sport the
  new season has no more, with how many workouts go. A rebuild without a preview that the athlete
  confirmed (the app's own, a replan, a change by the AI coach) takes nothing out.
- **A strength goal the AI coach set** for a week stays at a rebuild, with a template or without. It
  goes when strength is off or the week would be longer than the athlete's hours; the preview names
  it (`coach_strength`).
- **A race inside the block**: an A race, or one on its last day, is refused with the reason; the
  form offers to go toward that race. A smaller race is planned around as in any season.

**What comes next** (`query/plan_next_block.py`) is one decision in the inbox, `next_block`. It
comes in the last week when the test is done, else on the last two days. It is tried out first (a dry run of the
change), so a yes always makes a plan.

- It proposes the same block again from next Monday. Only an A race that came into the calendar
  since the block was made, lies after it, and has a template and enough time takes its place.
  What the athlete left out of the block stays out; what else a template cannot hold is named. An
  A race for which the time or the hours are too little is named in the form beside the next block.
- A test counts when a threshold came out of it or the athlete says it was one: a workout on that
  day can be an easy one. It is compared only with an earlier test or a threshold the athlete set.
  The reason names the outcome of the test (the new threshold
  next to the one before) and what was done in the last four weeks. The new plan starts from that,
  as every new plan does.
- "Put it in my calendar" makes the plan then, as one change with undo. "Change my answers first"
  opens the form with the goal and method filled in. "No, thank you" is kept: it is asked once.
- While it waits its text and dates stay up to date, without another notice. It is taken back when
  another plan takes the place of the block, at once. It is also taken back by the daily run when
  a yes can no longer make a plan, such as a swim block without a pool; the ordinary notice then
  says that the plan runs out.
- The ordinary notice that a plan runs out stays away only for a block that has this proposal. A
  block the AI coach made, or one with the templates switched off since, ends with that notice.
- Without an answer the calendar is empty after the block. The form keeps the offer at the top. A
  new goal race is offered there half way as well, and nowhere else until the end.

## A season that is under way

The season is looked at again from what was really done: the weeks behind the athlete hold their
own sessions, and the weeks to come follow from those and from the same season. It is never made
again from scratch: that would forget the recovery weeks and shrink after every missed week.

- **Who does the plan keeps the plan**, session for session. Nearly all of a session is the
  session: from `done_share` of it on it counts as asked.
- **No cliff under that line.** Who did most of a week but not nearly all of it is between two
  athletes: the one the rule follows for what was really done, and a twin who did all that was
  asked in every week that was mostly done and missed the same weeks. What may follow lies
  evenly between what the rule gives each of them: at `held_share` of a week and below it is the
  first, from all of it (`done_share` of every session) the second. The twin is asked the
  season's own week as far as the twin may go, so the twin is the season for who keeps coming.
  The lift is at most a normal step above what the athlete's own plan laid out in the last
  `long_window_weeks` weeks: what the plan really held, not the room there was. A week that was
  missed altogether keeps its place in that window and counts for nothing, so after a gap the
  lift starts from the first weeks back. A full week after poor ones therefore gives no jump. A session that was skipped altogether is handed over as missed and
  belongs to what its week asked.
- **One rule says what follows safely.** Per length (the week, the longest session, the hard
  minutes; with three sports per sport and for all together) the season keeps what the athlete is
  good for now. Each week that follows from what it was and from what was done, read against what
  the season from the start asked in that week, and it does not get lower by doing more.
  Training that was done raises it by the normal step at most. A week that was missed, or
  mostly, leaves a share of what it was (`after_gap_shares`: one, two, three weeks ago;
  `after_break_share` after a month, and that share again for every month after it, so that
  what was held long ago says less and less), and from there each week may hold a step more
  (`after_gap_step`), counted from what was really done.
- **A week is read against what it asked.** A recovery week or a taper that was done holds what
  the load weeks before it reached. A week that asked nothing of a kind (no long run in the
  weekend of the long ride, no hard work in a recovery week) says nothing about it, so one
  skipped session weighs as one session. What the season from the start asked is the same for
  every history: two athletes are compared with the same yardstick.
- **No week above the season from the start.** A week to come holds no more than the same week
  of that season: in minutes, in the longest session, in hard work and in race pace, per sport.
  The race pace has its own comparison: the season from the start can have given up a block of
  it because the week was too hard as a whole, and a week that is lighter elsewhere now (a sport
  skipped, its hard session gone) would else keep that block. What was done
  can make a week lighter and not heavier, whether the athlete did more, skipped one kind of
  session or missed weeks. A season that is held as planned is therefore the season from the
  start, week for week.
- **A week and a longest session follow on what was really done.** The rule for what was done
  gives at most the normal step, or `after_gap_step`, above the most of the last
  `long_window_weeks` weeks (the week per sport and for all together, and the longest session),
  whatever the shorter sessions of the weekends between held. A recovery week that was done
  counts as the load weeks before it for what the athlete holds, and gives no more room than
  that: without the bound, three weeks done for 60% and a full recovery week read as a full load
  week, and the week after could be half as heavy again as any of them. The lift stays within that
  bound too: the twin counts what was asked and not what was done, so without it a week after
  sessions done between `held_share` and `done_share` could ask up to an hour more of a long
  ride than follows on the longest one done. What was done is what counts of it (`done_share`
  of a session is the session). After two missed weeks at seven and six to go and everything done since, the long
  ride goes 175 (what two missed weeks leave of 270), 95 (recovery), 210; after three missed weeks at 23 to 21 to go it goes 50
  (recovery), 50, 80, since the recovery week is then the most that was done in a month. The
  limit of the rule itself is never under what the time without the sport leaves (after a month
  `after_break_share` of what it was), so a month away does not send a
  long run back to the first steps, and a little in that month is never worse than nothing.
  What a missed week leaves of a longest session is rounded to the nearest `round_minutes`.
- **A week keeps its kind.** A recovery week stays a recovery week, also on the way back: it is
  then a share of what the athlete is good for now. The season under way has the weeks of the
  season from the start, each as heavy as it was or lighter.
- **Most of a week done** (`held_share`) holds what the season had reached for that one week.
  Who does that share of every week gets each week a little smaller, since it follows on what
  was really done: the 10 km season that starts at a week of 85 minutes and a long run of 35 is
  at 60 and 20 after ten such weeks. Towards `done_share` more and more of the season's growth
  comes with it. Who skips the long run every week sees the week stay where it was and later
  shrink.
- **More done** is no reason for more: that is an offer.
  Days off count once: that comparison is made before a limit takes its days out.
- **The week after** keeps 48 hours from the last hard or long day that was really done; the key
  session moves for it.
- **A key session counts when its hard work was done**, not its minutes. Else the ladder waits.
- **A brick counts when it was one**: first the ride, then the run, both with race pace. The
  most a run after the ride is to be (`run_minutes`) is for laying one out: a run that was done
  for longer was a brick too. The
  sessions of a day are handed over in the order in which they were done.
- **What was done goes with the session it fits.** The sessions of a sport in a week and what was
  recorded are matched all at once, by length, by recorded hard minutes and by day; parts of one
  day may together be one session. So two sessions that changed places, a session on another day or
  one recorded in parts change nothing in the plan, and a hard day is hard on the day it was.
- **Nothing known** about a week, without a watch or a sync, is not the same as nothing done.
  Whoever hands over the weeks says which of the two it is.

`tests/template_replay.py` replays whole seasons with made-up athletes who are ill, skip sessions,
come irregularly or do more. `tests/test_template_wayback.py` holds the rule by itself and checks
on whole seasons: that who did more gets no lower ceiling and no worse outlook over random
histories, that no week is above what the rule allows or above the season from the start, that
90% and more of every session keeps the season, one or two missed weeks at every moment, and
that a season held as planned stays what it was. These are tests over many seasons, not a proof.

The bound on the longest session is held by a test per sport, over steady shares, a share per
session, skipped long sessions and gaps. Whether a changed season is offered, and when, is step 6.

## A season with three sports

- **Start, growth and hard work are kept per sport.** A strong rider who hardly runs starts late on
  the bike and early in running. The week as a whole has its own limit on top.
- **Weekends take turns.** When either is a long day, the long ride or the long run goes first and
  the other is about a quarter shorter, so a weekend never holds two long days. A session that is
  still short, or behind what the season has for that week, is not shortened: it has to catch up.
- **A long session leaves room for a second one.** Who once ran or rode for long but does little of
  that sport gets a long session that leaves place for the shortest easy one beside it. A size of
  a triathlon also asks that the week of the athlete has room for both.
- **The key session goes to the other sport**: running in a week with the long ride, riding in a
  week with the long run. From the build on the long ride has a run right after it.
- **A brick is whole.** Its ride has no cool-down and its run follows at once. If one of the two
  cannot be done, neither pretends to be a brick. The last three hold race pace, in the ride and at
  the end of the run.
- **A hard day adds up over the sports.** Ten hard minutes on the bike and ten in running shoes on
  one day are one hard day.
- **Two sessions a day at most**, strength included, never the same sport twice, and one day a week
  without training. Without room for strength the least important easy session makes way
  (`strength_over`, per sport from which rank).
- **One technique, four triathlons.** The sprint, the Olympic distance and the half are made as
  the full distance is. The goal says its lengths, bricks, taper and what is enough; what the
  method does differently for it (weeks, build, key sessions) stands in
  `[methods.<method>.by_goal.<goal>]` of the article. A race pace well above easy (`hard_race`)
  counts for how fast hard work may grow. When a week must be lighter the brick with race pace
  stays and the key session gets shorter first (`before_key`), as the order of importance says,
  and becomes an easy one before it goes. A long ride or run that is still shorter than the
  distance asks goes before the key session too, so that more training never reads worse than
  less. For the same reason a long ride or run shortens the other one no
  further than what it still needs to reach the distance by safe steps. A distance can have its own `rules`: the half has a
  shorter long day. The super sprint has no template yet.
- **A recovery week is a share of the season.** Its long ride and run are a share of what the
  season reached by then, never of what an athlete who is further once did, and the check
  refuses a recovery week that asks more than every load week around it.
  Long moments of the athlete's own can leave a load week less room for training than a
  recovery week has. The recovery week then holds no more than the largest load week of its
  block, and no longer ride or run: its easy session gets shorter before it goes.
- **One swim grows until there is room for two.** For a slow swimmer two of the shortest swims
  can be more than the week may hold. Then the one that stays takes the room there is, before
  hard work, so the week grows to two swims.
- **The 48 hours hold across the week boundary**, for hard and for long days.
- **A sport keeps its place.** When a week must shrink, easy sessions get shorter first, then the
  long ride and the long run wait with growing, and only then a session goes.
- **Hard work grows in steps**, per sport. The ladder of key sessions waits for a missed one.
- **The check reads steps, never names**: a key session without hard work is a fault.
- **A test before the sport waits too long**, by its own rule (`test_weeks` of the method):
  swimming every eight weeks, riding and running every twelve. The choice looks ahead to the next
  recovery week. When two would wait too long, a swim test stands beside that of another sport,
  never on the same day or the next. A test that finds no room in a small week goes to another
  sport. None in the easy week after a long race, a race week or the taper.
- **Two lines for swimming.** `enough` is what it takes to finish; `aim` is what the plan makes
  when the week has room: how many swims, and how far without a stop before the taper. A week
  above the hours maximum holds what is enough (`lean`), and so does a week in which
  riding, running or strength would hold less for it. A plan that stays under the aim says so with the reason:
  the hours, the days or the time. A plan stored before the aims is made again without them
  (`aims` in the record).
- **Ride by power or heart rate, swim by the swim threshold**; both by feel without a threshold.
- **Enough** asks more than one long session: hours, long ride, long run, two long bricks, two
  long swims without a rest, and how often each sport comes. Weeks missed in one sport count.

## Check and store: one route

1. Make the whole new plan as a candidate.
2. Lay limits, the athlete's own changes and preferences over it.
3. Check the whole result, not only what changed.
4. Look whether the stored plan changed meanwhile.
5. Store plan, decision and setting in one transaction, or nothing.
6. Only then calendar, watch and texts.

The check asks: whole weeks and groups, the stimulus really in the steps, the method's own
split, growth and room, the athlete's days and limits, nothing changed outside the change, and
the goal (on course, tight, or not reachable like this). It guards what the app makes. What the
athlete does by hand is stored, with its cost named once.

## A plan from a template

`query/template_season.py` connects the templates to the plan builder. Templates are on, unless the
environment variable `VIBESYNERGY_PLAN_TEMPLATES` is `0`; a plan comes from one when the builder
setting is `builder = "template"`, which the plan form sets. A plan the week calculation made stays
with it, also in a rebuild, until the athlete makes a new plan in the form. The ready-made plans
for 10 km and the half marathon are not offered beside the form (`ready_plans.offered`); one that
is in the calendar stays and can be undone. With the switch off the setting does not exist and the builder does what
it did: `builder` in a change of settings is an unknown setting like any other, and a choice
that was stored while the switch was on is not read and not stored again. A plan made from a
template stays as it is when the switch goes off, and can be moved and skipped; the next whole
rebuild calculates its weeks, and that revision says why (`template_off`). After that the plan
stays with the week calculation, also when the switch goes on again. A run step in % of
power gets a power target on the watch, and passes the plan check, only in a workout that a
plan template made; any other run keeps such a step without a target, as before.

- **Asked first.** The builder asks for a season from a template and gets one in its own shape,
  or the reasons why no template fits; then the week calculation builds the plan. The size is the
  biggest that fits the athlete's start and their most hours a week. Whatever built the plan, it
  goes the one route of check and store.
- **When in doubt no template.** Another goal or method than there is a template for,
  another main (A) race before the goal, a race block that does not fit, a
  triathlon without any pool, a rhythm without recovery weeks, a calm
  start, fewer hours than the smallest size asks (only hours the athlete gave: those of the plan
  there is are no limit here; the week calculation does go on from them) or a template with faults: each has a code and none
  is half supported.
- **What stands in the way is the athlete's choice.** A new plan with answers about the start
  (`starting_point`) for a goal and method with a template is not handed to the week calculation
  when something else does not fit: that one does not know the answers. The athlete leaves it out
  or takes the template back. `leave_out` holds the goal it is about and the codes; another goal,
  date or method, or something new, asks again. It stays in the settings, so a later rebuild of
  the plan goes on with it, and the notes of the plan name what it does not count on. A race, an
  event or a fixed moment stays in the calendar; a setting stays as it is. What a template can
  hold, but takes the room the goal needs, is asked in the same way, and then left out of the
  season. All that is in the way is named at once, and no more than it takes: each way out is
  really made as the plan it gives, with the same settings (`_Maker._in_the_way`), so who
  follows the advice never gets a second refusal. When leaving it out is not enough, because of
  too few hours or too little time, that is named with it and leaving out is not offered.
  A season that does not build up well (`faults`) gets the same tries, and then one training day
  more and a later race. Where nothing works, one sentence says so; the fault itself is only in
  the log.
- **Not enough time is an answer.** When there is a template for the goal and the method and the
  season does not reach the goal, no plan is made, not by the week calculation either: that one
  would fill the same weeks with harder work and not say so. The athlete reads what is lacking and
  what does work: from which day a race of this distance has a plan, and the longest shorter
  distance that has one on this day. Both were really made with the athlete's own days, hours and
  start. When fewer training days than the smallest plan has, or too few hours, are what stands in
  the way, `more` says how many it takes, and from which day when it is a later race too; for a triathlon the shorter one is the distance with the longest ride that works. The
  athlete can choose a plan that stays short of the goal: the setting `short_of_goal` holds the
  goal it is about (the refusal has it), so another goal or date asks again. It counts for one
  plan: the build takes it out of the settings, and starting again asks again. A plan that has not
  begun is made anew at a change of a setting with the same choice, unless the goal now clearly
  lacks more. The notes of that plan, its preview and the season chart (`short`) say what the goal
  lacks.
- **Mobility and core come next to the training** (`query/template_life.py`). They are placed by
  the week calculation's own functions, with the frequency, days and rotation of the workout
  method: on a day with an easy session and without a hard one, after everything else has its day.
  So no training moves or goes for them, they are no part of the hours, and the outlook is the same
  with and without them. A week that has room for fewer says so in the notes. Switched on under
  way, only they are added.
- **Other races** (`query/template_races.py`). A B or C race before the goal takes its place in
  the season; a race without a priority counts as a C race. What it asks are the values of the season
  method (`[races.B]`, `[races.C]`), read by the week calculation's own functions.
  - *Every race*: no training on its day, no key, long, test or strength session on the easy days
    before it and in its recovery days, and never within 48 hours. A race that takes as long as the
    long session of its sport is that week's long session. After a race longer than
    `recovery_week_over_minutes` comes a recovery week, easy only and without a test, and the
    rhythm starts again there; what that costs in later weeks is named as the shifted rhythm, not
    as recovery. No easy run or ride gets longer for what a race takes out.
  - *A B race*: its week keeps `week_hours_share` of its minutes and at most one hard session per
    sport. Nothing moves to another day: what cannot stay goes. The day before it is short. A
    long session on one of its easy days goes too and is named; that day has an easy one at most. In a
    triathlon plan the long swim, which is easy and one of the few without a stop, goes only for a
    race with swimming in it.
  - *A C race* is a training: it takes the place of the key session of its sport, and that session
    comes back a week later. The long session keeps its length and moves to a free day. In a
    triathlon plan a race without a key session of its own sport takes the other one on land, and
    a race with running so soon after the brick takes the run of that brick.
  - *An A race just before the season* gives its recovery weeks (`[races.A] recovery_weeks`) first.
  - *A shorter triathlon on the way to a longer one* is a long ride with a run right after it at
    race pace: from `race_minutes` it counts as one of the long bricks. Its week holds no long swim,
    which is known from the start, so another week takes that over. A plan that is tight and would
    be on course without the races says that they are the reason.
  - The outlook counts what the races take, and an `average` of weeks counts the minutes of the
    races in the plan's own sport. When a new season reaches its goal without them and not
    with them, the reason is `race_between`, and the week calculation builds the plan.
  - *Every session that makes way is named*, as long as it was: the season is laid out without the
    races too, and each key, long, test and brick session that is in that one and not in this one
    is in the notes.
  - *A race after the goal*: the template ends with its goal, and the weeks after it are those of
    the week calculation, up to the last race.
  - Added, moved or taken out under way, a race changes the weeks around it at the next rebuild.
    The races of the weeks behind stay in the season from the start, so they never read as missed.
    A key or long session that moves to the day of an easy one the athlete skipped is still there.
- **Events and fixed moments** (`query/template_events.py`). An event is read with the week
  calculation's own functions and the kinds of the season method, so a day off is off in both.
  - *A day off* (a holiday, a trip, the rest after it) has no training. In a week with other days
    left, the key and long sessions move to a free day and the easy sessions of the days off go, so
    the other days get no fuller. A session with no day left goes and is named. A week without
    any day to train is a rest itself (`template_events.rhythm`, as `missed_is_recovery` in the week
    calculation), so the recovery weeks around it are laid again: never right beside a week off,
    never with more load weeks in a row than the method has, never as the last week before the
    peak (unless a method with three load weeks in a row has its own there), and as near to the method's own places as that leaves. A test moves along, each to a
    recovery week of its own. The weeks behind keep the kind they were stored with, also when the
    event goes, and the recovery weeks to come are laid after them. What the week off costs counts
    as missed: the weeks after it build up again. After a hard day the day after it stays easy, and
    no hard session is within 48 hours of it.
  - *A fixed moment* is the athlete's own training: it keeps its day, length and load, and counts
    in the hours and in the build-up. It takes the place of a session of its sport: an easy one
    first, so no hard session goes for an easy or moderate moment: in a small week the long
    session gets shorter first, down to an easy one, and then the key session has fewer repeats.
    In a triathlon a long session that is still behind what the distance asks does not wait for
    that: then the key session makes way, and a long one that got shorter for a key session that
    had no room in the end gets its minutes back when no other sport loses any. Beside a moment an easy run may be the
    shortest there is (20 minutes): without it the week stays a few minutes short of one more
    run, every week again. The long ride with a run after it takes a day without a moment, and
    the long swim without a stop is the last swim to go, also in the last weeks of a season with a
    week off. A long swim that is just too long is swum 100 m shorter, not left out.
    The easy run with strides of the first weeks stays, as it opens the way to hard running.
    One as long as the long session takes the place of the long session, and the race pace of
    that one goes in the key session of the week; otherwise the long session moves off its day.
    Beside a moment longer than the size's first long run (`long_from`) it keeps a day between
    them while one is free. A moment adds to the week no more than its own minutes, and nothing
    in the taper (triathlon), and brings no session that the week has no room for without it. One
    much shorter than the easy session it stands for leaves the rest of that one as one easy
    session on a free day, so the week and the long session keep their length. A club swim is
    never the long swim of a swim goal: how far it goes without a stop is not known. A hard
    moment takes the place of general hard work (the second key session when the week has two), and never of the
    work of the race itself: a session at race pace goes on another day, and without a day its
    blocks go in the long run (not in a long swim, which has no race pace). A strength moment stands for a strength session. An optional moment holds nothing.
  - What makes way is found by comparison with the same season without events and moments
    (in a triathlon with the recovery weeks where a week off or a long race puts them, and as it was planned, not
    as it was done), so every key, long, test and brick session that is gone is named with why.
  - In the last weeks (`enough_weeks`) the outlook counts the sessions at race pace that the
    moments leave. One that had no room makes the season tight (`missed_tight`); more than that,
    with less than `tight_share` left, and the season does not hold its goal.
  - A new season that lacks something in one size is tried in the smaller ones first. What keeps
    it from its goal in all of them is the reason (`fixed_moments`, `events`). Then no plan is
    made: the athlete reads what the season lacks and what does work, and chooses to leave it out
    or to take the week calculation. That one never takes over without a word. What does work is
    only what was really made (`_Maker.beside`): one training day more, with how many that makes,
    and a later race, with its day. When leaving out the moments or the events alone is not
    enough, both are named.
  - A long swim that the plan had in a week off, or that had no room, moves to another of the
    last weeks when too few are left (triathlon).
  - Added, moved or taken out under way, both change the plan at the next rebuild, from the week
    after the running one. A moment new in the running week changes nothing in that week. A day
    off new in that week leaves the long and hard sessions on it when the week stays as it is
    stored; the notes then name them. A race or a day off new in that week that takes a long or
    key session out of it is named too.
  - In a taper a moment longer than the session it stands for costs no session: the shortest easy
    one stays while the week is at most `taper_most_share` of the heaviest (run, ride and swim).
- **Strength without an answer** (`Start.strength_open`, one sport): when `strength` is not among the
  settings the athlete chose, a week that asks less than `strength_twice_minutes` of the sport has
  strength once. A chosen answer stays: the method's number, or none.
- **Race blocks** (`query/template_blocks.py`). A B or C race in a sport the season does not train
  gets that sport's training, as the week calculation makes it from `[blocks]`. It takes at most
  `max_borrow_share` of the hours the athlete has in that week, the same hours as in the week
  calculation: they rise from the training of the weeks before the season (kept in the record as
  `begin`) to `hours_max`. Without a most the athlete gave, it is that share of the plan's own
  week (at least `hours_min`, when given), and the notes do not ask for more hours. The easy training lends the minutes: no key or long session goes, but
  the long one can be shorter in a smaller week. Its sessions come last, not beside a key or long session while another day is
  free, and the week keeps its day off. Its hard session is `hours_between` away from every hard day
  of the template, also over the end of a week; without such a day it is an easy one. Its sport has hours and a
  weekly target of its own; a swim on a day without a pool is left out and comes back with the
  pool. A block that asks more than its share gets what fits, and
  the notes name the choices, as in the week calculation. When a new season reaches its goal
  without the blocks and not with them, the reason is `race_blocks`.
- **The athlete's rhythm and taper** (`plan_templates.adapted`). A chosen rhythm or taper changes
  those values of the template and nothing else, within what the season method has.
  - *Rhythm* 2:1 gives a recovery week every third week. After a change under way the weeks behind
    keep the rhythm they were stored with, so none of them reads as half done.
  - *Taper*: its weeks count the race week, and the setting's help text says so. A shorter one
    leaves out the first weeks of the template's taper. A longer one starts earlier: a running week more has the key session of the
    template's first taper week, a triathlon week more that of the peak, and a share of a full
    week as in `[races.A] taper_shares`.
  - When a new season reaches its goal with the template's own values and not with the chosen
    ones, the reason is `rhythm` or `taper_weeks`, and the week calculation builds the plan.
- **A trail race** has the season of its distance, as in the week calculation. A goal time for it
  does not move race pace: the predictions are for the road.
- **Agreements and equipment are held.** Agreements about exercises, exercises without the
  equipment for them, swim drills and the length of the pool work as in any plan: the workout is
  written with what the athlete wants and has. Without a power meter the ride takes the next
  measure, and a test of power becomes an easy ride of the same length. The swims of a period
  without a pool are left out and come back with it; what is left gets no heavier, and the
  outlook counts them as missed.
- **A workout remembers how it was made.** Its stamp holds the sport, the measure, the race and
  the shift of race pace. `method_for` gives the workout method for a stamp, and everything that
  builds, checks or recognises a stored workout again uses it. So a new threshold, a limit or
  another language keeps the same blocks in the same measure, and a workout of the week
  calculation goes as before.
- **The plan check reads what a move can break.** On a plan from a template
  `vibesynergy_plan_check` leaves out the rules that measure by the season method's pattern, and
  names them. It keeps the rules about days (`plan_checks.ANY_BUILDER`): two hard sessions on one
  day, hard days closer than `hours_between`, hard work close to a race or a test, a day of rest.
  Which session is hard follows from the template's own rules: a short set at CSS pace is not, and
  the two parts of a brick are one.
- **A plan keeps its builder.** The revision that stores a plan records, in the same transaction,
  which builder made it and, for a template, the method, goal, size, first week, measures and the
  athlete's start. A plan that is under way is made again from that start, with the weeks behind
  the athlete as they were really done. Undoing the revision takes the record with it. A plan from before there were records
  counts as made by the week calculation.
- **Not known is not the same as not done.** A day counts as planned only when nothing at all
  is known of it or of any day after it: no training of any kind, no daily value, and no
  successful reading of a source of activities after that day. An empty week with training or
  such a reading after it was missed, also for who has no watch that gives daily values. The
  reading is counted a day short, because it is stored without the athlete's time zone.
- **Hard work is read from the recording**: the minutes above easy, by the heart rate or, on the
  bike, the power, against the athlete's own threshold of that day. Heart rate lags, so its
  minutes count for a little more (`heart_rate_shows`), and the top of easy is still easy
  (`hard_from`). Power is averaged over a minute, and no power is recorded too: that is coasting.
  Speed can only add to that, for a hill makes it low. Minutes that neither heart rate nor power
  recorded count as hard. What was shown counts in full, also after a short warm-up. Without such a recording
  or a threshold, in the water, and when the hard steps are hardly above easy (the race pace of a
  full triathlon), it is not known, and the session counts as done for the minutes it took.
  Hard minutes a recording shows above the work that counts, in an easy session or in training
  besides the plan, are no work of the plan: they make that day a hard one for the room the
  next hard session needs, and nothing else.
- **A threshold that looks too high** is said, and never blocks. When every key session of a sport
  that was done for its full time at the present threshold counts as easy by its recording, the
  preview says that the next ones stay smaller and that the threshold needs a check.
- **The running week** counts what was done of it, and for the days still to come at most what
  follows from the weeks before it. The stored week can be too much after missed weeks, and it is
  not done yet. For who does the plan that is the stored week itself.
- **A session done on another day** counts on the day and at the time it was done. A recording
  that goes on over midnight where the one before it stopped is the same training, on the day
  it began. A week with more sessions of one sport than can all be weighed against each other
  (more than ten) is matched by the most promising ways only, so it never takes long.
- **A part is no new plan.** A replan of some days, or of one kind of session, is made by the
  builder of the whole plan and records nothing. When the choice for a template is taken back,
  the next whole rebuild goes to the week calculation and says so in the record. Choosing it
  again goes on with the template from the start it had, with the weeks behind as they were
  done; when a template cannot make the rest of the season, the choice is refused with the
  reason. A plan the week calculation made keeps that builder, also at a replan before its first week:
  only the athlete moves one that has not begun to a template, by choosing the template after it
  was made. The other way round too: a plan from a template that has not begun stays, with the
  reason, when a template can no longer hold it; only a limit still makes it again. Undoing
  either revision gives both back, the plan and the choice. Taking it back is the builder setting
  set to nothing (`null`), and like any other setting it is refused when the plan it leads to
  would not hold the goal.
- **Another date for the race** keeps the season: its first week, the athlete's start and what was
  done. Only the weeks to come are laid out towards the new day. After the race the same goal is a
  new season.
- **Whole or not.** When a plan from a template that is under way can no longer be held by a
  template, or would not reach its goal any more, it stays as it is and the athlete reads why and
  what helps. A setting that causes this is refused before it is saved. A race or an event is
  saved, as always, and named at the next rebuild. A season that is tight is stored, and its notes
  say what is short. The check of the goal asks no more than that judgement: a brick less is tight,
  so the plan is not refused for it.
- **Safe, and within reach, are two questions.** What the weeks to come may hold follows from
  what was done, whether or not the goal can still be reached. When it cannot, the app stores
  nothing by itself, and it does not leave the athlete with the old weeks in silence either: it
  says plainly that the goal is out of reach and what it lacks, and the weeks that follow on
  what was done wait as one proposal. A look at what a rebuild would do proposes nothing.
- **The proposal of lighter weeks follows the plan.** Every build of the whole season looks at
  it. While the goal stays out of reach, the proposal that waits is brought up to date with what
  the goal lacks now. When a season can be stored again, after training or with another goal or
  date, it is taken back; after a limit the reason says that the limit made the weeks again
  from what was done. When the plan stays for another reason (a race added before the main
  race) nothing changed, and the proposal waits on. One that is being decided at that moment
  is left to that decision; a claim older than the 15 minutes after which it lapses is none.
  At most one waits, also when two builds run at the same moment:
  looking and writing are one transaction that starts with the write lock. An open proposal of
  somebody else to make the whole season again makes way for it, because it could not be
  carried out. Taking back and making way are decisions like the athlete's own, with an entry
  in the log, and the proposal holds the reason in the athlete's language. When the athlete was
  approving that other proposal at that moment, the answer says that it is closed and what
  waits in its place. A proposal for a part of the season is another question and stays.
- **A yes makes the weeks of that moment**, from what was done until then; when the goal is
  within reach again that is simply the season. Stored short of its goal, the plan's record
  holds what the goal lacked, and later builds go on from what is done without asking again,
  until the goal clearly lacks more.
- **A no is remembered for the plan and its goal**, not for the exact numbers: the question
  comes back only when the goal clearly lacks more (more weeks missed, or the least that is
  reached of what the goal asks under `done_share` of what it was), or when the goal or its
  date changed. The settings are never locked: a setting the athlete changes, while the
  proposal waits or after a no, stores the weeks that follow on what was done, and the preview
  and the notes of the plan say in one sentence that it does, and what the goal lacks. A
  proposal that waited is then closed as overtaken by that choice, with its log entry. By
  itself the app only ever proposes, and only the app: a replan proposal of anybody else with
  the lighter weeks is refused, and one that is there all the same is carried out without them.
- **The running week is stored lighter too** when its days still to come ask more than follows
  on the weeks before it, together with the weeks after it. Per sport those days get the sessions
  the season has for them now: never more of them, longer ones or more hard work than was
  stored, with easy sessions where the hard work was done already or a hard day has just been.
  A lighter week can have fewer sessions than the stored one. What was done, and the session of
  today, then takes its own place in it first; a skipped one only what the days to come leave. A
  session whose day is gone goes to a day still to come, as an easy one, so the weekend keeps a run.
  Today, what is behind, own edits, agreements, strength and a sport that still fits stay as
  they are stored, and the hours of the week follow its sessions. A replan of a part, or from a
  later week, leaves the running week alone. The lighter weeks are not offered through MCP.
- **A limit always holds.** It rebuilds the weeks after it step by step, whatever else is in the
  way: what a template cannot hold is left out and named, also when the goal is out of reach. Only
  when no template can be made at all does the week calculation make the weeks.
- **Fewer hours under way**: the plan goes on in the biggest smaller size that stays within the
  maximum. When none does, it takes the smallest that still reaches the goal and names the weeks
  above the maximum. More hours later do not make it bigger by themselves.

## Building order

| Step | What | Done when |
|---|---|---|
| 0 | Product rules, definitions, list of pairs | No rules that contradict each other |
| 1 | Check on the whole result, one route to store | The faults the reviews found are caught |
| 2 | Assembler and card, with the half marathon, pyramidal, middle size, in every measure | Green card, seen by the maintainer |
| 3 | Entry, growth, preferences, limits, goal time | A beginner and an experienced athlete both get a good plan |
| 4 | Beginner 10 km, full triathlon | Same technique for simple and complex |
| 5 | Replayed seasons, then live for new plans | Every trial green and the maintainer's yes |
| 6 and on | Adapting, the AI's choice, the other methods, the old week calculation out | Per step |
