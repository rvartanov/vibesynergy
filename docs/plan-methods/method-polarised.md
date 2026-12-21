# Methode: Gepolariseerd (Seiler, 80/20 in sessies)

**Kernprincipes, zoals VS ze toepast**
- **Twee uitersten, weinig midden**: ongeveer 80 % van de sessies is rustig (onder LT1,
  praattempo), ongeveer 20 % is echt zwaar (boven LT2). Het gebied ertussen (tempo,
  sweetspot) komt bijna niet voor.
- **Twee harde sessies per week** in opbouw en piek, met minstens 48 u ertussen; in de
  basis één. De zware sessie is bij voorkeur **lange intervallen** (zoals 4x8 min op het
  hoogste houdbare niveau, 2 min rust).
- **Rustig is echt rustig**: duurtrainingen met een plafond op LT1 (hartslag Z1–Z2).
- Seizoen, ritme en taper zoals Friel (basis → opbouw → piek → taper); alleen de inhoud van
  de weken verschilt.
- **Zones**: drie zones op LT1 en LT2; in VS uitgedrukt in Friel's hartslagzones
  (Z1–Z2 = rustig, Z5a en hoger = zwaar) en Coggan's vermogen.

**Doel:** maximale aerobe ontwikkeling (VO2max, drempel) met weinig vermoeidheid, doordat de
rustige dagen rustig blijven en de zware dagen echt zwaar zijn.

**Voordelen**
- Sterk onderbouwd in onderzoek en bij topsporters; klein voordeel voor VO2max.
- Eenvoudig: elke sessie is óf rustig óf zwaar.
- Weinig "grijze" vermoeidheid; goed vol te houden.

**Nadelen**
- Weinig racetempo-werk voor lange afstanden (halve en hele triatlon, marathon); daarom een
  variant met racetempo-blokken in de laatste weken.
- De zware sessies zijn echt zwaar; vraagt goed herstel.
- Bij weinig uren (< 5 u) is 80 % rustig maar een klein beetje training.

**Voor wie:** gevorderd en ervaren recreant, 6–20 u per week; lopen (5 km tot marathon),
fietsen, olympische triatlon; met de lange variant ook halve en hele triatlon.

**Bronnen:** Seiler 2010 (IJSPP 5:276–291); Stöggl & Sperlich 2014 (Front Physiol 5:33);
Seiler et al. 2013 (Scand J Med Sci Sports 23:74–83); Rosenblat et al. 2019; Oliveira et al.
2024; KB: `evidence-intensity-distribution`.

## Definitie voor de keten

```toml
[method]
id = "polarised"
name = { nl = "Gepolariseerd (Seiler)", en = "Polarised (Seiler)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride", "swim"]
distances = { run = ["5k", "10k", "half", "marathon", "custom"], triathlon = ["sprint", "olympic", "middle", "full", "custom"] }
level = ["intermediate", "advanced"]
hours = [6, 20]                          # interpretatie
evidence = "B"
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season", "pattern", "roles", "intensity.base", "method.hours", "races"]

[season]
phases = [
  { id = "base",  maps_to = "base",  weeks = [6, 16], share = 0.6 },
  { id = "build", maps_to = "build", weeks = [4, 12], share = 0.4 },
  { id = "peak",  maps_to = "peak",  weeks = [1, 2],  fixed = 2 },
  { id = "taper", maps_to = "taper", weeks = [1, 3] },
  { id = "race",  maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 8

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.65
recovery_in = ["base", "build"]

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
easy_days_after = 0

[intensity]
model = "3zone"
count = "sessions"                       # Seiler: ~80 % van de sessies rustig, ~20 % zwaar
base  = { z1 = 0.90, z2 = 0.0, z3 = 0.10 }   # interpretatie: één harde sessie in de basis
build = { z1 = 0.80, z2 = 0.0, z3 = 0.20 }   # Seiler 2010
peak  = { z1 = 0.80, z2 = 0.0, z3 = 0.20 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "sessions"                              # time or sessions
denominator = "sessions"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart
[variety]                                 # the plan audit (#811)
repeat = true                            # Seiler: de harde sessie (bijv. 4×4) blijft dezelfde; de vooruitgang zit in tempo en vermogen

[hard_days]
per_week = { base = 1, build = 2, peak = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
# Interpretatie (#290): een test telt als harde dag (race_counts) en de methode test in de
# herstelweek; hooguit één test per herstelweek, zodat de week licht blijft.
recovery_tests = 1

[zones.run]
basis = ["hr", "pace"]
model = "seiler_3zone"                   # weergegeven in friel_lthr: Z1–Z2 rustig, Z5a+ zwaar
threshold = "lthr"
[zones.ride]
basis = ["power", "hr"]
model = "seiler_3zone"
threshold = "ftp"
[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "run_test"
every_weeks = [4, 8]                     # interpretatie
when = "recovery"
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"
every_weeks = [4, 8]
when = "recovery"

[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "run_vo2"
key2 = "run_vo2"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.base]
key1 = "run_strides"                     # basis: rustig + versnellingen; geen tempo
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "ride_vo2"
key2 = "ride_vo2"

[pattern.run]
base = [[1, "key1", 0.25], [3, "easy", 0.3], [6, "long", 0.45]]
build = [[1, "key1"], [3, "easy", 0.3], [4, "key2"], [6, "long", 0.45]]
peak = [[1, "key1"], [3, "easy", 0.3], [4, "key2"], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
base = [[2, "easy", 0.4], [5, "long", 0.6]]
build = [[2, "key1"], [5, "long", 1.0]]
peak = [[2, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]
# De zwemtrainingen delen de zwemuren van de week (het derde getal, #285), binnen
# [limits.swim.*] van season-method; zonder getal houdt een training haar eigen lengte.
# De verdeling is interpretatie van VS.
[pattern.swim]
base = [[0, "easy", 0.5], [3, "easy", 0.5]]
build = [[0, "easy", 0.45], [3, "key1", 0.55]]
peak = [[0, "easy", 0.45], [3, "key1", 0.55]]
recovery = [[0, "easy"]]
taper = [[0, "easy", 0.5], [3, "key1", 0.5]]
race = [[0, "easy"]]

[addons.strength]
mode = "recommends"
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }
place = ["hard_day"]                      # STR-2: na de sleutelsessie
stop_days_before_A = 10
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "recommends"
[addons.doubles]
mode = "allows"
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "recommends"
applies = ["triathlon"]
phases = ["build", "peak"]
[addons.strides]
mode = "recommends"
reason = { nl = "Versnellingen houden snelheid zonder een harde dag te worden (telt als rustig).", en = "Strides keep speed without becoming a hard day (counts as easy)." }
[addons.race_pace_blocks]
mode = "excludes"
reason = { nl = "Gepolariseerd vermijdt het middengebied; voor de lange afstand is er de lange variant.", en = "Polarised avoids the middle area; for the long distance there is the long variant." }

[needs]
gear = { required = ["hr_strap"], optional = ["power_meter"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css", "lt1"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 2
doubles = false
strength = true
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "hr_drift_high", hard = "keep", moderate = "ease", easy = "ease", kb = ["TID-1"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "drop"                      # interpretatie: geen twee zware dagen achter elkaar om in te halen
ease_to = "easier"                       # een zware sessie wordt rustig, nooit "half zwaar"

[variants.long_course]
applies = { triathlon = ["middle", "full"], run = ["marathon"] }
# Halve en hele triatlon (#285): een lange zwemtraining op vrijdag die opbouwt tot ongeveer
# de wedstrijdafstand ([limits.swim.long] van season-method); in opbouw en piek is dat de
# derde zwemtraining. Interpretatie van VS.
[variants.long_course.pattern.swim]
base = [[0, "easy", 0.4], [4, "long", 0.6]]
build = [[0, "easy", 0.25], [3, "key1", 0.3], [4, "long", 0.45]]
peak = [[0, "easy", 0.25], [3, "key1", 0.3], [4, "long", 0.45]]
taper = [[0, "easy", 0.4], [4, "long", 0.6]]
[variants.long_course.intensity]
peak = { z1 = 0.75, z2 = 0.15, z3 = 0.10 }   # TID-2: racetempo-blokken in de laatste 8–10 weken
[variants.long_course.addons.race_pace_blocks]
mode = "includes"
phases = ["peak"]

# Signalen voor een herziening (#259). Gepolariseerd: te veel tijd in de grijze zone
# (zone 3 van vijf) twee weken op rij = de verdeling herstellen binnen de horizon.
[triggers.grey_zone]
kind = "intensity_drift"
action = "tune"
zone_kind = "hr"
zones = [3]
max_share = 0.10
weeks = 2
```

## Wat hier interpretatie is
- Het seizoen (fasen, ritme, taper): Seiler beschrijft een verdeling, geen seizoensindeling;
  VS gebruikt dezelfde opbouw als Friel.
- Eén harde sessie in de basis en de weekpatronen.
- De lange variant volgt de KB (TID-2), niet Seiler zelf.
