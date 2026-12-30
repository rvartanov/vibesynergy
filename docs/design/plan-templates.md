# Plan templates

Status: steps 0 to 4 of the building order are approved. `query/plan_templates.py` makes the
running templates (10 km and half marathon, pyramidal) and `query/triathlon_templates.py` the full
triathlon (Friel), each in three sizes and fitted to an athlete; `query/goal_time.py` judges a goal
time. Nothing here changes a plan until the maintainer has seen it.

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
| A distance of the athlete's own | the nearest profile by expected duration | No profile per kilometre |

A plan that runs now stays as it is. Until a pair has a template the current builder serves it,
so nothing disappears before its replacement is there.

## The athlete's own start

A template counts back from the race, so a later start means fewer weeks, not a squeezed season.

- **Size** follows the days the athlete has and what they already do, not what they wish.
- **Growth** starts from the longest session of the last 30 days and the usual week of the last
  four. Each load week holds at most 10% (or a few minutes) more than the last four weeks held.
  That holds for every session, not only the long one, and for every kind of week. After a month
  without the sport it starts again at half, with strides first, also when the race is near.
- **Hard work** starts at the rung that follows on what they did. Who did nothing faster starts
  with three weeks of strides. That is asked, not guessed from the data.
- **The long run fits the goal**, not the longest run ever: at most the longest of the size, and at
  most half of the week as it comes out, so that running often and the first strides have a place.
  Who hardly runs builds up from two short runs a week, and a season that stands still is a fault. It gets shorter
  before a load week holds fewer runs than a recovery week.
- **A week that is too small** for its hard work gets less of it: first the second key session
  goes, then repeats. The easy share is never what gives.
- **Days**: the hard days keep 48 hours between them on the athlete's own days. Without room for
  a hard day there is none, and the outlook says so. A long day the athlete wishes counts only
  when it is one of those days.
- **Room before the race**: the same 48 hours hold before the race, over the week boundary too, for
  every hard session, long day and strength. A key session moves to a day with room, or goes.
- **Limits** that pause the sport take those days out of the week as it was planned; the next hard
  session waits. What is left gets no longer or harder for it, in that sport or another. Limits on
  exercises keep working in the workout library.
- **Wishes**: a workout the athlete never wants has a replacement with the same purpose, or is
  named as one the goal cannot do without. Variation swaps a session only for a form with about
  the same work and a similar longest block.
- **Outlook**: on course, tight or not enough, with what is reached and what the goal asks. Weeks
  missed just before the race count against it, whatever was reached before them. It is
  information; the athlete decides.
- **Goal time**: what the athlete can do now comes with a band; what training adds is a scenario.
  Race pace in the sessions follows the goal, never faster than the normal scenario. A goal time
  never adds hours. With too little known there is no judgement; an old result never takes the
  place of a recent one. A goal too far from the method's race pace does not set the pace of the
  sessions, and that is said.

A season shorter than the template's own keeps to the same rules: race pace that does not fit in its
long run gets fewer repeats. The check then only names what the length cannot reach.

Not yet: other races during the season, fixed moments in the week, run-walk sessions for who
cannot run ten minutes in one go, a goal time for a triathlon, and a screen for any of this.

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
  `after_break_share` for longer), and from there each week may hold a step more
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
- **A longest session follows on what was really done.** The rule for what was done gives at
  most the normal step, or `after_gap_step`, above the longest of the last `long_window_weeks`
  weeks, whatever the shorter sessions of the weekends between held. The lift comes on top of
  that, after weeks between `held_share` and `done_share`, so a longest session can be more than a step above the longest that was done. Measured over
  a few hundred made-up seasons (steady shares, random shares, skipped kinds of session, one
  and two gaps): 6 minutes at most for the long run of a 10 km season and 16 for a half
  marathon; for the full triathlon about 20 minutes for the long run, 15 for the long swim and
  55 for the long ride. The largest are after weeks of which most but not nearly all was done. After two missed weeks at seven and six to go and everything done since, the long
  ride goes 135, 95 (recovery), 175; after three missed weeks at 23 to 21 to go it goes 50
  (recovery), 85, 115. The limit of the rule itself is never under what a month
  without the sport leaves (`after_break_share` of what it was), so a month away does not send a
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
  When that cannot be known it counts as done.
- **A brick counts when it was one**: first the ride, then the run, both with race pace. The
  most a run after the ride is to be (`run_minutes`) is for laying one out: a run that was done
  for longer was a brick too. The
  sessions of a day are handed over in the order in which they were done.
- **Nothing known** about a week, without a watch or a sync, is not the same as nothing done.
  Whoever hands over the weeks says which of the two it is.

`tests/template_replay.py` replays whole seasons with made-up athletes who are ill, skip sessions,
come irregularly or do more. `tests/test_template_wayback.py` holds the rule by itself and checks
on whole seasons: that who did more gets no lower ceiling and no worse outlook over random
histories, that no week is above what the rule allows or above the season from the start, that
90% and more of every session keeps the season, one or two missed weeks at every moment, and
that a season held as planned stays what it was. These are tests over many seasons, not a proof.

Open: the twin is a count of what was asked and not of what was done, so between `held_share`
and `done_share` a week can ask more than a step above the longest session that was really
done; how much is measured above and held by a test for the long run, not for the long ride.
Whether a changed season is offered, and when, is step 6.

## A season with three sports

- **Start, growth and hard work are kept per sport.** A strong rider who hardly runs starts late on
  the bike and early in running. The week as a whole has its own limit on top.
- **Weekends take turns.** When either is a long day, the long ride or the long run goes first and
  the other is about a quarter shorter, so a weekend never holds two long days. A session that is
  still short is not shortened: it has to catch up.
- **The key session goes to the other sport**: running in a week with the long ride, riding in a
  week with the long run. From the build on the long ride has a run right after it.
- **A brick is whole.** Its ride has no cool-down and its run follows at once. If one of the two
  cannot be done, neither pretends to be a brick. The last three hold race pace, in the ride and at
  the end of the run.
- **A hard day adds up over the sports.** Ten hard minutes on the bike and ten in running shoes on
  one day are one hard day.
- **Two sessions a day at most**, strength included, never the same sport twice, and one day a week
  without training. Without room for strength the least important easy session makes way.
- **The 48 hours hold across the week boundary**, for hard and for long days.
- **A sport keeps its place.** When a week must shrink, easy sessions get shorter first, then the
  long ride and the long run wait with growing, and only then a session goes.
- **Hard work grows in steps**, per sport. The ladder of key sessions waits for a missed one.
- **The check reads steps, never names**: a key session without hard work is a fault.
- **One test per recovery week**, a different sport each time.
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
