# Templates: from method and goal to a whole plan

## What this is
A template is a whole season for one method, one goal and one size (hours a week). The app puts it together from these values and checks it before anyone uses it (`docs/design/plan-templates.md`). The code only knows the structure; every coaching value is here.

Templates are not used for plans in the app yet.

## Effort and measure
A template fixes the **effort**: recovery, easy, tempo, race pace, threshold or fast. Only when the workout is made does it become a target in **pace, heart rate or power**. So the plan does not change when someone changes the measure.

- All values are percentages of the athlete's own threshold in that measure.
- Heart rate lags. Short fast parts therefore go by feel when heart rate is the measure.
- The load follows from the effort, not from the measure. So the same workout always counts the same.
- Running power only compares with a threshold from the same meter.
- With a goal time, race pace comes from that time, but never faster than what is feasible.
- Without a threshold in a measure the workout goes by feel (RPE).

## Where it comes from
- 10 km pace (99 to 102%): the same calculation, for runners of about 40 to 75 minutes.
- Full triathlon: long bricks from `evidence-brick-training` (BRICK-2), fuelling practice from `evidence-long-course-fuelling-pacing`. Race pace on the bike (65 to 75% of FTP) comes from `workout-method`. The hours, the lengths, the long ride and long run taking turns, and what is enough are practice and judgement.
- Riding by heart rate: the conversion `[ride_power]` in `workout-method`.
- Half marathon pace (95 to 98% of the pace you can hold for an hour): calculated with the formulas of Daniels and Gilbert, for runners of about 1:18 to 2:20 hours.
- Threshold by heart rate: Friel. Power: an interpretation of the five zones in `workout-method`. Other bounds: interpretation.
- Intensity distribution: `evidence-intensity-distribution`. Taper: `evidence-tapering`. The layout of the week, the minutes and the limit for a hard day are practice and judgement, not proven numbers.

## Shape
- `[efforts]`: what each effort counts for. `[measures.<sport>.<effort>]`: the target per measure.
- `[steps.<workout>]`: the effort per step. `[workouts]`: extra workouts for templates.
- `[goal_time]`: how a goal time is judged. The gain per 12 weeks is judgement.
- `[rules]`: limits for every template. `[goals]`: what a goal asks, per size. `[methods]`: how a method trains.
- Key sessions are written as workout, repetitions, minutes (swimming: metres). Weeks count back from the race.
- Who does not do the sport at all (a zero, which is not the same as not given) begins with the first steps in `[rules]` and never with the first week of a template as if it were done. The plan is complete and the outlook says that this is no plan for a first run (`from_nothing`, tight at best).
- An easy run with strides is a third of the week long, at least 20 minutes, and in a load week at most 10 minutes longer than the shortest easy run (`[rules] strides`). Practice and judgement.
- A triathlon week is written as day, sport, role and rank (1 matters most).

## For whom
- The 'small' size of the full triathlon is for finishing it, for someone who already swims, rides and runs regularly. Starting from nothing takes most of a year; the outlook says so.
- What is not known starts with the first steps of a beginner, per sport. So does a sport the athlete does not do at all, and the outlook says so per sport (`from_nothing`).
- The shortest technique swim always fits, also for someone who swims little and slowly: swimming begins there and grows from it.
- In a short week every sport stays in. The long ride and the long run then wait with growing.
- Hard work grows in small steps per week. A missed key session moves on to the next week.
