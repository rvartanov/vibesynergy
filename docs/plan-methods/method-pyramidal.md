# Methode: Piramidaal

**Kernprincipes, zoals VS ze toepast**
- **Van veel naar weinig**: het meeste werk is rustig (Z1–Z2), minder werk rond de drempel
  (tempo, sweetspot, drempelintervallen) en het minste boven de drempel.
- **Drempelwerk is de kwaliteitssessie** in basis en opbouw; korte zware intervallen komen
  pas in de laatste weken voor de race. Zo schuift de week van piramidaal naar
  gepolariseerd richting de race (zoals bij topsporters beschreven).
- Seizoen, ritme en taper zoals Friel; harde dagen hooguit 2 per week, ≥ 48 u ertussen.
- **Zones** op LTHR (hartslag), FTP (vermogen) en CSS (zwemmen).

**Doel:** een groot aeroob fundament en een hoge drempel, met racespecifiek werk dat goed
past bij lange afstanden.

**Voordelen**
- Zo trainen de meeste goede duursporters echt (vooral marathon en lange afstanden).
- Drempelwerk is minder zwaar dan VO2max-werk: sneller herstel, meer kwaliteit per week.
- Past goed bij racetempo voor halve en hele triatlon en marathon.

**Nadelen**
- Het middengebied kan uitgroeien tot te veel "grijs" werk als niet wordt bewaakt dat
  ≥ 80 % rustig blijft.
- In onderzoek een iets kleiner effect op VO2max dan gepolariseerd (klein verschil).

**Voor wie:** beginner tot gevorderd, 4–20 u per week; alle loopafstanden, alle
triatlonafstanden; vooral marathon, halve en hele triatlon.

**Bronnen:** Stöggl & Sperlich 2015 (Front Physiol, doi:10.3389/fphys.2015.00295); Casado
et al. 2022 (IJSPP 17:820–833, doi:10.1123/ijspp.2021-0435); Filipas et al. 2022 (Scand J
Med Sci Sports 32:498–511); KB: `evidence-intensity-distribution`.

## Definitie voor de keten

```toml
[method]
id = "pyramidal"
name = { nl = "Piramidaal", en = "Pyramidal" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride", "swim"]
distances = { run = ["5k", "10k", "half", "marathon", "ultra", "custom"], triathlon = ["super_sprint", "sprint", "olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [4, 20]
evidence = "B"
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season", "pattern", "roles", "intensity", "method.hours"]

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
count = "time"
# Piramidaal: z1 > z2 > z3. Casado 2022 / Filipas 2022: piramidaal in de voorbereiding,
# richting gepolariseerd in de wedstrijdperiode. Getallen = interpretatie (TID-1: z1 ≥ 80 %).
base  = { z1 = 0.80, z2 = 0.15, z3 = 0.05 }
build = { z1 = 0.80, z2 = 0.13, z3 = 0.07 }
peak  = { z1 = 0.80, z2 = 0.08, z3 = 0.12 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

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
every_weeks = [4, 8]
when = "recovery"
[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"
every_weeks = [4, 8]
when = "recovery"

[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "run_threshold"
key2 = "run_tempo"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.base]
key1 = "run_tempo"
[roles.run.peak]
key2 = "run_vo2"                         # richting gepolariseerd vlak voor de race
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "ride_sweetspot"
key2 = "ride_tempo"
[roles.ride.peak]
key2 = "ride_vo2"

[pattern.run]
base = [[1, "key1"], [3, "easy", 0.3], [6, "long", 0.5]]
build = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
peak = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
base = [[2, "key2"], [5, "long", 1.0]]
build = [[2, "key1"], [5, "long", 1.0]]
peak = [[2, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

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
mode = "allows"
[addons.race_pace_blocks]
mode = "recommends"
phases = ["peak"]                        # TID-2

[needs]
gear = { required = ["hr_strap"], optional = ["power_meter"] }
thresholds = { required = ["lthr"], optional = ["ftp", "css"] }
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
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "move"
ease_to = "easier"
```

## Wat hier interpretatie is
- De percentages per fase (de bron noemt alleen de vorm z1 > z2 > z3 en de verschuiving
  naar gepolariseerd), de seizoensopbouw en de weekpatronen.
