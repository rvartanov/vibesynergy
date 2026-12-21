# Methode: Pfitzinger (Advanced Marathoning)

**Kernprincipes, zoals VS ze toepast**
- **Vier blokken (mesocycli)** naar de marathon: 1 duur (volume opbouwen), 2 drempel en
  duur, 3 racevoorbereiding (VO2max en oefenwedstrijden), 4 taper van 3 weken.
- **Vaste soorten trainingen**: algemeen aeroob (GA), herstel, **middellange duurloop**
  (MLR, midweek), **lange duurloop** (LR), **drempelloop** (LT, op 15 km- tot halve
  marathontempo), **marathontempo** in de lange loop, en in blok 3 **VO2max-intervallen**
  op 5 km-tempo.
- **Twee lange lopen per week** (MLR en LR) dragen het duurvermogen; harde dagen worden
  gevolgd door herstel.
- Plannen van 12 en 18 weken in volumeklassen; VS schaalt op de uren van de atleet.

**Doel:** een snelle marathon (of halve marathon) door veel aeroob volume te combineren met
drempelwerk en racetempo.

**Voordelen**
- Specifiek voor de marathon; veel ervaring bij serieuze recreanten.
- Duidelijke trainingssoorten met een helder doel.
- Oefenwedstrijden in het plan.

**Nadelen**
- Veel volume; vraagt minstens 5–6 loopdagen per week.
- Minder geschikt voor beginners of voor weinig uren.
- Alleen lopen; bij triatlon past het slecht naast fietsen en zwemmen.

**Voor wie:** gevorderd, 5–12 u lopen per week (≥ 5 loopdagen); halve en hele marathon.

**Bronnen:** Pfitzinger & Douglas, *Advanced Marathoning* (3e druk 2019; 4e druk 2025,
Human Kinetics); Pfitzinger & Latter, *Faster Road Racing* (2015) voor 5 km tot halve
marathon; RoadTrailRun, boekbespreking van de 4e druk (2025).

## Definitie voor de keten

```toml
[method]
id = "pfitzinger"
name = { nl = "Pfitzinger (Advanced Marathoning)", en = "Pfitzinger (Advanced Marathoning)" }
kind = ["season", "sport"]
sports = ["run"]
distances = { run = ["half", "marathon"] }
level = ["intermediate", "advanced"]
hours = [5, 12]
evidence = "D"
sport_methods = { run = "self" }
interpretation = ["season.phases.share", "season.rhythm", "races.B", "races.C", "pattern", "intensity", "templates.*.params"]

[season]
# Pfitzinger: 4 mesocycli; plannen van 12 en 18 weken; taper 3 weken.
phases = [
  { id = "endurance",  maps_to = "base",  weeks = [3, 6], share = 0.4 },
  { id = "lt_endurance", maps_to = "build", weeks = [3, 5], share = 0.35 },
  { id = "race_prep",  maps_to = "peak",  weeks = [2, 4], share = 0.25 },
  { id = "taper",      maps_to = "taper", weeks = [3, 3] },
  { id = "race",       maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 12
max_weeks = 18                           # langer: eerst een basis van een andere methode

[season.rhythm]
options = ["3:1", "none"]                # plannen hebben terugstapweken (interpretatie: elke 3–4 weken)
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.8
recovery_in = ["endurance", "lt_endurance", "race_prep"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 3, max = 3, default = 3 }
taper_shares = [0.8, 0.65, 0.45]         # interpretatie binnen Bosquet (−41–60 %)
race_share = 0.35
recovery_weeks = 2
[races.B]
taper_weeks = 0                          # oefenwedstrijden (8–15 km, halve) in blok 3: korte rustdagen ervoor
week_hours_share = 0.9
easy_days_before = 2
easy_days_after = 2
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 1

[intensity]
model = "3zone"
count = "time"
endurance = { z1 = 0.88, z2 = 0.10, z3 = 0.02 }
lt_endurance = { z1 = 0.85, z2 = 0.13, z3 = 0.02 }
race_prep = { z1 = 0.83, z2 = 0.10, z3 = 0.07 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { endurance = 1, lt_endurance = 2, race_prep = 2, recovery = 1, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
long_runs_count = false                  # MLR en LR zijn "moderate", geen harde dag

[zones.run]
basis = ["pace", "hr"]
model = "race_pace"
threshold = "lthr"
paces = { LT = ["15k", "half"], VO2 = ["5k"], MP = ["marathon"], LR = { of = "marathon", slower_pct = [10, 20] }, GA = { of = "marathon", slower_pct = [15, 25] } }   # LR/GA: interpretatie uit samenvattingen
fallback = { LT = { lthr_pct = [95, 100] }, VO2 = { lthr_pct = [103, 106] }, MP = { lthr_pct = [88, 94] } }

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "run_test"
every_weeks = [4, 6]
when = "recovery"

[roles.run]
easy = "run_easy"
recovery = "run_recovery"
long = "pfitz_lr"
steady = "pfitz_mlr"                     # middellange duurloop (MLR)
key1 = "pfitz_lt"
key2 = "pfitz_lt"
[roles.run.endurance]
key1 = "run_strides"
[roles.run.race_prep]
key1 = "pfitz_vo2"
long = "run_mp"                          # marathontempo in de lange loop
[roles.run.taper]
key1 = "pfitz_vo2"

[pattern.run]
endurance = [[1, "key1", 0.12], [2, "steady", 0.2], [3, "recovery", 0.1], [4, "easy", 0.15], [6, "long", 0.3]]
lt_endurance = [[1, "key1"], [2, "steady", 0.22], [3, "recovery", 0.1], [4, "easy", 0.15], [6, "long", 0.33]]
race_prep = [[1, "key1"], [2, "steady", 0.2], [3, "recovery", 0.1], [4, "key2"], [6, "long", 0.33]]
recovery = [[1, "easy", 0.25], [2, "steady", 0.25], [4, "easy", 0.2], [6, "long", 0.3]]
taper = [[1, "key1"], [2, "easy", 0.3], [4, "easy", 0.3], [6, "steady", 0.4]]
race = [[1, "easy"], [3, "easy"]]

[addons.strides]
mode = "recommends"
[addons.strength]
mode = "recommends"
reason = { nl = "Pfitzinger raadt aanvullende kracht en romp aan.", en = "Pfitzinger recommends supplementary strength and trunk work." }
phases = { endurance = ["strength_mt_a", "strength_mt_b"], lt_endurance = ["strength_sm"], race_prep = ["strength_sm"] }
per_week = { endurance = 2, lt_endurance = 1, race_prep = 1 }
stop_days_before_A = 10
[addons.core]
mode = "recommends"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "allows"
reason = { nl = "De oefenwedstrijden in blok 3 zijn de test.", en = "The tune-up races in block 3 are the test." }
[addons.doubles]
mode = "allows"
reason = { nl = "In de hoogste volumeklassen zijn er dubbele dagen (herstelloopjes).", en = "In the highest volume classes there are double days (recovery runs)." }
[addons.race_pace_blocks]
mode = "includes"
phases = ["race_prep"]

[needs]
gear = { required = [], optional = ["hr_strap"] }
thresholds = { required = ["threshold_pace"], optional = ["lthr", "vdot"] }
data = ["race_result"]

[defaults]
rhythm = "3:1"
taper_weeks = 3
doubles = false
strength = true
tests = false
mobility = false
core = true

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "drop"
ease_to = "easier"

[templates.pfitz_lr]
sport = "run"
structure = "long"
name = { nl = "Lange duurloop {minutes}'", en = "Long run {minutes}'" }
purpose = { nl = "Duurvermogen: 10–20 % langzamer dan marathontempo.", en = "Endurance: 10–20 % slower than marathon pace." }
cue = { nl = "Rustig beginnen, de tweede helft iets steviger; drinken en eten als in de race.", en = "Start easy, second half a bit firmer; fuel as on race day." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { minutes = 120 }
easier = "run_long"
[templates.pfitz_lr.steps]
warmup = { minutes = 10, hr_zone = [1] }
work = { race_pace = ["marathon"], slower_pct = [10, 20], hr_zone = [2] }

[templates.pfitz_mlr]
sport = "run"
structure = "one_step"
name = { nl = "Middellange duurloop {minutes}'", en = "Medium-long run {minutes}'" }
purpose = { nl = "Midweekse lange loop: extra duurvermogen.", en = "Midweek long run: extra endurance." }
cue = { nl = "Gelijkmatig aeroob, iets langzamer dan de lange loop.", en = "Steady aerobic." }
phases = ["base", "build", "peak", "taper"]
load = "moderate"
params = { minutes = 80 }
easier = "run_easy"
[templates.pfitz_mlr.steps]
work = { hr_zone = [2] }

[templates.pfitz_lt]
sport = "run"
structure = "endurance"
name = { nl = "Drempelloop {minutes}'", en = "Lactate threshold run {minutes}'" }
purpose = { nl = "Drempel: 20–40' op 15 km- tot halve-marathontempo.", en = "Threshold: 20–40' at 15K to half-marathon pace." }
cue = { nl = "Op 15 km- tot halvemarathontempo, gelijkmatig. Alleen bij goed herstel.", en = "15K to half-marathon pace, even." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 55 }                # met 15' in- en 10' uitlopen = ~30' LT (interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.pfitz_lt.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { race_pace = ["half"], lthr_pct = [95, 100] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.pfitz_vo2]
sport = "run"
structure = "intervals"
name = { nl = "VO2max {reps}x{work_min}'", en = "VO2max {reps}x{work_min}'" }
purpose = { nl = "VO2max op 5 km-tempo, herhalingen van 600–1600 m.", en = "VO2max at 5K pace, 600–1600 m reps." }
cue = { nl = "5 km-tempo, gelijkmatig; dribbelpauze 50–90 % van de werktijd.", en = "5K pace, even; jog recovery 50–90 % of the work time." }
phases = ["peak", "taper"]
load = "hard"
params = { reps = 5, work_min = 3.5, rest_min = 2.5, low = 103, high = 106 }   # 600–1600 m omgezet naar tijd (interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.pfitz_vo2.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { race_pace = ["5k"], target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }
```

## Wat hier interpretatie is
- De verdeling van de weken over de blokken bij een ander aantal weken dan 12 of 18, de
  terugstapweken, de weekpatronen, de verdelingen en de omzetting van kilometers naar tijd.
- De tempo's van de lange loop en GA komen uit samenvattingen van het boek, niet uit het
  boek zelf; te controleren in de 4e druk (die de drempelsessies herschreef naar tijd).
