# Methode: 80/20 Endurance (Fitzgerald)

**Kernprincipes, zoals VS ze toepast**
- **80 % van de trainingstijd rustig** (zone 1–2), 20 % matig tot zwaar (zone 3–5). Geteld
  in tijd, niet in sessies.
- **Zeven zones: 1, 2, X, 3, Y, 4, 5.** Zone X (tussen rustig en drempel) en zone Y (net
  boven de drempel, 100–102 % van de drempel) worden zoveel mogelijk vermeden; alleen op de
  halve en hele triatlon mag zone X in de specifieke fase, omdat dat racetempo is.
- Seizoen in twee delen: **algemeen** (basis) en **specifiek** (opbouw en piek), daarna een
  korte taper met korte snelle stukken.
- Harde sessies op pace of vermogen (hartslag loopt achter), rustige op hartslag.
- Bij triatlon: fietsen en lopen apart (ochtend en avond) tenzij een brick gepland is;
  kracht is optioneel, met minstens een dag tussen twee krachtsessies.

**Doel:** fitter en sneller worden met minder vermoeidheid door de verhouding rustig/zwaar
streng te bewaken, met een eenvoudig en vol te houden systeem.

**Voordelen**
- Eenvoudige regel, makkelijk te controleren in VS (tijd per zone).
- Gebaseerd op het gepolariseerde onderzoek, maar praktischer voor recreanten.
- Plannen voor sprint tot hele triatlon en voor alle loopafstanden.

**Nadelen**
- Eigen zonesysteem (X en Y): VS moet de grenzen goed instellen; anders telt het verkeerd.
- Weinig racetempo voor lange afstanden behalve zone X in de specifieke fase.
- Dubbele dagen bij triatlon vragen tijd en planning.

**Voor wie:** beginner tot gevorderd, 4–15 u per week; loopafstanden van 5 km tot marathon,
triatlon van sprint tot hele afstand.

**Bronnen:** Fitzgerald, *80/20 Running* (2014); Fitzgerald & Warden, *80/20 Triathlon*
(2018); 8020endurance.com: "Understanding your 80/20 triathlon plan" en "Understanding your
Norwegian training triathlon plan" (zone Y = 100–102 % van de drempel); Seiler 2010; KB:
`evidence-intensity-distribution`.

## Definitie voor de keten

```toml
[method]
id = "8020"
name = { nl = "80/20 Endurance (Fitzgerald)", en = "80/20 Endurance (Fitzgerald)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride", "swim"]
distances = { run = ["5k", "10k", "half", "marathon", "custom"], triathlon = ["sprint", "olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [4, 15]
evidence = "B"
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season.phases", "pattern", "roles", "races", "method.hours", "hard_days.per_week", "zones.*.bounds"]

[season]
# 80/20: General en Specific; lengtes niet op de site, wel in de plannen (interpretatie).
phases = [
  { id = "general",  maps_to = "base",  weeks = [4, 12], share = 0.5 },
  { id = "specific", maps_to = "build", weeks = [4, 10], share = 0.5 },
  { id = "taper",    maps_to = "taper", weeks = [1, 2] },
  { id = "race",     maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 8

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
recovery_share = 0.7
recovery_in = ["general", "specific"]

[races.A]
taper_weeks = { min = 1, max = 2, default = 2 }
taper_shares = [0.7, 0.5]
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
model = "8020_7zone"
count = "time"                           # 80/20: tijd, ±10 % afwijking in een plan is geen probleem
general  = { low = 0.80, moderate_high = 0.20, avoid = ["X", "Y"] }
specific = { low = 0.80, moderate_high = 0.20, avoid = ["Y"] }
taper    = { low = 0.80, moderate_high = 0.20, avoid = ["X", "Y"] }
tolerance = 0.10

[hard_days]
per_week = { general = 2, specific = 2, recovery = 1, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true

[day_load]
# Interpretatie (#290 R1, R2): wat één dag hooguit draagt. Twee trainingen op een dag (mobiliteit
# en core tellen niet mee) alleen als geen andere dag ruimte heeft; daarboven schuift de
# planbouwer de sessie die het laagst in `keep` staat naar een dag met ruimte, of laat die weg
# (genoemd). Een dag met meer dan één training draagt hooguit `week_share` van de weekuren.
sessions = 2
# Interpretatie: het patroon zet geen twee sleutels van één sport op een dag; in een
# multisportschema mag elke sport zijn eigen sleuteldag houden, ook als die samenvalt (twee
# harde sessies op een dag, van één sport hooguit één, zoals Friel en block). Eén sport: één per dag.
hard = 2                                 # harde sessies per dag, alle sporten samen (multisport)
hard_per_sport = 1                       # harde sessies van één sport per dag
week_share = 0.5
keep = ["key1", "long", "key2", "test", "brick", "key3", "easy", "recovery", "strength"]

[zones.run]
basis = ["pace", "hr"]                   # 80/20: zone 4–5 op pace of vermogen, anders RPE
model = "8020_7zone"
threshold = "lthr"
bounds = { Y = [100, 102] }              # % drempel (8020endurance.com); andere grenzen uit hun calculator
[zones.ride]
basis = ["power", "hr"]
model = "8020_7zone"
threshold = "ftp"
cadence = [85, 95]                       # 8020endurance.com: 90 rpm ± 5
[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"

[tests.swim]
day = 2                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "swim_css_test"               # 80/20: STT (zwemtijdrit) voor kritische snelheid
every_weeks = [4, 8]
when = "recovery"
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"               # 80/20: CT (cycling tempo) om zones te controleren; FTP-test als VS-equivalent
every_weeks = [4, 8]
when = "recovery"
[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "run_test"
every_weeks = [4, 8]
when = "recovery"

[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "run_vo2"
key2 = "run_threshold"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.general]
key1 = "run_strides"
key2 = "run_tempo"
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "ride_vo2"
key2 = "ride_threshold"

[pattern.run]
general = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
specific = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
general = [[2, "easy", 0.35], [5, "long", 0.65]]
specific = [[2, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

[addons.strength]
mode = "allows"                          # 80/20: optioneel; ≥ 1 dag tussen twee krachtsessies
per_week = { general = 2, specific = 1 }
days = [1, 4]
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "recommends"
[addons.doubles]
mode = "recommends"
applies = ["triathlon"]
reason = { nl = "80/20 Triathlon: fietsen en lopen op dezelfde dag apart (ochtend en avond), ≥ 4 u ertussen, de zwaarste eerst." }
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "allows"                          # alleen waar het plan er een noemt
applies = ["triathlon"]
[addons.strides]
mode = "recommends"

[needs]
gear = { required = ["hr_strap"], optional = ["power_meter"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css", "threshold_pace"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 2
doubles = true
strength = false
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "soreness_high", hard = "ease", moderate = "keep", easy = "keep", kb = [] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "drop"
ease_to = "easier"
# 80/20: te veel spierpijn om te lopen → vervangen door niet-belastend cardio van dezelfde duur en intensiteit.
substitute_run = "ride_endurance"

[variants.long_course]
applies = { triathlon = ["middle", "full"] }
[variants.long_course.intensity]
specific = { low = 0.80, moderate_high = 0.20, avoid = ["Y"], allow = ["X"] }   # zone X = racetempo

# Signalen voor een herziening (#259). 80/20: meer dan 10 % van de tijd in de matige zone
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
- De lengte van de algemene en specifieke fase, het ritme, de taper en de weekpatronen.
- Alleen de zonegrens Y (100–102 %) en de cadans 90 ± 5 zijn letterlijk overgenomen; de
  andere zonegrenzen komen uit de calculator van 80/20 en zijn hier niet overgenomen.
