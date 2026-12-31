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
- With a goal time, race pace comes from that time, but never faster than what is feasible. A goal time that is easy, ambitious or not realistic is said. For a triathlon a goal time is not judged yet.
- Without a threshold in a measure the workout goes by feel (RPE).

## Where it comes from
- 10 km pace (99 to 102%): the same calculation, for runners of about 40 to 75 minutes.
- Full triathlon: long bricks from `evidence-brick-training` (BRICK-2), fuelling practice from `evidence-long-course-fuelling-pacing`. Race pace on the bike (65 to 75% of FTP) comes from `workout-method`. The hours, the lengths, the long ride and long run taking turns, and what is enough are practice and judgement.
- Riding by heart rate: the conversion `[ride_power]` in `workout-method`.
- Half marathon pace (95 to 98% of the pace you can hold for an hour): calculated with the formulas of Daniels and Gilbert, for runners of about 1:18 to 2:20 hours.
- Threshold by heart rate: Friel. Power: an interpretation of the five zones in `workout-method`. Other bounds: interpretation.
- Intensity distribution: `evidence-intensity-distribution`. Taper: `evidence-tapering`. The layout of the week, the minutes and the limit for a hard day are practice and judgement, not proven numbers.

### Sprint, Olympic and half triathlon
The structure is that of the full triathlon. What differs per distance, and how sure it is:

- **Key sessions**: in the build the length of the repeats follows Friel's intervals per distance: 3 minutes for the sprint, for the Olympic distance 6 minutes running and 8 on the bike, for the half 12 minutes running and 20 on the bike. Their number grows. A coach's method, not a trial. Different from his: the small sprint does the 3 minutes at the threshold and not above it, since that size is for beginners. A week with little room gets fewer or shorter repeats. The base, the peak week and the taper are our judgement.
- **Fast on the bike** (106 to 120% of FTP, for the repeats of 3 minutes) is Coggan's VO2max level.
- **Race pace on the bike** is 70 to 80% of FTP for the half, 80 to 90 for the Olympic distance and 90 to 100 for the sprint. We found no table of Friel's own, only two secondary sources, and they contradict each other: Tri247 gives these three, a reprint from The Power Meter Handbook gives 90 to 104% for the Olympic distance and the sprint together. For the half they agree (70 to 80%). We choose the lower one: it is given per distance, a recreational athlete takes longer over 40 km than a fast one, and riding too hard costs the run after it more than riding too easily. The heart rate next to it is our conversion.
- **How heavy race pace counts** (85, 93 and 99 for half, Olympic and sprint, with the threshold at 100) is our own judgement, held against those percentages.
- **Race pace on the run** lies below that of the same distance without a ride, and further below it after a longer ride. How much is judgement: little is known for recreational triathletes.
- **Hours, half**: fourteen recreational triathletes trained 12 to 13 hours a week for 13 weeks (Sellés-Pérez 2019). The large size comes near that. The smaller sizes are judgement, held against race times of a bit over five hours.
- **Hours, Olympic**: nine recreational triathletes trained about 6 hours a week in the last weeks and close to 9 over the year (Falk Neto 2021), with 2 swims, 3 rides and 3 runs a week. The sizes lie around that. They also did less than half of it easily; the study advises more easy work, and so does this plan. A small group.
- **Hours, sprint**: we found no study of what recreational athletes need. Judgement, scaled from the Olympic distance: the least certain numbers here.
- **What is enough** is judgement: the ride and the run close to or above the time they take in the race, the race distance swum without a stop, and two long bricks. For the sprint and the Olympic distance the ride and run are longer than in the race, because there endurance also comes from the week as a whole.
- **Days**: the smallest sizes ask four days, the sprint too. Three days hold two swims, rides and runs only by leaving out the long run or the easy ride, and leave no day for strength. Who chooses three days therefore reads what is missing. The middle half also fits five days: the third swim then makes room for strength, mostly once a week. Judgement.
- **Long day, half**: from 150 minutes of riding or 90 minutes of running; for the full distance that is 210 and 120. A weekend holds one at most, so no long run follows a long ride with race pace: the run is then 75 minutes at most, or 72% of its own length. Our own choice.
- **Bricks**: a run right after the ride with race pace in both. Our own choice, from `evidence-brick-training`; the studies of longer programmes are few and small. When a week must be lighter the key session gets shorter first and the brick with race pace stays. As long as a long ride or run is shorter than the distance asks, it goes before the key session too: our own judgement.
- **Taper**: two weeks for the half and the Olympic distance, one for the sprint. Studies support up to three weeks (`evidence-tapering`); the length per distance is a choice.
- From the Olympic distance down race pace lies around the threshold. So for all three it counts as hard work that may only grow slowly.
- For athletes over 40 the plan is the same: 48 hours between hard days, strength twice a week in the base and hard work that stays (`evidence-masters-athletes`). A recovery week after every two weeks is not in these templates yet.

Sources:
- Sellés-Pérez S et al. J Hum Kinet 2019. doi:10.2478/hukin-2018-0077
- Selles-Perez S et al. J Sports Sci Med 2019;18:708–715.
- Falk Neto JH et al. Sports 2021;9:94. doi:10.3390/sports9070094
- Etxebarria N, Mujika I, Pyne DB. Sports 2019;7:101. doi:10.3390/sports7050101
- Friel J. The Triathlete's Training Bible (2016), and his article on interval workouts for triathlon (2011, updated 2024).
- Coggan AR. Power Training Levels, TrainingPeaks. And: Allen H, Coggan A. Training and Racing with a Power Meter.
- Friel on race power, second hand: Tri247; The Power Meter Handbook (2012), reprint.

## Shape
- `[efforts]`: what each effort counts for. `[measures.<sport>.<effort>]`: the target per measure.
- `[steps.<workout>]`: the effort per step. `[workouts]`: extra workouts for templates.
- `[goal_time]`: how a goal time is judged. The gain per 12 weeks is judgement.
- `[rules]`: limits for every template. `[goals]`: what a goal asks, per size. `[methods]`: how a method trains.
- Key sessions are written as workout, repetitions, minutes (swimming: metres). Weeks count back from the race.
- Who does not do the sport at all (a zero, which is not the same as not given) begins with the first steps in `[rules]` and never with the first week of a template as if it were done. The plan is complete and the outlook says that this is no plan for a first run (`from_nothing`, tight at best).
- An easy run with strides is a third of the week long, at least 20 minutes, and in a load week at most 10 minutes longer than the shortest easy run (`[rules] strides`). Practice and judgement.
- A triathlon week is written as day, sport, role and rank (1 matters most).
- `[methods.<method>.by_goal.<goal>]`: what the method does differently for that goal; what is not there is as in the method.

## For whom
- The 'small' size of the full triathlon is for finishing it, for someone who already swims, rides and runs regularly. Starting from nothing takes at least eight months; the outlook says so. Most of a year leaves more room for a missed week.
- What is not known starts with the first steps of a beginner, per sport. So does a sport the athlete does not do at all, and the outlook says so per sport (`from_nothing`). Who does less than those first steps starts with them too: a little training gives no less than none.
- The shortest technique swim always fits, also for someone who swims little and slowly: swimming begins there and grows from it. While the week has no room for two swims, the one there is gets longer, before hard work, until two fit. Our own choice.
- Who once rode or ran for long but trains little has room beside the long session for the shortest easy one of that sport: a long session a week alone is no build-up. Our own choice.
- In a short week every sport stays in. The long ride and the long run then wait with growing.
- Hard work grows in small steps per week. A missed key session moves on to the next week.
- Per length (the week, the longest session, the hard work; in triathlon per sport and together) the plan keeps what you are good for now. Training holds it and lets it grow by the normal step. A week that was missed, or mostly, leaves a share of it, less the longer ago it was (`after_gap_shares`, after a month `after_break_share`, and that share again after every month that follows: a quarter after two months); after that each week may hold a step more (`after_gap_step`), counted from what you really did, until you are back at what the plan asks.
- For what you may do next, a little training gives no less than none, and doing more gives no less than doing less.
- No week to come is heavier than the same week of the plan as it started: not in minutes, not in the longest session (per sport) and not in hard work. That also holds for the race pace in the long ride and the run after it. What you did can make a week lighter, never heavier. Our own choice.
- The week and the longest session follow on the heaviest week and the longest session you really did in the last four weeks (the week per sport and together): the normal step, or the step of the way back, more. A recovery week you did holds what you had reached, but does not turn weeks you did only partly into full weeks. That also holds when the plan lifts you towards its own week (the next points), after weeks of which you did most but not nearly all. The limit of the rule itself is never lower than what the time without leaves (after a month `after_break_share` of what it was): who ran 100 minutes does not start with the first steps again after a month without, and doing a little in that month never gives less than doing nothing.
- What a missed week leaves of the longest session is rounded to the nearest five minutes, not down: a missed week then costs no round step more.
- Who did at least 90% of a session did the session: nobody trains to the minute. Between 70% and 90% there is no jump. What may follow then lies evenly between two answers: that of the rule for what you did (at 70% and below), and that for somebody who did all that was asked in every week that was mostly done (from 90% on); that one missed the same weeks as you. That lift is at most a normal step above what your plan really laid out in the last four weeks; a week you missed altogether counts for nothing there, so after a gap the plan builds on from your first weeks back. The 90% and this shape are our own choice.
- A session that you skipped altogether belongs to what the week asked.
- A week counts against what it asked. A recovery week or taper that you did counts as the load weeks before it. A week that did not ask for something (no long run in the weekend of the long ride, no hard work in a recovery week) says nothing about it: one missed session counts as one session.
- A recovery week stays a recovery week, also on the way back. Right after a break it is about the size of the first week back.
- Who does 70% of one week keeps what the plan had reached. Who does 70% of every week does not get the same week again: each week is laid out a little smaller, because it follows on what you really did, and the goal gets out of reach. A 10 km plan that starts with a week of 85 minutes and a long run of 35 is at 60 and 20 after ten such weeks. The closer to 90%, the more of the plan's growth you get. Who does more does not get more by itself.
- For the goal it is tight below what is enough, and not enough below 80% of that (our own choice). Of the two long bricks for a full triathlon one may fall out: that is tight, not out of reach.
- Less than 48 hours before the race there is no hard work, no long day and no strength. That is the same room as between two hard days; it is our own choice.
- Hard minutes that a recording shows outside the work that counts (in an easy session, or in training besides the plan) count like threshold work for the question whether that day was a hard one. They only give room around that day; they do not count as work of the plan that was done.
- A key session counts as done from 70% of its hard work. Running the time easily does not count, and the session comes back. Whether it was hard shows in the recorded heart rate, or on the bike in the power. Heart rate lags; the app allows for that. The top of easy still counts as easy. When that is not known, the session counts as done: not knowing is not the same as not doing. The 70% is our own choice.
- A long brick is a ride and right after it a run, both with race pace. Running first does not count, and neither do a few fast minutes in an easy ride and run.
- Running often comes before running far. The long run takes at most half of the week, with 5 minutes of slack for rounding, and is never longer than the longest of the size, also for who once ran further. With two running days it is therefore at most 10 minutes longer than the other run; for a half marathon that is tight. Our own choice.
- Who hardly runs builds up from twice 20 minutes a week. Fewer than two runs in a load week only happens for who has one running day. Our own choice.
