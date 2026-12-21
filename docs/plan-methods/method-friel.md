# Methode: Friel (klassieke periodisering)

**Kernprincipes, zoals VS ze toepast**
- Het seizoen loopt van **basis** naar **opbouw**, **piek**, **taper** en **raceweek**. De basis is
  ongeveer 60 % van de weken tot de piek, de opbouw de rest; de piek duurt 2 weken.
- **Ritme 3:1** (drie laadweken, één herstelweek op ~65 % van de laatste laadweek) of **2:1**
  voor wie langer herstel nodig heeft (Friel, Fast After 50).
- **Weekpatroon**: in de basis duur, kracht op de fiets en een lange duurloop; vanaf de
  opbouw één kwaliteitssessie per sport (intervallen lopen, sweetspot fietsen) en, bij
  triatlon, een brick.
- **Intensiteit**: vooral Z1–Z2 (≥ 80 % van de tijd onder LT1), in de basis wat tempo en
  sweetspot (piramidaal); harde dagen hooguit 2 per week, ≥ 48 u ertussen.
- **Zones** op LTHR (hartslag, Friel), FTP (fietsvermogen, Coggan) en CSS (zwemmen).
- **Testen** aan het eind van een herstelweek: looptest, FTP-test, CSS-test.
- **Kracht** hoort bij de methode, in fasen: in de basis twee keer per week (maximale
  kracht, MT), in de opbouw en de piek één onderhoudssessie per week (SM, op de dag van
  de sleutelsessie); de laatste 10 dagen voor de A-race geen kracht meer.

**Doel:** op het juiste moment in topvorm aan de start van de A-race, door eerst een brede
basis te bouwen en het werk daarna steeds meer op de race te laten lijken.

**Voordelen**
- Duidelijke opbouw die werkt voor elke afstand en voor triatlon met drie sporten.
- Herstelweken en testen zijn ingebouwd; kracht heeft een eigen plek.
- Goed te combineren met B- en C-races.

**Nadelen**
- Lange basis: voor een race die dichtbij is, is er weinig tijd voor de fasen.
- Veel onderdelen (kracht, testen, bricks): vraagt tijd en planning.
- Het piramidale deel (tempo, sweetspot) kan te veel "grijs" werk worden als het niet
  bewaakt wordt.

**Voor wie:** beginner tot gevorderd, 5–20 uur per week, elke triatlon- en loopafstand;
masters (40+) met ritme 2:1.

**Bronnen:** Friel, *The Triathlete's Training Bible* (4e druk, 2016); Friel, *Fast After 50*
(2015); Allen & Coggan, *Training and Racing with a Power Meter* (3e druk, 2019); KB:
`evidence-intensity-distribution`, `evidence-tapering`, `evidence-concurrent-strength`,
`season-method`, `workout-method`.

## Definitie voor de keten

De patronen hieronder zijn **gelijk aan wat de planbouwer nu doet** (`season-method`
`[pattern]` en `plan_builder.PATTERN`), zodat de kaart klopt met het schema. Friel's
periodelengtes zijn vertaald naar VS-fasen (Prep en Base 1–3 → `base`, Build 1–2 → `build`).

```toml
[method]
id = "friel"
name = { nl = "Friel (klassieke periodisering)", en = "Friel (classic periodisation)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride", "swim"]
distances = { run = ["5k", "10k", "half", "marathon", "ultra", "custom"], triathlon = ["super_sprint", "sprint", "olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [5, 20]                         # interpretatie
evidence = "C"
sport_methods = { run = "self", ride = "self", swim = "self" }
interpretation = ["season.phases.share", "hard_days.per_week", "pattern", "roles", "method.hours"]

[season]
# Friel (TrainingPeaks ATP met Friels periodenamen): Prep 3–4 wk, Base 8–12 wk, Build 6–8 wk,
# Peak 1–2 wk, Race 1–3 wk, Transition 1–6 wk. VS: Prep en Base samen in base.
phases = [
  { id = "base",  maps_to = "base",  weeks = [8, 16], share = 0.6 },
  { id = "build", maps_to = "build", weeks = [6, 8],  share = 0.4 },
  { id = "peak",  maps_to = "peak",  weeks = [1, 2],  fixed = 2 },
  { id = "taper", maps_to = "taper", weeks = [1, 3] },
  { id = "race",  maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 12

[season.rhythm]
options = ["3:1", "2:1"]                # 2:1 voor masters (Fast After 50; MAST-2)
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.65
recovery_in = ["base", "build"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 3, default = 2 }   # Bosquet 2007: 2 weken, volume −41–60 %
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
count = "time"
base  = { z1 = 0.80, z2 = 0.15, z3 = 0.05 }   # TID-1, TID-2: piramidaal in de basis (verdeling = interpretatie)
build = { z1 = 0.80, z2 = 0.10, z3 = 0.10 }
peak  = { z1 = 0.75, z2 = 0.15, z3 = 0.10 }   # racetempo-blokken (TID-2)
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { base = 1, build = 2, peak = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48                          # TID-3; 40+: liefst 72 u (MAST-2)
across_sports = true
strength_counts = false
race_counts = true
# Interpretatie (#290): een test telt als harde dag (race_counts) en de methode test in de
# herstelweek; hooguit één test per herstelweek, zodat de week licht blijft.
recovery_tests = 1

[zones.run]
basis = ["hr", "pace"]
model = "friel_lthr"
threshold = "lthr"
[zones.ride]
basis = ["power", "hr"]
model = "coggan_ftp"
threshold = "ftp"
[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "run_test"
every_weeks = [3, 4]                    # Friel: testen in de herstelweek; VS doet dat nu elke herstelweek
when = "recovery"
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"
every_weeks = [3, 4]
when = "recovery"
[tests.swim]
day = 2                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "swim_css_test"
every_weeks = [3, 4]
when = "recovery"

[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "run_intervals"
recovery = "run_recovery"
brick = "run_brick"
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "ride_sweetspot"
[roles.ride.base]
key1 = "ride_force"
[roles.swim]
easy = "swim_technique"
key1 = "swim_endurance"
long = "swim_long"                      # #285: de lange zwemtraining van de lange afstand

[pattern.run]
base = [[1, "easy", 0.3], [2, "easy", 0.25], [6, "long", 0.45]]
build = [[1, "key1"], [2, "easy", 0.3], [6, "long", 0.45]]
peak = [[1, "key1"], [2, "easy", 0.3], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
base = [[1, "key1"], [5, "long", 1.0]]
build = [[1, "key1"], [5, "long", 1.0]]
peak = [[1, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[1, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]
# Als de patroondag niet vrij is (vast moment, rustdag, de regel voor harde dagen), kiest de
# bouwer eerst deze dagen, in deze volgorde (#268); anders de dichtstbijzijnde vrije dag.
# Interpretatie: de sleuteltrainingen liefst midweek, ≥ 48 u van de lange training in het weekend.
[pattern.run.alternatives]
key1 = [3, 2, 4]
long = [5]
[pattern.ride.alternatives]
key1 = [3, 2, 4]
long = [6]
# De zwemtrainingen delen de zwemuren van de week (het derde getal, #285), binnen
# [limits.swim.*] van season-method; zonder getal houdt een training haar eigen lengte.
# De verdeling is interpretatie van VS.
[pattern.swim]
base = [[0, "easy", 0.45], [2, "key1", 0.55]]
build = [[0, "easy", 0.45], [2, "key1", 0.55]]
peak = [[0, "easy", 0.45], [2, "key1", 0.55]]
recovery = [[0, "easy"]]
taper = [[0, "easy", 0.5], [2, "key1", 0.5]]
race = [[0, "easy"]]

[addons.strength]
mode = "includes"                       # Friel: kracht hoort erbij, in fasen
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }   # STR-1 (evidence-concurrent-strength)
place = ["hard_day"]                     # STR-2: na de sleutelsessie, op dezelfde dag
stop_days_before_A = 10
# Friel (eigen tabel, joefrielsblog): AA 2–3x/wk 40–60 % 1RM 3–5x15–20; MT 70–80 % 3–5x8–12;
# MS 85–95 % 3–4x3–6; SM 1–2x/wk. VS wijkt hier bewust af: de KB-regels STR-1 en STR-2 gaan
# voor (zwaar in de basis, daarna één onderhoudssessie, ook in de piek; geen MS in de
# opbouw, omdat de zwaarste kracht dan op wedstrijdweken valt). AA staat nog niet in de code.
[addons.core]
mode = "recommends"
reason = { nl = "Friel rekent romp en stabiliteit tot de krachttraining.", en = "Friel counts trunk and stability as part of strength training." }
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "includes"
[addons.doubles]
mode = "allows"
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "includes"
applies = ["triathlon"]
phases = ["build", "peak"]              # BRICK-1
[addons.strides]
mode = "allows"

[needs]
gear = { required = ["hr_strap"], optional = ["power_meter", "pool"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 2
doubles = true
strength = true
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "move"                     # interpretatie: één dag schuiven als de spacing het toelaat, anders laten vallen
ease_to = "easier"

[variants.long_course]
applies = { triathlon = ["middle", "full"], swim = ["3800m", "5k"] }
# Halve en hele afstand (#268): de fietsuren passen niet in één lange rit plus de
# sleuteltraining. Een extra rustige rit midweek (donderdag) neemt een deel; de lange rit
# blijft binnen [limits.ride.long] van season-method. Interpretatie van Friel's weekschema's
# voor de lange afstand (drie ritten per week in basis en opbouw).
[variants.long_course.pattern.ride]
base = [[1, "key1"], [3, "easy", 0.3], [5, "long", 0.7]]
build = [[1, "key1"], [3, "easy", 0.3], [5, "long", 0.7]]
peak = [[1, "key1"], [3, "easy", 0.25], [5, "long", 0.75]]
recovery = [[3, "easy", 0.4], [5, "long", 0.6]]
# Halve en hele afstand (#285): een lange zwemtraining op woensdag die opbouwt tot ongeveer
# de wedstrijdafstand ([limits.swim.long] van season-method), en in opbouw en piek een derde
# zwemtraining op vrijdag. Interpretatie van Friel's weekschema's voor de lange afstand
# (drie keer zwemmen per week in de opbouw).
[variants.long_course.pattern.swim]
base = [[0, "easy", 0.4], [2, "long", 0.6]]
build = [[0, "easy", 0.25], [2, "long", 0.45], [4, "key1", 0.3]]
peak = [[0, "easy", 0.25], [2, "long", 0.45], [4, "key1", 0.3]]
taper = [[0, "easy", 0.4], [2, "long", 0.6]]
[variants.long_course.intensity]
peak = { z1 = 0.75, z2 = 0.20, z3 = 0.05 }   # TID-2: racetempo (Z2–Z3) boven Z5-werk op de lange afstand

# Signalen voor een herziening (#259). Friel koppelt de fasen aan de testen: een nieuwe
# drempel herziet het seizoen, niet alleen de trainingen.
[triggers.new_threshold]
action = "replan"
```

## Wat hier interpretatie is
- De verdeling 60/40 tussen basis en opbouw, de verdelingen per fase en het aantal harde
  dagen per fase: VS-keuzes binnen Friel's kader en TID-1..4.
- De lengtes van Friel's perioden komen uit de jaarplanner van TrainingPeaks met Friels
  periodenamen; de exacte weekaantallen van Base 1–3 en Build 1–2 in het boek zijn niet
  online geverifieerd.
