# intervals.icu: building workouts for Garmin and training apps

## Purpose
Every planned session in intervals.icu is a WORKOUT event with structured steps, so that intervals.icu calculates load and zones from it and pushes it automatically to Garmin (watch or bike computer) and to linked training apps (for example Zwift or MyWhoosh; intervals pushes about 7 days ahead). Strength and Pilates are the exception: VibeSynergy brings those to Garmin itself, with real exercise steps (see Strength and Pilates).

## Indoor cycling in a training app
Which app the athlete uses indoors is in their preferences (coach memory), not in this text. An app converts %FTP with its own FTP setting: it must equal intervals.icu (read the FTP live with vibesynergy_thresholds; after every FTP test, change it in the app too). Cycling workouts stay in %FTP, without ramps where possible. A ride in an app that was also recorded with a watch or bike computer gives a duplicate activity: report it and have it cleaned up.

## Event categories
- WORKOUT: planned training (sport: Ride, VirtualRide, MountainBikeRide, Run, TrailRun, Swim, OpenWaterSwim, WeightTraining, Workout/Pilates).
- NOTE: information or instruction without load (for example a weekly goal, a phase explanation). `for_week=true` → week note.
- RACE_A/B/C: races, with the priority from the race registration.
- TARGET: weekly goal per sport (`time_target` in s, `load_target`, `distance_target` in m); `for_week=true`, Monday.
- HOLIDAY / SICK / INJURED: absence.

## Syntax (in description)
- Step: `- <duration|distance> <target> [cadence]`. Duration first, target after.
- Time: `h`, `m` (= minutes), `s`. Distance: `mtr`, `km`. Never `m` for metres.
- Repeat: a line `4x` directly above the block (an empty line before and after).
- Sections: a heading line without `-` (Warmup / Main set / Cooldown).
- Text before the duration = a cue on the device.
- Cycling: `%` of FTP (for example `- 12m 88-92% 90rpm`), ramps `ramp 50-70%`. Not every app reads absolute watts or ramps well → for indoor, prefer blocks in %FTP.
- Running: always an HR or pace target, otherwise no load: `- 40m Z2 HR` or `80-88% LTHR`.
- Swimming: label + pace zone, for example `- Licht 300mtr Z1 Pace`. Rest: `- 20s intensity=rest` (text after the duration is dropped; without `intensity=rest` the rest shows as an ordinary step on Garmin and the watch waits for a lap).
- Strength/Pilates: see below.
- MTB without a power meter: an HR target (`Z2 HR`, `% LTHR`).

## Strength and Pilates (#175)
intervals.icu cannot send Garmin exercises along. So every strength and Pilates session (WeightTraining) gets a `[garmin]` block in the description. VibeSynergy builds the Garmin workout from it, puts it on the day in Garmin and removes the empty copy from intervals.icu. A change or move in intervals.icu is followed by VibeSynergy by itself.

Structure of the description:
1. First paragraph: the explanation for the athlete (Garmin shows it as the description).
2. An empty line, then the line `[garmin]`, then one step per line, and an empty line as the end of the block.
3. Then the intervals step for the duration/load: `- 40m free` (Pilates `- 60m free`).

Lines in the block (key=value, text between double quotes):
- `warmup time=5m "…"` / `cooldown time=5m "…"`
- Exercise: `CATEGORY/NAME sets=2 reps=15 rest=75s "Exercise name"` with Garmin's own keys (`vibesynergy_exercises` and Garmin's exercise library). A name without a category is allowed if it occurs in only one category. Optional `weight=16kg` / `27.5kg` / `35lb` / `bw` per exercise: Garmin fills in the weight per set (#190). A loaded exercise gets `weight=` and `src=` (where the weight comes from: `recent`, `older`, `related`, `baseline`, `test` or `basic`), from `vibesynergy_strength_loads` according to `strength-load-method` (SLOAD-1); `src=` does not go to the watch.
- Holds for time: `time=30s` instead of `reps=`; per side: `side=both` (left and right as separate steps per set).
- Pilates/yoga (the only line in the block): `pilates time=60m "Pilates class"` → a Garmin Pilates session, not 'Other'.
- The name between quotes is what the athlete reads on the watch and in the portal: in full, without abbreviations (not "RDL" or "DB", but "Romanian deadlift" or "with dumbbells"), and the session's name too ("Strength build: squat 45 min", not "Strength MT-A 45'"); see `coach-writing-style`.
- Example of a basic block (tendons and technique): `SQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s weight=12.5kg src=recent "Goblet squat"`, `HIP_STABILITY/DEAD_BUG sets=2 reps=10 rest=45s "Dead bug, per side"`, `PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Side plank"`.
- No `4x` or lines that start with `-` in the block. An unknown exercise or an error in the block is refused on writing: fix the line.

## Thresholds and zones in intervals.icu
One zone model: Friel, on LTHR. Set in intervals.icu (sport settings) and leading for workouts; Garmin's own zones may differ.
- Cycling: FTP and LTHR cycling: read live with vibesynergy_thresholds. HR zones by Friel on that LTHR; power zones: the intervals default (Coggan) on that FTP.
- Running: LTHR and HRmax: read live with vibesynergy_thresholds. HR zones by Friel on that LTHR.
- Swimming: threshold pace (CSS) and LTHR swimming: read live with vibesynergy_thresholds.

## Way of working
1. A rough plan as week notes (phase, focus, hours per sport) plus weekly goals (TARGET) per sport.
2. Detailed workouts only for the next 9 days; one more day added every day.
3. A change by the AI coach to the agreed plan is first a proposal to the athlete (ICU-4); revisions and changes the athlete asks for themselves apply directly.
