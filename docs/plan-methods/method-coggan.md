# Methode: Coggan (vermogen, sweetspot-basis)

**Kernprincipes, zoals VS ze toepast**
- **Alles op vermogen**, als percentage van je FTP, in zeven niveaus: L1 actief herstel
  (< 55 %), L2 duur (56–75 %), L3 tempo (76–90 %), L4 drempel (91–105 %), L5 VO2max
  (106–120 %), L6 anaerobe capaciteit (> 121 %), L7 neuromusculair (maximaal).
- **Sweetspot-basis**: in de basis veel werk tussen hoog tempo en laag drempel
  (~88–94 % FTP), omdat dat veel prikkel geeft voor relatief weinig vermoeidheid; ideaal
  bij weinig uren.
- In de opbouw drempel (L4) en VO2max (L5); in de piek racespecifiek.
- **FTP-test** (20 min, FTP = 95 %) aan het eind van een herstelweek, elke 4–6 weken.
- Belasting volgen met TSS en CTL (in VS: de belastingscurve).

**Doel:** de FTP en het duurvermogen op de fiets zo efficiënt mogelijk verhogen, met precies
gedoseerde trainingen.

**Voordelen**
- Objectief en precies; werkt goed binnen en buiten (Zwift, MyWhoosh).
- Sweetspot past bij weinig uren.
- De niveaus zijn de standaard in de fietswereld en in intervals.icu.

**Nadelen**
- Vraagt een vermogensmeter of slimme trainer.
- Veel sweetspot = veel middenintensiteit; zonder bewaking wordt het te veel en te weinig
  rustig (TID-1).
- Alleen fietsen.

**Voor wie:** alle niveaus met vermogensmeter, 4–15 u fietsen per week; wegwedstrijden,
tijdritten, granfondo's en het fietsdeel van triatlon.

**Bronnen:** Allen, Coggan & McGregor, *Training and Racing with a Power Meter* (3e druk,
VeloPress 2019); TrainingPeaks, "Power Training Levels" (niveaus en grenzen); KB:
`evidence-intensity-distribution` (TID-1, TID-2).

## Definitie voor de keten

Coggan is een **sportmethode** voor fietsen (en kan zelf een seizoen dragen voor een
fietsrace). Onder een andere seizoensmethode levert hij de rollen, zones en test voor de fiets.

```toml
[method]
id = "coggan"
name = { nl = "Coggan (vermogen, sweetspot)", en = "Coggan (power, sweet spot)" }
kind = ["season", "sport"]
sports = ["ride", "triathlon"]
distances = { ride = ["time_trial", "road_race", "gran_fondo", "custom"], triathlon = ["sprint", "olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [4, 15]
evidence = "C"
sport_methods = { ride = "self", run = "pyramidal", swim = "css" }
interpretation = ["season", "races", "pattern", "intensity", "hard_days.per_week", "templates.*.params"]

[season]
phases = [
  { id = "base",  maps_to = "base",  weeks = [6, 12], share = 0.55 },
  { id = "build", maps_to = "build", weeks = [4, 8],  share = 0.45 },
  { id = "peak",  maps_to = "peak",  weeks = [1, 2],  fixed = 2 },
  { id = "taper", maps_to = "taper", weeks = [1, 2] },
  { id = "race",  maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 8

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.6
recovery_in = ["base", "build"]

# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 2, default = 1 }
taper_shares = [0.6, 0.5]
race_share = 0.4
recovery_weeks = 1
[races.B]
taper_weeks = 0
week_hours_share = 0.85
easy_days_before = 2
easy_days_after = 1
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0

[intensity]
model = "coggan_ftp"
count = "time"
base  = { L1_L2 = 0.75, L3_SS = 0.20, L4_plus = 0.05 }
build = { L1_L2 = 0.78, L3_SS = 0.10, L4_plus = 0.12 }
peak  = { L1_L2 = 0.80, L3_SS = 0.08, L4_plus = 0.12 }
tolerance = 0.05
note = { nl = "In VS telt de KB-regel TID-1 (≥ 80 % onder LT1) als ondergrens voor wie > 8 u traint; bij weinig uren mag sweetspot een groter deel zijn.", en = "In VS the KB rule TID-1 (≥ 80% below LT1) counts as the lower limit for anyone training > 8 h; with few hours sweet spot may be a larger share." }
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "L4_plus"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { base = 2, build = 2, peak = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
# Interpretatie (#290): een test telt als harde dag (race_counts) en de methode test in de
# herstelweek; hooguit één test per herstelweek, zodat de week licht blijft.
recovery_tests = 1

[zones.ride]
basis = ["power", "hr"]
model = "coggan_ftp"
threshold = "ftp"
levels = { L1 = [0, 55], L2 = [56, 75], L3 = [76, 90], L4 = [91, 105], L5 = [106, 120], L6 = [121, 150] }
sweet_spot = [88, 94]                    # veelgebruikte definitie; VS-sjabloon ride_sweetspot gebruikt 88–93

[tests.ride]
day = 5                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "ride_ftp_test"
every_weeks = [4, 6]
when = "recovery"

[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
recovery = "ride_endurance"
key1 = "ride_threshold"
key2 = "ride_vo2"
brick = "ride_brick"
[roles.ride.base]
key1 = "ride_sweetspot"
key2 = "ride_tempo"
[roles.ride.peak]
key1 = "ride_threshold"
key2 = "ride_vo2"

[pattern.ride]
base = [[1, "key1"], [3, "key2"], [5, "long", 0.6], [6, "easy", 0.4]]
build = [[1, "key1"], [3, "key2"], [5, "long", 0.65], [6, "easy", 0.35]]
peak = [[1, "key1"], [3, "key2"], [5, "long", 1.0]]
recovery = [[2, "easy", 0.4], [5, "long", 0.6]]
taper = [[1, "key1"], [3, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

[addons.strength]
mode = "recommends"
reason = { nl = "Zware kracht verbetert de fietseconomie en het vermogen laat in de rit (Rønnestad).", en = "Heavy strength improves cycling economy and power late in the ride (Rønnestad)." }
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }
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
mode = "allows"
applies = ["triathlon"]

[needs]
gear = { required = ["power_meter"], optional = ["smart_trainer", "hr_strap"] }
thresholds = { required = ["ftp"], optional = ["lthr"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 1
doubles = false
strength = true
tests = true
mobility = false
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "hr_drift_high", hard = "ease", moderate = "ease", easy = "keep", kb = [] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "move"
ease_to = "easier"

# Signalen voor een herziening (#259). Coggan: een nieuwe FTP geeft nieuwe vermogensdoelen
# (zelfde opbouw). In een schema met meer sporten geldt dit alleen voor het fietsen.
[triggers.new_threshold]
action = "rerender"
metrics = ["ftp"]
```

## Wat hier interpretatie is
- Het seizoen, de verdelingen per fase en de weekpatronen. Alleen de niveaugrenzen en de
  FTP-test (95 % van 20 min) zijn letterlijk overgenomen.
- Het sweetspotbereik (88–94 % FTP) is de veelgebruikte definitie; de grenzen verschillen
  per bron.
