# Event kinds: what each event does to your plan

## What this is
An event that is not a race has a kind. What that kind does to the load of your week is coaching content and is kept here, not in the code. VibeSynergy reads this article for every event (`effect` in `vibesynergy_events` and `vibesynergy_races`) and the AI coach follows it when it adjusts a week around an event. Saving an event does not change the plan itself: the athlete asks the AI coach to adjust the weeks around it, through a plan draft with a preview. Changes go through `vibesynergy_kb_propose_change`.

The kinds:
- **Workout** (`workout`): a training of your own at a fixed moment in your calendar. The item itself does not count as load: the linked workout decides the load and whether it is a hard day. Without a workout (still to be added) it does not count.
- **Training camp** (`camp`): a few days with a lot of training. The camp's sessions are the planned sessions of those days; the camp does not count again on its own.
- **Tocht** (`tocht`, a long non-race outing): not a race, but a big effort (a long walk, ride or run). No other training on the day itself (`[events.tocht]` in `season-method`).
- **Group training** (`group_training`): you train along as a participant in a group.
- **Coaching a session** (`coaching_session`): you are the trainer; you move along easily. Load: moderate (`moderate`); an estimate beforehand, the measured load afterwards.
- **Unavailable** (`unavailable`): you are not scheduled on those days.
- **Note** (`other`): only a note in your calendar; it does not count towards load and changes nothing in the plan.

Races (A, B, C) are in `season-method` (`[races]`).

## Shape
Per kind a table `[kinds.<kind>]`:
- `load` (`easy`, `moderate` or `hard`): how heavy the event itself counts as load, for the week's load and its spread. Without `load` the event is no load by itself (if it carries a training, that counts).
- `hard_day` (`true` or `false`): whether the event is one of the hard days of the week (`hard_days` of the method).
- `day_after` (`normal`, `easy` or `rest`): the day after as usual, without hard training, or rest. For an event of several days this is the day after the last day.

A repeating event learns from itself. The table `[learning]` says how:
- `kinds`: the kinds that learn (a group training and coaching a session; a one-off event keeps the estimate of its kind).
- `window`: from how many of the most recent times done (with an activity linked on that day) the next times take their estimate: the average of the measured load.
- `easy_below` and `hard_from`: load per hour below which the estimate is easy and from which it is hard; moderate in between.
- `rpe_easy_to` and `rpe_hard_from`: the same for the RPE entered (1 to 10), for a time without a measurable load.
The athlete can set the estimate of one series to easy, moderate or hard (the event's `load`, for example a Pilates class lighter than a running group); once there are times done, the learning adjusts it.

Whether there are planned sessions on the days of a kind is set by `season-method` (`[events.<kind>] train`). If a rule is missing, VibeSynergy names it (`rule_missing`) and the AI coach does not decide on a number of its own.

## First values
Interpretation, no source of its own: a tocht is a long, hard day like a long training or a C race; coaching a session is moving along easily; a group training is an ordinary training of moderate weight. Adjust to the athlete's experience.
