# Methode: MAF / lage hartslag (Maffetone)

**Kernprincipes, zoals VS ze toepast**
- **Eén hartslagplafond**: je maximale aerobe hartslag (MAF-hartslag) = **180 min je
  leeftijd**, aangepast: −10 (herstel van ernstige ziekte of operatie, vaste medicatie),
  −5 (blessure, terugval, vaak verkouden, allergie of astma, net (weer) begonnen),
  0 (tot 2 jaar regelmatig zonder die problemen), +5 (meer dan 2 jaar zonder problemen en
  met vooruitgang). De atleet bevestigt de waarde zelf; VS bewaart geen reden.
- **Basis alleen aeroob**: in de basisfase blijft elke training onder het plafond, in alle
  sporten. Wandelen bergop hoort erbij.
- **MAF-test elke maand**: zelfde parcours, zelfde omstandigheden, op de MAF-hartslag; je
  wordt sneller bij dezelfde hartslag. Zolang de test vooruitgaat, blijft de basis.
- Pas als de test stilvalt, komt er een beperkte hoeveelheid werk boven het plafond
  (opbouw), daarna taper.

**Doel:** een groot aeroob vermogen en vetverbranding, met weinig blessures en
overtraining; sneller worden bij dezelfde lage hartslag.

**Voordelen**
- Eenvoudig: één getal, geen tests in het lab.
- Weinig belasting; geschikt voor herstarters en blessuregevoeligen.
- De maandtest maakt vooruitgang zichtbaar.

**Nadelen**
- De 180-formule is niet wetenschappelijk gevalideerd; het plafond kan te laag of te hoog
  liggen.
- Langzaam: verbetering duurt 3–6 maanden; in het begin veel wandelen of heel langzaam lopen.
- Weinig racespecifiek werk; minder geschikt voor wie een snelle tijd op 5–10 km wil.

**Voor wie:** beginner en herstarter, en ervaren duursporters in de basis; 3–15 u per week;
lange afstanden (halve en hele marathon, ultra, halve en hele triatlon).

**Bronnen:** Maffetone, *The Big Book of Endurance Training and Racing* (2010);
philmaffetone.com: "The 180 Formula" en "The MAF Test" (test maandelijks, aerobe verbetering
duurt 3–6 maanden).

## Definitie voor de keten

```toml
[method]
id = "maf"
name = { nl = "MAF / lage hartslag (Maffetone)", en = "MAF / low heart rate (Maffetone)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride"]
distances = { run = ["half", "marathon", "ultra", "custom"], triathlon = ["olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [3, 15]
evidence = "D"
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season.phases", "races", "pattern", "intensity.build", "hard_days", "method.distances", "addons.strength"]

[season]
# Maffetone: aerobe basis tot de MAF-test stilvalt (verbetering duurt 3–6 maanden);
# dan pas anaeroob werk. Lengtes en verdeling = interpretatie.
phases = [
  { id = "aerobic_base", maps_to = "base",  weeks = [12, 26], share = 0.75 },
  { id = "build",        maps_to = "build", weeks = [3, 8],   share = 0.25 },
  { id = "taper",        maps_to = "taper", weeks = [1, 3] },
  { id = "race",         maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 12
# De basis loopt door zolang de MAF-test vooruitgaat (stop_when = test_plateau).
extend = { phase = "aerobic_base", while = "test_improving", max_weeks = 26 }

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.7
recovery_in = ["aerobic_base", "build"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 3, default = 2 }
taper_shares = [0.7, 0.5, 0.5]
race_share = 0.4
recovery_weeks = 1
[races.B]
taper_weeks = 1
week_hours_share = 0.8
easy_days_before = 2
easy_days_after = 1
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 1

[intensity]
model = "maf_cap"
count = "time"
aerobic_base = { below_cap = 1.0 }       # Maffetone: alles onder het plafond
build = { below_cap = 0.90 }             # interpretatie
taper = { below_cap = 0.95 }
tolerance = 0.02

[hard_days]
per_week = { aerobic_base = 0, build = 1, recovery = 0, taper = 1, race = 0 }
min_gap_h = 72
across_sports = true
strength_counts = true
race_counts = true

[zones.run]
basis = ["hr"]
model = "maf_cap"
threshold = "maf_hr"
formula = { base = 180, minus = "age", adjust = { illness_or_medication = -10, injury_or_regression = -5, consistent_up_to_2y = 0, consistent_over_2y_progress = 5 } }
under_16 = 165
cap_width = 10                           # trainen tussen plafond −10 en plafond (Maffetone)
# Tot VS de MAF-hartslag zelf kent: Friel Z1–Z2 op LTHR als doel op het horloge (interpretatie).
fallback = { maf = { hr_zone = [1, 2] } }
[zones.ride]
basis = ["hr"]
model = "maf_cap"
threshold = "maf_hr"
fallback = { maf = { hr_zone = [1, 2] } }   # interpretatie, zoals bij lopen
[zones.swim]
basis = ["rpe"]
model = "rpe"                            # hartslag in het water is onbetrouwbaar (SWIMDQ): RPE 3–4
threshold = "css"

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "maf_test_run"
every_weeks = [4, 4]                     # Maffetone: elke maand
when = "fixed"
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "maf_test_ride"
every_weeks = [4, 4]
when = "fixed"

[roles.run]
easy = "maf_run"
long = "maf_run"
key1 = "run_tempo"                       # alleen in de opbouw
recovery = "maf_run"
brick = "maf_run"
[roles.run.aerobic_base]
key1 = "maf_run"
[roles.ride]
easy = "maf_ride"
long = "maf_ride"
key1 = "ride_threshold"
[roles.ride.aerobic_base]
key1 = "maf_ride"

[pattern.run]
aerobic_base = [[1, "easy", 0.2], [3, "easy", 0.2], [4, "easy", 0.15], [6, "long", 0.45]]
build = [[1, "key1"], [3, "easy", 0.25], [4, "easy", 0.2], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
aerobic_base = [[2, "easy", 0.4], [5, "long", 0.6]]
build = [[2, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

[addons.low_hr_cap]
mode = "includes"
reason = { nl = "Het hartslagplafond is de methode.", en = "The heart rate ceiling is the method." }
[addons.strength]
mode = "allows"
reason = { nl = "Zware kracht is anaeroob werk; in de aerobe basis licht en kort, zwaarder pas in de opbouw.", en = "Heavy strength is anaerobic work; in the aerobic base light and short, heavier only in the build." }
phases = { aerobic_base = ["strength_aa"], build = ["strength_sm"] }
per_week = { aerobic_base = 2, build = 1 }
stop_days_before_A = 10                   # STR-1: geen kracht in de laatste 10 dagen voor een A-wedstrijd
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "includes"
reason = { nl = "De maandelijkse MAF-test stuurt hoe lang de basis duurt.", en = "The monthly MAF test decides how long the base lasts." }
[addons.doubles]
mode = "allows"
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "allows"
applies = ["triathlon"]
[addons.strides]
mode = "excludes"
reason = { nl = "In de aerobe basis gaat geen training boven het plafond.", en = "In the aerobic base no training goes above the ceiling." }
[addons.hills]
mode = "excludes"
reason = { nl = "Bergop blijft onder het plafond (wandelen mag); heuvelherhalingen passen niet in de basis.", en = "Uphill stays below the ceiling (walking is fine); hill repeats do not fit the base." }

[needs]
gear = { required = ["hr_strap"], optional = [] }
thresholds = { required = ["maf_hr"], optional = ["ftp", "lthr"] }
data = ["age"]

[defaults]
rhythm = "3:1"
taper_weeks = 2
doubles = false
strength = false
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "skip", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "hr_drift_high", hard = "ease", moderate = "ease", easy = "keep", kb = [] },
  { when = "test_regressed", hard = "skip", moderate = "keep", easy = "keep", kb = [] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
# Maffetone: een slechte MAF-test of terugval → plafond −5 (de atleet bevestigt) en terug naar de basis.
test_regressed = { cap_adjust = -5, phase = "aerobic_base", confirm = true }
missed_key = "drop"
ease_to = "easier"

[templates.maf_run]
structure = "one_step"
name = { nl = "MAF-loop {minutes}'", en = "MAF run {minutes}'" }
purpose = { nl = "Aerobe basis onder je MAF-hartslag.", en = "Aerobic base under your MAF heart rate." }
cue = { nl = "Tussen MAF −10 en je MAF-hartslag; bergop wandelen als het moet.", en = "Between MAF −10 and MAF; walk uphill if needed." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 45 }
[templates.maf_run.steps]
warmup = { minutes = 10, cue = { nl = "Rustig opbouwen naar het bereik", en = "Build up gently to the range" } }
work = { hr_cap = "maf", cap_width = 10 }

[templates.maf_ride]
structure = "endurance"
name = { nl = "MAF-rit {minutes}'", en = "MAF ride {minutes}'" }
purpose = { nl = "Aerobe basis op de fiets onder je MAF-hartslag.", en = "Aerobic base on the bike under MAF." }
cue = { nl = "Tussen MAF −10 en je MAF-hartslag; lichte versnelling bergop.", en = "Between MAF −10 and MAF; easy gear uphill." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 75 }
[templates.maf_ride.steps]
warmup = { minutes = 10, cue = { nl = "Rustig opbouwen", en = "Build up gently" } }
work = { hr_cap = "maf", cap_width = 10 }
cooldown = { minutes = 5, hr_zone = [1] }

[templates.maf_test_run]
structure = "test"
name = { nl = "MAF-test lopen {minutes}'", en = "MAF test run {minutes}'" }
purpose = { nl = "Zelfde parcours op de MAF-hartslag: hoe ver kom je, of welk tempo per km.", en = "Same course at MAF heart rate: distance or pace per km." }
cue = { nl = "Zelfde parcours, zelfde tijdstip, uitgerust; precies op je MAF-hartslag.", en = "Same course and time of day, rested; exactly at MAF." }
phases = ["test"]
load = "easy"                            # de test is aeroob en telt niet als harde dag
params = { minutes = 20 }                # philmaffetone.com: 20 min op de MAF-hartslag, afstand noteren
# evaluatie (beschrijving, nog niet door VS berekend): { distance_at_hr = "maf" }
[templates.maf_test_run.steps]
warmup = { minutes = 15, cue = { nl = "Rustig opbouwen tot vlak onder je MAF-hartslag", en = "Build up gently to just under your MAF heart rate" } }
work = { hr_cap = "maf", cap_width = 2 }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.maf_test_ride]
structure = "test"
name = { nl = "MAF-test fietsen {minutes}'", en = "MAF test ride {minutes}'" }
purpose = { nl = "Vermogen of afstand op de MAF-hartslag, zelfde omstandigheden.", en = "Power or distance at MAF, same conditions." }
cue = { nl = "Liefst op de trainer: gemiddeld vermogen op je MAF-hartslag.", en = "Ideally on the trainer: average power at MAF." }
phases = ["test"]
load = "easy"
params = { minutes = 20 }
# evaluatie (beschrijving, nog niet door VS berekend): { power_at_hr = "maf" }
[templates.maf_test_ride.steps]
warmup = { minutes = 15, cue = { nl = "Rustig opbouwen", en = "Build up gently" } }
work = { hr_cap = "maf", cap_width = 2 }
cooldown = { minutes = 10, hr_zone = [1] }

# Signalen voor een herziening (#259). Maffetone: de basis loopt door tot de MAF-test
# stilvalt; drie testen zonder vooruitgang = langer in de basis (een stap terug), en dat
# herziet het seizoen.
[triggers.maf_stagnation]
kind = "test_trend"
action = "replan"
tests = 3
min_gain_pct = 1.0
direction = "stagnant"
measure = "speed"
sports = ["run"]
```

## Wat hier interpretatie is
- De fasenlengtes, de opbouw met beperkt werk boven het plafond, ritme en taper:
  Maffetone geeft geen vast schema (zijn site zegt dat er geen MAF-trainingsplan is).
- De keuze om zwemmen op RPE te sturen.
- Aanpassingen van het plafond gebeuren alleen na bevestiging door de atleet; VS bewaart
  geen gezondheidsreden bij het plafond.
