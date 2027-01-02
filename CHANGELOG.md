# Changelog

What changed in VibeSynergy for you and your AI apps, newest first, in plain language. Each
version has its own section, `## <version> – <date>`. Every release adds one to the last
number (`0.1.0-beta.0.1`, `0.1.0-beta.0.2`, …); `1.0.0` is the version out of beta.

A pull request that changes something you or an AI app notice adds its line as a file in
[changelog.d/](changelog.d/README.md); the **Release** workflow (or `vibesynergy release`) turns those lines,
and any under the Unreleased heading, into the next version ([CONTRIBUTING.md](CONTRIBUTING.md#versions-and-changelog)).
The short "What changed" the portal shows after an update is in
[`src/vibesynergy/releases.py`](src/vibesynergy/releases.py); everything VibeSynergy does is in
[docs/FEATURES.md](docs/FEATURES.md).

## Unreleased

## 0.1.0-beta.0.53 – 02-01-2027

- A fixed moment that is in your plan, such as a club training, is one item in the calendar and on Today instead of two, also when it was done or missed. It opens your own moment, now with the steps of the session and **Skip this session**, and a workout you add there replaces that session instead of standing beside it. The iCal feed and the copy in your own calendar have it once too, and so has any other event with a workout in that copy. When you move the workout to another day, the event itself stays on its own day, on Today and in both calendars. **Remove workout** is no longer offered where the plan would bring the session back (#1182).
- The month in the calendar names the plan's week in your language ("Week 9 · Base · Load week · ~5.8 h"). A week you are away for most of is called "Week away" and no longer a load week. A test counts as an important workout, with its icon, and an easy run with a few accelerations says on Today how the run should feel, not the accelerations (#1182).
- Plan templates: the hours target of a week counts the same sessions as the check of it, strength and a club training too, so a plan just made no longer asks you to raise its own target. The first line of a preview says when a goal time is not realistic, ambitious or easy, what is realistic and what you can do. A swim time is judged from a CSS of the last twelve weeks, and a time that cannot be judged is said to be so (#1182).
- Plan templates: a marathon or triathlon with a club training beside it keeps its long run, brick and runs in more seasons, and a long swim lost to a holiday moves to another week. When a club training or a holiday does keep the plan from its goal, no other plan comes in its place without a word: you read what is lacking and what does work, such as one training day more or a later race with its date, each really tried. When both stand in the way, both are named. A holiday also costs no brick, long swim or last recovery week that fits in the week itself or beside it, a triathlon done as planned with a club training stays as it was, and race pace by heart rate is never easier than an easy run (#1182).
- Plan templates: a club training takes its own place in a plan from a template and no more, so short club runs no longer cost a triathlete the hard running, and race pace moves to a weekday beside a long club run. The recovery week after a long race has no test, training for a race in another sport has its weekly target and minds a closed pool, and a race that is new in the running week names the long run it takes. A short club ride no longer shrinks the week of a gran fondo plan, and a club swim never replaces the long swim of a swim goal. The small gran fondo plan of Coggan moves its long ride to Sunday when only that leaves room for the second key session of the base (#1182).
- Plan templates: in the week of a B race the day before the race has no long session any more, hard training for a race in another sport keeps two days from the key sessions of the plan, and a triathlon without tests in a method that has no template gets a plan again instead of an error (#1182).
- Plan templates: a plan from a template also trains for a smaller race in another sport, such as a weekly swim for an open-water race during a running season (#1182).
- Plan templates: mobility and core sessions come next to the training of a plan from a template, on the days the method gives them (#1182).
- Plan templates: a plan from a template keeps your days off free and takes your fixed trainings along. A club training stands in for a session of its kind, a long or key session moves off a day that is not free, and after a week away the plan builds up again (#1182).
- Plan templates: a plan from a template takes your other races along. A B race gets an easier week before it and recovery after it, a C race stands in for a key session, and the weeks after your goal go on to a later race (#1182).
- Plan templates: a plan from a template follows your own rhythm of recovery weeks and your taper length, and a trail race gets a plan too (#1182).
- In a season a key session keeps the size of the week before when only the rounding of the week's minutes made it smaller: a swim of 11 times 100 metres no longer became 9 times in the next, equally long week (#1182).
- Plan templates: with long fixed sessions of your own in the week, a recovery week is never the largest week of its block any more (#1182).
- The new plan form no longer loses what you filled in under "Another goal, or all plan settings": both forms kept their input in one place. That form also comes back as you left it when the browser had dropped the page, and after logging in again the goal you chose is offered back with its plan (#1189).
- Plan templates: the time trial, the road race and the gran fondo have a template, by power, by heart rate or by feel. Coggan (sweet spot) has all three; the pyramidal method and Friel have the gran fondo (#1189).
- The plan form, behind the same switch, no longer offers Friel for a running race: it has a template for a triathlon and a gran fondo only (#1189).
- Plan templates: swim races of 750 m, 1500 m, 3800 m and 5 km have a template with the CSS method, by swim pace or by feel, with distances that fit how fast the athlete swims (#1189).
- The new plan form makes plans for cycling races: you choose whether it is a time trial, a road race or a gran fondo, with a first choice from the name and the distance of the race (#1189).
- The plan form no longer takes the hours of your old plan for a limit you gave. With too few hours or training days it says how many your goal needs and lets you change that answer (#1189).
- The preview of a plan from that form counts its weeks and hours in one way, and says what your fixed trainings add. Storing a plan with strength training is about three times as fast (#1189).
- The line above the season chart counts a plan's weeks from its first week to its last: a week without training in between, such as a holiday, now counts too. This is so for every plan (#1189).
- The plan settings start from the sport you stored with your race: a run named "Austria Marathon" is no longer taken for a triathlon, nor a long bike ride (#1189).
- Plan templates: a week off is a rest of the rhythm, so the recovery weeks around it are laid again and the load builds to the race after it; with a goal time, race pace lies around that of the goal when it is realistic and around what is feasible otherwise, and the workout says which, also by heart rate (#1222).
- A technique swim with fewer drills than usual explains only the drills it holds (#1222).
- Plan templates: when other races, a club training, a holiday or a setting keep the plan from its goal, all that is in the way is named at once. "Leave it out" takes out all of it, and is offered only when there is a plan then; every other advice was tried in the same way (#1225).
- Plans without a race: in the plan form you can choose to stay fit, or to keep or build a base, in running, cycling or swimming. You get a block of 12 weeks with a test at the end, by pace, heart rate or power, without AI. The calendar and the season chart show where the block ends, and nothing follows by itself. When the test is done you get one proposal for the next block, with the outcome of your test and what you did as its reason: you take it, change your answers first, or leave it. If you add a main race later that there is time for, the form offers to go on toward it from where you are. With few hours a week the block gets less strength training first; it is never refused (#1226).
- A plan made again after an undo is that plan, without the sessions of the old one beside it: an undo no longer counts as your agreement to what it puts back. What you agreed to, set, moved or skipped yourself before stays, one training at a time; a plan that already held two sets of trainings is put right by its next rebuild (#1230).
- The preview of a plan change says how many trainings you agreed to or changed stay as they are, and its hours count what will really be there (#1230).
- Plan templates: who says nothing about strength gets it once a week while the weeks are small, so it stays beside the sport, and a long club training in the taper no longer takes the last run of the weekend (#1231).
- The calendar marks a training that was missed with an icon, also the workout of a club training; such a day no longer gets a green tick (#1232).
- A club training you skip is no longer in what is ahead on Today and shows as skipped in the calendar; one whose workout you moved says so (#1232).
- The line that says a race was saved, with its Undo, stays with the page where you saved it, and undoing a new race says it is taken out again (#1232).
- A club training says when its estimate comes from what you did there before (#1232).
- A race changed to another distance no longer keeps the goal time of the old one; "Race week" is said once, and a week of a new plan no longer starts with "none →" (#1232).
- Plan templates: when other races or settings leave no season that builds up well, the refusal names what to leave out, or what does work, or says plainly that no change was found that solves it (#1233).
- A new limit, such as "no squats" or a pause from running, now takes hold in all coming trainings after you undid a plan change too; before, the trainings the undo had put back kept what the limit takes out. New training values and a concept plan reach those trainings as well. What you agreed to or changed yourself is treated as before (#1234).
- A week target you set yourself stays yours when your plan begins earlier and a later change of that target is undone (#1234).
- When you end a limit, such as a pause from running, the trainings it took out of this week come back too, from tomorrow on, with their share of the hours and targets of the week. Before, they only came back from next Monday. What you skipped or moved yourself stays as it is, and nothing comes back when your plan was changed in the meantime, or when you cannot use the pool or the equipment for it (#1235).
- Plans without a race: a week stays within your hours with everything the method adds by itself. Core and mobility go first, then strength from two workouts to one, and only then the sport gets shorter; the preview says what was left out. If you switched on core or mobility yourself, it says how many minutes come on top of your hours. The form also names a main race you cannot reach yet with your time and hours.
- Plan templates: when a plan does not reach your goal, the heading names what is too little: time, training days or hours a week. An event that is in the way is called by its own name.
- Your AI coach sees a plan without a race as it is: with the core and mobility that are in it, with its test, and without a distance or taper. For a race it sees the taper the plan really has.
- Plan templates: the hours below the chart count core and mobility as the chart does, or say how much comes on top. The week heading below the month shows the same planned time as the week itself.
- The list per week in the preview of a plan shows the same hours as the chart above it, core and mobility included. When you switch strength training off, its weekly goal goes too, so the chart no longer counts it.
- The season chart counts strength training once. In a plan whose running hours include it, the chart added it again, so its weeks looked up to two hours longer than they are. A weekly strength goal your AI coach set stays when you change something else in the plan, and goes when you switch strength training off; goals that were left behind from before count nowhere.
- On a phone the week chart on Today and under Training → Form stays within the screen when "The weeks as a table" is open; the table scrolls in its own box.
- **A new way to make your plan.** Plan → Build a plan is now one form: choose your race, or a block without a race to stay fit or build a base, then a training method, and answer a few questions about where you are now. The plan comes from a template for your goal and method, with or without an AI coach, and the preview says whether you reach your goal before anything is saved. The plan you have stays exactly as it is until you make a new one. The fixed 10 km and half marathon plans make way for this; one that is in your calendar stays. Ride base and walking and running are still there. To keep the old way, set `VIBESYNERGY_PLAN_TEMPLATES=0` ([how](INSTALL.md#problems)).
- A new plan no longer leaves half of an earlier plan behind it. When your earlier plan was for a later race that is gone, its workouts after the new plan are taken out; after a block without a race they always are. The preview says how many and from which day, what you agreed to or changed yourself stays, and an undo brings everything back. When the later race is still there, the training goes on to it, and the preview names the sports that go out.
- A plan without a race at few hours a week is no smaller than your hours allow.
- The strength time your AI coach sets for a week stays when your plan is built again, also in a plan from a template. When strength is off or it no longer fits in your hours, it goes and the preview says so.
- Moving, skipping or shortening a strength workout no longer changes the planned time of your running in that week.

## 0.1.0-beta.0.52 – 01-01-2027

- After logging in again, **Restore** also brings back the "Check and save" card with your changes in it, the sheet of a starting weight and the sheet of a planned session (#1177).
- The sleep check's reasons follow the 12-hour or 24-hour clock you chose, also for nights checked before you changed it; so do the start time in the intervals.icu copy of a race and the time of a RunSynergy group training (#1178).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): a slow swimmer's plan grows to two swims a week, a little training never reads worse than none, a week is never more than a step above what you really did in the last four weeks, a plan stored before keeps its race pace until you change your goal time, your agreements about exercises and your equipment are held in a plan from a template, and a goal time for a running race is judged (#1182).
- Plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): a plan that is under way no longer says too soon that your goal is out of reach. A marathon reads tight while a longest run of two hours can still be reached, and a long brick or a long swim that was a little shorter counts for tight. A new plan is held to the same line as before (#1182).
- A plan for a triathlon that is tight because one long brick fell out is stored with its note, and no longer refused with only "no plan stored" (#1182).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): in a triathlon plan more training never reads worse than less; a long ride or run that is still short, and the brick with race pace of the full distance, go before the key session when a week must be lighter (#1182).
- Plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): a plan from a template that has not begun yet stays when you add something a template cannot hold, with the reason, as a plan that has begun already did. When the switch goes off again, the plan stays, and the first change that makes its weeks again says that they are calculated from now on (#1182).
- The plan check your AI coach reads no longer measures a plan from a template by the rules of the season method, which called sound weeks a problem; it names the rules it leaves out. What your own moves can break it still reads: two hard sessions on one day or too close together, hard work close to a race or a test, and days of rest (#1182).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the questions about where you start come with an answer filled in from your training, thresholds and settings, and say whether it is known or estimated (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): one form on Plan → Build a plan for every plan, from your goal and a few questions to the plan in your calendar, made directly or with the AI coach. A connected AI app can set the answers too (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): in the first week back after a gap, today's session no longer takes away the last one of the weekend, and a hard session that has to become an easy one there no longer keeps the calculation going without end (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the 5 km and the marathon have a template too, with the pyramidal method. A marathon with too few weeks is refused with the reason, and its longest run has a limit in time (#1189). When there is not enough time for a goal, no plan is made; you read what is lacking and what does work, or choose a plan that stays short of the goal. Who starts from nothing gets four weeks of easy running first and is pointed to the walking and running plan.
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the polarised method and 80/20 have a template for the 5 km, the 10 km, the half marathon and the marathon. Race pace of the 10 km is only in the race week of these two, and the marathon differs per method in its hard work (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): when there is not enough time for your goal, the form shows why and lets you choose: a later race, a shorter distance (for a triathlon too), learning to run first, or a plan that stays short of the goal, which keeps saying so. Each method has one line that says what sets it apart (#1189).
- Still behind that switch: when your calendar or settings hold something a plan template cannot take into account, such as a second race, no plan is made that passes over your answers; you choose to leave it out or to have your plan worked out the former way. The AI coach gets your request after the same check whether there is enough time (#1189).
- The distance you choose for a triathlon counts, also when the name of the race says another one (#1189).
- Dutch texts say "wedstrijd" everywhere (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): a season can start from your own answers about how much you train now, also without any recorded training (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the sprint, the Olympic distance and the half triathlon with the Friel method, each in three sizes and by pace, heart rate, power or feel (#1189).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the plan wizard, a few plain questions about where you start, with a summary you can change (#1189).
- A session that was recorded twice, such as one ride from two devices, counts once in every total: the week bar, the calendar's week, Today, Plan against done, the volume chart, the totals above your activities, the time in zones and what your AI coach reads. Its second record stays in the lists, with an icon that says "Recorded twice, counted once" (#1191).
- A planned workout that was recorded twice is simply done; it no longer waits for you to say which record belongs to it (#1191).
- Your season as a chart (#1191): per week what is planned and what you did, stacked by sport, in load, hours or kilometres, with the phases, races, recovery and taper weeks. Tap a week for its workouts. You see it before you carry out a change of your plan (the plan as it is over the new one), on Training → Form with an optional fitness line, under the calendar's week view and in the Ahead tile on Today.
- The projection of your fitness counts only what is left of a week's target: nothing once all workouts of that week are done, and one hour when you did three of four. It leaves optional workouts out, as the week bar does, and no longer depends on the period chosen on Training → Form (#1191).
- Plan against done, as your AI coach reads it, counts the load of a session that was recorded twice once, and knows the planned load of strength workouts (#1191).
- The volume chart has the same colour per sport as the rest of the app (#1191).
- After a dialog closes, the page stays where it is instead of jumping to where it was when the dialog opened (#1191).
- A swim at your threshold (`swim_css`) now has zone 4 as its target: from your CSS pace to 6% slower. It said "CSS pace" but had zone 3, which is 6 to 14% slower. Its planned time gets about 3% shorter. Workouts that are already in your plan keep their text and are not sent to your watch again (#1217).
- A swim step that begins with a word and a mark ("Hard: at CSS pace") now shows that effort on a Garmin watch. Before, it showed no effort, or the one of its zone. A workout that is already on your watch is not sent again for this (#1217).

## 0.1.0-beta.0.51 – 31-12-2026

- Groundwork for plan templates: a whole half marathon season put together from the knowledge base and checked, with every workout by pace, heart rate, power or feel. Plans in the app do not use it yet.
- A run workout by power now gets its power target on a Garmin watch, from your own run power threshold.
- Groundwork for plan templates: the half marathon season now comes in three sizes and starts from what you really ran, on your own days, around limits and wishes, and says whether there is enough time. A goal time is judged as within reach, realistic, ambitious or too far. Plans in the app do not use it yet.
- Groundwork for plan templates: a 10 km season, also for beginners on three days a week, and a full triathlon season in three sizes that starts where you are in each sport. Plans in the app do not use them yet.
- Groundwork for plan templates: a season follows what you really did. After an illness it builds up again step by step, no week is heavier than in the plan as it started, a recovery week stays a recovery week, one skipped session weighs as one session, and who does the plan, or 90% of it, keeps it as it was; between 70% and 90% the plan grows evenly less, without a cliff, and a month away does not send a long run back to the first steps. Plans in the app do not use it yet.
- Groundwork for plan templates: no hard session or strength less than 48 hours before a race, a long run that fits the goal and the week, and only what was really done counts. Plans in the app do not use it yet.
- Groundwork for plan templates: a new plan for a 10 km, a half marathon or a full-distance triathlon can be made from a plan template. It is switched off (`VIBESYNERGY_PLAN_TEMPLATES`), so plans are built as before (#1157).
- Groundwork for plan templates: the proposal of lighter weeks stays in step with your plan. It is brought up to date or taken back when it no longer fits, a no is remembered for the plan and its goal, and a setting you change yourself always rebuilds the plan, also while the proposal waits; the preview of such a change says that it stores the lighter weeks (#1157).
- Clearer texts for your week, today and your training (#1170). More done than planned so far reads "Ahead of schedule", a week that is over says what you did of its plan, and a day whose workout is done says so. Plan phases, hours and speed read in your language, a workout's steps no longer show code, and a workout's page speaks of your linked services instead of naming ones you may not have.
- Today → Diary opens fast over a long period: it shows the newest month first, and **Load more** adds the month before it, until the whole period is there (#1171).
- One name for one thing in Dutch, and clearer texts in Settings (#1173). Your training plan is "schema" and VibeSynergy's own calendar "kalender" on every screen; the menu keeps its names. The sources of a ready-made plan, a new threshold and what a coach task reads first are in words instead of codes, and Settings says what is missing when you save an empty passphrase or token.
- Clearer texts at the start: the plan preview without a race says what to choose, the plan builder no longer speaks of an AI coach when none is on, and Progress says on which day your plan starts. The texts of limits, race priority, sport and equipment are shorter and plainer (#1174).
- Health → Recovery & sleep has "All time" and long periods of your own again: over more than a year it shows averages per week, and says so; a shorter period shows each day as before. Sleep over a long period also loads faster, for your AI apps too (#1175).
- Complaints, Workouts and an activity's texts show what the AI coach saves after you closed the chat, also when its answer ends later; a field you are typing in is left alone.
- The Form page opens quickly after new data: its figures are worked out in the background after a sync.
- A shared AI coach page names who wrote a message in plain words and no longer speaks to you as the owner.
- The advice of the day names a complaint in your language ("Kuit links" instead of "Left calf").
- A share link for only the calendar or only the diary opens on that content instead of an empty start page, and a shared plan no longer shows the Build a plan tab; its changes and downloads are under Races.
- Back closes an open window (quick add, the chat, a calendar item) instead of changing the page behind it. With unsaved input it stays open and asks first.
- When the server cannot be reached the app stays open, says so and goes on by itself once the connection is back. A save without a connection says that nothing was saved, or that it is not certain; the offline page opens the same page again.
- Calendar: when you move the start of a new item, its end moves along until you set the end yourself, also past midnight; a refusal now scrolls into view and gets the focus (#1178).
- Calendar: with a region that starts the week on Sunday, the week view's title and its mini calendar name the week that is shown, the plan's Monday to Sunday; the month still starts on Sunday (#1178).
- With the 12-hour clock, the week view, the chosen day, bedtimes and their charts, the day's time line, the AI coach's tasks and the changes listed in a chat write their times as 7:30 PM too (#1178).
- Calendar: an item past midnight shows its real end, and its remainder stands on the next day in the day and week view; its hours count once, on the day it starts (#1178).
- Just after midnight a new race or calendar item, the plan builder and the other date fields start on today, not on yesterday (#1178).
- Plan → Build a plan: without a race and without an AI coach the button is off and says why, with a link to the ready-made plans (#1179).
- In your first four weeks of training there is no load ratio, no "training load is rising fast" and no form zone yet; one sentence says so (#1179).
- A typed number with a thousands separator (5.000 in a Dutch region) is read as thousands; where it can mean two things, the app asks which (#1179).
- When your login has run out, every page and every failed save shows **Log in again**; it brings you back to the same page with what you typed (#1177).
- Quick add: Save is off after saving until you change something, so nothing is stored twice (#1178).
- Looking for unusual days over several years is much faster, with the same result (#1179).
- The knowledge base pages open faster: a text is checked again only when it, or something it refers to, has changed (#1179).
- A model from a gateway that puts the thinking level in the name (`model/medium`) works again: VibeSynergy no longer sends a second level with it, sees that it reads images, and offers each model once in the list, with the levels the gateway lists (#1181).
- An answer that breaks off with an error halfway now says so instead of ending as if it were complete, for services that speak the OpenAI format (#1181).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): the longest session never asks more than follows on the longest one you did, after missed weeks the rest of the current week gets lighter too, and choosing the template again goes on with your plan or says why it cannot (#1186).
- Groundwork for plan templates, still switched off (`VIBESYNERGY_PLAN_TEMPLATES`): a proposal of lighter weeks that belongs to another plan is refused in your own language, and the preview says so when your key sessions look easy next to your threshold, which may then be set too high (#1187).
- Around midnight a link to a day opens the right page: the calendar for a day to come, by your own date (#1187).

## 0.1.0-beta.0.50 – 30-12-2026

- Never run before? Under Build a plan there is a 14-week plan that starts with walking and running and ends at 30 minutes of running without a break. After each week you choose: on, again or a week back (#1163).
- Health → Recovery & sleep no longer offers "All time", which made the page fail on every visit; a page that remembered it, or another period it cannot show, opens on its usual period again (#1165).
- A page no longer waits for the update check, and when GitHub does not answer it is asked again after ten minutes instead of on every page (#1165).
- Check for updates says so when GitHub did not answer, instead of "Up to date" (#1165).
- With the keyboard you stay where you were after an answer in the check-in, after Save in Quick add and after a choice in the filters of Activities (#1165).
- What the app refuses, such as a weight that cannot be right, is now said in Dutch too, with the limits in your own units (#1165).
- An activity that is not there any more, and an address that leads nowhere, now get a heading, a sentence and a link to go on (#1165).
- Adding maintenance to your gear without saying what it is asks for that, instead of showing an error code (#1165).
- Pages load with fewer requests: parts of a page that need the same answer share it (#1165).
- A long result on the SQL page can be scrolled with the keyboard and has a name for a screen reader (#1165).
- The descriptions of ten kinds of Garmin data under Settings → Sources are now in Dutch too (#1165).
- The names in the Feel choice of an activity stay inside their button on a narrow phone (#1165).
- A share link to the Coach page opens the change log and a single message again, holds to the
  knowledge and the messages, and no longer offers boxes and buttons that only work for the owner.

## 0.1.0-beta.0.49 – 29-12-2026

- Groundwork for routes: `deploy/brouter.yaml` (Docker) or `deploy/brouter.service` (systemd) runs the optional route router on your own machine (INSTALL.md), and a loop starts in the direction that was asked for on older BRouter versions too. Suggestions compare four directions, or go out and back. (Part of #315.)
- The copy of your plan to intervals.icu is now optional: Settings → Sources → intervals.icu → "Copy my plan to intervals.icu", on by default. Switch it off and nothing is copied any more; the copies from tomorrow on are removed there, your plan in VibeSynergy stays as it is (part of #207).
- The AI coach and AI apps no longer read data from Strava's API, which Strava's API policy does not allow: activities, laps, streams, gear, photos, and titles and texts typed on Strava. They use the copy from your watch, imported files and your own Strava account export instead; a workout that is only on Strava gets no insight and is not in their answers. The portal, the sync and publishing to Strava stay as they are. The training load the AI coach reads also leaves such a workout out. The update builds the merged workouts once more. This update carries a small database migration (0113; your texts stay as they are).
- An AI app that keeps running can wait for events: `vibesynergy_events` has `wait_s` (0 to 50 seconds) and returns as soon as something happens. When your own AI agent answers your chat, the chat shows "Seen" once the agent has your message, and an open chat shows the answer by itself (part of #844).
- The limits on sign-in attempts, sign-in mails and passkey sign-ins count an IPv6 visitor per network (/64) instead of per address. The log and the security mails still show the full address.
- The app's mark now shows on the sign-in and offline pages and as the browser tab icon on every page, and the footer says "Part of MegaVibe" with a link (part of #528).
- Step cues and exercise names of the workout method and the training methods follow the language chosen in Settings → System: ride cadence, swim intensity (also as the Garmin swim intensity), and strength, mobility and core exercises. The knowledge-base text limit is 200,000 characters (#273).
- A plan revision's log entry and reason also follow the language chosen in Settings → System when it comes from a removed event, an applied concept, a limit, an undo or an approval (#273).
- Sessions the AI coach writes from a workout template, and a RunSynergy group training added to or taken over in the plan, are named and written in the language chosen in Settings → System (#273).
- A check keeps English out of the Dutch interface and Dutch out of the English one, and the glossary of on-screen words (docs/AI_HARNESS.md) is held to the interface's words (#273).
- Unused constants removed; nothing changes in use (#688).
- Every shipped knowledge-base article now says what it is used for: the article page shows a collapsed "Used for" near the top (which part of VibeSynergy reads the article and what it decides there), and a repository check keeps it from going stale.
- `vibesynergy db upgrade` (so also `update` and the container start) now brings new and changed shipped knowledge-base articles to an existing install when you have not edited them; edited articles stay as they are until `vibesynergy kb sync`. The `event-kinds` article gives "Training geven" the load estimate moderate, like a group training (part of #451).
- The week's planned hours now agree: the week bar and the total row of "plan against done" use one rule (week targets without optional sessions, else the required sessions), also in the month's Overview (#424).
- Calendar items show their kind as a colour bar plus a small icon with a name (such as "Group training" or "Note") in the week, the day list and the legend, never as a word per item; a workout shows only its sport icon (#459).
- Today → Coming up: an opened workout now stays inside its tile on a phone instead of running past the edge.
- Plan → Calendar has a Day view next to Week and Month: the day as a time line, with every item at its time, all-day items on top and a line for now. Tap an empty hour to add an item at that time, tap an item to open it; ‹ › or a swipe go to the day before or after. Every day in the week view and in "This week" on Today has a "Day ›" link, and a day ahead now opens in the Day view (#466).
- Settings → Sharing: the "may apply plan changes from the chat" tick of a coach app is now a full-size touch target on a phone. The portal keeps a tapped notification's page and your place after the browser reloads the page: the scroll position is put back again while the page is still filling in below and above it. (#393)
- AI apps with the `plan.write` permission can send one planned session to Garmin again with `vibesynergy_garmin_retry`, without retrying the whole plan: it returns a job id and says queued, delivered (Garmin lists it; not the same as the watch having synced) or failed with the reason, and retrying twice never leaves two workouts on Garmin. The whole plan is retried only with an explicit `scope` (#444).
- The swim technique session's drill rotation (which drills, in which order, with which equipment, and the intro text) now comes from the knowledge base, as `[swim_drills]` in the workout method, instead of from code; the shipped values are unchanged, so your sessions look the same. A value that is missing or wrong falls back to the shipped one and is reported in the workout's method stamp and the knowledge-base lint. An installation whose workout method you edited keeps working on the shipped rotation until the article gets the new table (propose it with `vibesynergy_kb_propose_change`) (#155).
- Events (a group training, a training you give) start from an estimate and are corrected by what was measured: the activity of that day is linked to the date, a date without one says "not recorded", the next dates of a repeating event start from the mean measured load of its last done dates, and you can set the estimate of one series to light, moderate or hard (#451).
- Calendar items now remember who made them (you, your AI coach, RunSynergy or your plan) and which workout belongs to them, instead of guessing it from the day and the sport; existing items and workouts are linked once when you update, after the usual backup (#424).
- A tap on any item in the calendar now opens the same item sheet, also a workout your plan made (week, month, day and the "This week" tile): it says where it comes from ("From your plan, week 50"), its date and its workout. Change the date and press ✓ to move it, or skip it, with Undo; the plan, intervals.icu and Garmin follow as before. A workout that a calendar item carries shows once, as that item. AI apps read every calendar item in one shape with `vibesynergy_calendar_items` (#424).
- Training → Zones & thresholds has a new card, Starting weights, instead of the working-weight form under Performance: a compact list of the loaded strength exercises in your next four weeks of sessions or done in the last three months, with the weight and reps each starts from, its max and where it comes from as a small icon. Estimates wait first; one tap on the tick says "looks right". Tap a row to change the weight, reps, how hard it was or the max. Every loaded exercise has a max (1RM) that its weights follow from: one you know, the initial test (ramping sets of 8, converted with the knowledge base's %1RM table), or an estimate your AI coach writes (`vibesynergy_strength_baseline_set` with `basis` `estimate` or `max`; `vibesynergy_strength_loads` with `test` gives the initial test as a session) (#457).
- Health: Recovery and Sleep are one page, Recovery & sleep, with the day's advice and four chips on top and one chart you switch between HRV, resting heart rate, sleep and readiness; the detail sits in closed rows. Body opens on the weight chart, with body composition and blood pressure as closed rows. Old Sleep links still work ([#462](https://github.com/rvartanov/vibesynergy/issues/462)).
- Coach → Conversations: the main chat is always the first row of the list, "Set aside" for a conversation is now "Archive conversation" (nl "Gesprek archiveren", with an Undo line), "Set aside" on a concept card is now "Discard" (nl "Weggooien"), and the chat's "What do you want to do?" menu is gone: ask for your plan in your own words, or use Plan → Build a plan (part of #464).
- Coach → Conversations works like a chat app: the list of chats on the left and the open chat on the right (a phone shows the list first and a chat full screen with a back link), a **+** starts a conversation, and a conversation can be deleted for good from its ⋯ menu after one confirmation, next to Archive (part of #464).
- The AI coach has a profile: choose a ready-made character and coaching type (calm mentor, data coach, club trainer, cheerful buddy; shipped as knowledge-base articles in Dutch and English), which the AI coach reads in every run after its safety rules (#468).
- Health → Complaints is now a log kept by your AI coach: tell it in your own words what hurts or that you are ill, or tap "I'm ill"; the page shows what is active (worst first, with the trend and what it means for training, and a one-tap "today? better / same / worse"), the log with the words each entry came from, undo and a comment, and Limits, the body map and healed complaints as closed rows. The slider form is gone; the Today tile shows the same status lines. AI apps log illness with `vibesynergy_log_injury` (`kind` `illness`, `source_text`, `advice`) and read `status_line` in `vibesynergy_injuries`. This update carries a small database migration (0105; existing entries stay) (#461).
- Plan concepts in the chat: your AI coach fixes what the plan checks find before it shows the plan, asks you only real choices as short questions with options (at most three at once), and the preview leads with "Ready to apply" or "2 choices for you"; the technical points sit under Details. AI apps get `vibesynergy_plan_concept_mark` to record what they did with each finding (#465).
- Coach and plan texts can be written as an ordered card: a title, a lead line and short blocks (Totals, Per day, Watch out, Next) with the sport icons, zone badges, day chips and a warning icon; the week's text uses it first, longer texts keep the rest behind "More", and old prose still shows as paragraphs (#501).
- The AI coach now writes every text you read (week text, advice, chat answers, plan explanations) in one clear shape from the knowledge-base article `coach-writing-style`: a short title, a lead line, then blocks for totals, per day, watch out and next, with a warning on its own line (#501).
- Today's advice, chat answers, coach messages and answers to your comments on a plan change now show in the same ordered card; once, your AI coach rewrites this week's and the next weeks' plain week texts in the new shape as a logged plan revision you can undo, and a push or notice shows the lead line instead of the markers (#501).
- `vibesynergy update` no longer stays blocked for good by a job that a worker on another machine left running (for example after the database moved): the message says so and names `vibesynergy jobs release <id>`, which shows the job, asks to confirm (`--yes` skips) and queues it again without using up an attempt; a job whose worker is alive on this machine needs `--force` (#507).
- New MyWhoosh rides on intervals.icu can be sent to Garmin Connect once: switch it on under Settings → Sources → intervals.icu (off by default; rides Garmin already has are skipped, "Remove from Garmin" undoes one); this update carries a small database migration (0106) (#477).
- The bottom navigation bar on a phone now stays fixed at the bottom of the screen while you scroll, also in browsers that moved it along with the page header (#509).
- `vibesynergy update` on a server now only installs the newest `main` (or the revision you give with `--rev`), backs up the database, upgrades it and restarts; before, it reinstalled the revision pinned at install time and tried to make a release and push to GitHub. Making a release is its own maintainer command, `vibesynergy release` ([#512](https://github.com/rvartanov/vibesynergy/issues/512)).
- Waiting for you now shows when each decision and notice arrived, newest first, and marks the ones that came after you last opened the page with a small "New" icon ([#511](https://github.com/rvartanov/vibesynergy/issues/511)).
- Plan against done looks the same in every calendar view: the month grid (the picked day's week) and the month's Overview (each week) now show the week view's bars (fill, tick for where you would be now, hatching when behind, total first, a key line) in a compact size, instead of text figures (#516).
- Plan against done can count distance as well as time: a Time / Distance choice next to the key line of the bars (week view, month grid and Overview, This week) opens on distance when your plan sets one and is kept on your device; sports without a distance stay in time, marked with a small clock; `schedule/progress` and the MCP `progress` carry planned, expected and done metres per sport and in total ([#518](https://github.com/rvartanov/vibesynergy/issues/518)).
- Starting weights on Zones & thresholds folds closed like the sport cards beside it; the closed row says how many exercises it holds.
- Quick add (+) is now a short menu: a calendar item (training, note, race or event, or an activity you did), a measurement (weight or blood pressure, with Undo), the morning check-in, and "Tell your AI coach", which opens the chat; limits and complaints go through the chat. A weigh-in, blood pressure reading or activity typed in by hand is stored like any source's data and shows on the Body page, in the calendar and everywhere else ([#521](https://github.com/rvartanov/vibesynergy/issues/521)).
- Settings → Account: turning on the second step (authenticator app or a code by mail) without typing your password first used to fail with a message at the bottom of the page, out of sight on a phone, which looked like the button did nothing (most likely after adding a passkey, since a passkey login never asks for the password). The answer now stands next to the buttons and the cursor goes to the password field (#525).
- The visitor's address is now found through one helper that follows `[server] trusted_proxies` (default: the local machine; add each proxy's range when you run behind more than one proxy), so the login log, the attempt limits and the security mails no longer show a proxy; a request from an untrusted address is never believed about its own. Security mails now say the address, device and browser, or "via your server's proxy (address unknown)" when only a proxy was seen (#524).
- Moving `[server] public_url` is now a checklist: `vibesynergy check urls` prints every public address the install gives out (connector, OAuth, share links, calendar feed, Strava and Withings callbacks) and warns when they disagree, and Settings → Sources shows once what to redo after the address changed (re-add the AI connector, update the callback address at Strava and Withings). INSTALL.md and deploy/README.md have a "Moving to a new public address" checklist (#530).
- Complaints (#328): high pain scores (7/10 or more, or short and movement-specific) are now signals the AI coach weighs with you instead of rules it can never soften; it may go milder with a stated reason, and keeps a session that loads the region only with a note why it spares it. Illness, red-flag notes, an injury that changes how you move and a complaint getting worse stay hard rules, with their reason. The `injury-method` article now holds the guidance on night pain, when to have a complaint assessed, region-sparing sessions and retrospective periods, with sources.
- Today's advice and the morning check-in continue as a conversation in the main chat (#382): a **Talk it over** button on the advice card and one on a filled-in check-in open the chat with the function "Today's advice" active; your AI coach answers in the written style, can ask the time you have and how you feel as a small form next to free text, and adjusts today's session visibly with Undo (prompt `coach-prompt-daily-chat`).
- Plan bars: in a week with only a distance goal, switching to Time (or reloading with Time kept) now keeps the bars list and the Time / Distance switch and says there is no time goal, instead of leaving old bars or hiding both. A finished week with a distance goal but no distances per session no longer reads "on schedule" with nothing done: the goal is what should have been done (mid-week there is simply no expectation yet).
- Quick add: a weigh-in or blood pressure reading entered for an earlier time no longer replaces a later reading of the same day, and a done activity entered today without a time no longer fails as "in the future" when it is still morning (it starts now).
- Settings → Account: a wrong current password in the password-change form shows its error again instead of failing silently (#537).
- The Deploy workflow no longer prints the server's output in the public Actions log: it shows only "deploy <sha> start", "backup ok" and "deploy <sha> done, login <code>", or "deploy failed (exit N); details are in the server log" (#536).
- Maintainers can cut a release from the GitHub Actions tab (Release workflow), without a home machine (#532).
- The second step in Settings → Account: setting up the authenticator app now survives a reload or switching apps (the pending key is kept for 30 minutes and resumes, or you cancel it); the app and the code by mail can be on at the same time, each turned on or off by itself (with the password), and every change is mailed to you with the source address and device. At sign-in the app is asked for first, with "Send a code by mail instead"; a passkey login still skips the second step. This update carries a small database migration (0107) (#548).
- The database migration for the second step (0107) no longer fails on a database with sign-in sessions, tokens or passkeys: it changes the account columns in place instead of rebuilding the table (#548).
- A workout with two Strava copies (an indoor app's upload and the bike computer's) now gets its title, texts and coach insight on Strava like any other: VibeSynergy writes to the copy its figures come from, the longest one, instead of skipping the workout.
- Indoor rides to Garmin no longer send a ride that a bike computer recorded at the same time: a Garmin activity that shares most of the ride's time counts as the same ride, not only one with the same start and length (#559).
- The secrets key can come from a systemd credential or the existing key file. Missing keys cannot silently orphan encrypted documents, and conflicting keys are reported. `vibesynergy secrets key-source --verify` checks the selected key against one stored document. INSTALL.md describes migration, backups and restore testing ([#531](https://github.com/rvartanov/vibesynergy/issues/531)).
- Talk over a completed activity with your AI coach and adjust your coming sessions (#382).
- Review a week with your AI coach from the week in the calendar: a short look back and, if it helps, a visible adjustment of the coming days with Undo (#382).
- Plan a threshold test with your AI coach from Zones & thresholds: it picks the test and a good day, puts the test in your plan and keeps the days around it easy, with a log line and Undo (#382).
- Talk over a diary note with your AI coach: advice on what it means for training and, if you want, a visible adjustment of the coming days with Undo (#382).
- Typed distances, weights and heights follow your Localisation settings (#436).
- Your AI coach, race descriptions and offline plans show distances and running paces in your chosen units (#436).
- Without a working AI coach, the buttons that open the chat (feedback on an activity, review the week, plan a threshold test) now stay visible but greyed, with the reason and a link to Settings → AI coach, instead of disappearing. On the plan builder the button then reads "Make a draft plan" and says it makes a draft (part of #382).
- Adjust the plan to a race or event change with your AI coach from the race sheet: advice first and, if needed, a visible adjustment of the coming days with Undo (#382).
- Shipped knowledge-base articles are now read-only (the AI coach and MCP can no longer rewrite them); instead you or your AI coach add a note to an article, with author, date, undo and comments, and the AI coach reads an article together with its notes. Short private supplements became notes; long ones stay your own articles that link to the shipped one (part of #331).
- The knowledge base has its own section under More: Methods, Workouts, Articles, Rules, Sources and Changes in one tab row, a search over all of it above the tabs, quiet icons for your own (custom) articles and for articles with notes, and archived articles behind "Show archived". Coach → Working method and Coach → Knowledge moved there (old links still work); Coach keeps its prompts as Coach → Coach prompts (part of #331).
- In the knowledge base you add notes to any article (change or remove them, with Undo) and write your own custom articles in Methods, Workouts and Articles, or ask your AI coach to draft one; shipped articles stay read-only. A private article may now stand on its own, without naming a shipped article it adds to (part of #331).
- Plan → Calendar · Week on a phone: the first day is in the first screen. The status is one short line, and plan against done and the icon key are one closed row below the days (#463).
- Today: "This week" and "Coming up" are one "Ahead" tile, and "The day in numbers" for today moved to Health → Recovery & sleep (another day's page keeps it). Coach → Messages no longer repeats today's advice card; it keeps the earlier versions and the continuity check (#463).
- Training → Activities on a phone: one search box and sport chips (period and order in a closed row) and a card per activity instead of a clipped table; the Training and Coach tab rows wrap instead of clipping their last labels (#463).
- Settings → Publishing and sync has "Send missing activities": switch on "Send activities that are missing on Garmin" and every new activity from your other services (intervals.icu, imported files) goes to Garmin once, so its training load, recovery and training status are complete. Only activities after you switch it on are sent; an activity Garmin already has (also from a bike computer that recorded the same session) is skipped; an activity only on Strava has no original file and is skipped; each one can be removed from Garmin again. It replaces the intervals.icu switch for indoor rides: if that was on, it stays on with its start date (#559).
- Today: "+ Note" and "+ Pain or niggle" are one say-it box with two chips ("I'm ill", "Something hurts"). Your AI coach turns what you write into a draft card (a note with tags, a complaint or an illness) that you check and save with one tap; fields it filled carry a small mark, tags have Undo and a pain score stays empty until you choose it. Without an AI coach, or when it is slow or fails, your words stay and the plain fields are open (#463).
- Move, swap or skip a planned session by talking it over with your AI coach in the chat (#382).
- A session that a plan change took out now links to that change, where you see why and can undo it (#557).
- More portal distances, paces, weights and temperatures now follow your Localisation choice, including body charts, race predictions and calendar summaries (#436).
- RPE and Feel after a session are chips you tap instead of two selects. Without a value from your watch, a chip is suggested from your heart rate zones, the length of the session and the plan it completed (marked with a star and an accessible name); it is saved only when you tap it, and Clear brings the watch value back (#463).
- Training → Zones & thresholds: a maximum heart rate the data shows (the highest of the last 12 months, from at least three sessions, only when it is above your plan's value) comes with "Use this": one tap sets it, the history logs it and Undo brings back the value it replaced. About you offers "from your data" heart rates the same way. What Garmin and intervals.icu hold is behind one line, "Differs from your watch", instead of two extra columns (#463).
- The coach's week review mail lists the coming week under "Coming week" instead of "Today", shows the week view's bars of plan against done, and lays out the review's headings, lists and attention lines instead of showing Markdown marks (#588).
- Today → Diary shows each day's own numbers in one compact line above its entries: overnight HRV, resting heart rate, the night's sleep, and fitness and form. Each number opens where it is explained (the metric's chart around that day, the day page, Training → Form). A share link that only shows the diary does not get them (#590).
- Training → Activities: the filters no longer fill the screen. They fold into one closed Filters row that names what is chosen (sport, period, order) with a count; open, it holds the sport, period and order. Reset filters next to it shows every activity again (#591).
- Training → Activities is a feed of cards: per activity the key figures large (distance, time, pace or speed, climb, heart rate or power), the route on a small map and the first photos with how many more. A wider screen can still switch to the table, kept on the device (#593).
- Plan → Progress is a new tab: plan against done as a card per week (this week and the three before it) and the chart per week (it was Training → Form → Plan against done; the old address leads there). The calendar is easier to read: the week view has plan against done as one closed row on top, and in Week + Overview every day is open (no folding); the month (grid and Overview) has the running week's plan against done as a closed row on top, and in the Overview every day is a closed tile with a summary of the day. The calendar's controls stay in view while you scroll, in every view (#592).
- Coach → Settings no longer has the "Trainings you give" card: it only explained the purpose "Coached by me", which you still choose on the activity, and a title with "training geven" is still recognised (#595).
- Settings → AI coach → Tasks is now the one place for every task: per task what it is for, on or off, when it runs, its model and what it cost in the last 30 days, in groups. The task cards moved there from Settings, which keeps the switch, the providers, the monthly limit and the cost report (#596).
- Pages load faster: VibeSynergy keeps its database connections open for reuse instead of opening SQLite again for every query, and reads a training-method article once per text. On a three-year test set Today's data comes about 3 to 4 times faster and the calendar and plan about 3 times (#597).
- Strength workouts are clearer: every exercise is a numbered row whose closed line shows a symbol when it has an explanation or pictures, so you see there is more before you open it. The strength sessions are named in full words instead of abbreviations (for example "Strength build: squat 55 min" instead of "Strength MT-A 55'"), and the AI coach is asked to write names without abbreviations (#598).
- AI coach: fewer new versions of the day's advice, to cut cost. By default at most 2 updates a day (was 10) after 30 quiet minutes (was 5); settings still at the old defaults move once, a value you chose stays. A new task, Advice check (Settings → AI coach → Tasks, under Daily advice), lets a light model read the advice and the new data first and answer whether it changes the advice; only then the advice runs again. A note, pain, your check-in and a reply always do, a sleep-check change alone never does, and without a model chosen for the check everything works as before (#602).
- Settings → Publishing and sync: "Send missing activities" to Garmin has a second box, "Also send activities that are only on Strava" (off by default). With it on, VibeSynergy builds a FIT file from Strava's data (route, heart rate, power, cadence, altitude) two hours after the activity ends and sends it to Garmin, so intervals.icu gets it from Garmin too; an activity entered by hand on Strava becomes a manual activity on Garmin. Strava's API terms limit passing its data on; you take that risk by ticking the box (#601).
- AI cost, part B: each AI coach task sees only the tools it needs and reads knowledge-base articles on request; chat tool results are cut at 8,000 characters; the day's workout insights are written together at the evening review's time; replans run once a day at that time, except for a new injury or illness (#604).
- The MCP connector address is now the short `<public address>/mcp` (Settings → Sharing, `vibesynergy mcp --url`, the install docs). Apps linked on `<public address>/vibesynergy/mcp` keep working; each address has its own sign-in metadata and a token only works on the address it was issued for (#605).
- A planned session no longer shows "match uncertain" because one activity fits two sessions of a day. After a pilates class is swapped for a core session, an activity goes to one session only: the session of its own sport first, and a core session that falls back on strength or pilates activities gets the one closest to its planned length. Two sessions of the same sport, or activities that cannot be told apart, stay uncertain.
- Quick add (+) now starts with one line, "Say what you did or plan": your AI coach turns a sentence like "ran 10 km on Tuesday" into a card to check and save, with the type, day, time, sport, title and done or planned filled in and marked (a past day always means done, a later day planned; anything the sentence leaves open stays empty). It also reads complaints, illness and diary notes, the same as Today's box. Measurement, Morning check-in and the four types stay behind plain buttons, and the line is greyed with a link to Settings → AI coach when no AI coach is set up or its monthly limit is reached. "Tell your AI coach" is gone from Quick add: the chat button does the same (#463).
- Settings → AI coach is one page: a "Set up my coach" box where one sentence gives a list of changes to your coach's profile, style, detail, language and which tasks are on (with the change in monthly cost), applied with one tap and each line with its own Undo; then closed rows for Your AI coach, Tasks, Limits and provider (with its own Save) and Advanced (cache and coach prompts). Your notes stay on Coach → Memory; the old Coach settings, Tasks and Coach prompts addresses open the page on their row. The planned task "Answer to your reply" says that a reply makes a new version of the daily advice (#463, #606).
- On a desktop screen a notice in the header (such as "Advice for today updated …") now sits on its own row under the menu instead of squeezing the menu items into each other (#615).
- Plan → Calendar: the date picker (the month and year button) now works in every view. In the Day view it shows the month's days and a tap opens that day (it showed rows that did nothing); in the Week view a tap on a day opens that week with that day open, and a tap on a week row or Enter opens the week (#616).
- The calendar subscription (iCal feed) shows a recurring training such as "Training geven" once: an event that links its planned session, and a coaching event on a day whose plan has its own "Training geven" session, are that session, with the event's name and start time in its description.
- Today → Diary says a note first (#463): the same say-it box and check-and-save card as on Today, where your AI coach fills the tags (marked, with Undo for the tags) and the plain fields stay when it is off, over its limit or slow; a tag can be added by tap and a note can have another date. The page shows notes and check-ins; the workouts of each day are behind "Show workouts", and its search is the Search page in the More menu (an old `#/diary?q=` address goes there).
- The full plan audit draws each method's sample from its own random stream, so a new method no longer reshuffles the others, and its baseline is current again.
- Start page: the "Calendar" link in Ahead and the activity links under Done are now full-size touch targets, so they no longer sit too close to the control above them (#628).
- AI apps can read an activity's photos and videos with the new `media.read` permission (off for every existing app and token until you add it): three read-only tools list what is stored and give a one-time download address that works for five minutes and serves the copy a share link shows, without the camera's location, never the original. Every call and every use of an address is in the audit log (#624). The consent page leaves the optional permissions (media.read, publish, plan.write) unchecked.
- When `vibesynergy update` (also the server deploy) fails to migrate the database, it now puts the previous version back, restores the pre-update backup if the migration had changed the schema halfway, says "Rolled back to <short sha>" and exits with an error; migrations are also tested in CI on a database filled with synthetic rows (#556).
- A key workout of your plan now shows a small key icon (named "Key workout" for a screen reader) next to the session in the calendar (week, month and day), on Today, and in the session sheet; a legend entry explains it. The plan's method says which sessions are key; the calendar items of the AI apps (`vibesynergy_calendar_items`) carry `key` on the workout too.
- Plan → Calendar · Week: plan against done is now part of the week's note instead of a separate block. The note's summary says the hours done against the plan; opened, it shows the conclusion line, the bars per sport and the icon key, with a link to every week in Plan → Progress (#617).
- The week bars, the "is behind" sentence, the targets list and the filter now show the plan's core and stability sessions as their own row, "Core" (nl "Core en stabiliteit"), with its own icon instead of a second "Strength" row (#637).
- Today, the dashboard and the planning page load faster (#594): the planning page reads the plan, its method and the on-track thresholds once instead of once per week, Today no longer works out the same five baselines twice, and the duplicate check on the load no longer compares every pair of activities. The numbers are the same.
- `vibesynergy webhooks unsubscribe withings` (and subscribe) now removes every Withings notification of this install, also those that still point at an earlier public address, not only the current one (#619).
- Refresh and a new Compact button are small icon buttons on the left under the header (with a name and tooltip). Compact keeps one part of a screen open at a time (the default); All open lets you open several. The choice is remembered per screen on each device, and the button shows only on screens with collapsible parts. The More menu now shows its sections collapsed and opens on the section of the page you are on; tap a heading to open another (#618).
- A reply to a coach report gets its own short answer from your AI coach in the same thread: one call without tools on the new task "Answer to your reply" (a model is chosen for it under Settings → AI coach → Tasks; without one a reply is read by the next advice update only, as before). The Tasks page no longer shows a placeholder for it (#606).
- Photos and videos of a workout now have a caption and a visibility you set with Edit on the workout page (explicit Save, with Undo, kept in the photo history): Only you, or On share links. A new photo or video starts as Only you and never shows on a share link or in its activity feed until you share it; the ones that were there before stay on share links. Share links name photos by a new opaque id and the old ids keep working; an AI app with `media.read` still sees every photo and video that is not removed, with its visibility. Database migration 0109 adds the visibility, the opaque id and the table the coming upload transfer uses; run it on a copy of your database first (#624).
- AI apps can add photos and videos to an activity with the new `media.write` permission (off for every existing app and token until you add it): two tools start and finish an upload, and the file itself goes in resumable chunks to a one-time address on the same public address, never through the chat. The file is checked by its content, size and checksum, stored like a photo you add yourself (a photo you already have is not stored twice), and the camera's position is removed from the kept original unless the app asks to keep it. A new item always starts as Only you, whatever the app asks. Each connection can add 1 GB a day (`[server] media_upload_quota_mb`) and have 10 uploads open; abandoned uploads are cleaned up daily; every step is in the audit log (#624).
- MCP sign-in hardening: the token endpoint refuses a repeated `grant_type`, `code`, `refresh_token`, `client_id`, `code_verifier` or `redirect_uri` and a multipart body; `<public_url>/mcp/.well-known/oauth-protected-resource` names the short address; the public service no longer redirects `/mcp/` (a redirect built from the Host header). Connected apps keep working; no new login (#608).
- An AI agent connected over MCP can now be started by the same triggers as the built-in AI coach: every task it would start (scheduled reports, new data for the advice, a reply, a done test, an insight) is recorded as a `coach.due` event in `vibesynergy_events`, once per idempotency key, whether or not the API coach runs. An entry written with that key is logged as a run by "mcp agent" at no cost, so Settings → AI coach → Tasks shows who did what; such an update for new data counts for the day's maximum of automatic updates, and nothing is spent on the advice check while the built-in coach is off (part of #643).
- Running the `vibesynergy` CLI by hand on an install whose secrets key is a systemd credential now explains that only the service units get the credential and how to run the command with it; INSTALL.md describes this, and CI restores a backup of a synthetic database into a fresh directory and checks integrity and row counts (#531, closes #620).
- `vibesynergy check urls --remote` also asks Strava and Withings where they send notifications and warns about each one that still calls an earlier public address; the "Moving to a new public address" checklist now covers share links, calendar feeds, DNS and how to verify the move (#530).
- An AI agent connected over MCP can now do more of what the built-in AI coach does (part of #643): `coach.due` also names your chat message that got no answer (task `chat`) and a conversation whose summary needs updating (task `chat_summary`); the new `vibesynergy_chat_reply` answers in your VibeSynergy chat as the AI coach, in your one permanent conversation, and `vibesynergy_chat_summary_write` writes the summary. A week, month or other report an agent writes for a due task is now mailed like the built-in coach's (once), and an entry only counts as the run of a task when it is of the type that task writes.
- An AI agent connected over MCP can now do the same replan as the built-in AI coach (part of #643): `vibesynergy_plan_replan_preview` shows what the plan builder would change from a day on, and `vibesynergy_plan_replan_apply` runs it as one plan revision with undo, under the same approval rules as every plan change. `coach.due` also names a `replan` task when the built-in coach would replan, and answering it logs the run as the MCP agent's.
- Settings → AI coach → Tasks: every task an AI agent can do now has a choice "Who handles it": AI coach in VibeSynergy (as before), Your own AI agent or Both (part of #643). With your own agent the AI coach's run of that task is skipped (no cost, no model needed) and only `coach.due` is recorded; with Both the first entry with the idempotency key wins. The agent choices are greyed until an MCP connection with the `coach.write` permission exists or has existed. The plan revision (task `replan`) follows the same choice: with your own agent the AI coach queues no revision and the changes wait as `coach.due`. When your own agent handles the chat, the chat accepts your messages even with the AI coach off, records each as `coach.due` for task `chat` and says "Your own AI agent answers here."; `vibesynergy_harness_tasks` shows the `handler` of each task.
- Settings → Publishing and sync → Send missing activities has a second switch, for Strava (off by default, nothing from before you switch it on): new activities from Garmin, imported files and intervals.icu that Strava does not have are added to Strava once, as the original file, two hours after they end. An activity Strava already has, also from another device or through Garmin's own link, is skipped, and nothing from Strava goes back to Strava. The switch is greyed with its reason when Strava is not connected or may not add activities, with a button to give that permission. Strava cannot delete an activity for VibeSynergy, so Undo stops keeping track of it and links to it on Strava (part of #559).
- The first Start page after a restart is as fast as the next one (the portal asks its first pages once in the background after a start), and a page no longer works out the same sick days and thresholds again for every figure: they are read once per request, with the same result (#594). The indexes on activities by date and on notes by start date that the issue wondered about already exist and are used, so no migration is needed.
- The plan builder audit (#290) also checks what an AI coach works with: the plan checks run on every stored season without a check stopping, and the replan tool (preview, apply from a day, undo, apply again) writes nothing in its preview, changes nothing before its day, restores the plan on undo and is idempotent.
- Garmin naps are kept as measurements (`sleep.nap_duration`, `sleep.nap_count`), apart from the night's sleep; Garmin's running economy, cycling ability and stamina curve are archived once a day for later mapping (#125).
- With your own AI agent handling the chat, the small forms of the chat functions (today's advice, change a planned session, activity feedback, week review, threshold, diary note, race) now work too: the form is stored with your message, the `coach.due` for the chat names the function, and the agent reads its goal, instructions, your answers and context with the new `vibesynergy_chat_function` before answering with `vibesynergy_chat_reply` (part of #382, #643). The plan form still stays with the AI coach in VibeSynergy.
- Photos and videos over MCP: a new `media.delete` permission (off for every app and token until you add it) lets an app hide a photo or video, nothing is erased; `media.write` now also changes captions and visibility and shows hidden items again. Settings → Sharing → Photos and videos shows, per app and token, which of the three rights it has, lets you take one away at once, and lists what it did (#624).
- Settings → Publishing and sync → Send missing activities has a third switch, for intervals.icu (off by default, nothing from before you switch it on): new activities from Garmin and imported files that intervals.icu does not have are added to intervals.icu once, as the original file, two hours after they end. An activity intervals.icu already has, also through its own Garmin or Strava link, is skipped, and an activity only on Strava is shown as having no original file. Undo deletes the activity on intervals.icu again (closes #559).
- Fix: a workout that arrives from Strava first and is merged with its Garmin copy while its AI-coach insight waits for the evening keeps that one waiting run. The workout page still says when the insight is written, publishing it from VibeSynergy no longer starts a second insight run, and the evening run reads the workout, its plan match and its key under the id it has by then.
- Training has a new tab, Workouts (#443): the ready workouts per sport with how long they take, and your own with a small icon. Open one to see its steps and repeat blocks, copy it into your own (with Undo), or use it on a date; the item sheet's "Pick from the library" lists the same workouts and links there. Your own workouts are private knowledge-base articles (topic `custom-workout`), so your AI coach can write them and `vibesynergy_workout_library` lists them with the sport profiles of the workout method, which say which fields a step of each sport can have.
- The AI insight for a new activity now comes right away, as soon as the activity is complete, instead of at the evening report. On the Insight card (Settings → AI coach → Tasks) you can choose "With the next coach run" or "At a fixed time" (you set the time) to have the day's insights written together in one run; an activity still gets one insight, within the monthly limit.
- Fix (#659): top notices (the coach's skipped advice, an injury with no pain logged) show in the page's language even when the language follows the browser, with dates in your date format. A name you set for an activity (you, or the AI coach) now shows in every list, the calendar, the day view, the iCal feed, the MCP tools and mails, and keeps winning after a sync. The demo source names its sessions in Dutch with the Netherlands region.
- Your own AI agent now also gets the insight rewrite after you change a workout's text: a `coach.due` for the insight task (reason `text_changed`), once per text version, after the quiet minutes and within the daily limit. The insight timing setting does not delay it.
- AI apps can read the power curve and the fastest running splits (400 m to a half marathon) of one activity in `vibesynergy_activity` (`efforts`), computed from the stored stream without any Garmin call (#125).
- Workouts (#443, phase 2): you can change your own workouts in Training → Workouts: name, what it is for, sport, and the steps and repeat blocks (add, move and remove them), with a preview of the structure and an explicit Save; a field the sport does not have is greyed with its reason and never blocks. A save is logged with an Undo, and what you typed is still there when you come back. "Save to library" on the item sheet of a workout on a date keeps that workout as one of your own. `vibesynergy_plan_session_set` takes an own workout (`template_id` `own:<slug>`) as template.
- AI coach: the knowledge base, the insight prompt, the MCP tools and the docs no longer say a workout must be public on Strava for its AI insight; publishing from VibeSynergy and the evening routine write it, public or private. `vibesynergy_activity_insights` drops `strava_public` (#671).
- Publishing: a workout without Garmin figures (a MyWhoosh ride uploaded to Garmin Connect, or another source) is published with Strava's figures, or else its own time, distance, heart rate and power, instead of "no Garmin figures to publish yet" (#672).
- Training → Workouts: the exercises of a strength, core or mobility workout open to their explanation and pictures, as they do in a planned workout (#669).
- Today → Diary is the feed of each day again: the workouts (with their own notes) show with the notes and check-ins, without the "Show workouts" toggle (#670).
- Pilates is a sport of its own, grouped under core and stability instead of mobility: a Pilates activity or class shows in the core row of the week bars, does a planned Pilates class (not a planned mobility session), and "Pilates and mobility" is now just "Mobility" (#673). No data is changed; it is a classification only.
- Training load: the stored load of a strength or other non-run session now follows the run threshold it was computed with, so a corrected threshold recomputes it; a heart-rate stream with little or no valid data falls back to the session's average instead of counting as almost no load, and the load records the method actually used; NaN or impossible heart-rate values (or rest, threshold and max out of order) count as missing, never as maximum intensity. Stored loads and time in zones are recomputed on the next read; no data is lost (#680).
- Heart-rate zones now start exactly where Friel puts them (zone 2 at 85% of LTHR when running, 81% when cycling, no longer one bpm late), and with a max heart rate below the top zones those zones are empty instead of running backwards. Time in zones and the heart-rate load now read a stream the same way (each sample holds until the next one), so an interval session's load and zone time agree; zone times and loads are counted again once (#681).
- Two caches no longer serve a stale result (#682): the sleep check is counted again when the exact usual bedtime, the time zone or the method version changes (a minute at the window edge can change the verdict), and time in zones no longer keeps an empty result for a stream file that was only missing for a while, nor after the file at the same place changed. Sleep checks and zone times are counted again once.
- Plan builder: a small revision (an absence, a C race) no longer renames or rewrites the core and mobility sessions of other weeks; their template now follows from the week, not from the number of sessions before it (#679, P05).
- A failed update never puts the pre-update backup back over a write made since: the restore now holds the database's write lock while it compares every table (also tables the migration altered) and replaces the content, so a write cannot slip in between, and it refuses when a table differs, the lock cannot be had or the check itself fails (#675).
- Plan builder: the recovery rhythm now runs on over the change from base to build (and between phases that both follow the rhythm), so a recovery week no longer comes a whole cycle late after the phase change (#679, P03).
- Training → Zones & thresholds: the maximum heart rate suggestion no longer comes from a one-sample sensor spike. It reads the heart-rate stream and offers the highest value held for about ten seconds, from that sport's own activities, names the activity it came from with a link, and has an Ignore button next to Use this: the ignored value from that activity is not offered again, it shows in the history and can be undone (#695).
- The block VibeSynergy writes into a Strava or Garmin description has a new frame: it opens with `<*Vibesynergy*>` and ends with an empty line and `<* https://vibesynergy.nl - Your data, your health, your potential. *>`. A block published with the previous frame is recognised and replaced in place at its next publication, never duplicated; the publication preview and the text restore, diary import and workout texts read both frames (#697).
- `vibesynergy update` now installs the dependency versions the release was tested with (the pinned set from `uv.lock` ships in the package and is used as constraints), so an updated install runs the same versions as the container and the tests (#677). The first `uv tool install` still resolves freely; run `vibesynergy update` once after it.
- Update reports and `deploy.json` no longer carry raw output of the install or migration: credentials in URLs, e-mail addresses, key-like values, addresses and home folder names are removed, only the kind of error stays. Database backups and update reports are readable by their owner only, and a backup that stops halfway leaves no partial file (#677).
- The knowledge-base articles on energy availability (REDs) and tapering now have Dutch and English text and say what the sources support: no single energy-availability cut-off or diagnosis from one number, and the taper advice separates the research (up to 21 days, volume −41–60%, intensity and frequency kept) from method choices and individual adjustment (#683).
- Pain score 3 and 4 no longer look like a contradiction: the diary's warning on a complaint starts above 3/10, while today's advice already keeps hard work easy from 3/10, and the advice says so. The two numbers live in one place in the code, the `injury-method` article explains them, and the training-load article now separates the running-distance rule (the study is about distance) from the duration rules of thumb, and says when the ACWR flag only explains, when the coach weighs it and what it limits (#684).
- A recovery week now takes its hours from the planned hours of the load week right before it (a peak week included), not from the last base or build week, so the plan builder and the plan audit use the same reference; each method card says so (#679).
- The diary's Delete button (and the "Discuss with your AI coach" button next to it) is now a real 32 px target with room around it, also as the "Really delete?" question and at 200% text size, so it meets WCAG 2.2 target size at 320, 390 and 1280 px; a browser test guards it in Dutch and English (#685).
- A plan session's sport family no longer depends on the first word that happens to match: `trail_walking` and `trail_cycling` are walking and cycling, not running; only a plain `trail` is running (#686).
- Plan workout titles are read as quantities: "1 uur 30 min" and "2 hours 15 minutes" count as 90 and 135 minutes, and a repeat such as "6 x 3 min" or "4 x 1 km" gives its core (18 minutes, 4 km) but no total, because warm-up and cool-down are unknown. Planned length and distance now carry a source and a confidence (#686).
- `vibesynergy load show` ends on your calendar day (your time zone), not the server's, so a server in another zone just after midnight shows the right days. The usual bedtime and wake time in a sleep check follow your 12 or 24-hour clock choice, and background runs read the portal language through the same function as the AI coach (#686).
- The plan builder's regression check now counts every case that has an error-level failure, also when a warning of the same kind comes first, so a change to a plan method or the season method can no longer pass while it makes plans worse. The fast audit's known-failure list now also records whether a case fails as an error or a warning, so a warning that turns into an error is caught (#678).
- `vibesynergy update` now proves the new version runs before it says it succeeded: after the restart it asks the service which commit and database revision it runs and that it started after the restart, and only then reports "ok". A refused restart, a service that does not answer in time, the wrong version or a manual restart is reported as a partial update (exit code 1) that says what is done (installed, migrated, started, verified). Database backups are written under a temporary name, checked and flushed to disk before they get their final name, so an interrupted copy can never be chosen or push out a good one; `vibesynergy db restore-drill` restores the newest backup into scratch space and reports how long it took and how old it is (#676).
- Strength steps on the Garmin watch no longer show "Next: Go" instead of the exercise: the rest between sets (and the pause until Lap) is now Garmin's own "rest" step type, as Garmin Connect builds strength workouts; the workout is redelivered once (#715).
- One sport-family mapping now serves the plan, the activity presentation (pace, speed or time only) and the plan's sport types, so the same activity is the same family everywhere. Rowing and multisport have no plan family, `trail` is a run only when no other sport word is present, Pilates stays its own family under core and Yoga is mobility, and a provider's own key such as `road_biking` or `lap_swimming` is accepted as a plan sport (#686).
- Plan weeks keep their hours target, feasible range, counted minutes, non-counting minutes and a reason (when target and feasible differ) as separate fields: in `vibesynergy_plan_model`, in the plan revision diffs and in the plan audit (`week.hours_fields`); a fixed session is linked to its moment by a stable key (#679 P04).
- The calendar day is the user's day wherever the server clock used to decide it (default dates in the intervals.icu mirror, events, race mirror, inbox count, starting weights, plan checks, gear sync and search), also just after local midnight and around both clock changes. One language order serves the reports, the coach prompts and the published text: the coach language, then the Settings → System language, then Dutch for a background task; an English coach language now reaches the AI coach also when no coach profile is chosen (#686, #273).
- The plan builder audit report keeps per case and invariant the worst severity, first date, largest deviation and affected weeks, shows an error example and a warning example apart, and `vibesynergy plan audit --against earlier.json` lists the cases a change resolved, made worse or newly broke. The weekly full run now also tracks how many known failures are errors, so a warning that turns into an error fails it (#678).
- The morning and evening advice now read the same training load as the dashboard: an ACWR above 1.5 gives the same "no hard training" flag there (it signals, it never refuses or blocks), and the AI coach sees the load numbers in its inputs (#684).
- Plan builder: a load week of base or build never rises more than the knowledge-base ramp above the load week before it, also without a recent start; the hours rules of recovery, taper and ramp refer to the planned hours of the week before a B or C race cuts them, and the peak week is the method's own share of the maximum. Each method card and the plan audit say so (#679, P06).
- Passkeys now state their policy: sign-in and registration work only in a top-level window on the portal's own address, and an embedded or cross-origin attempt is refused (#677). Nothing changes for a normal sign-in.
- Unsaved drafts now belong to the signed-in athlete: they survive a reload and signing in again, and are cleared on log out, "Log out everywhere" and a revoked session, together with the chat text you had not sent yet and a tapped notification's pending page (#677). Drafts open at the time of this update are carried over.
- The hours maximum is reliable (#731): a new plan setting, "The hours cover" (Plan → Settings → Hours), chooses whether your maximum covers all training (the default, as before) or endurance only, where strength, core, mobility and group classes come on top and are counted separately. The builder, the week's hours fields and the plan audit follow it, and a week above the maximum must carry a flag or the audit fails. When you change your hours and weeks you agreed to cannot follow, the revision now says so once, naming those weeks, instead of leaving a silent mismatch.
- Plan builder: B races now steer the rhythm (#730). The week after a long B race (more than `[races.B] recovery_week_over_minutes`) is a recovery week with its long session capped, the rhythm counts again from it, and a B race's week has at most one sharpening session per sport and no hard strength in the days before the race; all values come from the season method. The plan audit checks it (`rhythm.after_b_race`, `week.b_race_shape`).
- The plan builder's long-session path: the long session keeps building from the longest one so far, also after a race week; the knowledge base can set the share of the maximum it reaches before the taper (`reach`), the brick run grows with the phase, and a sport no longer starts far below its recent average (`[recent] sport_floor`). The plan audit checks all three (#732).
- A week's note no longer drifts away from its week (#733): when a revision changes a week's hours or sessions and leaves its note as it was, the revision carries a `week_note_stale` flag and the replan run asks the AI coach to rewrite those notes; the new plan check `week.note_matches` shows a note whose total hours or race priority differs from its week as outdated.
- Plan revisions stay local and stable (#739): a settings change that is only about mobility or core now changes only the mobility or core sessions (no week, no other session, so the day pattern of the season stays as it was), the plan audit checks it (`revise.local_setting`, `revise.day_pattern`), and `vibesynergy_plan_model` leaves sessions that a revision took out out of its answer unless you ask for them with `include_superseded`.
- Plan builder: a race's own estimated time counts in its week (#734). The season method's `[races.<P>] race_load_share` and `race_load_max_share` take it off the week's hours, a group session on a race day is not counted twice, the recovery rows after a B or C race grow with its length (a week or more for an ultra), and the plan audit checks `week.race_load`.
- Plan builder: test scheduling follows the season method's new `[tests]` (#735). No test within `race_buffer_days` of a race, at most `per_recovery_week` tests in a recovery week, and a retest after `retest_weeks` for a sport whose key sessions are in % of its threshold; the plan audit checks it (`test.near_race`, `test.per_week`, `test.retest_due`, next to `test.spacing`).
- A limit the plan cannot read into exercises or a paused sport (no reading) now puts its own words as a reminder on every strength, core and swim workout until it ends or passes its end date, instead of fading from the plan after the first weeks (#736). A review date was already part of a limit (`review_on`); the limit is marked due when it passes. New plan-audit invariant `limit.reaches_sessions`.
- Plan builder: strength follows the knowledge base periodisation (#737, STR-1, STR-2). Two heavy sessions in the base, one maintenance session (`strength_sm`) in build and peak, none in the last 10 days before an A race, placed after the week's key session; this holds for every training method and for the builder without one (the season method's `[strength]`). Two methods keep heavy strength in their intensity or build phase and say why in their method card. The athlete's `strength_place` stays retired.
- A planned session tied to a calendar event leaves the plan when the event is gone (#751): when an event is deleted, its series ends or one date is cancelled (also in a synced calendar such as RunSynergy), its future sessions are taken out as one plan revision with undo; the week's hours and targets go down with them and the week note is marked stale. The new plan check `fixed.event_exists` flags a session tied to a missing event.
- Plan builder: swims get intensity and real endurance (#738). The season method's `[pattern.swim]` uses `swim_steady` in the base, a CSS-pace set (`swim_css`) in build and peak and a long swim (`swim_long`) every week; before an open-water race (`[open_water]`: middle and full triathlon, 3800 m and 5 km swims) the long swim is one continuous swim of 1.5 to 3.8 km (new template `swim_continuous`). A swim's time estimate follows each step's pace zone instead of one flat pace (reference CSS 2:00 per 100 m), and the plan audit checks it (`swim.zone_pace`, `swim.css_set`, `swim.continuous`).
- A settings change leaves the weeks you agreed to as they are and says so (`hours_cap`). That flag now has an action: `vibesynergy_plan_replan_preview` and `vibesynergy_plan_replan_apply` take `release_agreed`, which builds the weeks agreed through a plan revision again with the new rules, as one revision with undo; your own edits to single sessions stay. Your own agent writes at once, the AI coach on your request (`requested_by_athlete` with `request_ref`); otherwise it is a proposal under Waiting for you.
- After a rebuild (#755): a week the sessions cannot hold (every one at the knowledge base's maximum) gets the hours its sessions hold and the entry names it; a fixed coaching moment counts its slot length, not the steps of the group workout; and the replan queues the AI coach's rewrite of week notes that went stale.
- Maintenance: the old calendar page file and three unused names are gone, the portal's recovery check-ins and the MCP diary now share one projection, and the duplicate-activity search only compares with sessions still running at that start.
- The vendored front-end bundles (echarts, maplibre, icons) now have their SHA-256 hashes recorded in `vendor/SHA256SUMS`, and a test fails when a bundle changes without its sum (part of #677).
- Plan checks name three more things: two hard sessions on one day, an easy and a hard session of one sport planned at overlapping targets, and a build season whose long sessions never practise race pace and fuelling when the method has such a session (information only). A triathlon's distance now follows its kilometres before words like "half" or "xxl" in its title.
- The plan builder no longer puts two hard sessions of different sports on one day: a hard swim, ride or run next to another hard or key session moves to another free day, or becomes its easier template, so a triathlon week keeps the method's hard days one session each (#761).
- The coached session of a fixed coaching moment keeps its link to the moment when a RunSynergy group training writes its workout, and a replan gives the link back to such a session that lost it (#763). Before, that session counted as your own edit, stayed shorter than the moment's set length and kept `fixed.honoured` open; its own content stays, its length is the moment's.
- The plan builder's warnings (a setting that did not fit, mobility and core defaults from the method, sessions moved to another day, sessions that could not be placed, hours the sessions cannot hold) now follow your language from Settings → System, in the replan and plan previews and in the replan result; Dutch is unchanged. The rest of the plan builder's texts is still Dutch (part of #273).
- A session a plan change took out (an event that ended, a rebuild, a revision, a sync) no longer shows as "skipped" in the calendar, the plan page and the plan model, also for ones stored earlier; only what you (or an AI coach on your word) skipped does. The change stays in the revision log (#767).
- AI coach text no longer uses internal names such as "floor is flag": the coach's safety inputs carry the plain meaning of each level and rule in the athlete's language, the coach rules and protocol say never to use internal names, a summary with one is refused, the continuity check flags stored ones, and plan notes no longer show knowledge-base setting keys (#766).
- A plan change that reaches past the plan horizon now says how many weeks, sessions and days it touches beyond it, counted apart (part of #679).
- More of the plan builder's texts follow your language from Settings → System (part of #273): the missing-rule lines of the knowledge base (race, test, limit, mobility and core rules), the race block warnings, the missing-method line, the "not used any more" line in the preview and the lines of a new revision's log entry. Dutch is unchanged. Preferences, week notes, session names and workout texts are still Dutch.
- The rest of the plan builder's warnings follow your language from Settings → System (part of #273): your day and time preferences and where they landed, the long-session start and build lines, the race simulation, race block and hours-limit lines, the starting point of a build on recent training, and the "AI coach" lines and the "interrupted" mark of a revision's entry. Dutch stays as it was.
- Housekeeping (part of [#688](https://github.com/rvartanov/vibesynergy/issues/688)): unused code and strings removed from the portal and the query layer; no change in behaviour.
- The alert about a finished or stuck history fill and the test alert (mail and push) follow your language from Settings → System (part of #273); Dutch is unchanged when Dutch is chosen.
- Release evidence (part of [#677](https://github.com/rvartanov/vibesynergy/issues/677)): every update records the version, commit and a fingerprint of the installed dependency set (`deploy.json`, one line per update in `reports/releases.jsonl`, `vibesynergy version --details`, `/version`), and keeps the dependency set it replaces so a rollback restores the same versions.
- Garmin courses (with their routes) and gear details are archived once a day, only as a history of changes, for later use; health snapshots and ECG are not collected (part of #125).
- The week view shows one quiet line under the week header when the hours target is not what the week can hold, with three choices (the change that fits, move the target with undo, leave it) and the numbers behind "Details" (part of [#679](https://github.com/rvartanov/vibesynergy/issues/679), P04).
- Group trainings from RunSynergy: VibeSynergy's own words in the workout (intro, warm-up and cool-down cues, part names) and the change reasons follow the language chosen in Settings → System; the group's schedule stays as the trainer wrote it (part of #273, #779).
- Strength, mobility and core workouts use the exercise substitute a limit names (a machine press instead of push-ups): it replaces the excluded exercise when the workout is built and when it is re-rendered, and the limit line says what was swapped ([#787](https://github.com/rvartanov/vibesynergy/issues/787)).
- Plan builder: what follows a race. The week after a long C race (like after a long B race) is a recovery week with a capped long session, and the recovery days after a B or C race hold no strength training (values from the season method: `recovery_week_over_minutes`, `recovery_week_long_share`, `recovery_strength`). A hard test is a hard day with the method's gap to the other hard days, and your own hard group session keeps its day while the plan's hard sessions move; a test within `[race_sim] test_free_days` after a race simulation is left out (#783, #784). The plan checks `rhythm.after_race`, `race.recovery`, `hard.spacing`, `hard.race_counts` and `day.one_hard` cover them.
- A planned swim now takes as long as its steps take at your own CSS pace (your confirmed CSS threshold, else a reference pace), so swim sessions and week hours are no longer too short for a slower swimmer (#781).
- A knowledge-base note can now say which rule it departs from: your AI coach sets `departs_from` (rule ids) with `vibesynergy_kb_note_add` and `vibesynergy_kb_note_edit`, and the article shows the note with a quiet icon and "Departs from rule X". The rule still applies (#331; adds a `kb_note` column, migration 0111).
- A replan keeps your swims as they are but works out their minutes at your own CSS pace (also in `vibesynergy_workout_rerender`, which lists such a swim with `retimed`), and a race in the days just before the first rebuilt week now counts in the starting point: an A race brings its recovery weeks, a long B or C race makes that week a recovery week (follow-up of #781 and #783).
- Plan consistency (part of #789): a stored week without per-sport targets counts only the sessions that count toward its hours (the same rule as the week check), the RunSynergy link's list of group trainings leaves out dates you removed from the plan, and the Friel method article describes its strength phases as its rules do.
- Plan builder: the long swim before an open-water race is one continuous swim in build and peak for every training method, not only the builder's own pattern (#782); the plan check `swim.continuous` now also reads a stored plan. A steady swim's text gives the pace of the step's own zone (zone 3, 6 to 14 % slower than your CSS pace, in seconds at your CSS), the new check `swim.text_pace` flags a swim text that does not match its zone.
- Plan builder: a long run of days in a row with endurance training (#785). The season method has a maximum (`[rest] max_streak_days`); where a week would go past it, the builder makes the shortest day of easy sessions of that run optional, with the reason in the session's notes, and names it in the revision. A fixed moment, key, long and test sessions stay. The new plan check `rest.streak` reads the longest run in a built or stored plan (an optional session does not count).
- Week notes follow every change to their week (#788): a session you move, skip or put back, a week's hours choice, a concept the AI coach submits and a revert queue the AI coach's rewrite of a note that no longer fits (before, only a rebuild did), a fine-tuning step names the weeks whose note is still to rewrite, and a race-week note names only planned sessions with their planned length. A brick run's name shows whole minutes ("Brickloop Z2 23'", not "22.5'").
- Plan builder input is checked at one entry (#803): a minimum above the maximum hours (also after a partial change), text such as "false" for a yes-or-no setting, a custom distance that is negative, not finite or all zero, a goal with both a race and a new race, a race too close to prepare for, and a race more than two years ahead are refused with a clear sentence (Dutch or English) that names the field, in the portal, chat and MCP alike.
- Swims follow your confirmed CSS pace in every plan path (#800): a season draft no longer sizes every swim at the reference pace (reading the library's metadata reset it midway), and the pace now belongs to the request that loads it, so two requests never read each other's pace. Without a confirmed CSS the reference pace still applies.
- The plan check now runs more rules on a stored plan (hours fields, strength dose, stop and placement, the CSS set, the race-pace long run), so the same plan gives the same findings as a draft, and its answer carries `coverage`: how many rules ran, ran in part, were not checked or do not apply, with a statement that no finding is no approval for the rules not checked (#808).
- Plan builder: the default options are decided in one place (#804). An option you did not choose (rhythm, taper weeks, strength, tests, mobility, core) takes the training method's own default, in the portal form, in chat and over MCP alike, so the same request gives the same plan (before, a request that left them out got the builder's own 3:1, two taper weeks and strength and tests on, other than the form for 9 of the 15 methods). Choices you made or stored stay.
- The Norwegian method's double threshold day now reaches the plan: its morning and afternoon threshold sessions on one day stay as they are, with their time of day, instead of the second one being eased to an easy run. The pair counts as one hard day (#805).
- A rebuild of your plan keeps a planned multisport (a swim, ride and run on one day) whole: when you changed one part, the other parts stay too instead of one being replaced, and no loose session of the same sport is added. The plan check names a multisport with a missing or doubled part (#806).
- The plan builder no longer builds a plan from a method that cannot fill the goal (#801). A method for one sport (CSS swimming, Daniels, Lydiard, Hansons, Pfitzinger) is not offered for a whole triathlon, a sport method chosen for a sport it has no sessions for is refused, and so is a method id the knowledge base does not have; the form, preview, chat and MCP give the same answer as the draft.
- A small plan change no longer spreads far (#807): a replan with a last day (`to_date`, for example for a B or C race) keeps every later session as stored, recomputes the long-session growth, test spacing and hours cap only inside that window, and names what the build would have changed after it instead of applying it. The audit check `revise.local` now passes for the C race cases and its known-failure lines are gone.
- The plan builder builds each week from its hours: strength stays in the week up to your maximum hours instead of being dropped first, a week whose required sessions need more time than its hours gets that time (named in the plan), and a week whose sessions cannot fill its hours is lowered to what they hold, so a week's hours and its sessions agree (#810).
- Carrying out a plan change is now bound to the preview you saw: if the plan, the settings or the races changed in between (a second window, a sync, your AI coach), nothing is written and the dialog shows what would change now. `vibesynergy_plan_replan_preview` returns a `token` and `vibesynergy_plan_replan_apply` takes it as `preview_token` (#809).
- Race simulations and long bricks are checked against the knowledge base (#786): the plan check `race_sim.matches_race` warns when a planned simulation names another terrain than the race profile of its format, has a part that is no leg of the race, or uses an intensity band that differs without saying why; the race profile (terrain and simulation band per format) lives in the `race-formats` article. BRICK-2 reads the same in the article and the rule (2 to 3 rides of 4 to 5.5 hours with race-pace blocks and a 30 to 45 minute run, the last at least 14 days before the race), and `brick.grows` no longer passes without valid ride and run pairs and names the constraint that blocks a missing one.
- The plan audit measures what a method defines (#811): the method article states in `[intensity_check]` which targets count as its top intensity, the unit (time or sessions) and the denominator, fixed moments are shown apart as unknown instead of counted as easy, and a split in sessions allows one session either way; `workout.variety` compares the work a key session asks from week to week (a method can repeat its key sessions on purpose with `[variety] repeat`); `prefs.honoured` lets a hard limit of your week (rest day, race, fixed moment) win without a finding and names it when a preference gave way to a method rule; and the plan builder keeps each phase to the method's own weeks band when the season allows, or says which phases do not fit.
- The plan builder now uses the kilometres of a custom distance (#802): they pick the build-up of the nearest standard distance of the sport (bands in the `race-formats` article; a triathlon by its bike leg) and scale the long sessions, within the method's limits. A distance beyond the largest band is refused with a clear message, and the plan's summary names the goal properties (sport, distance, type, method) the build follows.
- Custom distance: replan and the plan checks read the distance band the kilometres map to, like the season builder (#830).
- The plan builder now plans the long brick pairs of a full-distance triathlon (#829, BRICK-2): in the last weeks before the A race the long ride becomes a brick ride of 4 to 5.5 hours with race-pace blocks and no cool-down, the brick run of 30 to 45 minutes follows it the same day, and the ride's text carries the fuelling cue (FUEL-2). The long ride still grows in the knowledge base's weekly step; when it cannot reach the pair's ride on your hours, the plan says so instead of jumping.
- The item sheet of an event shows the steps of its made workout and lets you edit its name and steps in place with an explicit Save; two events of one sport on one day each keep their own workout (#836).
- A workout whose publication was interrupted because Strava or Garmin was briefly down is now finished by itself, with the AI-coach insight of that moment; before, it stayed unpublished for good. A workout you unticked, or whose section an AI app removed, stays private on every place until you publish it again (#843).
- Training → Workouts: **New workout**, steps and repeat blocks added from other workouts while editing, and **Ask the AI coach** (your words, or shorter, easier or another sport) to have a workout made or adjusted and saved as your own, with Undo; you can reply to refine it (#443).
- The server keeps the newest 20 update logs; older ones are removed at the next update (#677).
- The knowledge base follows your language (#273). The 15 training methods with their cards, the plan builder's help lines and add-on reasons, and three reference articles (form zones, on-track threshold, swim data) now have English text next to the Dutch; the portal and `vibesynergy_kb_get` (also with a `language` argument) return the text in your language from Settings → System, and say "only in Dutch" when an article has no English text yet. Your AI coach writes in that language too. The articles still to translate are listed in `docs/kb/README.md`.
- The publication block now opens with `<*VibeSynergy*>` (compound names are written in CamelCase in public texts). Blocks published with the earlier spelling `<*Vibesynergy*>` are recognised in any letter case and replaced in place, never duplicated.
- A replan from a later date continues the rhythm and the phases from the weeks before it that stay as stored (a kept recovery week counts), instead of from next Monday (#824).
- `vibesynergy webhooks subscribe withings --new-token` replaces the secret token in the Withings callback URL and removes the callbacks with the old token.
- Two trainings of one kind on one day: events with the same name and sport at other start times are two items, and the new MCP tool `vibesynergy_event_workout` gives each event its own workout (steps, a ready workout or an attached planned session), delivered to the watch.
- Plan builder: in a week without a race the easy and steady sessions take the hours that were left open; the week of a B race gets lighter (named) when it holds more than its hours or one day is heavier than a normal training day, and strength it takes out is named (#810).
- The release command takes only a line that reads exactly as the Unreleased heading for that heading, never a mention of it in running text.
- The plan audit's session-length check also compares a swim name's metres with its steps and catches timed steps that alone pass the planned length in a session that mixes time and distance; a time trial's name states its effort, not the session, and a long run whose race-pace block does not fit is named at its real length (#831).
- Key sessions now build up over the load weeks of a phase instead of repeating the same work (#789): the steps per workout (reps, block length or minutes) are in the `[progression]` table of the season method, and the last step falls in the phase's last load week.
- Mobility sessions have 15 seconds of change-over between exercises, as a rest step on the watch (`change_over_s` in the workout method); `vibesynergy_workout_rerender` rebuilds sessions already planned (#845).
- Plan builder: an easy or steady session no longer disappears from a week without being named; when a fixed moment leaves too little for each, one session takes the minutes left; a week made lighter around a race shows the hours it has; and a long lone session in a B race's week is made shorter (#810).
- Plan builder: for a custom distance the training methods on offer and the plan's rules now follow the standard distance its kilometres count as, as the built plan already does.
- Strength, mobility and core workouts sent to Garmin show the rest steps ("Rest 75s", "Rest at least …, then Lap") in the language chosen in Settings → System; a workout already on the watch is not sent again for a language change alone (#273).
- The plan builder writes session names, descriptions, fixed moments and swim drill cues in the language chosen in Settings → System (Dutch when it follows the browser). Step cues that the workout method has in one language stay as written (#273).
- AI coach and plan builder: the shipped knowledge base keeps what installs had added themselves. A fixed sport moment is built from a workout template per sport and load; the advice tasks weigh your own words of the last days; the insight after a workout also covers older workouts it is started for, takes your correction into a rewrite and no longer mentions intervals.icu.
- `vibesynergy support bundle` writes one zip for a bug report: version, setting names, database, sync and job state, earlier updates and recent errors, without secrets, personal data or message text (#677).
- A threshold your AI coach proposes now records how it was written (from which AI app and role), like its other entries (#386).
- Garmin Health Snapshot sessions and ECG recordings can be archived: off by default, switched on per dataset with `extra_datasets = ["health_snapshots", "ecg"]` under `[sources.garmin]`, fetched at most once a day and archive only, so what is in them does not appear in metrics, the portal or the AI coach (part of #125).
- Plan builder: with a method that puts strength on the hard days, strength follows a key session that moves for a day preference, a rest day or a fixed moment, and stays off the days around a hard fixed moment (#810).
- Plan builder: a week whose long session is at its step or its maximum no longer stays below its hours while an easy or steady session can still take the minutes (#810).
- `/vibesynergy/health` tells its status and parts in the shape other monitoring reads (`pass`, `warn` or `fail`), and answers 503 when a part has stopped, so Docker then marks the container unhealthy. It no longer shows how many jobs there are or how long they run; the portal's data page and `vibesynergy status` do. `ok` stays.
- The plan builder has "What you can use": untick swim gear you do not have (or have the AI coach mark it away for a period) and the swim drills go without it (#256).
- Lab results can be stored: an AI app you give the new rights to see and to change your lab results (ticked when you connect it, or on a token in Settings → Sharing) saves what you tell it from a lab report, with the lab's reference range. Your AI coach takes a value outside its range into account, and a public line on Strava or Garmin never names a lab test. This update carries a database migration (0112) (#219).
- Your AI coach sees the laps and workout steps of a recent structured workout in its view of your day, so it can tell how each part went.
- Chat with the AI coach: a "Texts" function writes the name and public text of an activity, with Undo; a published activity whose texts are synced shows them first (#665).
- Groundwork for route planning: VibeSynergy can ask a BRouter you host yourself for a loop of a wanted length as GPX (`[routing] url`, off by default; no screen yet) (#315).
- AI apps: with the new `issues` permission (off until you add it) an app can look up existing issues and draft a bug report, a feature request or a comment, screened for personal data; you submit it from your own GitHub account (#316).
- Plan review: choose a model for it under Settings → AI coach → Tasks, and a separate AI looks at the coming two weeks of your plan when it changed and says under Waiting for you what does not fit. It changes nothing (#61).
- The MegaVibe mark stands beside "Part of MegaVibe" at the bottom of the portal, and the approved logo and icons live in one folder, `brand/` (#528).
- Your AI coach also sees the 7-night averages of your HRV (against your own range) and of your sleep duration (#322).
- Strength workouts follow the equipment you have: untick a barbell, dumbbells, cable machine or pull-up bar under What you can use in the plan form, and the workout takes another exercise and says so (#256).
- Plan → Build a plan has ready-made plans without the AI coach (10 km, half marathon, ride base): choose a start or race date and your training days, check the preview and put it in the calendar, with undo (#430).
- Plan review: ignore a finding under Waiting for you, with Undo and room to say why. Your AI coach gets the findings at its next run, and after many plan changes on one day the review looks once more (#61).
- AI apps can ask which services are linked (Garmin, intervals.icu, Strava), whether one needs a new sign-in, what they may do with each here, and which MCP server a service has of its own: `vibesynergy_linked_services`. VibeSynergy passes on no free API calls (#625).
- Strength weights fit your own dumbbells and plates: fill them in under What you can use in the plan form, and a weight is rounded down to what you can load (#256).
- The AI coach's activity report and evening review see which workout step each lap of a structured workout belongs to (part of #125).
- AI apps can file a bug report, feature request or comment on GitHub by themselves, if you want that: store a GitHub token for it (`vibesynergy support issue-token`) and give the app the new `issues.file` permission. Off by default, screened for personal data, at most five reports and twenty comments a day (#316).
- A Garmin sync takes much less time: it asks for today and yesterday every time, and for the six days before that once an hour or as soon as yesterday changes. A late correction by Garmin to an older day can arrive up to an hour later (part of #125).
- Once a week VibeSynergy checks how your AI coach did, without AI cost: reports that did not come or did not finish, tasks that got dearer, proposals that wait, rules that are not in use and predictions that drift. See Settings → AI coach → Advanced (#61).
- Settings → AI coach → Advanced shows what keeping the cache warm cost again; amounts below a cent showed as $0.
- An activity's page has a closed row Best efforts: a run's fastest time per distance, and the best average power per duration when the activity has power (part of #125).
- Health → Lab results: type in results from a lab report, see each test over time against its reference range, and change, delete or undo them. Tests outside their range come first; no share link shows this page (#219).
- Tapping a push notification opens the page it is about. Alert pushes name that page instead of the Inbox, an iPhone or iPad (iOS 18.4 or later) opens it itself, and an app installed on another of the portal's addresses no longer falls back to the start page.
- Chat with the AI coach: tell it what a done activity was or how it felt and it saves the purpose and effort with that activity, and when a public insight is not right it passes your correction on so the insight is written again. Two sessions of one sport on a day are matched to the two activities by length when that is clear; when it is not, your AI coach sees which activities a session could be and asks.
- Python dependencies updated to their latest releases.
- The dependency audit skips one Pillow advisory without a fixed release until 01-02-2027; VibeSynergy does not use the affected image arithmetic.
- The insight under an activity weighs more than the average: your AI coach gets the minutes per heart-rate zone, the peak against your threshold, your RPE and feel and Garmin's label side by side, and names a hard part in an otherwise easy session. When it is not clear which planned session an activity was, it writes about the activity itself and asks you. A note or your own effort added to an activity after its insight has the insight written again, as a changed text does.
- Fixed: "make my plan" and other chat functions could stop with an error on newer models when the AI coach asked you a question or started a function halfway through its answer (#921).
- Fixed: on newer models that always think first, the check whether new data changes your advice ended without an answer, so every change made a new version. The chat summary, the AI coach setup and the diary draft had the same tight limit and now have room too (#921).
- Today: while a complaint or illness is open, its tile stands next to your check-in, so you can say every day in one tap whether it is better, the same or worse. It goes into the same log as Health → Complaints, and when the complaint is resolved the tile is gone (#911).
- Plan builder → What you can use now also lists a resistance band and a foam roller: untick one and your mobility and core sessions take another exercise, such as a hamstring stretch with a towel, and say so in their notes. The AI coach can mark them away for a period too (part of #256).
- Every Garmin sync also archives when a device last synced to Garmin, to measure whether a sync can later ask Garmin for less when nothing is new; what is fetched stays the same (part of #125).
- Health details stay out of your public texts more reliably. The check on the AI coach's insight and workout name now also catches forms such as "pain-free", "slept badly" or "the calf held up", whatever model you use, and it now covers the name and public text that the AI coach writes in the chat or an AI app writes. Heart rate, RPE, pace and other figures of the workout stay fine. What you type yourself is never blocked, and nothing already on Strava or Garmin changes (#922).
- The plan review follows the plan more closely: what it said about a week goes once a session leaves that week or its target changes. It uses your notes to its instruction and the thinking level you chose, and its link opens the right week.
- The row Best efforts on an activity's page shows your best in the 90 days before next to each fastest time and best power, and marks a new best (#125).
- Garmin's running economy (ml/kg/km) and cycling ability (aerobic endurance, aerobic capacity, anaerobic capacity) are measurements with a history, from the day Garmin set them. After the update, `vibesynergy normalise garmin -d running_economy` and `-d cycling_ability` followed by `vibesynergy derive` add the days already archived (part of #125).
- A Garmin sync is shorter again: what rarely changes, such as your gear, devices, zones, records and Garmin's scores and race predictions, is asked for once an hour. Activities, sleep, HRV, readiness, weight and your calendar still come with every sync (part of #125).
- Recovery & sleep has a closed row This morning's readiness with Garmin's score and its parts. After a badly measured night only the parts from that night drop out; recovery time, training load and stress still count, also for your AI coach (`readiness_parts` in `vibesynergy_today`) (part of #125).
- AI apps no longer have the six tools that worked on intervals.icu directly (`vibesynergy_icu_events`, `_create_event`, `_update_event`, `_move_event`, `_delete_event` and `_revert`). VibeSynergy is where your plan lives: a change goes through the `vibesynergy_plan_*` tools, and the copy on intervals.icu follows. The `plan.write` permission now reads "Change my training plan" (#207).
- Health → Lab results → **From a file** reads the results from your lab's PDF or CSV file. The file stays on your device; you check every result, save them together and can undo that (#219).
- Health → Lab results → **From a file** also takes a scan or photo of a lab report. You cover your name and other details, and only when you tap **Let AI read this** your AI service gets the picture; it is not kept. You compare every value before you save (#219).
- A core session that is on your Garmin is no longer reported as missing: VibeSynergy finds its
  own workouts there by the number Garmin gave them, not by name and sport alone.
- A planned workout that did not reach your Garmin now shows at the top of every page until it is solved, with a link to why and Try again. Before, it only stood in a closed line of the week view.
- Tell your AI coach what you cannot use, such as "no pool next week": a small form with that filled in shows under the answer, and saving it adapts your plan, with undo (part of #256).
- Training → Gear has a new row, What you can use: untick what you do not have, or say that something is away for a while, and the planned workouts of the coming 14 days adapt at once, with Undo; later workouts follow when they come near. When only your equipment changes, through this row or your AI coach, the season is no longer rebuilt (part of #256).
- What you can use now also lists a hill to run on: untick it and a hill session becomes the same repeats on the flat (part of #256).
- You can set the length of your pool under What you can use: swims then come out on whole lengths, and the workout on your watch counts with that pool (part of #256).
- What you can use now also lists a swimming pool: untick it, or mark it away for a while, and the swims on those days are left out of your plan; they come back when the pool does (part of #256).
- What you can use, in Training → Gear and the plan builder, now also lists a power meter or smart trainer: untick it and your rides go by heart rate, the hardest intervals go on feel, no FTP test is planned, and a method that needs power is greyed with that reason (part of #256).
- New: a route for a planned run or ride. Open the session in Plan and choose "Make route": you see the map with your hard blocks, the length, climb, surface and traffic lights, and download the GPX. "Another route" gives a loop or out and back, paved or unpaved, preferably flat or along the water, another start point, or your own words to your AI coach. Start points are under Training → Zones & thresholds, where a place you often start from is offered. It needs a route router of your own (INSTALL.md) (#315).
- New for AI apps: `vibesynergy_session_route_suggest` makes a route for a planned run or ride and `vibesynergy_session_route` reads it, when a route router is set up (INSTALL.md). It compares four directions and keeps traffic signals out of the hard blocks where it can. An AI sees the name of a start point, never the place (part of #315).
- At a route you now read how to get it on your watch, also when VibeSynergy is not connected to Garmin: you open the GPX with Garmin Connect. Your AI coach knows this too (#315).
- The morning check-in shows a face with each number, from bad to good; for soreness and stress a high number has the unhappy face.
- The day's advice no longer needs a watch's own scores: without night measurements it follows your check-in, and when nothing is known it says so and leaves the plan as it is.
- A low readiness score from a watch is now a note next to the advice when HRV, sleep or resting heart rate was measured; it no longer decides on its own.
- "Dismiss" on the notice that your public address changed now closes it for good.
- Settings → AI coach now recommends a light model for the morning and evening advice and the week review, and a balanced one for the line under a workout, after comparing models on made-up situations. Your own choices stay as they are (#552).
- Update reports leave out every long key-like value; only a version id that git or uv names as one stays.
- Fix: a change that an AI coach proposes for a day that already has a training shows as a change of that training, and an approved addition never replaces what came there in the meantime.
- Fix: undoing a change and answering a proposal can no longer cross with another change at the same moment.
- Fix: a yes to a proposal no longer puts it over a training, week or target you changed after it was made: the app says the plan changed.
- Fix: a new training on a day no longer replaces one that was moved from that day to another.
- Your AI coach gives advice, answers you in the chat and changes your plan only when you ask; what it changed by itself earlier stays in the history with Undo.
- Strength workouts: an exercise your limits exclude no longer comes back as the replacement
  for one you have no equipment for.
- Strength workouts: step-ups go without weight when you have no dumbbells, a dumbbell in
  pounds counts at exactly its own weight, and the workout an AI app gives an event follows
  your equipment (#256).
- The events an AI app reads no longer name the Strava copy of a workout in a task that is due.
- The weekly check of the AI coach's tasks counts a run in the week it ran, so a failed
  rewrite for an older workout is no longer missed (#61).
- Reports: the privacy check recognises more ways a text can hold a secret, related numbers are issue numbers only, and a call to GitHub signs in with the stored token alone.
- When the normal Garmin connection fails for a day, VibeSynergy can keep getting your workouts, sleep and recovery with your own key for Garmin's official Personal API. Save the key under Settings → Sources → Garmin → Backup with your own Garmin key; without a key nothing changes. Training readiness and training status are missing while the backup stands in (#907).
- A ready-made plan you pick right after changing your training days stays picked (#907).
- A question ("is that ok?") or a yes with a condition ("yes, but wait") no longer approves a change
  of the plan; the AI coach asks again (#844).
- Fix: undo of a week works for any spelling of the sport (#844).
- A message in the chat with your AI coach costs less: it starts with the tools most messages need and looks up the others when your question asks for them, in the same answer (#913).
- Every run of your AI coach costs a little less: after a change of model it keeps the cache lifetime that fits how often it runs, and data that every answer repeats is sent once (#913).
- Each AI coach call costs less: the descriptions of its tools are about a fifth shorter, with the same tools and options. An AI app over MCP gets them unchanged (part of #913).
- Best efforts of a trail or treadmill run show the pace next to the time (#125).
- Today opens faster when the AI coach has written advice and your workouts also come from Strava: the training load behind that advice is worked out once instead of several times per visit (#931).
- Pages and chat answers start sooner with years of data: VibeSynergy no longer counts the whole archive or runs the same checks twice for every page and question (#931).
- Pages move on faster while VibeSynergy computes in the background, such as after a sync (#931).
- A chat answer or a page no longer shows an old sync status or plan that an earlier request left behind on a shared database connection.
- Today and Calendar open faster: Today asks for the AI coach's advice once instead of twice, and the week view only for the part of your plan it shows (#931).
- Pages wait much less while VibeSynergy computes in the background: Today and Plan read far fewer rows for your resting heart rate, and background work makes room for a page sooner (#931).
- Share links, connected AI apps and the AI coach's public texts keep more strictly to what each may show.
- The start page and other pages open faster on an install with a long history: the AI coach's log is
  read once instead of once per entry, and the state of the archive once per page.
- For AI apps: `vibesynergy_harness_runs` also gives each run's output tokens and why the model stopped. The cost of the newest strong and medium models is counted at their own price; the medium one counted double (#921).
- An AI app can no longer copy your own private words into the public insight or name of a workout: text from your notes, check-in, complaints, limits, private workout text and corrections of that day is refused, as it was for the built-in AI coach with part of these. Ordinary training words such as "10 km in zone 2" pass (#937).
- The check on what an AI coach writes for others to read is stricter: it also looks at the name of an own workout or event that becomes a session's name, and at private texts of a workout that were changed later.
- The AI coach and AI apps can no longer put a health detail in the name of a planned session or an own workout, such as "Easy run, calf still sore": your watch can use that name as the title of the activity on Garmin and Strava. The description is not checked, and what you type yourself is never blocked (#937).
- When you move, skip or change several planned sessions shortly after each other, the AI coach rewrites the week note once instead of after every change: about 20 minutes later for this week, in the evening for a later week. Your change itself is still immediate (#942).
- Routes can pass a place of your choice: under "Another route" choose one of your saved places, or tap a spot on the map for this route only. Start points are now called Places, because a route can start there or pass there (#944).
- For AI apps: `vibesynergy_session_route_suggest` takes `via_id`, a saved place to pass. An AI still sees only the name of a place, never where it is (#944).
- Routes for a planned run or ride: choose flat or hilly, busy roads to cross in your hard blocks count as a stop just like traffic lights, and one line tells where to expect headwind or tailwind on the day (#944).
- For AI apps: `vibesynergy_session_route_suggest` takes `hills` (any, flat, hilly) instead of `flat`, and `vibesynergy_session_route` also gives busy crossings and the wind on the route. `vibesynergy_weather` gives the wind direction (#944).
- Health → Body has a row **Girths and skinfolds**: type in what you measured, see each girth and the sum of your skinfolds change over time, and edit, delete or undo. Quick add (+) has it under Measurement too (#955).
- Typed input on Lab results is no longer offered back after you saved or cancelled it.
- Today: on the tile of an open complaint you can now also change today's pain score and mark the complaint as resolved, with Undo (#959).
- Fixed: "better / same / worse today" on a complaint no longer clears what the day's entry already said, such as "changes how you move", and that warning stays on the next days until an entry says otherwise or a day ended without pain. Undo of closing an illness also takes back the extra sick days (#959).
- Each screen remembers which sections you opened and closed, and Compact or All open, the same
  in every browser and on every device; the start page too (#960).
- Two changes of one body measurement at the same moment no longer leave an old day value behind, and a kept change of a deleted measurement asks before it becomes a new one. An AI coach's change that is refused no longer changes the workout first.
- Strength sessions in the coming four weeks always carry their weights: VibeSynergy fills in every weight it can work out from your last sessions and keeps it current; where it cannot, the exercise says how heavy it should feel. Weights from workouts you followed on your watch now count too, and a weight never jumps far above your last one, nor goes up in a recovery week or with a limit on that exercise (#963).
- Ask your AI coach why a day has no training and it now has the recorded reason at hand: what was taken off that day, when and why, instead of a guess (#964).
- Lists in an answer of your AI coach stay below the sentence they belong to, instead of all together at the end (#965).
- Opening a share link in the tab where you are signed in no longer clears text you had not saved yet, and the pages also open in a browser that blocks storage (part of #968).
- A replan from a later week goes on from the weeks before it: the hours build on from your last planned load week, and a B or C race just before it still gets its recovery days (part of #968).
- When you let a week's hours follow what the week can hold, the goals per sport move along. A workout you skipped stays skipped after you undo a revision, with Put back (part of #968).
- A plan change that only changes the workouts in a week also shows what that means for the week's hours (part of #968).
- Replanning keeps more of what is already there: a coached group training keeps the workout that came from RunSynergy, a replan up to a day in the middle of a week leaves the rest of that week alone, and a rebuild of agreed weeks that you undid can be applied again (part of #968).
- The plan builder lays out a season more evenly: the rhythm of load and recovery weeks runs on when a plan is rebuilt halfway, a recovery week of a block plan stays one after a race, spare minutes go to every session with room, and core and mobility use all their templates also when one session a week fits (#969).
- Around races: no heavy strength in the days before a B race, also when those fall in the week before; strength taken out of the days after a race does not come back in a lighter form; which sessions a full race week gives up first is now in the season method (`[races.B] give_up`) (#969).
- Methods without strength sessions of their own (CSS, Norwegian, 80/20) take those of the season method when you turn strength on, and strength stays in the plan when your hours are for endurance only (#969).
- A custom distance takes its kilometres from your race, sets the length of the long session at every distance and refreshes the methods you can choose (#969).
- The preview and the revision say why weeks got more hours, why the first weeks are below your average, that a race changed the rhythm and which standard distance a custom one follows, in Dutch and English (#969).
- Interval names show the real length ("8x30s", "5x3.5'"), a title such as "1 hour 30 min or 2 hours" is read as a choice, a progression never asks more than your own workout, and mobility sessions fit their minutes with the change-overs included (#969).
- A substitute for an exercise you cannot do now follows all your limits: one you allow by name is used, another limit's instruction goes with it, and an exercise already in the workout is not added twice. A quotation mark in its name no longer keeps the workout off your watch (#970).
- Your own strength workouts show the explanation and pictures of an exercise with a text of your own too (#970).
- A Pilates class under another name, such as "Evening class", counts as done when you did it (#971).
- A complaint with pain below 3/10 that gets worse no longer says that the pain itself counts for today's advice (#971).
- The day's advice takes your training load from the same moment as its other numbers, also when an activity arrives meanwhile (#971).
- A weekly RunSynergy training that stops, or whose role you untick, now also takes its planned sessions out of the plan (#971).
- Deleting a weekly event also removes the session of a date you had changed on its own. Undoing such a change keeps the date, its session and its place in the RunSynergy list (#971).
- A weekly RunSynergy training that comes back after it was gone returns to your calendar with its workouts, and a weekly event you made yourself goes on when RunSynergy no longer gives that training (#971).
- The max heart rate suggestion looks at every session of the last year. A sensor spike no longer hides a real maximum, backs up another spike or passes as one because the stream has few readings (#971).
- Time in zones: with a maximum heart rate below zone 5, time at that maximum counts in the highest zone that exists, not in the empty zone 5 (#971).
- The warnings and the starting point of a plan come from the same word list as the rest of the app, in Dutch and English: "1 week" instead of "1 weken", "hardlopen" and "kernsessie" as elsewhere, and numbers with your own decimal separator (#972).
- Plan warnings in English write numbers with the decimal separator of your Localisation region (6,5 h with a Dutch region) (#972).
- A changed knowledge base note shows "Departs from" as a heading instead of the internal field name (#972).
- `vibesynergy plan audit --against` refuses a report of an older version at once, with what to
  do, instead of stopping after the whole audit; the report shows the simplest failing example
  again (#973).
- The plan checks find more: a run of training days with a race in it, an easy and a hard session
  at the same single target (such as Z2), a jump in hours to a week that is nearly full, and a
  week note that gives your main race the wrong priority. They no longer read "a race" in an
  English note as an A race, and a long fixed session no longer hides a week that is too hard
  (#973).
- The plan checks read a week's hours better: a session outside its limits no longer hides that
  the week's target does not fit, a race week that kept all its hours is found, rounding around a
  race gives no false recovery warning, and a week without configured hours shows no target. A
  long brick counts only when the run comes straight after the ride. Plan → Calendar
  now also says so when your sessions together take more time than the week's target because one
  is shorter than its minimum (#973).
- The route of a planned run or ride now goes to your watch by itself. It becomes a private course in your own Garmin account, named after the day and the workout, and arrives at the next sync. A new route replaces it and Take off Garmin deletes it. Rather not? Switch it off under Route on your watch at the route (#988).
- For AI apps: `vibesynergy_session_route` says whether the route is on Garmin or on its way there (#988).
- No more notice that your plan runs out while it goes on after a rest day or a race. An AI app reads the plan's real last day as `planned_through` (#991).
- Your AI coach sees which weights VibeSynergy filled in, which were written, and by whom and why, so it no longer calls a weight you agreed to an error (#992).
- The summary of your older chat keeps only what still holds, with dates (#993).
- The chest press is in the exercise library, so your AI coach can keep your weight for it (#994).
- In the chat, your AI coach can now publish a done activity on Strava or Garmin: it asks, the chat shows the exact text, and does it only after your yes, each time again. It can also look at your lab results, photos and videos when your question asks for it; changing or deleting them stays yours (#995).
- The chat with your AI coach can do what an AI app can over MCP: also add, change or end a limit, save your check-in, change plan builder settings, replan, remove a race or put it back, undo a plan revision, comment on a change and fetch new data (#995).
- New page Training → Routes: all your routes together, also those of your workouts. Make a route for any day, give it a name, send it to your watch, or use it for a workout. At a workout you can now also choose one of your routes (#1000).
- Your places for routes moved from Zones & thresholds to the Routes page (#1000).
- The AI coach reads a knowledge-base article as it is now, without the text of every older
  version. That makes plan revisions, reports and the chat cheaper; the advice does not change.
  An AI app gets the older versions with `versions=true` in `vibesynergy_kb_get` (#1002).
- When the AI coach only rewrites a week note after a small plan change, it now reads just that
  week and the writing style, and it knows beforehand how the totals must add up. That costs less
  and the note is right the first time more often. After a rebuild it still checks the whole
  plan (#1002).
- `vibesynergy db upgrade` and `update` now warn clearly when the database was upgraded but the
  knowledge base was not, and running the upgrade again repairs its search index.
  `vibesynergy kb sync` exits with code 1 when an article or the index failed (#1004).
- Add a photo, a picture from the camera or a file (PDF, CSV or text) to your message in the chat, and find everything back in the new Files tab: put it in the conversation again, download it or remove it. It goes to your AI service only when you send it, without the place of a photo (#1014).
- Ask your AI coach in the chat for a list or table to keep: it puts a text file, or a CSV that opens in your spreadsheet, under its answer. You find it back in the Files tab (#1014).
- The AI coach, in the chat and in an AI app, can now see all your routes and make, rename, delete and restore a route without a workout, or use one of your routes for a workout. It sees names and measures, never where they are. On the Routes page you can also ask in your own words, and put back a route you deleted in the last 30 days (#1015).
- Replanning halfway with the reverse method keeps its order: from the intensity phase the volume phase still follows, and from the volume phase you do not go back to intensity unless a race with recovery weeks starts the plan anew (#1020).
- A check-in answer shows as chosen the moment you press it, also on a slow connection, and a
  failed save on the start page says so.
- The start page no longer hangs in Safari on a large screen: its two columns are now plain
  elements. A tile you open also stays in its own column.
- A redraw of the check-in no longer takes the cursor out of the text box you are typing in.
- Archive and Delete in a separate conversation with your AI coach work at once, also while its messages still load.
- The small calendar behind the month in the Calendar works in Safari and on an iPhone: a tap on a week or a day opens it.
- The training load in the Calendar, your records, the complaints chart and the activity list is VibeSynergy's own, as in Form, so it also shows without a Garmin watch. An activity's page names Garmin's figure as Garmin's.
- Load and fitness work before you set any zones: until then they use the highest heart rate your workouts show.
- The server log says where the time went when a page takes more than three seconds.
- The sleep check also looks at nights that Withings or an imported file measured, not only at Garmin nights.
- The start page and the planning open faster when the plan is copied to your calendar: they no longer read the whole list of copies each time.
- The start page opens faster after a sync: the best efforts of an activity are worked out once, not again for a whole year of activities.
- **Coach screen uses the room on a wide screen**: beside the conversation you now see your week, the activities of the last 7 days and the month, exactly as elsewhere in the app. On a phone they are folded behind one row (#1045).
- **Coach screen**: a button in the header switches to one simple screen with how you are, what to do today and next, a few buttons that fit the moment, and the chat with your AI coach (#1045).
- **Coach screen on a phone**: the message field stays above the keyboard while you type, and the messages get the room (#1045).
- The AI coach can show an interactive chart in the chat: tap a day for its value, choose another period, or open it in Metrics. The app draws your stored values.
- **Exercise drawings in the chat**: when your AI coach explains exercises, their drawings stand under the answer; tap one for the full explanation (#1046).
- Speech with the paid service: your words now appear in the message field while you talk, and the whole recording is written out once more when you are done. For listening, for the words during the talking and for reading aloud you can each choose the model, from the provider's own list. The chat says what is going on: listening, writing down, reading aloud.
- Speech in the chat can use OpenAI for listening and reading aloud, with your own key (paid, chosen per device). Listening then also works in the app on a phone's home screen.
- Talk to your AI coach: with **Speech** on (Settings → AI coach) the chat has a microphone that
  puts your words in the message field, and "Read aloud" under each answer. An answer to a
  question you spoke is read by itself. Your own device listens and reads; it is off by default.
- Live talking: choose how long a conversation goes on in the background (5 minutes unless you change it). The chat says when your device paused the microphone and takes it again when you return, and the server ends a conversation that a page no longer keeps.
- Talk live with your AI coach: choose in Settings → AI coach → Speech between talking in steps and a live conversation. You see what is said while you talk, and your AI coach answers with everything the chat can do. The time and the cost show, it ends by itself after a silence, and there is a monthly maximum that you can change or turn off.
- The chat shows one activity in full, a night of sleep and the check-in of today, as on their own pages; "show my last workout", "show last night" and "show my check-in" work without an AI call (#1049).
- In the chat you can add your weight, blood pressure or girths and an activity, with the same forms as the + button; "enter my weight" and "add an activity" work without an AI call (#1049).
- **The app in the chat**: ask your AI coach for your week, a month, a day with its workouts or your activities, and it shows them under the answer, looking and working as on their own page; for the rest it gives a button to the right page (#1049).
- Tell the AI coach your weight, blood pressure, girths or an activity ("I weigh 75.2") and it saves it, with Undo under the answer; AI apps can do it too with `vibesynergy_manual_add` (#1049).
- The chat shows your gear, lab results, form, best efforts, progress and races under the answer, as on their own pages: change them there too. "Show my gear" is answered by the app itself, without an AI call (#1049).
- What you type on Gear and have not saved comes back after you leave the page (#266).
- The first steps (a source, zones, an AI coach and now also a goal) stand on the coach screen too, and in the chat when you ask for them; zones and thresholds are a part in the chat (#1049).
- A new threshold you typed and did not save comes back after you leave the page (#266).
- On a computer the window to change a race, a workout or a starting weight opens above the chat instead of behind it, and unsaved changes under What you can use come back (#1049).
- A proposed threshold in the chat that is still loading while you decide on it in another answer shows the outcome (#1049).
- A threshold your AI coach proposes in the chat stands under its answer with Take over, Ignore and Undo, as on Zones & thresholds; before, only a link to that page (#1049).
- **Faster chat**: today, your recovery and your week are at hand with every message, so an ordinary question needs no looking up; for hard work the chat's model calls in a helper model that finishes the same answer. Choose both in Settings → AI coach → Tasks (#1053).
- **Known parts at once and free**: tap your sleep, recovery or week on the coach screen, or write "show my week", and the app shows it itself, without a call to the AI model; one tap asks your AI coach what it says (#1053).
- While the helper model takes over an answer in the chat, the line under it says that it is
  looking further.
- "What is planned tomorrow?", "What does my week look like?" and the fitness button on the coach
  screen are answered by the app itself: at once, without using your AI coach.
- The run log keeps for each answer in the chat how long the preparation took and when the first words came (#1053).
- When the helper model or the fallback model takes an answer over, it is told of everything already
  saved, so nothing is saved twice; what tools answered is marked as information. Stopping while a
  provider is busy ends as stopped, not as an error.
- A connected AI app that supports MCP Apps can show your week, a day, an activity, a night and other parts under its answer, drawn as in VibeSynergy itself; other AI apps get a link.
- A share link to Zones & thresholds shows the page again, without buttons to change it.
- **Choose AI models per group**: the tasks of your AI coach are in five groups: chat, daily advice, training plan, reviews and races, and background. Each group has a main model and, for heavier work, a helper model. One tap brings a group or everything back to the recommendation or puts one model on every task, and any task can still have its own provider, model and thinking level. What runs now does not change (#1058).
- **A recommended model for every AI provider**: the recommendation now comes from the list of the provider you choose, by name and with a thinking level that model really takes. With a provider that offers models of many makers, well-known makers go first (#1061).
- With an OpenAI key the newest models can now use the coach's tools (#1061).
- **A fallback model**: choose under AI coach one model that takes over when the provider of a task gives an error, in the chat and for every report. The answer, your notices and the run log say that it happened and why, and show which model answered (#1062).
- When the fallback model takes over, a tap shows why more exactly: a used-up limit or only busy, the provider's code, when the limit starts again if the provider says so, and whether the fallback is paid per use. A provider that is busy for a moment is asked once more first (#1062).
- On a phone the name in the header no longer runs under the coach screen's button; where there is no room only the mark shows.
- Foam rolling, the Pallof hold and standing on one leg now show an exercise name on your watch instead of "Go", also in sessions already planned (#1066).
- The monthly limit of the AI coach can be switched off: Settings → AI coach → Limits and provider → Monthly limit for API keys. Without it your AI coach never pauses or warns about the month's use; the amount now has its own Save button beside it.
- The app no longer shows what your AI coach costs: with a subscription those amounts were wrong. The monthly limit stays, folded in, only for use on an API key (#1068).
- The sport filter you choose in the week on the coach screen stays when that week is read again at the same moment.
- The bell counts the notices you have not read as well as the proposals that wait on you, with the same rule as the list under it.
- Notices are read one by one when you follow them, or all at once with "Mark all as read". Opening the page no longer marks them.
- A notice at the top of the screen goes away by itself after a while; it stays unread under the bell.
- Connect any OpenAI-compatible API or gateway as an AI provider: its address, a key when it asks for one, its own model list, and the thinking level for the models it is known for (Settings → AI coach → Limits and provider). Costs count only when the service reports them.
- Strava: "Fetch partial months again" works for an old run. It fetches only what is missing and waits when Strava's limit is reached, instead of being refused.
- Chat: an answer that is being written no longer holds up a restart of the app. The page waits until the app is back and then shows the answer, instead of an error.
- Chat: the AI coach starts on your question sooner. The app keeps its tools at hand between messages instead of building them again for each one, also for the first message after a start.
- Strength, core and mobility sessions state the time their exercises really take, and get enough sets to come close to the length you asked for (#1111).
- Once you did the same exercises completely twice, the planned time follows how long they took; the sets do not change (#1111).
- An exercise session with every set done is no longer called shorter than planned (#1111).
- An AI insight that the monthly limit held back is still written once there is room again, for workouts of the last three days.
- The core sessions for runners and swimmers and the anti-rotation session have more exercises, so a session of 20 minutes really takes about 20 minutes (#1111).
- Coming core and mobility sessions that planned more time than their exercises take are filled up with sets and exercises to that time, visibly and with undo; before, only their time was made shorter (#1111).
- Lab results from a scan: a result whose own column date could not be read asks for its date instead of taking another column's, a result of another sample than blood keeps asking for its name after the unit is filled in, Cancel works while a file is still being prepared, and an older scan no longer replaces a newer file you are checking.
- A weight you wrote in a strength session stays when you change another line of the same exercise, and when you change the session just while its weights are worked out again.
- A strength, mobility or core session that an AI coach puts in the plan from the workout library now keeps to your limits right away.
- Weights for coming strength sessions are never rounded up above what is allowed, follow the equipment you have on that day, and are no longer held back for an exercise your limit names as fine.
- An equals sign in the text of a strength exercise no longer stops the workout from reaching Garmin.
- A week's target can be lowered to nothing when no session is left in it.
- A session you skipped stays skipped when the plan is rebuilt after an undo, and a filled group session stays with its own event.
- Choosing a session's own route again keeps the version before it for undo.
- The AI coach keeps the usable parts of the morning readiness after an incomplete night, and the explanation only says a value does not count when that is so.
- The route on your Garmin follows your choice more exactly: a route you take away while it is being sent goes off again, switching the sending off also stops what was waiting, and when your settings cannot be read nothing is sent by itself. When Garmin does not keep a course private and does not delete it, the route says so and VibeSynergy keeps trying.
- A half-typed chat message and results read from a lab scan stay with your own session, and the server's access log no longer holds the numbers of map tiles.
- The plan checks and the marks on key sessions no longer stop for the whole plan when one planned workout has no stored template: it is recognised by its text, as intended.
- You decide about your plan. A complaint or illness you log is a diary entry: the plan stays as it is. After a complaint, missed weeks or poor recovery for days the AI coach may make one proposal under Waiting for you, with its reason, and you approve it or leave your plan as it is. A limit you set still changes your sessions at once.
- An open complaint no longer slows the build of a new plan. The plan builder offers "Build up more calmly in the first weeks" while one is open, off until you choose it.
- A mild, steady complaint no longer makes the day's advice stricter: it is named as something to weigh, and you decide. A complaint that gets worse, high pain and illness still give clear advice.
- The Routes page shows a replaced route at once, also when the new one has the same length, climb and start.
- An empty day keeps its reason when you moved a session by hand and then undid the plan revision that had taken it off that day.
- What the plan check finds is no longer a list of notices you can only ignore: your AI coach handles it in the evening. A text that is out of date it corrects itself, with undo in the plan's history; for a change of the training you get one proposal with its reason, to carry out or turn down. Turned down, it stays away. What it still looks at is on the task's card under Coach.
- Barbell weights the app fills in are weights you can load: rounded down in steps of 5 kg (2.5 kg on both sides), or of twice your own smallest plate when you entered one with your equipment. Machines, cables and dumbbells keep their own steps.
- What you ask for in the chat now stays when your plan is built again, like your own changes:
  a training set, moved or skipped, a week's hours and a weekly goal.
- What the AI coach changed with a reason stays too, as long as that place in your season is
  the same. If it no longer fits, the revision says what was not kept and why it was made.
- The chat can change your whole plan, not only the coming days.
- The chat can now do what you can do in the app: gear and its upkeep, start points, a threshold,
  a lab result, a photo's caption, a proposal that waits, your settings, undoing a change. It uses
  the same checks and the same undo as the buttons.
- What leaves VibeSynergy, cannot be brought back or lets others see something waits for your
  typed yes. Keys, connections, access and what the AI may cost stay with you.
- Build a plan has a list "Standing agreements": another exercise in the place of one, every week or
  every other week, or variation in strength, core or mobility. An agreement holds for this plan,
  every rebuild and every new plan until you change or stop it.
- You first see which trainings change and what to weigh, then save, with one undo. The AI coach can
  change the same list in the chat after your yes. Limits and equipment always come first.
- The knowledge base explains when variation helps, when it costs build-up, and which exercises are
  equals.
- What waits for your yes in the chat: the app now asks that question itself, and your yes counts only
  for what that window showed you: the same activity, places and texts, or exactly that action.
- With "keep texts the same" on, the chat shows your own name and text that go along with a
  publication before you say yes.
- The chat takes a race or event away only after your typed yes.
- What you or an AI app puts in a chat file, and what a file with lab results is about, is kept
  apart in more cases: also when the conversation that said so is deleted.
- A PDF with some scanned pages is no longer read in part without saying so.
- A file you take out just before sending no longer goes along with the message.
- The chat says it plainly when a change follows by itself after a running plan change, and no
  longer reports a change when nothing was changed.
- When the AI coach changes a note or check-in you had just edited, the answer keeps your own
  latest words.
- Your own Garmin backup key: a key of another Garmin account is no longer accepted, the key is not
  used at all while Garmin is disconnected, and one that Garmin refuses shows as refused right away.
- With the backup key a day without a step count keeps its heart rate, stress and Body Battery, and
  the backup also steps in when you only fetch your weight from Garmin.
- Choosing another main race no longer keeps the kilometres of the race before it: a custom distance asks for its own.
- Strength on a method's fixed weekdays follows the days you train, with at least two days between two sessions.
- A method that does not say when strength stops before the main race takes the season method's rule, in the builder and in the plan check.
- The plan check counts a race in an ordinary last week of a plan in that week's hours.
- Skipping a workout takes its route off Garmin, and putting it back sends the route again (#1125).
- A route made for another sport than the workout has now does not go to Garmin; the route says why (#1125).
- Before you publish a workout from its page, the preview also shows your own name and text and
  the gear that go along to Strava and Garmin.
- After logging in, the page you came for opens only when it is a page of your portal (#1139).
- You can add a sign-in service of your own (OpenID Connect) as an extra way to log in. It is off
  until you set it up with `vibesynergy sign-in-service`; the other ways keep working.
- **Fixed**: "Available again" in the chat ends only the absence of now, not a later one, and says what ends and what stays. The form saves nothing when what you can use was changed elsewhere in the meantime, and an unsaved pool length stays on screen when a newer form changes only the dates. A season that lays intensity before volume keeps its division when it is rebuilt halfway after base weeks of another method. (#1140)
- The plan builder no longer puts a test in the three days before or after a race simulation, nor
  on the day before a long ride or run in a load week when another day is free (#1141).
- The plan check now also says when the longest ride, run or swim of the season stays short of
  what your race distance asks, for methods whose base or build has several parts (#1141).
- Internal review of your plan: after a new or rebuilt plan, or with "Have it reviewed" under
  Plan → Build a plan, several AI models look at the whole plan apart from each other and one
  brings it together. What has to change comes as one proposal; you decide. It runs once you
  choose the models under Settings → AI coach → Tasks (#1142).
- A calendar item with a workout, such as a training you give, has a switch "Counts toward your weekly hours". Off: it comes on top of the hours you chose, so your own training keeps its room. The AI coach can set it for you too.
- A plan fits your goal or it is not stored: the builder first makes the longest run, ride and swim long enough within your hours, and when that does not work your current plan stays and you see what falls short and what helps (#1145).
- Fewer notices: only what you must know or decide. Changed coaching texts, changes you made or agreed to yourself, and a single hiccup of your AI coach or Garmin no longer ring the bell; health and broken connections come first (#1146).
- A race simulation you planned yourself, with a long ride and a run straight after it, counts as one of the long bricks your distance asks. What helps no longer names a training you give that has already ended (#1147).
- A plan change is checked as a whole before it is stored, whoever makes it: a combined workout never loses one of its parts, blocks a session promises are really in its steps, and a change is never written over a plan that moved meanwhile. An undo puts a combined workout back whole or leaves it alone. A settings change the plan cannot take is not saved either, and a session that disappears for a limit of yours never blocks it. The undo button only shows when the undo can really do something. What you see in a preview is what is carried out: when your plan changed since, you see it again first, and a concept your plan cannot take says so on its card. A session you moved to another week stays there when the plan is built again.
- The plan builder makes your first plan itself: choose a race and your hours, look at the preview and save (#1158).
- When a goal needs more hours than you have, the preview says how many hours a week are enough (#1158).
- A plan that starts later can now start earlier (#1158).
- A new triathlon gets the distances of the format you choose: sprint, middle and full no longer keep the Olympic distances (#1158).
- A ready-made plan is built around your race when you have one, with extra weeks at the starting level when the race is further away (#1158).
- No more warning that your plan stops when it only starts later (#1158).
- The advice for today no longer contradicts itself on a day without hard training, and names an open complaint next to a hard session (#1158).
- "Something hurts" on Health → Complaints opens the same short form as on Today and saves the complaint (#1158).
- A maximum heart rate is only suggested after a maximal effort or well above your threshold, not from ordinary training (#1158).
- Moving a session tells you when that day already has the same sport, or a hard session is next to it (#1158).
- A planned workout now reads in plain words: what to do, how it should feel from 1 to 10, and your own heart rate, pace or power when your zones are set, with a bar that shows the blocks (#1159).
- After an update the "What changed" card stays small: a long list opens with one tap (#1160).
- Today always shows your check-in and your next workout, also before you connect a watch or on a rest day; the steps to get started come below them (#1161).
- The preview of your first plan says in a few sentences what you get: how many weeks, the hours a week and your longest workouts, and what differs from your choices. Everything else waits under Details (#1162).

## 0.1.0-beta.0.48 – 09-12-2026

- One week view: Plan → Calendar · Week and the "This week" tile on Today are now the same view. It starts with how the week goes in one sentence, then plan against done per sport: a bar with a tick for where the plan says you should be now; behind is hatched with a warning sign and bold numbers. When the threshold for "on schedule" is passed comes from the knowledge base (`week-on-track`). Tap a sport to show only its sessions. The watch check and a group training you join show only when they need you; then the days, today open. Every item shows its sport, kind, origin and status as icons with a name; ⓘ explains them (#424).
- Settings → AI coach loads again: once a task had run, the AI coach part showed "This part could not load right now." A part that fails to load now shows the server's own message where there is one.
- Every workout, group training, training you give and race in the Calendar has a sport, right under its kind, with its icon in the calendar. The item and its workout always share the sport; changing it with a workout linked asks first, with Undo. A race's sport decides its distances (from the knowledge base); a multisport race has a format (triathlon, duathlon, aquathlon, swimrun or other), a standard or custom distance and legs you can edit and reorder. Triathlon and duathlon races become multisport races by themselves, and items without a sport take their workout's sport, else running (#424).
- Calendar items and races open in one item sheet, like a phone calendar: ✕ closes, ✓ saves with Undo. Tap + or the chosen day to add one; a workout can be built on the spot, picked from the library or made by the AI coach. Plan → Events is now Races (races only, with + Race); other events live in the Calendar. "Other" is now a Note, with its own quiet look. Items from RunSynergy stay read only, also for the AI coach, but your notes and workout on them are yours. A new item is a Workout; times follow your region's clock; what you type survives a reload. The week's text in the Calendar is one closed bar (also at the start of every week in Overview), and "Are your workouts on your watch?" moved to Today (#424).

- Plan check: a fixed moment that is a repeating event (a weekly group run, a training you
  give) now counts as kept when its day has a planned session of its sport at about its
  length, also one the AI coach wrote for it. It is read from your events even without plan
  builder settings, and a day where you removed the event is not asked for. (#450)
- Calendar (#424, phase a): Overview is now a list of the month or week you are looking at,
  day by day, instead of a year of collapsible weeks; Today scrolls to today, and the
  calendar remembers your last view. Plan → Week is gone: its week text (focus, targets,
  note) and the watch check are on top of the calendar's week view, and old Week links open
  that week. Plan against done moved to Training → Form → Plan against done.
- Strength working weights in the portal (#448, part 4): Training → Performance has a form to
  enter a weight you know per exercise (kg or bodyweight, reps, how hard it felt, date) with
  the earlier entries below and what each exercise now starts from. In a strength session,
  open an exercise to see where its weight comes from.
- Strength loads follow a decision order in the knowledge base (#448, part 1): the AI coach
  takes each weight from your recent sets of that exercise, older sets (reduced), a related
  exercise (on the low side) or, with no history, asks you for a working weight you know or
  plans an initial test. A weight without its source is named in the plan checks with the
  suggested value. New knowledge-base article `strength-load-method`; new AI coach tools
  `vibesynergy_strength_loads` and `vibesynergy_strength_baseline_set`. Run
  `vibesynergy normalise garmin --dataset activities` once to read the loads of older sessions.
- Group trainings from the running club schedule: the easy part between blocks (a jog,
  dribble, walk or DL1 between pyramid blocks, in a repeat or after the effort on a clock
  repeat) is now a recovery step on the watch, not a running interval. Warm-up and
  cool-down stay one Press lap step. Which words mean easy is in the workout method
  article (`[group_training]`); adopted sessions are rebuilt on the next run.
- Planned sessions no longer silently miss your watch: a plan change that would leave a
  strength, mobility or core session without its exercises, or a run, ride or swim without
  steps, is refused with what to add; a session that lost them anyway keeps its earlier
  workout on your watch. "Are your workouts on your watch?" names such a session with a button
  to let the AI coach make the steps, and **Try again** says what it sent (#445).
- Events: saving a change to an event (its kind, say) no longer makes it repeat every week
  by itself. Changing or deleting one date of a repeating event now asks, like a phone
  calendar, "This event only" or "All future events", and each saves at once with Undo;
  deleting only one date works again in Dutch. A day in the Calendar shows its events, and
  one opens on Events as that date. In Calendar → Overview, **Today** brings this week back
  into view.
- Settings → System has a Localisation heading: pick your region (Netherlands, United
  States, United Kingdom or Germany/Europe) and dates, times, the first day of the week,
  numbers, distances, pace, elevation, weather, weight and height follow it. Each part can be
  set on its own under Custom choices; language and time zone moved there too. Wind can now
  also be shown in mph.
- The Season tab under Plan is gone; nothing on it is lost. Your weeks are in Calendar →
  Overview. Your races and events have their own tab, Plan → Events. Your drafts are at the
  bottom of Build a plan, and below them, each in a closed row with a one-line summary, the
  latest plan changes with Undo and Comment, plan against done and the downloads. Old links to Season still
  work: they open Events, or the plan change they name on Build a plan.
- Calendar has a third view, Overview: the weeks of a year, each with its plan in one line;
  open a week to see its days, totals and the day you pick. One week is open at a time and
  this week opens first. Tap the month and year in the calendar's header to jump with a small
  calendar: to a month in Month view, to a week in Week view, to a year in Overview.
- Fixed moments are now repeating events (#424). The first time you open Build a plan or
  Races and events after this update, each fixed moment becomes a repeating "Group training"
  or "Coaching a session" event with its workout; an event you already had for that day and
  kind is used instead of a second one, and one Undo takes it all back. The plan settings
  show one line linking to Races and events. The plan builder reads the events, and keeps a
  hard session off an event's hard day and the easy day after it, as the knowledge base says
  for each kind.
- Adding, changing or deleting a race no longer rebuilds your plan (#424). The race saves at
  once with Undo, and one line offers "Let the AI coach adjust it": the chat opens with a
  request for only the weeks of its taper and recovery. "Make my plan" still builds a whole
  plan when you ask for one.
- RunSynergy trainings now appear as events by themselves (#425). Under Settings → Sources →
  RunSynergy, tick "I am a coach", "I am an athlete" or both. A training you give becomes a
  "Coaching a session" event with the trainer workout; one you join becomes a "Group
  training" event with the group's workout. Weekly trainings are one repeating event; a
  substitute turn is an event of its own. Until the group schedule is filled in, the workout
  is a placeholder that never goes to your watch. A change or cancellation in RunSynergy
  follows; what you change yourself stays. No training shows up twice, and an event you
  already made for that day is linked instead. Each one says "From RunSynergy" and every
  change has Undo.
- Events no longer change your plan (#424): every event that is no race, "Not available"
  included, saves at once with Undo and keeps every planned session as it is. New kinds:
  "Challenge" (no race, but a real effort) and "Coaching a session" (you are the coach);
  "Group training" now means you train along in a group. The kind picker says in one line
  what each kind does to your plan; what each kind does to your load (how heavy, a hard
  day, the day after) is in the knowledge base. After saving a camp, a challenge, a group
  training or a time not available, one line offers "Let the AI coach adjust it": the chat
  opens with the request for those weeks written out, for you to send. "Holiday" is now
  "Not available", with an optional reason (holiday, work, …). Changing "this and later
  dates" takes one Undo. "Make
  one" asks the sport, the minutes and one line on what the workout is. In forms, a
  checkbox or radio button now sits right before its label.
- Making a repeating event in the portal (#424) works like a phone calendar: name, kind,
  date, time and minutes first, and one "Repeat" row that opens the days and the end only
  when you want them. An open repeating event lists its next dates, each with Change (only
  this date, this and later dates, or all dates). An empty workout of a date has "Make one"
  (write its steps yourself) and "Ask the AI coach" (the chat opens with the request written
  out, for you to send).
- Events can repeat (#424): every week or every few weeks on the days you choose, until a
  date or without an end, as one event. Skip one date, or change only this date, this date
  and the ones after it, or every date, each with undo. An event can say how long it takes
  and carry a workout that starts empty (sport and minutes) and is never sent to your watch
  until it is filled in. Its kind decides what it does to your training: not available
  blocks the day, coaching a session counts as light load. Your AI coach makes "every
  Tuesday I give a training" one repeating event, and intervals.icu gets the dates of the
  next 8 weeks.
## 0.1.0-beta.0.47 – 08-12-2026

- Plan → Build a plan is one form with your plan settings in it: after Method come Tests and
  starting point, Rhythm and taper, Fixed moments, Preferences and Other races, in the same
  groups, each filled in with what you saved. **Make my plan** sends them with your choices;
  they are saved when you apply the plan. The separate Plan settings page is gone (its
  address opens the form). Without an AI coach the same form shows the plan the builder
  makes, to carry out or keep as a draft. What you chose and typed in it is kept when the
  browser drops the page, and comes back (it asks first after a reload by hand); a method
  you choose sets the test weeks, rhythm and taper; days you leave out warn when a day
  preference lands on them.
- Chat: a full-season plan check no longer ends the turn with an error. The check result
  reaches the AI coach as shorter, valid JSON (one Dutch/English sentence, rule texts once),
  and the chat notes the checked concept from the call itself, so showing the plan works.
- AI providers as in one list for all apps: Settings → AI coach offers Anthropic (Claude),
  OpenAI, Google (Gemini), xAI (Grok), OpenRouter and a local server, in that order. Google
  takes an API key; OpenRouter an API key or **Sign in with OpenRouter** (you approve
  VibeSynergy on openrouter.ai and it gets a key of its own; needs the portal on https).
  Every task has its own model again: per task a provider (only the ones you set up), a
  model from a real dropdown of that provider's current list, and its thinking level
  ("Denkniveau"), shown only when the model takes one and only with the levels it takes. The
  chat has three lines of its own: **Chat**, **Plan in the chat** (making or reshaping your
  plan, from its first turn) and **Chat summary**. Each task shows a quiet recommendation (a
  light, medium or heavy model and a thinking level) and says so when your choice is clearly
  below it; **Use for all tasks** and **Recommended model for every task** show what would
  change before they apply it. No model is chosen for you any more: a task with nothing
  chosen shows the suggested model and skips with one plain line until you choose, and a run
  skipped that way still runs once you choose within its time window. A model
  that left the provider's list stays chosen with a note; only a provider without any list
  gets a text field. An update changes nothing any task runs on: a task that ran on a model
  level gets exactly that level's model and thinking level as its own. Costs follow Google's
  prices and OpenRouter's reported cost, and the cost report groups by task and model. An
  answer whose provider reports no usage counts toward the monthly limit at the highest known
  price instead of as free.
- Making a plan is one form (#417): on Plan → Build a plan your choices sit in closed
  groups (goal, sports, days and time, method), one open at a time with a one-line summary;
  below them a small field for anything you want to add in your own words; then one
  **Make my plan** button. The chat's plan form is the same form. After every choice the
  form asks VibeSynergy what still fits: an option that does not fit what you chose before
  is greyed with the reason (a triathlon greys the methods not made for one, a few hours a
  week greys the methods that ask for more, "no race" leaves the stay-fit method) and
  cannot be chosen; a later choice that no longer fits is cleared with a short note that
  stays until you close it. A method is judged as the plan builder judges it, with the
  race's own distance (a 10 km race greys a method made for the half marathon and longer);
  a race without a usable distance leaves the methods of its sport open, and a race whose
  sports VibeSynergy cannot tell says your AI coach weighs the method. A duathlon greys the
  methods made for none of its sports. A saved fixed moment on a day you leave out is named
  under the days. Choosing a race also sets the plan's sport and distance when the choices
  are saved, so what the form accepted is saved whole. What you add (strength, mobility,
  core, or nothing extra) is its own choice, each read and saved as itself, with or without
  a race. The detailed settings (fixed moments, day preferences, race blocks) moved to their
  own page, Plan settings, linked under the form.
- A group training or other event with a sport no longer makes VibeSynergy think another
  app keeps changing your plan in intervals.icu (#427). intervals.icu keeps no sport on such
  an event, and VibeSynergy took that for someone else's change, wrote the event again on
  every run and after a few runs stopped putting your plan back. Now a copy only counts as
  changed by another app when it really changed after VibeSynergy wrote it. If your
  intervals.icu copy was stopped by this false alarm, the update lifts the stop by itself.
- The chat shows what your AI coach changed in an answer as one collapsed line ("5 changes made") instead of a stack of identical lines (#423). Opened, each change says what it is (the race and its date, the session and its day, the first words of a memory note, and from what to what), with its own Undo and Comment; several writes to the same thing become one entry, and "Undo everything from this answer" appears where every change can be undone. A change waiting for you stays visible above the line.
- An update no longer cuts off your AI coach in the middle of an answer (#422).
  `vibesynergy update` waits (up to 15 minutes, with one line saying what runs and since
  when) until a chat answer or a scheduled report is finished; `--no-wait` stops at once
  with that message and `--force` updates anyway. **Update now** says the AI coach is busy;
  try again when it is done. When the service stops anyway, a running answer ends
  after its current step and keeps what it made; after the restart the chat says the
  answer was interrupted and what was kept (for a plan: how many weeks are written, the
  concept stays open), and a plan you asked for goes on by itself, once. A scheduled
  report that had not written anything yet is simply tried again.
- Making a plan in the chat no longer stops halfway with "this answer reached its length
  limit" (#382): your AI coach's answers have no length limit of their own any more. An
  answer that runs out at the model's own limit goes on by itself, a plan is finished in the
  same turn when weeks are still missing, and a turn stops only when it goes round in
  circles; then the chat says what is there and what is missing, and the concept is kept.
  The monthly limit still holds. In `[coach_runner]` the `chat_*_output_tokens` and
  `chat_*_input_tokens` keys now default to no limit, and `chat_max_rounds` and
  `chat_function_max_rounds` (150) are only a last-resort backstop. Scheduled tasks have no
  length limit of their own either (`max_output_tokens` now defaults to no limit): an answer
  that was cut off goes on or the task is retried, and a report already written is never
  redone or reported as failed. A conversation that grows too long goes on from its summary,
  and the monthly limit is checked before every step, also with several turns at once.
- Conversations (#382, step 3c): under Coach → Conversations you start
  separate conversations with your AI coach next to the main chat, in the same chat window
  (making a plan works there too); the main chat knows what you discussed in them, and a
  conversation can be set aside and brought back (nothing is deleted). For AI apps,
  `vibesynergy_chat_history` takes
  a `session_id` and lists the sessions with `list_sessions`.
- A job no longer stays "running" for ever (#413) after the database was briefly locked: the
  worker puts such a job back in the queue (or marks it dead after its last attempt) and
  retries its own writes a few times; a job whose worker is gone is released on the next
  poll. `vibesynergy update` names the job that holds it up, with its start time, and goes
  on when that job's worker no longer exists.
- Exercise pictures (#300, part 2): an exercise's explanation can show one or two pictures
  from a picture set shipped with the app, with a credit line and the set's licence. Picture
  sets are modules (a directory with a `set.toml` under `src/vibesynergy/exercise_sets/`),
  found without code changes; Settings → System chooses between them when more than one is
  installed, and `vibesynergy_exercises` returns the pictures. A check holds every set to its
  licence, known exercise ids, files inside the set, allowed formats and sizes, and
  `tools/import_exercise_pictures.py` turns a downloaded set into a module.
- Exercise pictures: the first picture set, Workout Guide line drawings (Bryl Lim, partly
  after Everkinetic, CC BY-SA 4.0, recoloured), shows a start and end position or one
  picture for 44 of the 67 exercises in the library. An exercise the chosen set lacks takes
  its pictures from another installed set unless "Fill gaps from the other sets" is switched
  off in Settings → System; each credit line names its own set and licence.
- Log in with a passkey (#405): Face ID, a fingerprint or your device's PIN. Add one in
  Settings → Account (it asks your password once), with a name you choose; the list shows when
  each was added and last used, and **Remove** takes one away (your password keeps working).
  The login page has **Log in with a passkey**, and where the browser can, the address field
  offers your passkeys too. A passkey replaces the second step; a password login keeps it.
  A passkey works on the address it was added on (INSTALL.md). Adding or removing a passkey
  is mailed to you, and `vibesynergy password-reset --reset-mfa` now also removes every
  passkey.
- A training method to stay fit without a goal race (#287): with "No race" the plan builder
  now offers **Stay fit**. It is varied, fitness-focused training over one or more sports in
  blocks of three or four weeks, each with its own theme, mostly easy with one harder
  session a week, strength twice a week and mobility, and no peak or taper. The AI coach
  makes the plan from it in the chat and judges progress without a race (consistency,
  easy pace at the same heart rate, an occasional simple test, strength). Its evidence, with
  grades and sources, is the knowledge-base article `evidence-stay-fit`; run
  `vibesynergy kb sync --apply` to get both articles.
- The plan check on a saved plan now agrees with the check on the draft for a season with a B or C
  race in another sport (#408): the short sessions of that race's block are no longer reported
  as too short for an easy run. A plan saved before this update gets the fix at its next change.
- Sign in instead of pasting a key (#399): Settings → AI coach → AI providers → OpenAI
  has **Sign in with OpenAI**. The card shows a link and a short code; type the code at that
  link on any device and the card links by itself, with nothing to paste. Your AI coach then
  runs on your ChatGPT plan instead of API credits; the run log and cost report say
  "included in your plan". This is an unofficial route that may stop working (an API key
  always works). **Unlink** revokes it. The model list comes from your account. Anthropic
  does not allow other apps to offer sign-in, so it stays an API key there unless the
  installer has Anthropic's approval (INSTALL.md).
- Make my plan in the chat (#382, step 3b): the plan builder page has a short request block
  (your own words and a few choices: race or none, how long, training days, time a week,
  method or "let the AI coach choose", and the sports only without a race; a race brings its
  date, sport, distance and goal time; only what you set yourself is filled in).
  Its button opens the chat, where your AI coach makes a concept plan with you, checks it
  and shows a preview card with what changes; **Carry out** (Doorvoeren) applies exactly
  that version as one plan revision with Undo and stores your choices in the builder
  settings, **Draft** (Concept) keeps it for later, and a concept can be set aside. A reply
  in the chat reworks the same concept. In the chat the menu "What do you want to do?" opens
  the same form, and asking in your own words works too. A concept made in the chat is only
  applied by you, never by a run of the AI coach. The old builder stays as it is. A build
  you start gets its own per-answer limits (`chat_function_max_rounds`,
  `chat_function_max_output_tokens`, `chat_function_max_input_tokens`); the monthly limit
  still holds.
- On your phone an opened planned workout on Today no longer pushes the page wider than the
  screen: long text wraps inside the card, the list shows one bullet per row, and the section
  names and "free" steps of a workout read in your language.
- Exercise library (#300, part 1): every exercise in a strength, core or mobility workout
  opens in place to its explanation: the main point, how to do it, common mistakes, an
  easier and a harder version and when to take care, in Dutch and English. The 67 exercises
  live in four knowledge-base articles (`exercises-strength`, `-core`, `-mobility`,
  `-activation`); `vibesynergy_exercises(exercise=...)` gives the AI coach the same entry.
  The calendar's day list no longer pushes the page sideways on a phone when a workout has a
  long summary.
- A new, empty chat with the AI coach now starts with a short introduction of what you can ask,
  with example questions you can press to put them in the message field (nothing is sent).
- The knowledge base has three new methods for the AI coach, each with its evidence and
  sources (#286): trail and ultra running (train for the race's terrain, time on feet,
  back-to-back long days, climbing and descending), a long distance on few hours a week (a
  fixed weekly budget, one aim per session, the long session kept), and fuelling for long
  sessions and races (carbohydrate per hour, gut training, drinking and sodium, a race-day
  plan, stomach trouble). They arrive with `vibesynergy kb sync`.
- On your phone the Today and Diary tabs now sit above the page on both, in the same place,
  instead of below Today.
- Pick your AI coach's model from a list (#295): Settings → AI coach → Tasks shows the
  models your provider offers, fetched with your own key, newest first with their names,
  with a refresh button and when the list was fetched. When the provider can't be reached
  the last list stays and the page says so; you can still type a name. A model that is no
  longer offered is marked, and saving a name the provider does not list is refused.
- Choose how much your AI coach reasons per task (#291): off, low, medium, high, extra high
  or maximum, only the levels the chosen model takes. More for plan revision and the
  reviews, less for the daily advice by default; the cost report shows the level per task.
  Settings saved before keep working with the task's default.
- RunSynergy's MCP as a source (#166): Settings → Sources → RunSynergy has **Connect with
  RunSynergy**. You sign in at RunSynergy with your own login and two-factor step (OAuth, no
  keys) and VibeSynergy reads, read only: the trainings you join as a runner, your Cooper
  tests and race results, and your messages with the group coach (under Waiting for you, private).
  The card shows your role per running group. The calendar link stays as the fallback and
  for the trainings you give; no training shows twice. **Unlink RunSynergy** revokes the
  link at RunSynergy. AI apps see the trainings (with your role) and results in
  `vibesynergy_day`, `vibesynergy_plan` and `vibesynergy_calendar`.
- The start page is calmer (#168, #230): every tile is one row with its title and one line
  of key figures, such as "Form -5 · High risk", the recovery summary or what is coming
  tomorrow. Tap a tile to open its details; only one is open at a time, so opening another
  closes the one before. The page opens with today's advice; a check-in still to fill in stays
  open until it is done. Which tile you opened is kept while you use the page, not for the
  next visit. The Form tile opens to fitness, fatigue and form with the last six weeks and a
  link to Training → Form.
- Chat with the AI coach (#382): the speech-bubble button at the top of every page opens one
  ongoing conversation with your AI coach (full screen on a phone, a side panel on a
  computer). Ask about your training, your plan or how you feel; what you ask it to change
  is done at once with an Undo, the answer comes in as it is written, a Stop button ends it,
  and each answer shows its cost. What you type stays until you send it. AI apps read the
  conversation with `vibesynergy_chat_history`.
- Mobility in the knowledge base (#292, first part): an evidence article with grades and
  sources, a mobility method (dose, a table of which kind of mobility suits which kind of
  session, progression over the season, when not to stretch) and fourteen new mobility
  sessions next to the four that exist: a block after strength, short sessions per sport,
  after a hard day and for a rest day, a short activation before a run, ride or swim, and a
  focus session on one area. Each exercise has a cue, its hold or reps and a lighter and a
  harder variant, and every session reaches the watch as a mobility workout. They arrive with
  `vibesynergy kb sync`. A knowledge-base article may now be up to 100,000 characters long.
- The absolute form bands (fresh, neutral, optimal training, overreaching risk) now come from
  the knowledge-base article `form-zones`, in an `[absolute]` table (in the product seed, so
  `vibesynergy kb sync --apply` brings it to an existing install), instead of fixed numbers
  in the code (#281). The label on your load, the attention alert and the -30 line in the form
  chart all read the same one, so they always show the same bands. The numbers are the same
  as before; change them with `vibesynergy_kb_propose_change`. Until the table is in your
  article, the product seed's table is used and `form_bands.source` says `fallback`. Your AI
  coach now also gets deep form as a signal (today's form, its band, since when form has been
  below the deep bound), not as a rule: it weighs it itself.
- Concept plans for an AI coach (#382, second step), and two knowledge-base read tools (#83,
  #81): an AI app opens a concept for a date range with your request, writes weeks and
  sessions into it, checks it with the plan checks and shows the preview, all without
  touching your plan, calendar or watch; applied, it is one plan revision with an entry,
  undo and room for your comment (new tools `vibesynergy_plan_concept_open`, `_write`,
  `_check`, `_submit`, `_discard` and `vibesynergy_plan_concept`). Agreements and sessions
  you made yourself change only through a proposal; a concept kept for later stays usable
  (what moved into the past is left out, and the preview says what changed in the plan
  since), and with no plan yet a concept makes the first one. `vibesynergy_kb_rules` gives
  the text of many rules in one call, `vibesynergy_kb_proposals` lists the knowledge-base
  proposals, and each version of a text names the proposal it came from.
- Published texts end with a fixed closing line (#325): every activity text VibeSynergy publishes on Strava or Garmin ends with a link to VibeSynergy and the slogan "Your data, your health, your potential." It is on from installation and cannot be switched off or edited, so the opening and closing line settings are removed. Texts already published change at their next publication; restoring your own text removes the block with the line. `vibesynergy_activity_publication_preview` shows it.
- Plan checks on any plan (#382, first step): the checks the plan builder runs on its own
  draft now also run on the plan as it is stored, whoever made it. An AI app reads them with
  the new tool `vibesynergy_plan_check` (the whole plan, a range of weeks or one revision),
  and the plan writes return the findings for the weeks they touched. Each finding says
  where, what was found, which knowledge-base rule or setting it rests on and whether it is
  worth a look or likely a problem. They inform and never block; a check that cannot be read
  reliably from a stored plan is listed as not checked, with why.
- The knowledge base that comes with VibeSynergy is now in the repository, complete (#331):
  the AI coach's prompts and working method, every training method, the season and workout
  methods, the reference tables and the evidence with its rules and sources. A new install
  gets all of it (`vibesynergy init`). `vibesynergy kb sync` brings a newer product text to
  your install with a three-way merge: an article you did not edit follows the update, your
  own edit is kept and merged, and a conflict is shown for you to decide; nothing of yours
  is overwritten, and every change has an undo. Articles now have a layer: product, or
  private for your own additions, which add to a product article and never replace one.
  `vibesynergy kb check-seeds` checks the product texts for your own personal words.
- One open collapsible at a time on every page (#334), not only in the plan builder: opening
  a row closes the others in its set (settings cards, gear cards, workout details, history
  lists, the coach log, the source cards and more) and scrolls it into view when its title is
  out of sight. A closed row shows a one-line summary after its title. A collapsible that is
  alone in its place stays as it was; the tables per source under Data keep several open to
  compare, and a multisport's parts stay open. A test fails when a new `<details>` has no
  group and is not on the list in `tests/test_accordion_groups.py`.
- Share link address (#231): Settings → System → Addresses lets you set the public address
  and the own address, and choose which one share links use. Share links now also open on
  the own address, so VibeSynergy works on its own server with one domain and no
  Tailscale (see INSTALL.md, "Own server without Tailscale"). An address only reachable
  inside your own network gets a warning before saving. Nothing changes until you choose:
  links keep using the public address, and existing links work on both.
- The Diary is a tab of Today now and searchable (#336): a word (or part of one) finds the matching notes and check-in notes, with the match marked, for a period and kind of entry. `vibesynergy_notes` takes `query` for the same; the global search finds check-in notes too. `#/diary` still works.
- intervals.icu copy of the plan (#312): a workout the mirror made just before it stopped is
  taken over instead of made a second time, a copy removed in intervals.icu comes back,
  undoing the same change twice does it only once, and two mirror runs no longer overlap.
- AI coach updates (#169): Settings → AI coach has a tick box "Limit updates to n per day",
  on by default with 10 (a number you saved before stays, ticked). Unticked there is no daily
  limit: only your monthly budget stops updates, and quick changes still join one update.
  `vibesynergy_coach_state` shows the limit as `update_limit`.
- One data time in the header (#271): the line under the header now says "Gegevens van 21:40 ·
  Vernieuwen", the time of the newest sync of your data, instead of when the page was drawn
  (that is in its tooltip and read by screen readers). A live source that is six hours or more
  behind is named, for example "Garmin 7 u oud", and links to Settings → Sources. The footer
  has no "updated" time any more.
- Push notifications open their own page (#262): on iOS, tapping a notification no longer
  leaves the app on the last page. The app is told where to go (and a cold start reads the
  waiting target before it shows anything). A knowledge-base change opens its article with
  the change, Restore and comments at the top.
- One period picker for every page with charts (#296): the one the Health pages had, with
  the same choices everywhere (7 days to 12 months, year to date, a year, all time or your
  own dates). Training → Form uses it instead of its own range, and on Training →
  Performance one choice now sets the period of the best efforts, the fitness markers and
  the power curve. Each page remembers its last choice in this browser and keeps it in the
  address, so it is still there when you come back. An older Form address with a range
  opens the same past.
- Dates read the same everywhere (#373): day-month-year (`12-11-2026`) and the time as
  `19:30`, on every page, in mail and push texts and in the plan export. Where the day matters
  (a training, a planned session, a message, an alert) the weekday comes first: short in lists
  (`do 12-11-2026 19:30`, English `Thu 12-11-2026 19:30`), in full where there is room
  (`donderdag 12-11-2026`). Month names in dates (`12 nov`) are gone.
- Dates always show two digits for the day and the month (#387): `09-12-2026`, with a weekday
  `wo 09-12-2026` / `Wed 09-12-2026`, on every page and in mail and push texts.

## 0.1.0-beta.0.46 – 7-12-2026

- Plan builder guard (#290): an AI app that changes a training method, the season method or
  the workout method (`vibesynergy_kb_upsert`, or a change it may apply without your
  approval) now first has the plan builder build test seasons of that method with the new
  text. When the change would break plans that work now, it is not applied: the upsert is
  refused with the list, and a proposal waits for your approval with the check's result.
  A change to the wording only, not the values, is not checked. For developers: a change to
  a method text runs the plan audit in GitHub Actions, and the full audit runs weekly.
- Charts by range (#218): a value past a limit takes the limit's colour (red, or orange for
  a milder step) and a triangle or stripes, the limit is a dashed line, and the key and the
  tooltip say what it means. Health → Recovery: resting heart rate 5 beats or more above
  your own 60-day norm, and readiness at or under the low score; Health → Sleep: a night
  under 6 hours; Health → Complaints: pain from 3 and from 7; Health → Body: blood pressure
  from stage 1 and stage 2 (the dashed lines there now come from the same table as each
  reading's category); and the readiness tile on the start page. The limits are the ones
  the safety rules of the daily advice already use; a kind of data without one keeps one
  colour.
- Running power (#327): a run test with running power now also gives a running power
  threshold, from the same part of the test as the threshold pace, and running power zones,
  both as the training method in the knowledge base says (without them in the method there
  is none, and the test says why). You take it over on Zones & thresholds like the other
  values, and with "Also in Garmin" / "Also in intervals.icu" the value and its zones go
  there too and are checked. Each power threshold, also the cycling FTP, keeps what it was
  measured with; a run whose power comes from another device says your power zones may not
  fit it, because running power differs between devices.
- Approving an AI app with your portal login (#298): the page that opens when an AI app
  (an AI coach, a chat app) connects now asks you to log in with your VibeSynergy account,
  with the same password, link by mail, second step and limits on wrong attempts as the
  portal. Already logged in to the portal on that address? Then you only confirm the app and
  what it may do. The separate passphrase is only used while there is no portal account; apps
  you approved before keep working. A new personal token in Settings is confirmed with your
  password.
- A strength step for an exercise your limit names now carries only your instruction for it
  ("RDL only to knee height, back neutral"), never the sentence describing the complaint,
  and is never cut off mid-instruction: when it is too long, whole instructions are left out
  and the one naming that exercise stays (#332).
- Coach feed (#80): a message on the Coach page can be retracted, with a reason. It leaves
  the feed, your AI coach's brief and context and the alerts, and does not count as a run
  of its task, but it stays in the history (switch on Show retracted messages), struck
  through with who retracted it, when and why, and you can undo it. Nothing is deleted. An
  AI app retracts its own entries with `vibesynergy_coach_retract(entry_id, reason)`;
  `vibesynergy_coach_entries(include_retracted=true)` lists them too. One message that
  never belonged on the feed (an app-development note from 17 November) is removed for
  good by this update, once.

- An AI-coach insight written seconds after a workout was published now reaches Strava and
  Garmin (#228): the publish reads the description again instead of stopping for review.
  When the VibeSynergy section was removed or changed on Strava itself, the other platform
  still gets the insight; the workout page says so and offers **Put the section back**,
  which adds the section below the text that is there now. An edited section is never
  overwritten.

- Alerts that end are clearer (#224). The "resolved" message is one short sentence about what
  is fine again (for example that your plan is copied to intervals.icu again), never the old
  alert with its instruction. When you end an alert yourself, for instance by confirming a held
  plan copy, you get no resolved message. Resolved alerts stay under "Waiting for you" for a
  week, with when they started and how they ended.

- An approval is used once (#304): your "akkoord" covers the change it was given for,
  with its week note, targets and linked workouts in the same run, and can no longer be
  used later by the AI coach for another change.
- Links sent before stop working (#310): when you change your password or log out
  everywhere, unused login and reset links (and a mailed code) from before no longer work.
  With a second step on, "Forgot your password?" stores your new password only after
  that step; the steps you go through are the same.
- Sign-in hardening (#306): a backup code for the second factor works once, also when two
  requests use it at the same moment, and the access log no longer shows the secret part of
  a calendar feed address.
- Limits (#332): Health → Complaints has a Limits section for things you train around for
  longer, apart from complaints that start and end. Write a limit in your own words;
  VibeSynergy shows how it understood it (exercises, until when) and you correct it by
  changing the wording. A pause of a whole sport is only a suggestion until you confirm it
  with one tap. The plan follows as a normal revision with Undo (which also takes the limit
  back): strength, mobility and core workouts leave out excluded exercises and say so, an
  exercise to take care with carries your words on its step, a paused sport gets no
  sessions until its date. Every change is kept with the plan revision it caused; an ended
  limit stays in the history, with who changed it: you, a share link with write access, or
  an AI app by name. AI apps get
  `vibesynergy_limits`, `vibesynergy_limit_add`, `vibesynergy_limit_change` and
  `vibesynergy_limit_end` (your primary AI coach writes at once with undo, an advisory one
  proposes or applies what you agreed to in the chat when you let it), limits in
  `vibesynergy_injuries` and `vibesynergy_coach_state`, and `vibesynergy_limit_from_memory`
  (and `vibesynergy limits from-memory`) to move a coach-memory item into a limit word for
  word.
- An update whose migration fails no longer restores the backup over data written during
  the update: the restore is refused and the changed tables are named (#305).
- A published session that a plan change moves beyond the publishing horizon no longer
  leaves its old copy in intervals.icu; the copy is removed and added again once the horizon
  reaches the new date (#311).
- Fixed (#82): after a change to the plan, a session on the first or last day next to it no
  longer gets a false "the text refers to a session, but the day before (or after) has none"
  warning when that session exists. A real missing reference is still reported.
- The plan builder's choices follow from each other (#339). Your main race sets the sport
  (a trail race also the type), and the builder offers only training methods that fit the
  sport and distance, as the method's knowledge-base article says. When a choice no longer
  fits after you change an earlier one, the builder changes it and says why in one line;
  the server refuses a set that does not fit. A new race you type in only suggests a sport
  from its name (a triathlon name picks triathlon for you); it never blocks. You can choose "No race (stay fit)", but it
  needs a method that works without a race; none does yet (#287), so the builder says so.
- You now choose the days you train instead of your rest days (#339); at least two. Rest
  days you chose before become the other days. The method places the sessions; two on one
  day only when it allows that and no other day has room. Next to an easy (or fortnightly)
  fixed moment the plan's session of that sport stays on its day when the method allows two
  a day; a moderate moment moves it to a day with room first, else it stays as the day's
  second session; only a method that plans one a day makes it lighter there, and the notes
  say so.
- Strength, mobility and core are a tick each next to the training method (#339), always
  there unless the method excludes one (then greyed out with the reason). How often and on
  which days follows the method. The choices that are gone: two sessions on one day, the
  strength days, at most sessions a day, and how often and on which days for mobility and
  core. If you chose any of them, the plan ignores them; the builder and the preview name
  them once and your next Save removes them.
- When you come back to the portal from another app, the sections you had open and where
  you scrolled stay as they were (#340), also when your phone threw the page away in the
  meantime and loads it anew; what you typed in the plan builder comes back without asking.
- For AI apps: `vibesynergy_plan_settings_set` takes `training_days` (`rest_days` is still
  read and converted) and `goal: {"none": true}` (#339). It refuses a sport, type or method
  that does not fit the main race. `doubles`, `strength_place`, `preferences.max_per_day` and
  the frequency and days of `mobility` and `core` are no longer used: sent back unchanged
  they are ignored, a new value is refused, and replies list them in `preferences_unused`.
- Connected apps explain their role where you choose it (own agent, primary or advisory AI
  coach, one plain line each) and show when each app or token was last used, or that it never
  was, so unused connections are easy to revoke (#345).
- An AI app can carry out a plan change you agreed to in the chat (#319). Under Settings →
  Sharing → Coach apps each app and token (other than your own agent) has "May apply plan
  changes I agreed to in the chat", off by default. With it on, a change you explicitly said
  yes to in that chat (a session changed, moved, skipped or put back, a week note or a lower
  weekly target) is carried out at once instead of waiting for you, once. The change log and
  the Coach page say which app did it, "agreed in chat" and your words, and Waiting for you
  lists it with **Undo**. A change the safety rules hold back, season planning beyond the plan
  horizon, a higher target, races, builder settings, thresholds and the knowledge base still
  wait for you. AI apps send `athlete_confirmed: true` with your words (`confirmation`) and an
  `idempotency_key`; every proposal now answers `status: "waiting"` with its id and the link
  to it under Waiting for you, and an applied change answers `status: "applied"` with how to
  undo it.
- A skipped session can be put back (#330). In the calendar's day and under Plan → Week a
  skipped session shows with **Put back**; it returns exactly as it was before the skip (same
  workout, same day), and intervals.icu and Garmin get it again within minutes. A skip by your
  AI coach that you approved is put back the same way. The change log shows both the skip and
  the put-back. A session on a past day, or one that was changed or replaced since the skip,
  says in one line why it cannot be put back. AI apps put a session back with
  `vibesynergy_plan_session_skip` and `put_back: true`, with the same rights as skipping.
- On a phone the menu bar stays on the bottom edge again. An opened complaint (its notes field)
  or a long metric name made the page a few pixels wider than the screen, and the bar then
  floated or slipped below the edge. Opening a section of the plan builder now scrolls the page
  at once instead of smoothly.
- The plan builder asks for fewer days (#335). "Voorkeuren" now holds only your swim days
  (also the days the pool is open) and the day of your long run and your long ride; rest
  days, strength days and fixed moments stay where they were. Your
  training method places every other session, the brick goes with the long ride unless a
  fixed moment says otherwise, and the AI coach moves a single session when you ask. The run
  and ride days, key-session days, the brick, test and open-water days, the days that stay
  easy and every time of day are gone. If you chose any of them before, they stay in your
  settings but the plan ignores them; the builder and the preview name them once, and your
  next Save in the builder removes them. The warning for contradicting choices now only
  checks a long-session or swim day that is also a rest day.
- The plan builder's seven sections are one accordion (#334, the builder part): opening one
  closes the others and scrolls it into view when its title was out of sight. A closed
  section keeps its one-line summary up to date while you edit.
- For AI apps: `vibesynergy_plan_settings_set` takes only `swim_days`, `long_run_days` and
  `long_ride_days` in `preferences` (#335, #339). A dropped key sent back unchanged is
  ignored, a new value for one is refused, and `[]` removes a stored one. Replies show the
  stored ones in `preferences_unused`.
- The service port is one setting (#130): `[server] port` (default as before) decides where
  `vibesynergy serve` listens and the address `vibesynergy mcp` falls back to when no public
  address is set; no number is hard-coded in the code any more. `--port` still overrides it.
  The shipped service file and container start without a fixed `--port`.
- AI apps and browsers show the VibeSynergy logo (#299): the MCP server announces its icons
  and website when `[server] public_url` is set, and the service serves the icons and a
  `/favicon.ico` without login, cached for 30 days.

## 0.1.0-beta.0.45 – 6-12-2026

- Archived knowledge-base articles are really out of use now (#331). They no longer show
  up in search, the AI coach's handbook, the coach booklet, the plan export, the
  knowledge-base care task or anything the AI coach starts a run with, and neither do
  their rules. You can still open one (with its history) and bring it back. No
  knowledge-base article counts as "the plan" any more because of its name: the plan is
  VibeSynergy's own, and the booklet and the export print the rules of the training method
  you chose. The routine instructions VibeSynergy ships send the AI coach to the plan and
  the method instead of to a plan article. An older plan article that is still active keeps
  counting until you archive it; Coach → Working method suggests archiving it.
- Coach → Working method (and every AI coach, in the handbook) warns about a text that
  refers to a rule or article that is not in use, also when a whole family of rules is
  gone, and about your own personal words in a product article: list them yourself under
  `[knowledge] private_markers` in config.toml (#331).
- For AI apps: `vibesynergy_kb_get` without `slug` or `rule_id` lists the articles in use,
  and says `in_use: false` for an archived article or rule; `vibesynergy_coach_state` has
  `method`, the training method the plan follows, and `legacy_plan`, the rules of an
  older plan article that is still active (#331).

- Pain is judged per complaint and per sport now (#328). Before, any complaint at 7/10 or
  more made the whole day a rest day for every sport, even when the pain was a short peak
  during one movement. When you log pain, "More about the pain (optional)" lets you say how
  it behaves: the pain at rest, during specific movements, during and after exercise, at
  night, how often and how long, what it feels like, which movements bring it on and whether
  it gets better or worse. What you leave open stays unknown, never zero. High pain that is
  short, comes and goes and only with some movements, while rest is quieter and nights are
  free of it, now rests only
  the sports that load that spot; other training stays easy, and the advice says to have it
  assessed by a physiotherapist or doctor. Which sports load which spot comes from the
  knowledge-base article `injury-method`; until it is there, the whole day rests as before
  and the advice names the missing rule. Constant pain, pain at rest, during or after
  exercise or at night, pain that radiates, gets worse or changes how you move, illness and
  a red-flag note still mean rest for the whole day, and the AI coach can never soften them.
  The advice lists, per complaint, what triggered it, what rests, what stays fine and what
  must be true to resume. Entries you logged before keep their meaning.
- The AI coach gets the pattern of your pain and the restrictions per sport. It never keeps
  a session in a sport a complaint rests, does not cancel an adapted session that spares the
  spot, and reconsiders sessions it skipped on an older reading (it proposes, nothing goes
  back on its own) (#328).

- No more false "Another app or device keeps changing your plan in Garmin" alert (#323).
  Garmin sometimes answers a month of its calendar without the scheduled workouts in it;
  VibeSynergy then took all its delivered workouts as removed, put every one back and
  counted that as another app at work. Now a workout counts as removed only when a complete
  read of Garmin's calendar, started after the delivery and covering that day, no longer
  lists it and a fresh read of that month agrees. Several sessions gone at once with an
  empty fresh read is doubt: nothing goes back that round. VibeSynergy replacing its own
  workouts (new thresholds, a replan) never counts. The update starts the Garmin count anew,
  so the earlier false put-backs no longer keep the alert going.
- The threshold pace VibeSynergy sets in your Garmin profile is right now (#320). Garmin
  keeps it as a speed (m/s divided by ten); VibeSynergy wrote and read it as seconds per
  metre, so Garmin got a slower pace than your plan's, and the lactate threshold pace
  history from Garmin showed the wrong pace as well. Paces already stored are converted by
  the update. If you set your thresholds in Garmin before, Zones & thresholds now shows the
  pace in your Garmin profile as different from your plan: press "Set your plan in Garmin"
  once to correct it.
- Right after "Set your plan in Garmin" (or a ticked "also in Garmin") the page compares
  your plan with what Garmin holds then, not with the last sync, so a successful push no
  longer shows "Not the same everywhere". The warning names each difference once with both
  values, and the threshold heart rate and pace in your Garmin profile each have their own
  line. When Garmin keeps part of its own values, the message says which part.

- A test the plan splits into parts now gives its thresholds (#317). The run test is
  delivered as its first 10 and last 20 minutes, so the watch records two laps; the
  evaluation looked for one lap of 30 minutes and found none. Laps in a row with no break
  between them (no warm-up, cool-down, rest or recovery lap, no pause) that together make
  the test length now count as the test, for the CSS swims too. Threshold pace comes from
  the whole test, LTHR from the last 20 minutes. A test already done is read again after
  the next sync, so its proposal appears under Zones & thresholds; a proposal you took over
  or dismissed never comes back.
- The mail after a test links to Zones & thresholds when new thresholds wait there, or says
  in plain words why the test gave none. The AI coach's test evaluation names only values
  you can take over, and never asks for an 'akkoord' reply for a threshold: no reply takes a
  threshold over.
- The documentation is up to date again with how VibeSynergy works now: where things are
  in the menu, how sources are connected, what the AI coach changes at once and what waits
  for your approval. A test now checks that the commands, menu paths, tool count and links
  in the docs match the app.

## 0.1.0-beta.0.44 – 5-12-2026

- VibeSynergy no longer removes a Garmin workout it did not create (#302). A workout of
  yours with the same name as a planned session on that day stays on your calendar and in
  your workout library; the Planning page names it as twice on your Garmin, so you can
  remove it yourself if it is a leftover copy.
- Taking a permission away from a connected app (`vibesynergy mcp scopes --remove`) now
  only narrows what each of its tokens already holds (#303). Before, it could hand the app
  a permission you had declined when you approved it. Adding a permission no longer widens
  live tokens: the app can ask for it, and you grant it when you approve the app again.
- Approving an app with every permission unticked now asks you to choose one, instead of
  granting everything the app asked for (#303).
- The plan builder's day choices are per sport (#290, phase B): "Hard days" and "Longest
  session" are gone, and what you chose there moves to the key-session and long-session
  days of each sport. The form warns when chosen days contradict each other (a key day
  that stays easy, a sport whose only days all go to its long session), and a key session
  stays on its sport's own days instead of the day after a long session.
- "At most sessions a day" counts the plan's own sessions (#290): a fixed moment that is
  easy or happens sometimes takes no place, a moderate or hard one does, and a session
  moved to another day never makes that day fuller than your maximum.
- A B race's week loses volume instead of crowding its other days (#290, phase B): what
  cannot stay around the race becomes easier or goes, and its long sessions keep the KB's
  share. A B or C race at least as long as the week's long session is that long session,
  and the days after a race (as many as the KB gives for its length) hold no test and no
  hard session. Without those rules the plan says which one it misses.
- Hours your sessions cannot hold are one calm line (#290): when the sessions are at their
  limits in the knowledge base, the plan says once, for every sport, how far below the hours
  target which weeks stay; nothing needs to be done, and it raises no alarm.
- The plan builder spaces tests and keeps race weeks light (#290, phase B): tests of a
  sport at least the KB's weeks apart and in the method's phases, a test or B/C race counts
  as a hard day, no test on a long-session day or after a hard day, no long session or hard
  work on the easy days around a B or C race, one endurance session per sport a day, and
  shorter long sessions right after a race simulation.

## 0.1.0-beta.0.43 – 4-12-2026

- `vibesynergy plan audit` checks the plan builder (#290, phase A): it builds seasons for
  made-up athletes over every method and option and checks each against the rules of a
  responsible plan and its workouts, with a report per method. It only reads your database.
- Gezondheid is tidier (#247). Klachten is the one home of complaints: **Klacht
  toevoegen** opens the body map; each complaint is a closed row with its latest pain, one
  open at a time, with the warnings, the pain next to your training, today's pain with
  **Opslaan** (no saving while you choose) and the notes. Dagboek holds your notes (**Notitie
  toevoegen**) and day by day your notes, check-ins and workouts; its pain form and complaint
  cards moved to Klachten. What you typed in either is offered back after a reload.
- Herstel shows each night's HRV in the colour of where it falls against your own normal
  band, with a mark below it (#218), and the recovery markers that were under Zones &
  drempels; the morning check-ins are in the Dagboek.
- The plan builder's Preferences are an accordion like the fixed moments: one row open at a
  time (#247). One shared helper (`accordion.js`) keeps every named `<details>` group to
  one open item, also where the browser does not do that itself; gear uses it too.
- You can see a plan revision at work: a line next to "Bijgewerkt · Vernieuwen", on the
  plan pages and in the plan builder says "Schema wordt herzien… (stap 2 van 3: de AI-coach
  stemt af)" (the plan builder, then your AI coach's fine-tuning, then the copy to
  intervals.icu and Garmin), updates by itself and ends with "Schema herzien" and a link to
  the revision (#267).
- Doorvoeren while a revision runs no longer starts a second one beside it: "Er loopt al
  een herziening (gestart om 14:05)" lets you choose Wacht en voer daarna uit (your change
  becomes the next revision), Onderbreken en nu uitvoeren (your AI coach stops fine-tuning
  the running one, what the plan builder did stays, its entry says it was interrupted, and
  yours runs right after), Opslaan als concept or Annuleren. Every revision keeps its own
  undo (#267).
- AI apps see the same progress in `vibesynergy_plan_revisions` (`progress`); while a
  revision runs, their direct plan changes and race or setting changes wait for it
  (`queued_behind_revision`) and are carried out when it ends (#267).
- A new menu with five homes: Vandaag, Plan, Training, Gezondheid and Coach, each with its
  own tabs (Plan: Week, Kalender, Seizoen, Plan bouwen; Training: Activiteiten, Vorm,
  Prestaties, Zones & drempels, Materiaal; Gezondheid: Herstel, Slaap, Lichaam, Klachten,
  Dagboek; Coach: Berichten, Geheugen, Werkwijze, Logboek). On your phone the five are a bar
  at the bottom, and Zoeken, Inzicht and Instellingen are under Meer. Every home opens on the
  tab you were last on, the menu name is the page title, the AI coach's settings and tasks
  are under Instellingen → AI-coach, and old addresses and share links keep working (#247).
- Vandaag is now eight tiles in your order: Advies en plan, Check-in, Herstel, Vorm, Deze
  week, Komt eraan, De dag in cijfers and Klachten last. Most are folded to their key line
  (Komt eraan shows three days, De dag in cijfers one line with steps, stress, Body Battery
  and your notes) and open with one tap, which is remembered. Once your check-in is filled
  in it moves to the bottom. A group training that waits for you is one line to Wacht op
  jou (#247).
- The new Vorm tile shows today's form with its zone, fitness and fatigue against a week
  ago, and opened, the last six weeks with the line to your races, the ramp rate and this
  week's load per sport (#230, #247).
- Form has one set of words everywhere: Overgang, Fris, Grijze zone, Optimaal and Hoog
  risico. Their bounds are in the knowledge base (article "form-zones"), so your AI coach
  can change them without an update (#247).
- Readiness is called "Paraatheid" everywhere in Dutch (#247).
- A new best of the last 12 months shows in Deze week; the full lists stay under Training →
  Prestaties. Body and measurements, the diary and the full calendar left Vandaag for their
  own pages; a measurement of today is in De dag in cijfers (#247).
- One "Bijgewerkt · Vernieuwen" under the header: Vandaag lost its own Verversen button and
  the footer its second "last updated" line (#247).
- Plan → Week is about this week: the week against your plan, one line on whether your
  workouts are on your watch (the details only when something needs checking), and the
  coming days, where you can now move or skip a session yourself. A group training that
  waits for you is one line to Wacht op jou and a mark at its session. The races, plan
  tegenover gedaan, the phases still to come and the downloads moved to Seizoen; the form
  line left Week (form has its own place under Training → Vorm) (#247).
- Plan → Seizoen has everything about the season on one page: every week up to your A race,
  your races and events, plan tegenover gedaan, your drafts, the latest plan revisions with
  Herstellen and Commentaar geven, and Downloaden (Excel, PDF, CSV, coachboekje, and a link to
  your calendar subscription) (#247).
- Races and events are a list of closed rows: each shows the countdown, name, priority and a
  one-line summary; open one to see its details and change it, one at a time. A new one
  opens with the cursor in its name. If you typed something and open another row, it asks
  first: Sluiten zonder opslaan or Verder bewerken. The preview with Doorvoeren, Opslaan als
  concept and Annuleren works as before (#247).
- Plan → Kalender opens on the week on your phone and on the month on a laptop. The day you
  pick no longer repeats its measurements; "Open de dag" shows them on Vandaag (#247).
- Training → Vorm now holds everything about your form: fitness, fatigue and form with the
  line to your races, the volume per week and the time in zones (the former
  Trainingsanalyse, whose address now opens Vorm). One row of choices for the whole page:
  Bereik and Sport, and folded away how load is counted (VibeSynergy, TRIMP, TSS or Garmin,
  with or without coaching). The duplicate fitness tiles and chart are gone (#247).
- The form line takes the colour of its zone (Overgang, Fris, Grijze zone, Optimaal, Hoog
  risico), with a mark on days in Overgang or Hoog risico and the zone's name in the key and
  when you point at a day; also in the Vorm tile (#218, #247).
- Training → Prestaties is a page of its own: Beste prestaties, Wedstrijdvoorspelling (moved
  from Vorm), Fitheidsindicatoren (VO2max and fitheidsleeftijd) and the Vermogenscurve, which
  loads when you open it. The table "Beste hardloopprestaties" was the same as Beste
  prestaties and is gone (#247).
- Training → Materiaal is a list of closed rows: each item shows how far it has gone and what
  needs attention; open one to see and change it, one at a time. Your changes are kept with
  Opslaan, never while you type. Eigen materiaal toevoegen opens the new item with the cursor
  in it; Materiaal op Strava en Garmin folds away once everything is matched (#247).
- Zones & drempels opens one sport at a time; VO2max moved to Prestaties and the
  herstelwaarden are folded away (their home is Gezondheid → Herstel) (#247).
- The activity page starts with the facts, how it went and the charts; your texts, gear,
  photos and diary follow, and weather, training load and sources are folded together (#247).
- Long sessions grow to the distance (#285). The plan builder sizes your swims from the
  week's swim hours, gives the long course a long swim that builds to about the race
  distance and a third swim in build and peak, and lets the long run, long ride and long
  swim grow to their maximum from the knowledge base in the last weeks before the taper. A
  fixed moment that counts toward your hours now shortens the easy sessions first, not the
  long one. The share of the hours per sport is read from the knowledge base. The new values
  are in the knowledge base (season method, workout method and the Friel, CSS and polarised
  methods); until they are there your plan builds as before.
- Fixes from the plan builder audit (#290). A workout never has a step without a length: a
  session too short for its warm-up and cool-down (a 20-minute easy ride) is now one easy
  step of that length, where it had a main step of minus five minutes that could not be sent
  to your watch.
- Key sessions keep the length of their structure (#290): minutes that fit nowhere else no
  longer turn an interval session into one of several hours. They go to the easy and long
  sessions within their limits, and what is left is named in the plan notes.
- Long sessions start from what you do now (#290): with "build on recent training" on, the
  long run, ride and swim start from your long session of the last weeks, and the start
  point says which. From week to week a long session grows by at most the step in the
  knowledge base, also from one phase to the next, so no jump of 45 minutes at the start of
  the build. Where your hours or the method's maximum do not allow it, the plan notes say so.
  In reverse periodisation the long sessions reach their full length in the volume block.
- The share links on Settings → Sharing show their heading while they load, and a link to
  one plan revision no longer takes the focus back when you already moved on with Tab (#290).

## 0.1.0-beta.0.42 – 3-12-2026

- The plan builder has day and time preferences: swim days (also the days the pool is
  open), run and ride days, the day of your long run, long ride, brick, key sessions per
  sport, test and open-water swim, your preferred hard days and the days that stay easy, at
  most so many sessions a day, the longest session in the weekend or on a weekday, and a
  time of day per sport or kind of session for days with two sessions. Every choice is
  several days or "Geen voorkeur". The plan follows them where your method's spacing and
  hard-day rules allow, otherwise the nearest day that fits; a fixed moment goes first. The
  preview and the revision say where they landed and what could not be met (#270).
- The plan builder is easier to scan: seven closed sections (Doel en sport, Methode, Uren en
  ritme, Kracht mobiliteit en core, Vaste momenten, Voorkeuren, Wedstrijden), each with a
  one-line summary; weekdays are tap chips; options show only when they apply; Save stays at
  the bottom of the screen (#270).
- A fixed moment you only do sometimes no longer holds anything: the plan is made as if it
  weren't there, so no key session moves away and no strength or hard session is changed
  for it. Do you do it after all, adopt its group training from RunSynergy (it is offered to
  add) or tell the AI coach: the AI coach then adjusts that one week (#275).
- Your season plan is complete from the start: every build week has its key sessions. When a
  fixed moment, a rest day or the hard-day rule blocks one on its day, it moves to the best
  other free day of that week; with two sessions a day allowed it stays on the day of an
  easy group run, in the morning. Only when nothing fits is it made lighter, and the
  revision says so (#268).
- No more endless single sessions: every ride and run stays within the minimum and maximum
  from the knowledge base for its phase and distance. Extra hours go to the other sessions
  of that sport, or the week stays below its hours and the revision says why. A test day has
  no long session of the same sport (#268).
- Strength, mobility and core can go on fixed days and/or several placements at once (for
  example "after an easy session" or "on a rest day"); strength now has a choice of days too.
  The draft plan shows where they land (#268).
- The page no longer refreshes by itself while you are filling something in. The plan
  builder, the race and event form and Settings only refresh when you ask; any other page
  waits while a form on it has changes you did not save, also at midnight and after an
  update (then "New version available" shows instead). After a reload the plan builder and
  the race and event form offer your unsaved changes back (#266).
- Every page has "Updated 14:05 · Refresh" right under the header: when its data was drawn,
  and a button that draws the page again where you are. Handy when automatic refresh is off
  and in the home-screen app. With unsaved changes on the page it asks first (#266).
- Fixed moments in the plan builder are now closed rows with a short summary ("Thu · evening
  — Pilates 60' · easy · every week"); open one to change it. One is open at a time, and a
  new one opens with the cursor in its first field (#266).
- The plan builder no longer lists a card for every training method. Only the method you
  chose has its description, closed, right under the choice; open it to read it. Choose
  another method and the card shows that one (#252).
- You can subscribe to your plan in any calendar app: Settings → Publishing and sync has a
  calendar link with every session of your season and its workout, your races and events
  and the week notes. Make a new link when the old one got out; the old one stops at once
  (#132, #229).
- Copying to your own calendar (iCloud and the like) now copies your VibeSynergy plan for the
  whole season (sessions, races and events) instead of the Garmin schedule. The first run
  replaces the Garmin copies from today on with your plan's own; past days and copies you
  edited stay as they are. The preview shows it before you turn copying on (#229).
- Mobility is now a choice in the plan builder, next to strength: how many sessions a week,
  how long, and when (after an easy session, on a rest day or before a run). The sessions
  (hips and hamstrings, ankle and calf, upper back and shoulders for swimming, a general
  round) come complete with their exercises and the gear you need, reach your watch as a
  Garmin mobility workout and never land on a hard day. A mobility, yoga or pilates activity
  counts as done for one (#126, #229).
- Swim workouts on your Garmin watch no longer show a speed in km/h. Each step now shows its
  intensity the way a swim made in Garmin Connect does (Easy for Licht, Moderate for Middel,
  Hard for Zwaar), the rests count down at the wall instead of as swimming time, and every
  distance is in metres. Swims already on your watch are replaced by the new version.
  Which word becomes which intensity is part of your training method in the knowledge base
  (#244).
- Before your own change of the plan builder settings, a race or an event reshapes your
  season plan, you now see what it would change: per week the phase, kind and hours before
  and after, the sessions that move, come or go, the taper and recovery around your races,
  and warnings. Then you carry it out at once, keep it as a draft that changes nothing yet,
  or cancel. Drafts are listed on the season view, the plan builder and the races card. A
  change you ask your AI coach for is carried out at once, with a notice that quotes your
  request (#245).
- Fixed moments in the plan builder now offer every sport and kind the plan knows, grouped:
  running (road, trail, giving a training), cycling (road, mountain bike, indoor), swimming
  (pool, open water), strength and classes (strength, pilates, core and stability, yoga, a
  group class, mobility) and other (walking, hiking, another workout). Each moment has its
  time of day, load (easy, moderate, hard), how often (every week, every other week from a
  date, or sometimes), whether it counts toward the week's hours and whether it stays in
  race week. A moment only replaces a session of the same kind that day: a group run takes
  an easy run's place, a class comes on top of strength. Yoga and mobility moments stand for
  a mobility session; pilates is core and stability and does not. Strength moves away from
  the days around a hard moment, and a "sometimes" moment is not planned but keeps its day
  light. Every moment comes with a complete workout: giving a training as a trainer workout
  (filled from RunSynergy when the group training is there), a class as one open step on
  your watch as its own Garmin type (pilates, yoga, mobility, strength or cardio). The
  preview shows what they change, and your AI coach can set them too (#249).
- Core & stability is its own choice in the plan builder, next to strength and mobility: how
  often, how long and when (after an easy session, on a rest day or after a strength
  session). The sessions (anti-rotation, hip stability, a runner's and a swimmer's core
  round) come with their exercises to your watch, never on a hard day, and a pilates or core
  class among your fixed moments counts as one. Your AI coach can switch it for you (#250).
- The plan builder has a new checkbox, **Bouw verder op je recente training** (on by default):
  a new or revised plan starts from where you are instead of from zero. Your first new week
  starts from the hours you actually trained the last weeks and builds up no faster than
  your training method allows; your rhythm and phase go on where they are, and a recent race,
  an open injury, a recent test and missed weeks count. The preview shows the starting point
  before you carry it out (#251).
- The plan builder now offers more training methods, each from the knowledge base: Friel,
  polarised, pyramidal, 80/20, the Norwegian method, MAF (low heart rate), block and reverse
  periodisation, Daniels, Lydiard, Pfitzinger, Hansons, Coggan for cycling and CSS for
  swimming. Only the methods that fit your sport and distance are offered, and the one you
  choose now really shapes your season: its phases, rhythm, taper, hard days, weekly pattern,
  workouts and tests. Cycling and swimming can be the plan's own sport. Choosing a method
  fills in its defaults and greys out what does not fit, with the reason; the preview warns
  when a choice goes against the method (#253).
- Each method has a card in the plan builder: how VibeSynergy applies it, its goal, pros and
  cons, who it suits and its sources. Your choice is open; open the others to compare. The
  builder's other choices (rhythm, taper, doubles, tests, strength, mobility, core) have a
  one-line explanation too (#252).
- Seasons with races in more than one sport: your goal race and your training method still
  set the season, and a B or C race in another sport (a half marathon in a cycling season,
  say) now gets its own block of that sport: a few sessions a week all season, sharper weeks
  before a B race with a longer long session and one specific session, then the taper and
  easy days around the race. The block borrows hours from your main sport's easy sessions,
  never from its key sessions, stays within your hours, and a hard run and a hard ride count
  together for your hard days. When your hours or the weeks left are too few, the preview
  says so and lets you choose: aim to finish, make it a C race, raise your hours or accept
  the risk. Adding a race in a sport your plan does not train yet asks whether to add that
  sport and with which method. The plan builder lists all races in your season with the
  priority VibeSynergy proposes, and the preview and draft show each block (#254).
- Your plan now also gets revised when your training, body or season asks for it: a week
  with clearly fewer hours than planned, a long or key session you could not make up,
  unplanned extra load (you get recovery, not more training), an injury that is over, several
  days of low readiness, a new threshold, fitness clearly behind or ahead of the plan for
  weeks, a B or C race result, and the end of your season after your A race (recovery first,
  then a prompt to plan the next one). A race in a sport your plan does not train yet is
  named as such. Your training method can add its own signals, such as a MAF test that stops
  improving or too much grey-zone time. Each one gives at most one revision, with the usual
  notice, undo and comments, and it does the least that works: adjust the coming days,
  rebuild the workouts with new values, or revise the season. Every signal and its
  thresholds come from the knowledge base (#259).
- Your AI coach costs less to run. Every run starts with the same text about you and its tools,
  kept ready for an hour, and kept warm in your active hours only when a next run is expected
  and that is cheaper than writing it again. New data that comes in close together (sleep, HRV,
  your check-in) gives one update after the last of it; you set how long it waits. Coach →
  Settings shows per task the runs, the cost and how much came from the cache, and your AI app
  reads the same report (#260).

## 0.1.0-beta.0.41 – 2-12-2026

- A group training adopted from RunSynergy is now a trainer workout: warm-up and cool-down
  until you press lap, the core in time steps, one per block of the group schedule, and no
  heart-rate target anywhere. Each step says what the runners do, and the session's name
  says the workout's real length (#235).
- The taper now comes from your plan: the start page, the daily advice, the race brief and
  the block review call it a taper when your plan's weeks say so, and the race week by name.
  Without a plan only the race week itself counts (#229).
- One plan horizon everywhere: the days you set under Settings (9 by default) are the days
  the AI coach adapts, the days on your Garmin and the "Next days" on the Planning page. The
  AI coach adds new sessions on its own only inside those days (#229).
- Changing a race's priority is now saved like every other race change: with an undo, on the
  coach feed, and an AI coach's own change waits for your yes (#229).
- VibeSynergy now notices when a race, an event, your plan settings, a new injury or a
  missed week would call for a revised plan, and notes it for the coming plan revisions
  (#229).
- Your whole season can now live in your plan, up to your A race (and your last race when
  that is later): each week's phase, kind, hours per sport and targets, and a complete session
  for every training day, built by the plan builder with your B and C races and your events
  in it. A rebuild keeps past days, what you agreed and what you changed by hand. Sessions
  further ahead than your plan horizon stay in VibeSynergy until the horizon reaches them; only
  then they go to intervals.icu and your Garmin (#229).
- A plan revision is applied at once and tells you what changed per week and why, with a
  notice "Schema herzien". It says so when it is a large change beyond your horizon, when it
  has no clear cause, or when a setting you chose did not fit. You can undo the whole
  revision in one go and leave a comment on it for your AI coach (#229).
- Your AI coach can now revise your season plan on its own when a race, an event, your plan
  settings, a new injury or a missed week change, or when you comment on a revision: a few
  minutes after the last change, from the first week that changes, within the rules of the
  knowledge base, and applied at once with a notice, undo and comments. It answers your
  comments on a revision. A setting you chose that no longer fits is named with what was done
  instead. It starts working once your season plan has its first revision; until then
  nothing changes (#229).
- Your AI coach can now change a coaching text at once when you asked for it, or when the
  change rests on a source, your own data or a setting you chose. You get a notice and a
  coach feed entry with the changed lines and why; Methods & rules marks the text, and you
  can restore the previous version or leave a comment. Plan revisions on the coach feed get
  the same two buttons (#236).
- For AI apps: `vibesynergy_kb_propose_change` takes `requested_by_athlete` with
  `request_ref`, or a `basis`, and then applies at once for your own agent or primary AI
  coach. `vibesynergy_changes` lists plan revisions and knowledge-base changes in one shape
  with your comments, and `vibesynergy_change_comment` answers them (#236).
- Planning & progress has a new Season tab: every week up to your A race (or your last race)
  with its phase, kind of week, hours per sport and the races and events on it, this week
  marked. Below it your latest plan revisions, each with what changed per week, its cause,
  and the buttons to undo it or comment on it. The notice and the coach feed entry of a
  revision open it there (#229).
- The calendar shows every planned session of your season; a session after the plan horizon
  is marked "planned, can still change" (#229).
- A plan revision now goes to intervals.icu in one go when your AI coach has finished it,
  with the week notes and weekly targets of the whole season. When another app keeps
  changing a week note or target there, VibeSynergy puts it back and stops after a few
  times, as it does for sessions (#229).
- When a plan revision changes today or tomorrow, your daily advice is made again, within
  its daily limit and once the revision is finished (#229).
## 0.1.0-beta.0.40 – 1-12-2026

- Your planned workouts reach your Garmin straight from your plan, also when intervals.icu does
  not take them or is not set up. A workout with a sport intervals.icu does not know (such as
  "running") is now saved as its proper type, so intervals.icu takes it too. When a workout is
  not on your watch yet, the Planning page says why and has a Try again button; Settings →
  Connections → intervals.icu lists what intervals.icu did not accept (#232).

## 0.1.0-beta.0.39 – 28-11-2026

- At most one new version a day: later updates that day wait for the next version (#205).

## 0.1.0-beta.0.38 – 28-11-2026

- Help is offline for now: the video manuals are gone, and Help will come back as written guides.

## 0.1.0-beta.0.37 – 27-11-2026

- Removed the unused workout-equipment register (the `equipment_item` and `equipment_location` tables). The tables are dropped only when they are empty; an install with rows keeps them and logs a warning. The Gear page and your coach's "Equipment" items to remember are unchanged (#211).

## 0.1.0-beta.0.36 – 27-11-2026

- The portal's start page loads faster: in English it no longer downloads a 260 KB word list it did not need, the map is only loaded on an activity with a route, and your preferences are fetched once instead of three times (#208).

## 0.1.0-beta.0.35 – 27-11-2026

Small fixes behind the scenes.

## 0.1.0-beta.0.34 – 27-11-2026

- The Today card on the start page and the Coach page always shows the current colour (green, amber or red) on its edge, also once the day is done; "Done for today" stays as text. When there is no colour (advice off, not loaded, none yet) the edge is neutral grey instead of green, and a short line says why (#217).

## 0.1.0-beta.0.33 – 27-11-2026

- Charts are fitted to their box again whenever it changes size, so a chart drawn while its start-page block was folded (the timeline) no longer stays squeezed after the block is opened.

## 0.1.0-beta.0.32 – 27-11-2026

- Behind the scenes: the service repeats less work. The publishing settings are read from disk only when the file changed, the start page computes the training load once instead of four times and keeps the gear usage until a sync or gear change, finished jobs older than 30 days are removed once a day, and the audit log has indexes for its lookups. Nothing changes in the app (#203).

## 0.1.0-beta.0.31 – 27-11-2026

- Behind the scenes: code nothing used any more is removed, among it eight portal endpoints no page called and the MCP tool `vibesynergy_current_coaching_state`, which only returned empty placeholders; a dead-code check in CI keeps it from growing back. Nothing changes in the app (#202).

## 0.1.0-beta.0.30 – 27-11-2026

- Behind the scenes: the browser tests are more reliable and all run on every change; nothing changes in the app (#209).

## 0.1.0-beta.0.29 – 27-11-2026

- A one-day race copied to intervals.icu was read back with the next day as its end, taken for another app's change and rewritten every run until the conflict guard stopped the plan mirror. It is now seen as unchanged.

## 0.1.0-beta.0.28 – 26-11-2026

- A notice at the top of the portal is hidden once you click its link, as with its close button (remembered on this device for a day).

## 0.1.0-beta.0.27 – 26-11-2026

- The workout method can hold how a test is evaluated (`evaluation`: `ftp_pct` for the FTP test, `lthr_last_minutes` for the run test). The threshold calculations read them, so a change in the knowledge base changes the calculation (#84).

## 0.1.0-beta.0.26 – 26-11-2026

- **Mark a workout as a race or a test** (#84): choose *Test* (new) or *Race* as the
  purpose of a workout. A workout on the day of a planned test or race of the same sport is
  marked by itself, and you can undo that; it then stays undone. From a marked test
  VibeSynergy works out your FTP, CSS, threshold heart rate and threshold pace, and from a
  test or race a higher max heart rate; each new value waits for you under Zones &
  thresholds, with a link to the test it came from. A race also counts in your race
  predictions, and you see how the prediction did against it. Your AI coach's test
  evaluation now explains the values VibeSynergy worked out instead of working them out
  again.

## 0.1.0-beta.0.25 – 26-11-2026

- **Ready for Strava's longer ids** (#87): from 1 June 2027 Strava activity and athlete ids
  can be longer than a browser can hold as a number. VibeSynergy now keeps every Strava id as
  text, from fetching and new-activity notifications through to the portal and your AI apps,
  so a link always opens the right activity.

## 0.1.0-beta.0.24 – 26-11-2026

- **A RunSynergy group training shows its day** (#113): the workout to adopt for your
  "Training geven" session now says which day it is for and its start time ("do 20 nov,
  19:30") on Today, under Waiting for you → Your decision (where you can adopt it), on
  Planning, in a notice and push, and for your AI apps in the plan view. It is marked when
  that day has passed or already has another session in your plan.

## 0.1.0-beta.0.23 – 26-11-2026

- The Coach page opens quickly again. The message list rebuilt the full day state for every past advice to check whether it was still current, which took over 20 seconds; it now checks only yesterday and today, once per day and kind, and the page no longer waits for the list before it shows.
- **Strava webhook with a secret address** (#196): the address Strava sends new activities
  to now carries a random secret, like the Withings one, so nobody else can make VibeSynergy
  fetch or remove an activity. **Once after this update**, run `vibesynergy webhooks
  subscribe strava` (with `vibesynergy serve` running): it replaces the old subscription.
  Until then the old address keeps working. An activity of another athlete is never kept.
- **Size limit on what anyone can send** (#196): the login, app-connection and webhook
  addresses refuse oversized requests, so nobody can fill the server's memory or its log
  through them.
- **Connecting an AI app is safer** (#196): an app you never approved can no longer use
  VibeSynergy's address to send someone to a site of its choice, and strangers can no longer
  push your own waiting approval out.
- **A copied app login stops working** (#196): when an AI app's login is used twice, or
  the app signs out, every login of that app ends, so a copy is useless; the app simply
  connects again.
- **Strangers can no longer lock you out of the portal** (#196): wrong passwords typed for
  your email elsewhere now only make the next try wait a little (up to a minute) instead of
  locking your right password out for 15 minutes, and a place you logged in from before is
  not slowed down at all. Strangers can no longer use up the login-link mails either.

## 0.1.0-beta.0.22 – 25-11-2026

- **Every planned workout is complete on its own** (#192): a workout never says "zelfde drills
  als vorige week" any more. The AI coach writes every drill and step out by name with its
  cue (harness rules v11), so the watch shows what to do and the gear line sees the fins.
  VibeSynergy refuses a session that refers to another one while its steps name nothing but
  an intensity, and warns about a reference when the steps are written out.

## 0.1.0-beta.0.21 – 25-11-2026

- **Gear in the workout's notes** (#112): a planned workout that needs gear now says so in one
  line at the top of its notes, like "Materiaal: pullbuoy, paddles". You see it on the start
  page, in This week's workout details, in the Garmin workout and in intervals.icu. The plan
  builder writes it, the AI coach adds it, and VibeSynergy adds it from the steps when it is
  missing, never twice.

## 0.1.0-beta.0.20 – 25-11-2026

- **Multisport and Zwift in published workouts** (#114): every Strava part of a brick or
  triathlon now gets the workout's public text under a short part line ("Deel 2/3: fietsen")
  and the workout's name with the part ("Example sim – zwemmen"); Garmin gets the text once,
  on the multisport activity. A text you change on one part reaches Garmin and the other
  parts; a name you change on one part stays on that part. With Zwift's copies and the
  watch's, the texts go to one Strava and one Garmin copy, and a new Garmin copy no longer
  counts as a change of yours.

## 0.1.0-beta.0.19 – 25-11-2026

- **The AI coach names your workouts** (#188): a new workout's name now comes from the AI
  coach, as part of its insight, and fits what you actually did (a Zwift ride is named as a
  Zwift ride, also when the plan said MTB). The rule that copied the plan session's title is
  gone; without an insight the workout keeps its name from Garmin or Strava. A name you change
  yourself still stays. AI apps: `vibesynergy_coach_write` takes `workout_name` with the
  insight (harness rules v9).

## 0.1.0-beta.0.18 – 25-11-2026

- **Photos from the Strava archive** (#114): importing the Strava account archive also
  brings the photos of your workouts, through the same path as the photos from Strava itself,
  so each photo is kept once and is not fetched again. Videos are left out; the result says
  how many photos were added.

- **Videos of a workout** (#114): *Add photos or videos* on the workout page also takes MP4
  and MOV (up to 500 MB), and the videos on Strava and in the Strava archive come in by
  themselves, each video once. A video plays in the browser's own player on the workout page
  and on share links, from a copy without the file's metadata (so without the place it was
  filmed), with one of its frames as poster. Removing and putting back work as for photos.
  Videos need ffmpeg (now in the container); without it photos work as before.

## 0.1.0-beta.0.17 – 25-11-2026

- **New workouts get a name by themselves** (#114): Settings → Publishing and sync → *Give
  workouts a name automatically* (on by default). A new workout is named after the plan
  session it matched, or else its sport, part of the day and place, such as "Ochtendloop
  Utrecht" ("Morning run Utrecht" in English), in the language of the published text.
  The name follows the normal text sync to Strava and Garmin for a published workout. A name
  you change yourself, in VibeSynergy or on Strava or Garmin, is locked: VibeSynergy never
  renames that workout again, also not when it is analysed again; the workout page says so
  in the name's history. Workouts from before the setting keep their name.

## 0.1.0-beta.0.16 – 24-11-2026

- **No more outgoing coach links** (#182): the card "AI coach after a workout" under Coach →
  Settings is gone, with the webhooks it sent to routines in an AI app. Nothing used them any
  more. Your AI coach in VibeSynergy still writes its insight when you make a workout public,
  and AI apps still read the events with `vibesynergy_events`. The update deletes the stored
  links and their secrets; their history stays.

## 0.1.0-beta.0.15 – 24-11-2026

- **Workouts you can open** (#181): a workout named in an advice ("Advies voor morgen"),
  in a plan change on the Coach page or under Coming up on the start page opens to its
  steps, and once it is done it takes you to the activity. On the plan page a done workout
  links to its activity too.

## 0.1.0-beta.0.14 – 24-11-2026

- **Photos on the workout page** (#114): add photos to a workout with *Add photos*; the
  photos on its Strava and Garmin copies come in by themselves, each photo once. They show
  on the workout page and on share links, without the place they were taken. Strava and
  Garmin take no photos from other apps, so a photo you add stays in VibeSynergy; removing
  one only removes it here and can be undone.

## 0.1.0-beta.0.13 – 24-11-2026

- **Your AI coach remembers what you wrote** (#170): every advice now takes in your own words
  of the last 9 days: check-in notes, complaints, diary notes and the name, texts and notes
  of each workout. "Shoulder felt stiff" with yesterday's swim is in today's advice. When
  there is a lot, older days are shortened, but complaints stay word for word and no day is
  left out. AI apps: context block `recent_words`, harness stamp `c7`.

## 0.1.0-beta.0.12 – 24-11-2026

- **Week progress on a phone**: when you open a sport on the dashboard, a workout's text
  now runs under its status chips on a narrow screen instead of squeezed in a thin column
  beside them.

## 0.1.0-beta.0.11 – 24-11-2026

- **Publishing and sync** (#175): Settings → Sync between sources is now **Publishing and
  sync**, with one card, **Publish workouts**. Choose under **Publish to** where a published
  workout goes: Strava, Garmin or both (Garmin without Strava works too). Each place keeps its
  own text with VibeSynergy's section below it; **Keep name, texts and gear the same
  everywhere** makes the name, text and gear the same. The old "Copy the Strava text to
  Garmin too" is now the Garmin tick (your choice carries over), and the separate copy that
  followed Strava for 7 days is gone, so Strava is no longer read twice. One status line per
  place says whether it is connected, may be written to, when it last synced and which
  workout needs a look. The language, quote, weather and markers are under **What goes in
  the text**. The card "AI coach after a workout" left this page; its link is under Coach →
  Settings.

## 0.1.0-beta.0.10 – 23-11-2026

- **Gear with one tap** (#114): the workout page suggests the gear you most likely used (the
  gear of your last workout of that sport, else your default) and says why; one tap links
  it, and a small picker takes other gear, no gear or several swim items. Add swim gear of
  your own, such as a pull buoy, paddles or fins, on the Gear page, and match your gear with
  Garmin's once there (VibeSynergy suggests the matches). The setting that keeps names and
  texts the same is now **Keep name, texts and gear the same on Strava and Garmin** (still
  off by default): a published workout's gear is kept the same on Strava (one bike or pair
  of shoes) and Garmin too; a change made there comes into
  VibeSynergy, and every change stays in the workout's history. Swim gear stays in
  VibeSynergy.

## 0.1.0-beta.0.9 – 23-11-2026

- **Your AI coach's insight follows your texts** (#114): publishing a workout in VibeSynergy
  has the insight written when there is none yet. When you change the name or a text after
  the insight (on the workout page, or on Strava or Garmin with the text sync on), your AI
  coach writes the insight again a few minutes later, at most a few times a day per workout.
  Not right? **Correct the insight** on the workout page ("I wasn't with the group"): only you
  see your correction, and the insight is rewritten with it in mind. The page says when the
  insight is being written and keeps the earlier ones. The new insight reaches Strava and
  Garmin by itself once the workout is published.

## 0.1.0-beta.0.8 – 23-11-2026

- **Keep names and texts the same on Strava and Garmin** (#114): switch on *Sync names and
  texts with Strava and Garmin* in Settings → Sync between sources (off by default). A
  published workout then gets the same name and public text in VibeSynergy, on Strava and on
  Garmin, with your AI coach's insight and the figures below it. Change it in VibeSynergy, on
  Strava or on Garmin and the others follow within a few minutes; when two places changed,
  the latest change wins and the other stays in the workout's history, marked "overwritten".
  Your private text is never sent. VibeSynergy cannot make a Strava activity public (Strava
  does not allow it), so the workout page says when only you can see it on Strava.

## 0.1.0-beta.0.7 – 23-11-2026

- **Edit your workout texts on the workout page** (#114): change the name, your public text
  and your private text right on the workout, see where each version came from (VibeSynergy,
  Strava, Garmin or your AI coach) and when, and put an older one back. The public part also
  shows your AI coach's insight and the figures; the private part shows your AI coach's
  comments, and stays yours alone. A **Publish** tick puts the AI coach's insight and the
  figures in the Strava description (and on Garmin when that copy is on); your name and texts
  are not sent by it. Settings → Sync between sources now asks whether new workouts start
  **public** (published by themselves) or **only me** (you tick Publish yourself); only me
  stays the default.

## 0.1.0-beta.0.6 – 23-11-2026

- **Your workout texts in VibeSynergy** (#114): every workout now has its own name, public
  text and private text in VibeSynergy, with every change kept and older versions
  restorable. They start from your notes and your own Strava and Garmin text, without doubles.
  Your AI apps can read and change them, and your AI coach reads them; the private text is
  never published. Editing on the workout page follows.
- **Nothing written to intervals.icu any more** (#114, #160): VibeSynergy no longer puts its
  block in the intervals.icu description, because intervals.icu passed it on to Strava and
  your own text there got lost. The "Also in intervals.icu" switch is gone.

## 0.1.0-beta.0.5 – 22-11-2026

- **Links open on your own domain** (#117): login and reset links, mails, notices, push and
  the links your AI apps get now always use VibeSynergy's own address (the first domain under
  Settings → System → Portal domains, or `canonical_url`), also when you asked for them on the
  tailnet name. Settings → System shows that address, with the other addresses below it under
  "Also reachable at". Those keep working; with `redirect_aliases = true` the portal's pages
  move on to the own address. Addresses that services on the internet call (coach apps,
  webhooks, share links) stay on the public address.

## 0.1.0-beta.0.4 – 22-11-2026

- **An alert when another app keeps overwriting your plan** (#110): when another app or
  device keeps changing your plan in intervals.icu, Garmin or your calendar, you get an alert
  (portal, mail and push) that says where, which sessions, since when and, where it is known,
  which app. After 3 put-backs in a row VibeSynergy stops putting that copy back until you
  confirm under Waiting for you → Notices that the other app is stopped.

## 0.1.0-beta.0.3 – 22-11-2026

- **More Garmin data as measurements** (#125): your morning training readiness and what
  makes it up (sleep, sleep history, recovery time, HRV, acute load, stress history),
  Garmin's acute and chronic load with their ratio and the four-week load focus, heat and
  altitude acclimation, endurance and hill score, weekly running tolerance, lactate
  threshold (heart rate, pace, power) and cycling FTP. They are in the metric lists and
  for your AI apps in `vibesynergy_catalog`, `vibesynergy_series` and `vibesynergy_day`;
  new days fill in with every sync. For a structured workout VibeSynergy also keeps what you
  did per workout step, and for a HIIT class its rounds; `vibesynergy_activity` shows them
  as `workout_steps` and `rounds`. VibeSynergy now uses `garminconnect` 0.3.20.

## 0.1.0-beta.0.2 – 22-11-2026

- **Races and events, added, changed and deleted by you and your AI apps** (#91): on
  Planning & progress a "Races and events" card lists your races and your other events (a
  group training, a training camp, a holiday, a time you are not available), with an "Add
  race or event" form and Edit and Delete per row; a delete can be undone right away. AI
  apps have `vibesynergy_race_add`, `vibesynergy_event_add`, `vibesynergy_race_update`,
  `vibesynergy_race_delete`, `vibesynergy_race_revert` and `vibesynergy_races`, each with a
  required reason. VibeSynergy keeps them and copies them to intervals.icu (a race as an
  A, B or C race, the rest as a note); a change made in intervals.icu does not change them,
  and Garmin is only read. A race that is already there (same date, name and sport) is not
  added twice, and one that also comes from Garmin or intervals.icu shows once. Your own
  request through your agent is carried out at once; an AI coach that changes a race on its
  own initiative asks you first under Waiting for you.

## 0.1.0-beta.0.1 – 22-11-2026

- **Version numbers and "What changed"** (#140): VibeSynergy now has a version number,
  `0.1.0-beta.0.1`, at the bottom of every page, in `vibesynergy --version`, `/version` and
  the MCP server information. Every update that brings new changes is a new version: the
  last number goes up by one, with the date of the update. After an update, the first page
  you open shows once a card "What changed in version …"; after that you find every
  version's changes under Waiting for you → Notices (no push, no mail). AI coaches and AI
  apps find what changed for them in `vibesynergy_coach_handbook` (`what_changed`) and in
  the MCP server information. The package version in `pyproject.toml` is `0.1.0b0`.

The first version with a number also brings everything since 0.0.1a1:

### Added
- **Workout values from the method, not the code** (#142): every coaching value of the
  workout library (the cadence band, cues, % FTP and zones, warm-up and cool-down minutes,
  distances, rests, strength exercises, names and descriptions) now lives in the
  knowledge-base article "Trainingsmethode: waarden van de workoutbibliotheek"
  (`workout-method`, under Coach → Methods & rules); the code only knows how a workout is
  built. The update adds the article with exactly the values of before, so no workout
  changes, including the 80–95 rpm band of the Z2 rides. Your AI coach changes a value by
  proposing a new version of the article (`vibesynergy_kb_propose_change`); it waits for
  you, shown as a diff, and once approved the next workout uses it, without an update.
  Sessions planned from a template remember the template and the method version; after a
  change, `vibesynergy_workout_rerender` (or `vibesynergy plan rerender --from <date>`) lists
  and, on request, rebuilds the planned ones from tomorrow on. Done sessions and sessions
  written by hand never change. A value the article lacks or holds in the wrong form comes
  from the built-in values, with a warning in the check of the texts and in
  `vibesynergy_explain` (`workout:<template>`). `vibesynergy_kb_upsert` refuses the article,
  and `vibesynergy_plan_session_set` takes `template_id` and `template_params` instead of
  the step text. A template parameter sent as 75.0 is now 75 in the name ("Duurrit Z2 75'").
- **Text fixes without your approval, and a diff instead of whole articles** (#137): a
  change to a knowledge-base text that only fixes a warning from the check of the texts, the
  mechanical way, no longer waits for you. That is an old article name or the old app name
  replaced by the current one, a range of rules from 1 given its real end ("ICU-1..4" →
  "ICU-1..6"), or, on a plain instruction line, a threshold written as a number replaced by
  "read live with vibesynergy_thresholds". VibeSynergy makes these fixes itself once a day,
  and your own agent or your primary AI coach may send them; a proposal from an advisory AI
  coach always waits. VibeSynergy checks every changed part: one other word, number, date,
  day, session or rule anywhere, or a fix that needs a choice (a tool of another app, a rule
  that does not exist), and the whole proposal waits for you as before. Coach → Methods &
  rules lists what was fixed under the check of the texts, each with **Undo** (a new version;
  the change log keeps every one), and Waiting for you → Notices has one line ("Texts updated
  (3): outdated names, rule ranges"); nothing is pushed or mailed. A change that still waits
  for you, on Coach → Knowledge, Coach → Methods & rules and Waiting for you, now shows only
  the changed lines with a little context, and **Show the full text** opens the rest.
  `vibesynergy_kb_propose_change` takes `editorial=true` as a request, and its reply says
  whether the fix was applied and, if not, why. Proposals made before stay as they are.
- **Check of the knowledge-base texts** (#120): Coach → Methods & rules now shows a warning,
  with a link to the article, when a text your AI coach follows uses a retired name (the old
  app name, the removed plan-source command, an old article name), refers to a range of
  rules that does not match the rules in use ("ICU-1..4" while ICU-6 exists), names a rule
  or a tool that does not exist ("SendUserMessage"), or writes a threshold as a fixed number
  ("FTP 300 W", "5:00/km") in a routine instruction, the working method or the plan, where it
  goes stale after the next test. Every AI coach gets the same warnings in the handbook, and
  a proposed change gets them before you approve it. A warning only: you decide about the
  text.
- **Sleep check for every night** (#100): Garmin's sleep tracking is not always right, so
  VibeSynergy now checks each night itself and marks it as fine, possibly off, incomplete
  or badly recorded, with the reason ("Sleep may be badly recorded: no REM sleep recorded
  in a night of 10 h 55 min; HRV measured only from 20:22 to 00:07"). It looks at whether
  the watch measured your heart rate all night, whether the night fits your usual bedtime
  and wake time, whether the sleep stages are plausible, whether HRV covered the night, and
  whether Garmin updated the night later. Today shows the mark with "Yes, incomplete" and
  "No, it's right"; your choice wins and can be undone, also through your AI app
  (`vibesynergy_sleep_check_set`). Sleep, HRV, readiness or resting heart rate from a
  badly recorded or incomplete night no longer count for the day's advice, your AI coach
  weighs them less and says the night is uncertain, and they stay out of your baselines and
  trends. The sleep page lists the marked nights. A changed mark updates the advice. **This
  changes behaviour**: a night found badly recorded or incomplete leaves the advice without
  being asked first; say "No, it's right" to count it again.
- **Contact window for every AI coach** (#119): Coach → Settings → Contact window says
  when an AI coach may reach you, by default 07:00–23:00 in your time zone. Outside it your
  AI coach still runs and writes its advice, and you see it in the portal, but the notice,
  the push and the mail wait until the window opens; for a day's advice only the version
  that is current then goes out, once. Report mails, "Messages from your AI coach" and the
  notice that a run failed wait too. The one exception: today's advice to rest because you
  reported illness, a red-flag complaint, pain 7/10 or more or an injury that changes how
  you move goes out at once. AI coaches over MCP get the window in
  `vibesynergy_coach_state` and the handbook (`contact_window`) and keep to it. **This
  changes behaviour**: an advice update made at night (new sleep data at 05:00, say) no
  longer pushes at once but at 07:00.
- **One ongoing conversation with your AI coach per day** (#115): every run (07:00, an
  event, an update, the evening, a check-in, pain) gets the day thread in its context:
  the earlier versions of the advice, what changed and why, and your replies. A new
  version must say what changes against the current one and why (`changed_because`,
  naming its id); without it the output contract refuses the write, for the AI coach
  inside VibeSynergy and for AI coaches over MCP alike. The start page ends with "Changed
  because: …"; the Coach page numbers the earlier versions, marks them *Replaced* and links
  each to its own report; a report page says whether it is the current version.
- **Every notice traceable** (#115): every notice, push and mail about your AI coach is
  read back from a stored report and opens exactly that report (`#/coach/report/<id>`).
  A text that is not stored, or a replaced version, is not sent; a version that only
  rewords points the day's notice at itself without a new push. An MCP coach's daily
  advice gets the same per-day notice as the built-in one. A daily continuity check
  (Coach page, `vibesynergy_today` `continuity`, audit log) reports gaps: a notice without
  its report, a notice on an older version, an advice without a notice, a change without
  a reason. **This changes behaviour**: a second daily advice for the same day without
  `changed_because` is refused, and the advice notice links to the report instead of the
  start page.
- **More than one AI coach, each with a role** (#118): in Settings → Sharing → Coach apps
  every app and token gets a role. *My own agent* works on your request and what it writes
  counts as approved. The *primary AI coach* (exactly one; the AI coach inside VibeSynergy
  unless you choose another) gives the daily advice. An *advisory AI coach* gives a second
  opinion and proposals only. VibeSynergy enforces the role for every write tool and
  refuses a write outside it with an error that says what to do instead. Apps and tokens
  that were connected already keep working as your own agent; a new connection starts as
  advisory until you choose.
- **Plan changes wait for your approval** (#118): a plan change by the primary AI coach
  needs an approval reference (`approval_id`: a proposal you approved or your 'akkoord'
  reply, at most 48 hours old). Without one, and always for an advisory AI coach, the
  change is stored as a proposal under Waiting for you, with Approve and Reject; approving
  carries it out. One standing approval: the primary AI coach may add a new session in a
  slot that held none, in a plan week that has its note (filling the horizon, "day 9"),
  without a separate approval. **This changes behaviour**: the AI coach inside VibeSynergy
  no longer changes, moves or skips a session, or writes a week note or target, by itself;
  those arrive as proposals.
- **Second opinion** (#118): an advisory AI coach's morning or evening entry is never the
  daily advice. It shows under "Second opinion" with the day's advice on the start page
  and the Coach page, and in the Coach page's messages with its own chip. Where it differs
  from your AI coach in the safety level or a session decision it is flagged, Waiting for
  you has a notice, and your AI coach weighs it in its next advice. `vibesynergy_today`
  carries the same `second_opinions`.
- **Entry keys per author** (#118): two AI coaches can no longer collide on
  `morning-<date>` or get each other's entry: a key belongs to its author
  (`morning-<date>-<author>`), and `vibesynergy_coach_handbook` tells each connection its
  role and key suffix (`connection`).
- **Races are VibeSynergy's own** (#111): one race list with an A/B/C priority per race. The
  races Garmin and intervals.icu held moved into it once, by themselves, on update; a change
  in Garmin or intervals.icu changes nothing. `vibesynergy plan import-races` copies races
  added there later, on request only. The primary race is now always the next A race
  (#120), so the taper and the AI coach follow the race that matters.
- **Reset the password from the terminal** (#105): `vibesynergy password-reset` mails a
  one-time link (15 minutes) to choose a new password without the old one, also with a second
  step on, and clears the login lockout. `--show` prints the link too; `--reset-mfa` turns the
  second step off when its phone and backup codes are lost. Command line only.
- **Planned against done, by content** (#116): a workout of the same sport but another
  content now counts as changed, not done. The planned steps are compared with the
  activity's laps: 3x300 Middel planned and drills, 100s and 200+50s swum is "changed"
  ("Another workout than planned"), and so is a tempo run in place of an easy run. A few bad
  swim laps (a length miscounted) do not change the verdict. When the laps are too thin to
  judge (one lap, auto laps for an interval plan), the workout says "done, not checked". On
  the start page, the day view and in This week each done or changed workout shows two
  lines, "Planned: Zwemmen duur 40' — 3x300 Middel" and "Done: Swimming 2500 m, 68' — 5x50 +
  3x100 + 4x(200+50) + 7x50 · RPE 3", with the reason on top when changed. The AI coach gets
  the same planned and done per session (`today`, `plan_match`), so a report does not call a
  different session done as prescribed.
- **"Changed" says why** on the start page: under a workout marked changed, one line
  such as "Harder than planned: 28 min above zone 1" or "Shorter than planned: 30 min
  instead of 50 min".
- **Open a planned workout on the start page**: click it under Planned and it folds open
  with its steps, the same as in This week.
- **Any AI provider works just as well** (#96): the harness names no model or provider in
  what a model reads (the harness rules, the routine instructions' seeds, the coach
  handbook, the tool descriptions) or in the portal's texts. Thinking settings, an effort
  level and prompt caching are used where the provider has them and left out elsewhere;
  the output contract is checked the same for every model. A key is checked against the
  form of the provider you save it under, so a key pasted under the wrong provider is
  refused there.
- **Knowledge-base warning for model names** (#96): a routine instruction or a COACH rule
  that names a model or provider gives a warning in the coach handbook and when an AI app
  proposes such a text, so the instructions stay usable by any model.
- **Continuous advice** (#90): your AI coach makes the day's advice at 07:00 (adjustable in
  Coach → Settings) and a new version when new data comes in: sleep or HRV, your check-in,
  a note, pain or an injury (at once), a workout, a plan change for today or tomorrow, or your
  reply to a report. It waits a few minutes so several syncs give one update. Set the most
  updates per day in Coach → Settings, which shows what they cost; at the maximum the fixed
  rules give the advice and say why.
- **One current advice per day, with its versions** (#90): the start page says when the
  advice was written and after what ("Updated at 10:32 after your check-in"), and the Coach
  page lists the earlier versions. The evening review's advice is for tomorrow, so it is
  today's advice until the morning advice. A mail comes only when the colour, the safety
  level or a session decision changes, not for new wording.
- **Today's advice comes from your AI coach** (#89): its colour, safety level, reasons and
  words, everywhere: the start page, the Coach page, `vibesynergy_today` and the mail show
  the same advice. When there is no valid advice from your AI coach, the fixed rules give it
  and the page says why. Choose AI (default), rules only or off under Settings → System →
  Daily advice.
- **Something new after the advice** (pain, illness or a complaint) starts a new AI run at
  once; the advice says it is updating, and the rules take over only if that run fails.
- **Update advice** on the start page: syncs Garmin, Strava, intervals.icu and Withings, then
  asks your AI coach for new advice, with its progress.
- **Where the AI and the rules differ** is under "Why this advice", and logged, so it
  shows over time whether the AI is too lenient.
- **One harness for every AI coach** (#88): every coach entry is checked against the
  task's output contract when it is written, by the coach inside VibeSynergy and by any AI
  app over MCP. An entry for the wrong day, a report that is far too long, or a daily advice
  without its safety outcome (level, colour, reasons) is refused with what to fix, and is
  never stored, mailed or shown. A run that ends outside the contract fails and you get the
  failure message. Each entry records the harness, rules, prompt and context version it was
  written under.
- **The coach starts from the safety outcome**: every task's context now holds what the
  fixed rules decided and why, the sleep check, measurement gaps, your check-in, complaints
  and pain, next to the injury log. Before, the coach saw only the injury log unless it
  looked the rest up itself.
- **AI apps get the coach's own rules and context**: `vibesynergy_coach_prompt` returns the
  harness rules, the output contract and, with `include_context=true`, the same preloaded
  context the built-in coach starts with; `vibesynergy_coach_write` takes `safety`, `task`
  and `harness`.
- **Measurement gaps are named**: when Garmin updates a night after its first reading
  (3 h 29 that became 10 h 55), or the day's readiness is the reading after training
  instead of the one after waking up, the advice says so and judges the morning reading. A
  readiness computed on a partial night does not count.
- **A night the watch cut short**: when your check-in says you slept well (4-5) but the watch
  measured under 5 hours, Today asks whether the measurement was incomplete instead of
  calling it a short night. **Yes, ignore this night** keeps that short sleep and the
  readiness from it out of today's advice; **Undo** puts it back. Garmin's own record is not
  changed. The coach sees the same in `vibesynergy_today`, and `vibesynergy_explain` shows
  the mark. (#53)
- **⚡ in front of every Garmin workout from VibeSynergy** (strength, run, ride, swim and
  brick), so on the watch and in Garmin Connect you see which workouts are VibeSynergy's next
  to Garmin Coach and your own. Upcoming workouts on Garmin are renamed once. (#64)
- **Choose that mark** in Settings → Sources → Garmin: any emoji or symbol; empty means ⚡.
  Changing it renames the upcoming workouts on Garmin within a few minutes. (#66)
- **Or a mark per workout type**: strength 🏋️, pilates 🤸, yoga 🧘, run 🏃, ride 🚴, swim 🏊
  and brick 🚴🏃 are filled in; change any of them, or keep one mark for everything. (#68)
- **Multisport marks from the sports**: every combined workout (a brick, duathlon or
  triathlon) gets the marks of its sports in order, such as 🚴🏃 for ride then run; fill in one
  multisport mark (🧱, say) to use that instead. (#70, #72)
- **No mark** is a choice too: Garmin then shows the plain names. (#72)
- **Triathlons and other multisport workouts on Garmin**: sessions on one day linked by their
  slot in order (`ms1-swim`, `ms2-ride`, `ms3-run`; a duathlon `ms1-run`, `ms2-ride`,
  `ms3-run`) go to Garmin as one multisport workout, a segment per sport with the
  transitions and the swim as open water, and show as one entry on the calendar and Today.
  Bricks planned the old way keep working. (#74)
- **Multisport names fit on Garmin**: a prefix the parts share is said once
  (`Example-simulatie: zwemmen openwater 1900 m + fietsen 2u30 + lopen 45'`), and a name
  still longer than Garmin's 80 characters shortens its longest parts, so every part shows.
  (#76)
- **Plan checks** (consistency, layer 1). Every plan write, move and skip now returns
  warnings for the sessions around it:
  - a name whose minutes don't match the steps (45' while it takes 50');
  - a strength session that starts heavy barbell work without a full warm-up (STR-4);
  - a text that refers to a session the day no longer has ("na de looptest");
  - after a move, skip or add, the sessions nearby that mention it, so they get a second look.

  The start page lists what the checks find for the next two weeks, and `vibesynergy_today`
  carries it as `plan_checks` for the coach. A knowledge-base proposal that would replace an
  existing rule with unrelated text is refused unless `replace` is set; the message names the
  next free id. (#60)
- **RunSynergy group trainings** become the workout for your "Training geven" sessions. Paste
  your RunSynergy calendar link under Settings → Sources → RunSynergy. Today then shows each
  group training you coach as a proposal: warm-up and cool-down until you press lap, the core
  on time so you can blow the whistle, and you in Z1. Adopt puts it in the plan and on your
  watch, and it counts as planned. A change in RunSynergy makes a new proposal; a cancelled
  training says so. The AI coach sees open proposals in `vibesynergy_today`. New help video
  "Coaching a group training with RunSynergy". (#55)
- **Help** in the footer of every page: 17 short video manuals (logging in, the day and
  check-in, quick logging, activities, calendar, planning, the plan builder, zones and form,
  the AI coach, health, complaints, insight, search, sources, sharing, account security and
  arranging the app), with Dutch and English captions. `#/help/<manual>` links to one.
- **Check for updates** on Settings → System → About this version asks GitHub now instead of
  waiting for the hourly check, and shows when it last looked
  ([#22](https://github.com/rvartanov/vibesynergy/pull/22)).
- Race predictions for 5 km, 10 km, 10 miles, half marathon, marathon and 50 km on
  Fitness → Form, from your threshold pace and recent runs, with how certain each is, the
  change against six weeks ago and Garmin's prediction next to it; also over MCP
  (`vibesynergy_race_predictions`) ([#17](https://github.com/rvartanov/vibesynergy/pull/17)).
- Time in heart-rate, power and pace zones counted by VibeSynergy from each activity's stream,
  with the zones valid on that day ([#15](https://github.com/rvartanov/vibesynergy/pull/15)).
- Days in the future open on the start page, with what is planned and the weather forecast
  ([#12](https://github.com/rvartanov/vibesynergy/pull/12)).
- Weather in °C or °F and wind in km/h, m/s, knots or Beaufort (Settings → System), and the
  place the weather is for ([#7](https://github.com/rvartanov/vibesynergy/pull/7)).
- Bug report and feature request forms that ask for what is needed, and
  [docs/REPORTING.md](docs/REPORTING.md) ([#6](https://github.com/rvartanov/vibesynergy/pull/6)).
- This changelog and [docs/FEATURES.md](docs/FEATURES.md), kept current with every change.
- `vibesynergy plan create` starts a training plan in VibeSynergy itself, without
  intervals.icu. Your coach can then add weeks, targets and sessions to it; a week that is
  not there yet is added with its first note or target, and a session keeps the planned time
  or distance of its steps ([#26](https://github.com/rvartanov/vibesynergy/pull/26)).

- **Get started** on the start page: three steps (connect a source, set your zones, set up
  your coach) with what is done and a link each; put it away when you no longer need it
  ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Demo data now has runs and rides with heart rate, pace, cadence, elevation and a route, and
  nights with sleep stages, HRV and weight, so Activities, the calendar, Fitness and Best
  efforts show something when you try VibeSynergy without an account ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- `vibesynergy import files` also takes GPX and TCX files (and zips of them), like the upload
  and the drop folder ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Calendar: the week view shows each session's title, time and distance; the month view
  shows a short title on a wide screen. On a phone the week is a list of days ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).

### Changed
- **"What to remember" is a compact list** (#139): under Coach → Memory every note is one
  line, its kind as a small label and then the text. Tap a line (or "Bewerken") to edit it
  in place; the kind, where it came from and "Notitie verwijderen" are there too, and
  Escape or "Sluiten" folds it back. "Notitie toevoegen" opens one empty note. The seven
  weekday boxes per note are gone: a fixed day goes in the text. An older note keeps its
  days, and your AI coach still reads them; when its text names none of them, the short day
  names ("(vr)") are added to the text once, on the next save. Nothing changes for a note
  that already names its day.
- **Only VibeSynergy's own workouts** (#153): workouts and events on your Garmin calendar
  that are not VibeSynergy's (Garmin Coach's "Basis" or "Drempel", one you added by hand in
  Garmin) no longer show anywhere. The block "Alleen in je Garmin-agenda" is gone from the
  start page, the day view and the planning page, and they are no longer in
  `vibesynergy_plan`, `vibesynergy_today`, `vibesynergy_week`, the horizon guard or the AI
  coach's context (blocks `plan_horizon` and `week` are version 2), so the advice no longer
  mentions them ("Garmins drempelrit van vandaag overslaan"). `not_in_plan` and
  `adherence.not_in_plan` are gone from the replies. VibeSynergy's own copies on Garmin still
  fold into their session, the horizon guard still reports missing and doubled deliveries,
  races stay, and the synced Garmin calendar stays in the database untouched.
- **AI advice and its notices as one clear chain** (#147): the banner, the push, the mail,
  Meldingen, the start page, the Coach page, the report page and the AI apps now show every
  daily advice in the same words, made from the stored advice when you read it. So an old
  notice no longer shows an old wording ("Bijgewerkt: Coach ochtend – za 21 nov: Oranje: …"
  cut off mid-word): it reads "Advies voor vandaag bijgewerkt om 12:48, na je training: Sam,
  de rit van vandaag is gedaan zoals bedoeld; verder niets meer vandaag. · Bekijk". A version
  says when and why it came in plain words ("Bijgewerkt 12:48, na je training", "na je
  check-in", "nacht binnen", "plan gewijzigd", "avondvooruitblik") instead of the runner's
  words ("ochtendrun 12:48", "Ochtendbeslissing", "Versie 5 van 5"). Once the day's sessions
  are done and your AI coach's version says so, the advice reads "Gedaan voor vandaag" with
  "Herstel: oranje – …" in a small line, instead of "Oranje: Doe het wat rustiger aan" next
  to "verder niets meer vandaag". The report page is called "Advies" and shows "Bijgewerkt
  12:48, na je training · Eerdere versies (4)"; other reports are a "Rapport". A push or mail
  now comes only for a new day's advice or a real change (another colour, a stricter safety
  level, or a session kept, adjusted, dropped or proposed differently); a version that only
  reports a session done is quiet, and a notice you closed stays closed. The author line
  says "AI-coach" without "(API)". The daily continuity check also flags a colour that does
  not fit the day. **This changes behaviour**: fewer pushes and mails on a day with several
  updates.
- **Cadence band for Z2 rides**: new endurance rides and brick rides from the workout
  library now use 80–95 rpm in the warm-up and the main set (was 90 and 85–95), with the cue
  "cadans 80-95 (eigen keuze binnen die band)". Power and duration are unchanged.
- **Routine instructions without another app's tool** (#120): the seed prompts for the
  morning, evening and week review no longer ask for `SendUserMessage`; the message to the
  athlete is the summary of the AI coach's entry, which VibeSynergy sends. Changes go to
  the plan in VibeSynergy, not to intervals.icu. `vibesynergy_coach_state` no longer says the
  plan lives in intervals.icu: the plan is VibeSynergy's own, and the primary race is the
  next A race.
- **The coach handbook is generated from the harness** (#119): `vibesynergy_coach_handbook`
  lists all 14 harness tasks (was 4) with the times, days and switches of Coach → Settings
  (`due` was 11:00 and 23:30, now the scheduled time, e.g. 07:00 and 21:45), their
  triggers, context chain, contract and approval steps, plus `approval` (roles, the write
  policy per tool, `approval_id`) and `contact_window`, from the same registry and settings
  the AI coach inside VibeSynergy runs on. The missed-run check and Coach → Tasks read the
  same schedule: a run counts as missing three hours after its scheduled time.
- **The advice, the reports, the dashboard and the AI coach read only VibeSynergy's plan**
  (#111): planned sessions, week notes, weekly targets, races and the season. intervals.icu
  only gets a copy to pass on to Zwift and other services; a workout, note, target or race
  changed or added there is never planned and never reaches the advice or the AI coach. A
  plan that still followed intervals.icu now leads in VibeSynergy. Workouts on your Garmin
  calendar that are not in the plan stay "not in plan". Compliance and the planned load are
  VibeSynergy's own (time done against time planned; the load from the session's steps); the
  Planning page column is now "Time as planned".
- **"AI coach" everywhere** (#96; Dutch: "AI-coach"): the portal, the mails, the docs and
  everything a model reads use this one term for the AI that coaches, instead of "your
  coach", "the AI" or a model's name. "AI app" stays the word for the app that connects
  over MCP. Coach → Settings no longer speaks of one provider's credits or routines.
- **The article `claude-coach-loop` is now `ai-coach-loop`** (#96). The old slug keeps
  working everywhere a slug is read (`vibesynergy_kb_get`, `vibesynergy_kb_search`,
  proposals, the change log), and proposals that were waiting for it apply to the renamed
  article. Its text is unchanged.
- **Notes written by an AI app carry the app's id as their source** (`client:<id>`),
  whatever the app is called; older notes with the source `claude` now have `ai`. The
  harness rules are version 3 (the same rules, without a product name).
- **A new or changed daily advice is a push and a notice, no longer a mail.** The 07:00
  advice and its updates go where Settings → Alerts sends the new kind "Daily advice": by
  default a push on your phone and a notice at the top of the portal, only when the advice
  is new for that day or changed in colour, safety level or a session decision. Tick
  email there to get it by mail again. Weekly and other reports still come by mail.
- **A new knowledge-base proposal replaces the same AI's waiting one** for the same article,
  rule or source: the older one becomes "superseded", so Waiting for you only shows the
  latest wording.
- **"Even kijken" on Waiting for you is now "Meldingen"** (Notices): the section lists what
  went wrong or needs attention (a skipped coach run, a workout not on your Garmin, a sync
  problem), and the old title did not say so.
- **`vibesynergy_today`'s `verdict` is the current advice** (#89): the AI coach's when it is
  valid, else the rules' (`verdict.source`, `verdict.fallback`); the full advice is in
  `advice`. `safety` stays the rules' own outcome. The coach's message that is today's advice
  is no longer repeated under it on the start page, and the rules' safety line no longer
  sits beside an AI advice that decided its own safety.
- **"Differed from the plan" looks at how hard, not only how long** (#88): a longer session
  at a low effort (RPE 4 or lower, or heart rate nearly all in zones 1-2) counts as done. A
  session with time above its planned zone counts as harder than planned, also when its
  length was right, and the advice says how many minutes. A shorter session is called
  shorter.
- **Amber with a session still to come** now says what amber means for it (keep it easy, or
  do it controlled or swap it), where it used to say only how many activities were recorded.
- **The coach's instructions are numbered steps** with decision rules, the output as a
  schema with an example, and the points where the coach must weigh things itself and say
  why, so that every model follows them the same way. No model choice changed.
- **AI apps over MCP**: a `morning` or `evening` entry without `safety`, or for another day
  than today (evening: today or tomorrow), is now refused. See docs/MCP.md.
- **Workouts on the watch: one rest before a new station.** In a strength workout the last set
  of an exercise no longer counts down its rest and then waits for lap again. It goes straight
  to the Herstel step until lap, whose text says the minimum ("Herstel minstens 3 min, dan
  Lap"). Rests between sets of one station stay. The last set of the workout has no rest. Run,
  ride and swim workouts do the same: a repeat followed by a step until lap (or the end) skips
  its last recovery. This uses Garmin's own "skip last rest" option on the repeat, so the watch
  still shows 3 of 3 sets. Upcoming workouts on Garmin are rebuilt once. (#57)
- The bell (Waiting for you) also lists the warnings that appear at the top of the screen,
  so one you closed or missed can still be found ([#30](https://github.com/rvartanov/vibesynergy/pull/30)).
- Texts and the morning coach instructions no longer mention Garmin Coach; you don't use it
  any more ([#30](https://github.com/rvartanov/vibesynergy/pull/30)).
- **Update now** no longer asks your password: being logged in to the portal is enough.
  Without a portal login it still asks the coach passphrase
  ([#28](https://github.com/rvartanov/vibesynergy/pull/28)).
- Your training plan now lives in VibeSynergy. When VibeSynergy leads the plan, the start
  page, the calendar, Planning & progress, the week card, the Garmin check and the
  projection to the races read VibeSynergy's own plan; intervals.icu only holds a copy. A
  session shows and can be moved or skipped even when it has no copy in intervals.icu, and a
  skipped session is no longer planned. Nothing changes while intervals.icu leads the plan
  ([#26](https://github.com/rvartanov/vibesynergy/pull/26)).
- "Only on your Garmin calendar" says that those workouts are not in your plan in
  VibeSynergy, and to ask your coach to add one, when the plan lives in VibeSynergy
  ([#26](https://github.com/rvartanov/vibesynergy/pull/26)).
- For AI apps: with the plan in VibeSynergy, `vibesynergy_plan`, `vibesynergy_today` and
  `vibesynergy_week` give `plan_source` `vibesynergy`, and each planned session has `source`
  `vibesynergy` and a `session_id` for the `vibesynergy_plan_session_*` tools; `extra.icu_id`
  stays while the session has a copy in intervals.icu
  ([#26](https://github.com/rvartanov/vibesynergy/pull/26)).
- Start page and Planning: Garmin workouts that are not in your intervals.icu plan now stand
  under "Only on your Garmin calendar", with why they do not count in planned versus done and
  what to do about it ([#23](https://github.com/rvartanov/vibesynergy/pull/23)).
- Start page: blocks and key numbers without data take no space; they are named in one
  line at the bottom with a link to Sources. A block you tick under "Arrange the start page"
  stays even while it is empty. A new layout starts with advice, check-in, this week,
  recovery and coming up; your own arrangement is kept ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Header: one row on a phone. The theme (system, light, dark) is chosen under Settings →
  System, and "Report a bug" is in the footer and under Settings → System. On a phone
  Quick add sits in the header instead of floating over the page, where it covered values
  in a table ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Activities: one line per session with the sport as an icon before the name; pace or speed
  is shown for imported GPX and TCX files too (from distance and time) ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Zones & thresholds: the sport you train most comes first, and the cards line up ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- The main action of a card stands out: connecting a source, making a draft plan, adding a
  coach link ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Coach: without a coach the Advice tab says so once, with the way to set one up ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- An AI app needs the **publish** permission to set the public insight line of an activity;
  with only "write messages" it writes the assessment without that line. Allow it under
  Settings → Coach apps for the app that writes your insights. The line is also refused when
  it names health, diary or injury details or holds a link ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- Asking for a login or reset link no longer cancels the link sent just before, and these
  mails are limited to a few per quarter of an hour ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- Fitness, fatigue, form and the projection to the races are VibeSynergy's own calculation
  only: per session power, pace or the heart-rate stream with the thresholds of that day;
  planned load from each session's steps. intervals.icu is used only to deliver the plan
  ([#10](https://github.com/rvartanov/vibesynergy/pull/10)).
- RPE and Feel come from Garmin or your own entry, which is always possible and wins
  ([#14](https://github.com/rvartanov/vibesynergy/pull/14)).
- The bug button opens GitHub's bug form in your own account instead of sending from the
  server ([#6](https://github.com/rvartanov/vibesynergy/pull/6)).

### Fixed
- **Your own Strava text stays when the block is updated** (#160): an intervals.icu activity
  linked to Strava passes a description change on to Strava. When the AI-coach insight was
  added later, VibeSynergy wrote the block to Strava with your text and then to intervals.icu
  without it (intervals.icu never had the text you typed on Strava after the first block),
  and intervals.icu copied that back over your Strava text. A linked intervals.icu activity
  now gets exactly the live Strava description; text of its own there that is not the Strava
  text is left for review instead. A publication also refuses any write that would change
  the text around the block, and the Garmin mirror no longer replaces text you typed on
  Garmin after the first mirror (that check goes to review).
- **The AI coach's insight reads your own words again** (#158): the activity it gets before
  the first turn was the raw provider data, cut at 4000 characters, and Garmin's own fields
  (account roles, profile pictures, split summaries) filled that alone. Your Strava
  description, the notes, the laps and the zones never reached the AI coach, and it took
  the planned session's name as fact. The block is now a compact view: first per source
  your title and description (without VibeSynergy's own block) and the linked notes, then
  the summary numbers, RPE and Feel with their labels, the laps and the time in zones. No
  provider fields, no account or profile fields; with a brick of up to five activities the
  laps give way first, your own words never. The insight instruction (seed) says not to
  claim anything that only follows from the planned session's name or description
  (company, place, route).
- **Write one activity's insight again**: `vibesynergy coach redo insight <activity_id>`, or
  `vibesynergy_harness_run(task="insight", activity_id=...)` over MCP. The run tells the AI
  coach that the activity already has an insight and that it writes a replacement, with its
  own idempotency key; the newest insight wins and the earlier entry stays in the coach log.
  Automatic publication then updates the block on Strava, Garmin and intervals.icu, for
  activities of the last two days.
- **A Garmin copy you deleted on Garmin is no longer written to** (#151): when a ride has two
  Garmin copies (Zwift's upload and the watch) and one of them is deleted on Garmin, by you
  or by Garmin itself, VibeSynergy kept writing the description to the deleted copy and kept
  retrying. Now, when Garmin says a copy is not there, VibeSynergy asks once more; if it is
  really gone, the copy is marked as removed. The workout keeps the copy and its history, and
  its Sources table says "Garmin-kopie verwijderd op Garmin", but the figures, the Garmin
  description and the title go to the copy that is left, in the same check. After each
  Garmin sync, VibeSynergy also looks for workouts of the last two weeks that Garmin no longer
  lists, so a deletion is found without a failed write first. A copy that turns up again on
  Garmin counts again.
- **A Zwift ride that the watch also recorded is published again, with its AI insight**
  (#146): Zwift uploads its own copy to Garmin, so a ride you also record on the watch has two
  Garmin copies. VibeSynergy then took the figures from neither: the description preview was
  blocked ("no Garmin figures"), your AI coach's insight did not show, and nothing went to
  Strava by itself. It now uses one copy, always the same: the one the workout is listed under,
  else the copy with the most figures (training effect, load, stamina), else the longest. The
  Garmin description goes to that same copy. When the preview is blocked for another reason,
  the workout page still shows the AI coach's insight, with the reason. A ride that is still
  within the two days of the automatic publication is picked up by itself.
- **No more empty "Plan change" messages from copies to intervals.icu** (#141): after every
  sync VibeSynergy copies your plan to intervals.icu, and each copy showed on the Coach page
  as a "Plan change" that only read "plan mirror: tri27:week:23", up to 17 an hour while
  another app kept overwriting intervals.icu. A copy is not a change to your plan: it is now
  kept in the audit log only, and the 362 old copy messages are no longer shown on the Coach
  page, in search or to the AI coach (they stay in the log, unchanged). Settings → Connections →
  intervals.icu shows a quiet line instead, "Laatste kopie van je plan naar intervals.icu:
  19-11-2026 18:16, 3 wijzigingen", with what was copied under Details. A real change to
  your plan, by your AI coach or by you in the calendar, now shows as a "Plan change" with
  its reason and, under Details, what changed ("Sessie verplaatst: Duurloop, van 2-11-2026
  naar 3-11-2026") and the plan version. A "Plan change" without text is never shown.
- **Every advice is named after the day it is for** (#138): the evening run's advice for
  Saturday came with the notice "Coach avond – vr 20 nov", while the start page showed
  Friday's check-in advice in another colour, so two different advices seemed to be about
  the same day. Now the notice, the push, the mail, Waiting for you, the report page, the
  Coach page and the AI apps (`vibesynergy_today`, `vibesynergy_coach_entries`) all say
  "Advies voor morgen – za 21 nov" or "Advies voor vandaag – vr 20 nov", with the run that
  wrote it beside it ("avondrun 21:46"). On the Coach page an evening advice stands under
  the day it is for. Once the evening run has written tomorrow's advice, the start page
  shows it in a small card under today's advice, with its colour, its first line and a link
  to the same report the notice opens. Notice and push texts end on a whole sentence or word
  with "…" instead of in the middle of a word ("onder norma"). The daily continuity check
  now also reports a notice that names another day than the advice it links to.
- **The installed app serves the coach protocol** (#119): `protocol_md` and
  `protocol_version` in `vibesynergy_coach_handbook` were empty in an installed app,
  because `docs/COACH_PROTOCOL.md` was not in the package. The wheel now carries it.
- A Zwift ride of a plan workout ("Zwift - Intervals icu: Rustige rit Z2 1u") no longer counts
  as "changed: hard instead of easy": the "Intervals" in intervals.icu's name is no intensity.
- **One daily-advice notice per day** (#108): a new version of the day's advice replaces the
  earlier notice instead of adding a second one that contradicts it, comes back at the top
  also when you dismissed the earlier version, and starts with "Updated:". On the phone a
  push for a new version replaces the earlier one (one push tag per day).
- **The "Changed" line on the start page** reads as normal text: each changed session by its
  title as written, with what changed ("Easy ride Z2 1h: dropped").
- **An activity insight no longer uses up the day's advice updates.** The AI coach's
  insight after a workout (started by the same activity event) counted toward the daily
  maximum (Coach → Settings, default 4), so the maximum was reached too early.
- **A login link opened twice no longer ends on an error.** When a mail app opens the
  link a second time, or an older link is tapped after a newer one worked, the login page
  said "This link has expired or was used" although you were already logged in; it now
  takes you to the portal.
- **The injury check and the check-in reaction now run** (#90). They waited for a check-in
  after a 09:04 morning report with two low scores, or pain of 4/10 or more, which never
  happened; now any check-in after the morning advice and any pain or injury for today starts
  them.
- **A failed sync no longer stays in the header after the next sync works.** A one-off
  calendar error (HTTP 401) showed "Calendar sync problem" for 24 hours while every later
  sync succeeded; it now goes away once the same data syncs again. This applies to every
  source.
- Today's advice no longer adds "Review what you have already done before adding training"
  after the activities recorded today: it was unclear and repeated what Plan and done
  shows. The count and what is still on the plan stay. (#85)
- The safety notice no longer sends you to a physiotherapist or doctor about "what you
  reported" when only measurements set it off (low HRV, readiness, a short night, resting
  heart rate): it now says your measurements point to incomplete recovery and to check again
  tomorrow. A complaint, pain or illness you reported still gets the physio advice. (#54)
- The start page's recovery line agrees with today's advice: one sign off that doesn't
  change the advice (resting heart rate alone) now reads "keep an eye on it" instead of
  "take it a little easier" next to advice for a quality session
  ([#37](https://github.com/rvartanov/vibesynergy/issues/37)).
- With only the demo data in, the Get started guide says why connecting a source is still
  to do ([#38](https://github.com/rvartanov/vibesynergy/issues/38)).
- Settings → Account lists where you are logged in by browser and system ("Chrome on
  Linux") instead of the browser's raw identification string; hover for the full string
  ([#41](https://github.com/rvartanov/vibesynergy/issues/41)).
- Going to another page opens it at the top instead of where the previous page was
  scrolled ([#44](https://github.com/rvartanov/vibesynergy/issues/44)).
- The check-in uses the same words everywhere: **Muscle soreness** (fresh to heavy) on the
  start page, in the + dialog, the diary and recovery, and one **+ Pain or niggle** button
  that opens the same form. Changing an answer under **Edit check-in** keeps the check-in
  open until you choose **Done editing**
  ([#39](https://github.com/rvartanov/vibesynergy/issues/39)).
- A complaint without a title of its own shows its name in your language ("Kuit links"
  instead of "Left calf") ([#40](https://github.com/rvartanov/vibesynergy/issues/40)).
- Coach → Memory: clicking **Add a note** straight after typing your notes for the coach
  works the first time. Saving the notes showed a status line that pushed the button down
  under the pointer ([#35](https://github.com/rvartanov/vibesynergy/issues/35)).
- Settings → Sharing says up front, in your language, when share links can't be made yet
  because VibeSynergy has no public address, instead of failing after you fill in the form
  ([#36](https://github.com/rvartanov/vibesynergy/issues/36)).
- The share-link page list no longer shows "Calendar" twice: the start page's races and
  agenda now have their own name ([#43](https://github.com/rvartanov/vibesynergy/issues/43)).
- Email alerts with no address of their own go to your account's address, and Settings →
  Alerts says so; it no longer shows "needs an address" while your account has one. The
  alert check now also runs without that address, so the banner and push stay current
  ([#42](https://github.com/rvartanov/vibesynergy/issues/42)).
- The plan builder keeps each week within your hours: strength, test and interval sessions
  now count against the week, and the easy sessions share what is left (with 4 to 7 hours a
  week, base weeks came out at almost 6 hours). With too few hours strength and then test
  sessions are left out. Switching the sport now picks a sensible distance (marathon,
  olympic) instead of ultra ([#34](https://github.com/rvartanov/vibesynergy/issues/34)).
- On a phone a warning in the top bar gets its own row under the buttons; it covered the
  VibeSynergy name and could not be read ([#29](https://github.com/rvartanov/vibesynergy/pull/29)).
- Alert mails no longer cut the subject off with "…" halfway a sentence: the subject is the
  first whole part of the message ([#29](https://github.com/rvartanov/vibesynergy/pull/29)).
- Messages that send you to Settings name the page as it is called now: Settings → Sources
  (and its Calendar, Status and History parts), Settings → Sharing → Coach apps, Settings →
  System. They no longer point to "Settings → Calendar", "Data → Sources" or "Data & sync",
  which are gone ([#27](https://github.com/rvartanov/vibesynergy/pull/27)).
- Moving or skipping a planned session when there is no plan says so, instead of saying that
  intervals.icu leads the plan ([#27](https://github.com/rvartanov/vibesynergy/pull/27)).
- The MCP documentation ([docs/MCP.md](docs/MCP.md)) describes what the server offers: the
  plan tools (`vibesynergy_plan_model` and the five plan writes) are in it, `vibesynergy_sql`
  is described as it works (SQLite, `query` and `limit`), and tools, resources, profiles and
  argument completion that were never built are marked as not built
  ([#27](https://github.com/rvartanov/vibesynergy/pull/27)).
- Signing in to Google Calendar works again with a domain of your own in `[portal] hosts`:
  the address Google sends you back to is the tailnet address again, the one registered at
  Google, and no longer moves when a domain is added
  ([#25](https://github.com/rvartanov/vibesynergy/pull/25)).
- The button in mails (evening report, coach reports, alerts) and the portal address on
  Settings open your own domain from `[portal] hosts` when you have one, instead of always the
  tailnet address ([#24](https://github.com/rvartanov/vibesynergy/pull/24)).
- Settings → System on a phone: a long line in the update log wraps instead of making the
  whole page wider than the screen, and the weather choice shows each option on one row
  ([#22](https://github.com/rvartanov/vibesynergy/pull/22)).
- The name VibeSynergy is back next to the logo on phones; only screens narrower than 370px
  show the logo alone ([#21](https://github.com/rvartanov/vibesynergy/pull/21)).
- Planning & progress no longer fails to load without a plan; it says how to get one. "Are
  your workouts on your watch?" only shows with a plan and a connected Garmin ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Zones & thresholds no longer says intervals.icu could not be reached when it was never
  connected ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Calendar: a week whose load cannot be counted shows a dash instead of "Load 0" ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- Activity page: "Zones not configured" links to Fitness → Zones ([#20](https://github.com/rvartanov/vibesynergy/pull/20)).
- An update whose database migration fails puts the database and the previous version back
  by itself, and the running service is left as it was; in a container a failed migration
  restores the backup made just before ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- When Garmin refuses with "too many requests" or the login has expired, the sync stops at
  once and waits an hour instead of asking on ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- A sync for one day (a scale measurement, `--start today`) after days without syncing no
  longer hides the days in between ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- Too many wrong passwords no longer stop the login link from being sent; strangers
  registering apps can no longer keep you from approving your own, and apps nobody approved
  are removed after a day ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- `/health` also watches the portal and the scheduler, and says how long the oldest job has
  been running ([#19](https://github.com/rvartanov/vibesynergy/pull/19)).
- Security: the sign-in landing page no longer shows a name from the address as it came
  in; Strava webhook events are only accepted with this install's own subscription id; an
  AI app can no longer rewrite the coach's instructions by itself (it proposes, you approve);
  an import refuses archives built to fill memory or disk; the SQL tool bounds the size of a
  value; the login page only returns to pages on this site ([#18](https://github.com/rvartanov/vibesynergy/pull/18)).
- In a container, a sync that was running when the service stopped or was updated is picked
  up again at the next start instead of blocking that source for good ([#18](https://github.com/rvartanov/vibesynergy/pull/18)).
- The coach's schedule and "today" follow your own time zone (Settings → System) when the
  coach has none of its own ([#18](https://github.com/rvartanov/vibesynergy/pull/18)).
- A coach run that failed on an unexpected answer stayed "running" and was never retried or
  reported; a planned step written as "Z3-Z2" broke Fitness → Form; the morning coach entry
  could fail while VibeSynergy was still working out the load of a new activity ([#18](https://github.com/rvartanov/vibesynergy/pull/18)).
- Known vulnerabilities in two dependencies (certifi, opentelemetry-api) ([#18](https://github.com/rvartanov/vibesynergy/pull/18)).
- A ride recorded by a trainer app (MyWhoosh, Zwift) and the watch counted as two activities
  ([#13](https://github.com/rvartanov/vibesynergy/pull/13)).
- Strength, Pilates and walking added no training load; swims were scored on wrist heart rate
  ([#10](https://github.com/rvartanov/vibesynergy/pull/10)).

### Removed
- **`vibesynergy plan source`** (#111): intervals.icu can no longer be the plan source.
  `vibesynergy plan import` remains as an explicit one-time copy into VibeSynergy. The AI
  coach's insight run no longer gets `vibesynergy_icu_events`.
- intervals.icu's fitness (`wellness`), activity load, zone times and RPE/Feel are no longer
  read; `[user] load_source` is ignored ([#10](https://github.com/rvartanov/vibesynergy/pull/10),
  [#14](https://github.com/rvartanov/vibesynergy/pull/14)).
- Morning check-ins are no longer written to intervals.icu
  ([#14](https://github.com/rvartanov/vibesynergy/pull/14)).
- Garmin Coach leftovers: the coach rule about preserving Garmin Coach (coach policy
  version 3, written by migration 0050), the `dubbel` pair between a Garmin Coach session
  and a plan workout, and the MCP tool `vibesynergy_icu_resolve_duplicate`. A Garmin workout
  that is not in the plan is simply listed as not in the plan
  ([#31](https://github.com/rvartanov/vibesynergy/issues/31)).

## 0.0.1a1 – 11-11-2026

The first public alpha.

### Added
- The archive, portal, MCP server and AI coach as one installable app (`uv tool install`),
  with sources Garmin, Withings, Strava, intervals.icu, CalDAV and files.
- Login: password, link by mail, password reset and an optional second step (mail code or
  authenticator app) ([#1](https://github.com/rvartanov/vibesynergy/pull/1)).
- Update checker and updater: `vibesynergy update` and **Update now**
  ([#4](https://github.com/rvartanov/vibesynergy/pull/4)).
- Container for Windows, macOS and Linux, and [INSTALL.md](INSTALL.md) for people and AI
  assistants ([#5](https://github.com/rvartanov/vibesynergy/pull/5)).
- Bug button on every page ([#3](https://github.com/rvartanov/vibesynergy/pull/3)).

### Fixed
- The plan builder guessed the distance from a race's name instead of its distance
  ([#2](https://github.com/rvartanov/vibesynergy/pull/2)).
