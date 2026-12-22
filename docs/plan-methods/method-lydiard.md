# Methode: Lydiard (eerst de basis)

**Kernprincipes, zoals VS ze toepast**
- **Een piramide van fasen**: eerst een lange **aerobe basis** (zo lang als het kan, vaak
  12 weken of meer), dan **heuvels** (~4 weken: kracht in de afzet), dan **anaeroob**
  (hooguit ~4 weken), dan **coördinatie en scherpte** (~4–6 weken, met tijdritten en
  wedstrijden), dan **opfrissen** (taper).
- In de basis veel rustige tot stevige duurlopen ("aerobe steady state") en elke week een
  **lange duurloop**; geen intervallen.
- **Anaeroob werk is kort en beperkt**: te lang anaeroob trainen breekt de aerobe basis af.
- Gevoel en hartslag sturen; geen tabellen met tempo's.

**Doel:** een zo groot mogelijke aerobe motor, daarna in korte, opeenvolgende stappen
kracht, snelheid en scherpte bovenop die basis.

**Voordelen**
- Het fundament van de meeste moderne loopmethodes; een duidelijke volgorde.
- Weinig zwaar werk tot laat in het seizoen: weinig overtrainingsrisico.
- Goed voor alle afstanden van 800 m tot marathon en voor trail.

**Nadelen**
- Lang seizoen nodig (vaak 24+ weken) om alle fasen te doen.
- Veel volume in de basis; voor weinig uren moet het sterk worden afgeschaald.
- Faselengtes verschillen per bron; weinig modern onderzoek.

**Voor wie:** beginner tot gevorderd, 4–12 u lopen per week; 5 km tot marathon, ook trail.

**Bronnen:** Lydiard & Gilmour, *Running to the Top* (1997); Livingstone, *Healthy
Intelligent Training* (2009); Lydiard Foundation, "Lydiard Training Principles"
(lydiardfoundation.org/about).

## Definitie voor de keten

```toml
[method]
id = "lydiard"
name = { nl = "Lydiard (eerst de basis)", en = "Lydiard (base first)" }
kind = ["season", "sport"]
sports = ["run", "triathlon"]            # bij triatlon alleen als loopmethode
distances = { run = ["5k", "10k", "half", "marathon", "ultra", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [4, 12]
evidence = "D"
sport_methods = { run = "self" }
interpretation = ["season.rhythm", "races", "pattern", "intensity", "templates.*.params", "method.hours"]

[season]
# Lydiard Foundation / Livingstone: basis zo lang als mogelijk (vaak ≥ 12 wk), heuvels ~4 wk,
# anaeroob ≤ 4 wk, coördinatie 4–6 wk, opfrissen 1–2 wk. Bronnen verschillen in de lengtes.
phases = [
  { id = "aerobic",      maps_to = "base",  weeks = [8, 24], share = 1.0 },
  { id = "hills",        maps_to = "build", weeks = [3, 4],  fixed = 4 },
  { id = "anaerobic",    maps_to = "build", weeks = [2, 4],  fixed = 4 },
  { id = "coordination", maps_to = "peak",  weeks = [2, 6],  fixed = 4 },
  { id = "taper",        maps_to = "taper", weeks = [1, 2] },
  { id = "race",         maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 16
shorten_order = ["aerobic", "coordination", "hills", "anaerobic"]   # interpretatie: basis eerst inkorten (nooit < 8)

[season.rhythm]
options = ["3:1", "2:1", "none"]         # Lydiard: geen vast ritme; afwisseling zwaar/licht binnen de week
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.75
recovery_in = ["aerobic"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 2, default = 1 }
taper_shares = [0.6, 0.5]
race_share = 0.4
recovery_weeks = 1
[races.B]
taper_weeks = 0
week_hours_share = 0.9
easy_days_before = 1
easy_days_after = 1
[races.C]
taper_weeks = 0
week_hours_share = 1.0                   # coördinatiefase: wekelijks wedstrijden of tijdritten
easy_days_before = 1
easy_days_after = 0

[intensity]
model = "3zone"
count = "time"
aerobic = { z1 = 0.80, z2 = 0.20, z3 = 0.0 }       # rustig tot "steady" aeroob, geen anaeroob
hills = { z1 = 0.80, z2 = 0.12, z3 = 0.08 }
anaerobic = { z1 = 0.78, z2 = 0.10, z3 = 0.12 }
coordination = { z1 = 0.80, z2 = 0.10, z3 = 0.10 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { aerobic = 0, hills = 3, anaerobic = 2, coordination = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
note = { nl = "In de heuvelfase is heuvelspringen 2–3x per week; elke sessie is kort genoeg om de dag erna rustig te kunnen lopen.", en = "In the hill phase hill bounding is done 2–3 times a week; every session is short enough to run easy the next day." }

[zones.run]
basis = ["hr", "rpe"]
model = "friel_lthr"
threshold = "lthr"

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "lydiard_time_trial"
every_weeks = [1, 2]
when = "fixed"
phases = ["coordination"]                # Lydiard: tijdritten in de coördinatiefase

[roles.run]
easy = "run_easy"
long = "run_long"
steady = "lydiard_steady"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.hills]
key1 = "lydiard_hills"
key2 = "lydiard_hills"
key3 = "lydiard_hills"
[roles.run.anaerobic]
key1 = "lydiard_anaerobic"
key2 = "lydiard_anaerobic"
[roles.run.coordination]
key1 = "lydiard_sharpening"
key2 = "lydiard_time_trial"

[pattern.run]
aerobic = [[1, "steady", 0.2], [2, "easy", 0.15], [3, "steady", 0.15], [4, "easy", 0.1], [6, "long", 0.4]]
hills = [[1, "key1"], [2, "easy", 0.2], [3, "key2"], [5, "key3"], [6, "long", 0.45]]
anaerobic = [[1, "key1"], [2, "easy", 0.2], [3, "steady", 0.2], [4, "key2"], [6, "long", 0.4]]
coordination = [[1, "key1"], [2, "easy", 0.3], [4, "easy", 0.2], [5, "key2"], [6, "long", 0.5]]
recovery = [[2, "easy", 0.5], [6, "long", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]

[addons.hills]
mode = "includes"
reason = { nl = "De heuvelfase hoort bij de methode.", en = "The hill phase is part of the method." }
[addons.strides]
mode = "recommends"
[addons.strength]
mode = "allows"
reason = { nl = "Lydiard verving krachttraining door heuvelspringen; extra kracht mag, maar niet in de heuvelfase.", en = "Lydiard replaced strength training with hill bounding; extra strength is allowed, but not in the hill phase." }
phases = { aerobic = ["strength_mt_a", "strength_mt_b"], coordination = ["strength_sm"] }
per_week = { aerobic = 2, coordination = 1 }
stop_days_before_A = 10                   # STR-1: geen kracht in de laatste 10 dagen voor een A-wedstrijd
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "includes"
phases = ["coordination"]
[addons.doubles]
mode = "allows"

[needs]
gear = { required = [], optional = ["hr_strap", "hills"] }
thresholds = { required = [], optional = ["lthr"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 1
doubles = false
strength = false
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "drop"
ease_to = "easier"
# Lydiard: de anaerobe fase niet verlengen als de race verschuift; dan de basis langer.
anaerobic_max_weeks = 4

[templates.lydiard_steady]
sport = "run"
structure = "one_step"
name = { nl = "Stevige duurloop {minutes}'", en = "Steady aerobic run {minutes}'" }
purpose = { nl = "Aerobe steady state: stevig maar nog aeroob, de kern van de basis.", en = "Aerobic steady state: firm but aerobic." }
cue = { nl = "Stevig, gelijkmatig; je kunt nog korte zinnen zeggen. Rustig beginnen.", en = "Firm and even; short sentences still possible." }
phases = ["base", "build"]
load = "moderate"
params = { minutes = 60 }
easier = "run_easy"
[templates.lydiard_steady.steps]
warmup = { minutes = 10, hr_zone = [1] }
work = { hr_zone = [2, 3] }              # interpretatie: Friel Z2–Z3

[templates.lydiard_hills]
sport = "run"
structure = "intervals"
name = { nl = "Heuvelspringen {reps}x{work_min}'", en = "Hill springing {reps}x{work_min}'" }
purpose = { nl = "Kracht en souplesse: verend bergop springen, bovenaan rustig lopen, bergaf los.", en = "Strength and suppleness: springing uphill." }
cue = { nl = "Bergop verend op de voorvoet, knieën hoog; bovenaan 3' rustig; bergaf ontspannen sneller.", en = "Spring up on the forefoot; easy at the top; relaxed faster downhill." }
phases = ["build"]
load = "hard"
params = { reps = 6, work_min = 2, rest_min = 3, low = 95, high = 102 }   # interpretatie; Lydiard: ~1 uur circuit, 2–3x per week
easier = "run_easy"
[templates.lydiard_hills.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct", cue = { nl = "Heuvelspringen", en = "Hill bounding" } }
recovery = { hr_zone = [1], cue = { nl = "Bovenaan rustig, bergaf los", en = "Easy at the top, relaxed downhill" } }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.lydiard_anaerobic]
sport = "run"
structure = "intervals"
name = { nl = "Anaerobe herhalingen {reps}x{work_min}'", en = "Anaerobic repetitions {reps}x{work_min}'" }
purpose = { nl = "Anaerobe capaciteit, kort en beperkt (hooguit ~4 weken).", en = "Anaerobic capacity, short phase only." }
cue = { nl = "Zwaar, tot je moe bent maar niet kapot. Stop als het tempo zakt.", en = "Hard until tired, not wrecked. Stop when pace drops." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 6, work_min = 2, rest_min = 2, low = 103, high = 110 }   # interpretatie
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.lydiard_anaerobic.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.lydiard_sharpening]
sport = "run"
structure = "intervals"
name = { nl = "Scherpte {reps}x{work_min}'", en = "Sharpening {reps}x{work_min}'" }
purpose = { nl = "Coördinatie: korte snelle stukken op racegevoel, veel herstel.", en = "Coordination: short fast efforts at race feel." }
cue = { nl = "Snel en ontspannen, volledig herstel.", en = "Fast and relaxed, full recovery." }
phases = ["peak", "taper"]
load = "hard"
params = { reps = 8, work_min = 0.5, rest_min = 2, low = 103, high = 115 }   # interpretatie
easier = "run_strides"
[templates.lydiard_sharpening.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.lydiard_time_trial]
sport = "run"
structure = "test"
name = { nl = "Tijdrit {minutes}'", en = "Time trial {minutes}'" }
purpose = { nl = "Tijdrit over (een deel van) de raceafstand: waar sta je en wat moet nog.", en = "Time trial over (part of) the race distance." }
cue = { nl = "Op racegevoel, gelijkmatig.", en = "At race feel, even." }
phases = ["test"]
load = "hard"
params = { minutes = 20 }
[templates.lydiard_time_trial.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { cue = { nl = "Racegevoel", en = "Race feel" } }
cooldown = { minutes = 10, hr_zone = [1] }

# Signalen voor een herziening (#259). Lydiard: een fase eindigt als haar doel gehaald is.
# De aerobe test gaat drie keer vooruit = klaar voor de volgende fase (herzien); geen
# vooruitgang = de fase vasthouden (afstemmen binnen de horizon).
[triggers.phase_ready]
kind = "test_trend"
action = "replan"
tests = 3
min_gain_pct = 2.0
direction = "improving"
measure = "speed"
sports = ["run"]

[triggers.phase_hold]
kind = "test_trend"
action = "tune"
tests = 3
min_gain_pct = 1.0
direction = "stagnant"
measure = "speed"
sports = ["run"]
```

## Wat hier interpretatie is
- Alle sessie-inhoud (aantal herhalingen, minuten), de weekpatronen en de verdelingen.
- Faselengtes: de bronnen geven bereiken die verschillen (basis 12–24 weken of "zo lang
  als kan"; coördinatie 4–6 weken; opfrissen 1–3 weken). VS kiest het midden.
- Lydiard's klassieke 100 mijl per week is niet overgenomen; het volume volgt de uren van
  de atleet.
