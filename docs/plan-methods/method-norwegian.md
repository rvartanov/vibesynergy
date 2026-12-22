# Methode: Noorse methode (dubbele drempel, op lactaat)

**Kernprincipes, zoals VS ze toepast**
- **Veel drempelwerk, net onder de drempel**: twee keer per week een **dubbele drempeldag**
  (ochtend en avond een drempelsessie), plus één korte zware sessie (VO2max of heuvels) per
  week. Al het andere is rustig.
- **Gestuurd op lactaat** in plaats van op tempo: de drempelsessies blijven tussen ongeveer
  2 en 4,5 mmol/L (ochtend langere herhalingen aan de lage kant, avond kortere aan de hoge
  kant). Zonder lactaatmeter stuurt VS op hartslag en tempo net onder de drempel
  (Friel Z4) en op gevoel: "het moet kunnen, niet moeten".
- **Intervallen, geen tempoduurlopen**: korte rust houdt de snelheid hoog bij een lage
  metabole belasting, zodat je de volgende dag weer kunt.
- Seizoen zoals Friel, maar de drempeldagen lopen het hele jaar door; de taper houdt de
  drempelsessies, met minder volume.

**Doel:** zoveel mogelijk tijd rond de drempel opbouwen zonder de vermoeidheid van zware
intervallen, zodat de drempel en de loopeconomie stijgen.

**Voordelen**
- Bij topatleten (1500 m tot marathon, ook triatlon) zeer succesvol.
- Drempelwerk herstelt sneller dan VO2max-werk: meer kwaliteit per week.
- Objectief te sturen met lactaat.

**Nadelen**
- Ontwikkeld voor topsporters met veel uren (150–180 km lopen per week) en twee sessies per
  dag; voor recreanten met weinig uren is het niet onderzocht.
- Vraagt een lactaatmeter en discipline (te hard = de methode werkt niet).
- Dubbele dagen vragen tijd; weinig wetenschappelijk bewijs buiten beschrijvingen van
  topsporters.

**Voor wie:** gevorderd en ervaren, ≥ 8 u per week en tijd voor twee sessies op een dag;
lopen 5 km tot marathon, fietsen, olympische en halve triatlon. Niet voor beginners.

**Bronnen:** Casado, Foster, Bakken & Tjelta 2023 (Int J Environ Res Public Health
20:3782, doi:10.3390/ijerph20053782); Tjelta 2019 (Int J Sports Sci Coach 14:694–700,
"Three Norwegian brothers all European 1500 m champions: what is the secret?"; jaargang en pagina's niet geverifieerd); Casado et al.
2022 (IJSPP 17:820–833); 8020endurance.com, "Understanding your Norwegian training
triathlon plan" (dubbele dagen: ≥ 4 u ertussen, zwaarste eerst).

## Definitie voor de keten

```toml
[method]
id = "norwegian"
name = { nl = "Noorse methode (dubbele drempel)", en = "Norwegian method (double threshold)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride"]
distances = { run = ["5k", "10k", "half", "marathon", "custom"], triathlon = ["olympic", "middle", "custom"] }
level = ["advanced"]
hours = [8, 25]                          # interpretatie; de bron beschrijft topsporters
evidence = "C"
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season", "races", "pattern", "roles", "method.hours", "templates.*.params", "zones.*.fallback", "method.distances.triathlon"]

[season]
phases = [
  { id = "base",  maps_to = "base",  weeks = [6, 16], share = 0.5 },
  { id = "build", maps_to = "build", weeks = [6, 12], share = 0.5 },
  { id = "taper", maps_to = "taper", weeks = [1, 2] },
  { id = "race",  maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 10

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.7
recovery_in = ["base", "build"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 2, default = 1 }
taper_shares = [0.6, 0.5]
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
# Casado 2023: 3–4 drempelsessies (LGTIT) + 1 VO2max-sessie per week, verder laag. In tijd
# is dat piramidaal: veel z1, duidelijk z2, weinig z3. Getallen = interpretatie.
base  = { z1 = 0.78, z2 = 0.20, z3 = 0.02 }
build = { z1 = 0.75, z2 = 0.20, z3 = 0.05 }
taper = { z1 = 0.75, z2 = 0.20, z3 = 0.05 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 5, pct_lthr = 100, pct_ftp = 100 }   # above LT2 (its sub-threshold work is z2); a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart
[variety]                                 # the plan audit (#811)
repeat = true                            # dezelfde drempelsessies elke week; de vooruitgang zit in tempo en herstel, niet in de opzet

[hard_days]
# Een dubbele drempeldag telt als één harde dag; de VO2max/heuvelsessie als tweede.
per_week = { base = 2, build = 3, recovery = 1, taper = 2, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true

[zones.run]
basis = ["lactate", "hr", "pace"]
model = "lactate"
threshold = "lthr"
targets = { am = [2.0, 3.0], pm = [3.0, 4.0], range = [2.0, 4.5] }   # mmol/L; Casado 2023 (2–4,5), Tjelta 2019 (am lager, pm hoger)
fallback = { am = { lthr_pct = [92, 96] }, pm = { lthr_pct = [95, 99] } }   # zonder meter: interpretatie (Friel Z3-top/Z4)
[zones.ride]
basis = ["lactate", "power", "hr"]
model = "lactate"
threshold = "ftp"
targets = { am = [2.0, 3.0], pm = [3.0, 4.0] }
fallback = { am = { ftp_pct = [85, 92] }, pm = { ftp_pct = [90, 97] } }   # interpretatie
[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "nor_lactate_step"
every_weeks = [4, 8]
when = "recovery"
needs = ["lactate_meter"]
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"
every_weeks = [6, 8]
when = "recovery"

[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "nor_threshold_long"
key2 = "nor_threshold_short"
key3 = "nor_hills"
recovery = "run_recovery"
brick = "run_brick"
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "nor_ride_threshold"
key2 = "nor_ride_threshold"
key3 = "ride_vo2"

[pattern.run]
# Tjelta 2019: di en do dubbele drempel, za heuvels/VO2max, zo lange duurloop.
base = [{ day = 1, role = "key1", slot = "am" }, { day = 1, role = "easy", share = 0.12, slot = "pm" }, [2, "easy", 0.2], { day = 3, role = "key1", slot = "am" }, [4, "easy", 0.18], [6, "long", 0.4]]
build = [{ day = 1, role = "key1", slot = "am" }, { day = 1, role = "key2", slot = "pm" }, [2, "easy", 0.2], { day = 3, role = "key1", slot = "am" }, { day = 3, role = "key2", slot = "pm" }, [5, "key3"], [6, "long", 0.45]]
recovery = [[1, "key1"], [3, "easy", 0.4], [6, "easy", 0.6]]
taper = [[1, "key1"], [2, "easy", 0.5], [3, "key2"], [5, "easy", 0.5]]
race = [[1, "key2"], [3, "easy"]]
[pattern.ride]
base = [[2, "key1"], [5, "long", 1.0]]
build = [{ day = 2, role = "key1", slot = "am" }, { day = 2, role = "key2", slot = "pm" }, [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "key1"], [5, "easy", 1.0]]
race = [[1, "easy"]]

[addons.strength]
mode = "allows"
per_week = { base = 2, build = 1 }
days = [1, 3]
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "recommends"
[addons.doubles]
mode = "includes"
reason = { nl = "De dubbele drempeldag is de kern van de methode.", en = "The double threshold day is the core of the method." }
min_gap_h = 4                            # 8020endurance.com: ≥ 4 u tussen twee sessies
[addons.lactate_testing]
mode = "recommends"
reason = { nl = "Lactaat meten (elke 1–3 herhalingen) houdt de drempelsessies in het goede bereik; zonder meter stuurt VS op hartslag, tempo en gevoel.", en = "Measuring lactate (every 1–3 repetitions) keeps the threshold sessions in the right range; without a meter VS steers by heart rate, pace and feel." }
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "allows"
applies = ["triathlon"]
[addons.strides]
mode = "recommends"
[addons.race_pace_blocks]
mode = "allows"

[needs]
gear = { required = ["hr_strap"], optional = ["lactate_meter", "power_meter", "hills"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css", "lt1"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 1
doubles = true
strength = false
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "lactate_high", hard = "ease", moderate = "keep", easy = "keep", kb = [] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
# Interpretatie: bij twijfel valt eerst de avondsessie (pm) van een dubbele dag; de ochtend blijft.
drop_first = "key2"
missed_key = "drop"
ease_to = "easier"

[templates.nor_threshold_long]
sport = "run"
structure = "intervals"
name = { nl = "Drempel lang {reps}x{work_min}'", en = "Threshold long {reps}x{work_min}'" }
purpose = { nl = "Ochtenddrempel: langere herhalingen aan de lage kant van de drempel.", en = "Morning threshold: longer reps at the low end." }
cue = { nl = "Lactaat 2–3 mmol/L; zonder meter: net onder de drempel, rustige ademhaling. Het moet kunnen, niet moeten.", en = "Lactate 2–3 mmol/L; without a meter just below threshold." }
phases = ["base", "build", "peak", "taper"]
load = "hard"
params = { reps = 5, work_min = 6, rest_min = 1, low = 92, high = 96 }   # Tjelta 2019: ochtend o.a. 5x6' / 5x2000 m; rust ~1'
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.nor_threshold_long.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct", lactate = [2.0, 3.0] }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.nor_threshold_short]
sport = "run"
structure = "intervals"
name = { nl = "Drempel kort {reps}x{work_min}'", en = "Threshold short {reps}x{work_min}'" }
purpose = { nl = "Avonddrempel: kortere herhalingen aan de hoge kant van de drempel.", en = "Evening threshold: shorter reps at the high end." }
cue = { nl = "Lactaat 3–4 mmol/L; zonder meter: rond de drempel, gelijkmatig. Nooit voluit.", en = "Lactate 3–4 mmol/L; never all out." }
phases = ["build", "peak", "taper"]
load = "hard"
params = { reps = 10, work_min = 3, rest_min = 1, low = 95, high = 99 }   # Tjelta 2019: avond o.a. 10x1000 m / 25x400 m; omgezet naar tijd (interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.nor_threshold_short.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct", lactate = [3.0, 4.0] }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.nor_hills]
sport = "run"
structure = "intervals"
name = { nl = "Heuvelsprints {reps}x{work_min}'", en = "Hill reps {reps}x{work_min}'" }
purpose = { nl = "De wekelijkse zware sessie boven de drempel, bergop.", en = "The weekly session above threshold, uphill." }
cue = { nl = "Bergop krachtig; terug dribbelen. Alleen bij goed herstel.", en = "Strong uphill; jog back." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 20, work_min = 0.6, rest_min = 1, low = 100, high = 110 }   # Tjelta 2019: zaterdag o.a. 20x200 m heuvel; tijd = interpretatie
easier = "run_strides"
[templates.nor_hills.steps]
warmup = { minutes = 20, hr_zone = [1, 2] }
work = { target = "lthr_pct", cue = { nl = "Bergop", en = "Uphill" } }
recovery = { hr_zone = [1], cue = { nl = "Terug", en = "Back down" } }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.nor_ride_threshold]
structure = "intervals"
name = { nl = "Drempel fiets {reps}x{work_min}'", en = "Threshold ride {reps}x{work_min}'" }
purpose = { nl = "Drempel op de fiets onder lactaatcontrole.", en = "Bike threshold under lactate control." }
cue = { nl = "Lactaat 2–3,5 mmol/L; zonder meter net onder FTP. Gelijkmatig.", en = "Lactate 2–3.5 mmol/L; without a meter just under FTP." }
phases = ["base", "build", "peak", "taper"]
load = "hard"
params = { reps = 5, work_min = 8 }      # interpretatie
easier = "ride_endurance"
kb_rules = ["TID-4"]
[templates.nor_ride_threshold.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [85, 95] }
work = { ftp_pct = [85, 95], lactate = [2.0, 3.5] }
recovery = { minutes = 2, ftp_pct = [50] }
cooldown = { minutes = 10, ftp_pct = [50, 60] }

[templates.nor_lactate_step]
sport = "run"
structure = "intervals"
name = { nl = "Lactaattrappentest {reps}x{work_min}'", en = "Lactate step test {reps}x{work_min}'" }
purpose = { nl = "Per trap tempo, hartslag en lactaat: waar liggen 2, 3 en 4 mmol/L.", en = "Pace, HR and lactate per step." }
cue = { nl = "Elke trap iets sneller; na elke trap een druppel bloed meten. Stop boven 4 mmol/L.", en = "Each step a bit faster; measure after each step; stop above 4 mmol/L." }
phases = ["test"]
load = "hard"
params = { reps = 5, work_min = 5, rest_min = 1, low = 85, high = 102 }   # interpretatie
# evaluatie (beschrijving, nog niet door VS berekend): { lactate_points = [2.0, 3.0, 4.0] }
[templates.nor_lactate_step.steps]
warmup = { minutes = 15, hr_zone = [1] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1], cue = { nl = "Lactaat meten", en = "Measure lactate" } }
cooldown = { minutes = 10, hr_zone = [1] }

# Signalen voor een herziening (#259). Noorse methode: lactaat boven de bovengrens van de
# drempelsessies = de drempelintensiteit omlaag. VS heeft nog geen lactaatwaarden; tot die
# er zijn staat dit signaal uit en noemt VS het.
[triggers.lactate_high]
kind = "lactate"
action = "tune"
above_mmol = 4.5
```

## Wat hier interpretatie is
- De vertaling naar recreanten (uren, aantal dubbele dagen in de basis), het seizoen, de
  taper en de fallback zonder lactaatmeter. De bron beschrijft topsporters met 150–180 km
  per week.
- Herhalingen in afstanden (2000 m, 1000 m, 400 m, 200 m) zijn omgezet naar tijd.
- De triatlonvariant (bekend van Noorse toptriatleten) is niet in vakliteratuur beschreven;
  VS past alleen het loop- en fietsdeel toe, zwemmen volgt CSS.
- De lactaattrappentest is een algemene praktijk, niet uit de genoemde bronnen.
