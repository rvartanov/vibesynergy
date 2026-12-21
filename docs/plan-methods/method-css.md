# Methode: CSS-zwemmen (Swim Smooth)

**Kernprincipes, zoals VS ze toepast**
- **Eén getal, CSS** (critical swim speed): het tempo per 100 m dat je ongeveer 1500 m
  voluit kunt houden, uit een 400 m- en een 200 m-tijdzwem:
  CSS = (400 − 200) / (t400 − t200).
- **Alle zwemtempo's rond CSS**: rustig = CSS + 8–10 s per 100 m, steady = CSS + 6 s,
  drempel = op CSS.
- **Drie zwembeurten per week**: een aerobe (steady), een techniek- en herstelsessie
  (rustig) en een drempelsessie (op CSS). Bij twee zwembeurten valt de steady-sessie samen
  met de drempelsessie.
- **Opnieuw testen elke 6–8 weken.** Verwacht 0,3–0,5 s per 100 m per week vooruitgang en
  een plateau na 8–12 weken; een gemiste week kost ongeveer 1 s per 100 m.
- Techniek met één focus per week (zoals nu al in VS: SWIMTECH-1).

**Doel:** sneller zwemmen over 750 m tot 5 km door gericht drempelwerk en een tempo dat
precies past bij je niveau.

**Voordelen**
- Eenvoudige test, geen hartslag nodig (die is in het water onbetrouwbaar).
- Tempo's die meegroeien met je CSS.
- Past bij triatlon en open water.

**Nadelen**
- Vraagt een zwembad met tijdsmeting voor test en sets.
- CSS ligt iets boven het echte drempeltempo; lange sets op CSS kunnen te zwaar zijn
  (daarom CSS + 2–5 s voor lange sets, SWIM-4).
- Techniek blijft de beperkende factor voor beginners; CSS-werk helpt dan minder.

**Voor wie:** alle niveaus met basis-techniek, 2–4 zwembeurten per week; zwemmen 750 m tot
5 km en het zwemdeel van alle triatlonafstanden.

**Bronnen:** Newsome & Young, *Swim Smooth* (Wiley 2012); Swim Smooth blog, "Understanding
training zones" (CSS + 6 s steady, CSS + 8–10 s rustig, retest 6–8 weken, 3 sessies);
Swim Smooth CSS-calculator; KB: `swim-technique-drills`, `swim-data-quality`.

## Definitie voor de keten

CSS is een **sportmethode** voor zwemmen. Voor een zwemrace als A-race kan hij ook het
seizoen dragen.

```toml
[method]
id = "css"
name = { nl = "CSS-zwemmen (Swim Smooth)", en = "CSS swimming (Swim Smooth)" }
kind = ["season", "sport"]
sports = ["swim", "triathlon"]
distances = { swim = ["750m", "1500m", "3800m", "5k", "custom"], triathlon = ["super_sprint", "sprint", "olympic", "middle", "full", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [2, 8]
evidence = "C"
sport_methods = { swim = "self" }
interpretation = ["season", "races", "pattern", "intensity", "templates.*.params"]

[season]
phases = [
  { id = "base",  maps_to = "base",  weeks = [4, 12], share = 0.5 },
  { id = "build", maps_to = "build", weeks = [4, 12], share = 0.5 },
  { id = "taper", maps_to = "taper", weeks = [1, 2] },
  { id = "race",  maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 6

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
taper_weeks = 0
week_hours_share = 0.85
easy_days_before = 1
easy_days_after = 1
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0

[intensity]
model = "css"
count = "sessions"
base = { easy = 0.34, steady = 0.33, css = 0.33 }    # Swim Smooth: 3 sessies, één van elk
build = { easy = 0.34, steady = 0.33, css = 0.33 }
tolerance = 0.1
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "css"                            # the class that is checked: its key in the split tables
unit = "sessions"                              # time or sessions
denominator = "sessions"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { base = 1, build = 1, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
# Interpretatie (#290): een test telt als harde dag (race_counts) en de methode test in de
# herstelweek; hooguit één test per herstelweek, zodat de week licht blijft.
recovery_tests = 1

[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"
offsets = { easy = [8, 10], steady = [6, 6], threshold = [0, 0], long_threshold = [2, 5] }   # s/100 m boven CSS; long_threshold uit SWIM-4
garmin_words = { Licht = "easy", Middel = "moderate", Zwaar = "hard" }

[tests.swim]
day = 2                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "swim_css_test"
every_weeks = [6, 8]                     # Swim Smooth
when = "recovery"
expect = { gain_s_per_100_per_week = [0.3, 0.5], plateau_weeks = [8, 12], missed_week_loss_s = 1 }

[roles.swim]
easy = "swim_technique"
steady = "swim_steady"
key1 = "swim_css"
long = "swim_long"                       # #285: de lange zwemtraining (was swim_endurance)
[roles.swim.base]
key1 = "swim_steady"

# De zwemtrainingen delen de zwemuren van de week (het derde getal, #285), binnen
# [limits.swim.*] van season-method; zonder getal houdt een training haar eigen lengte.
# De verdeling is interpretatie van VS.
[pattern.swim]
base = [[0, "easy", 0.3], [2, "steady", 0.4], [4, "key1", 0.3]]
build = [[0, "easy", 0.3], [2, "steady", 0.4], [4, "key1", 0.3]]
peak = [[0, "easy", 0.3], [2, "steady", 0.4], [4, "key1", 0.3]]   # #285: ontbrak; een seizoensmethode met een piekfase kreeg daar geen zwemtrainingen
recovery = [[0, "easy"], [3, "steady"]]
taper = [[0, "easy", 0.5], [3, "key1", 0.5]]
race = [[0, "easy"]]
# Bij te weinig zwemuren voor drie beurten valt de steady-sessie eerst weg (interpretatie);
# de season engine laat een rij weg zoals nu met kracht en testen (_sessions).
drop_order = ["steady", "easy"]

# Lange afstand (#285): de steady-training wordt de lange zwemtraining, die opbouwt tot
# ongeveer de wedstrijdafstand ([limits.swim.long] van season-method). Interpretatie van VS.
[variants.long_course]
applies = { triathlon = ["middle", "full"], swim = ["3800m", "5k"] }
[variants.long_course.pattern.swim]
base = [[0, "easy", 0.25], [2, "long", 0.45], [4, "key1", 0.3]]
build = [[0, "easy", 0.25], [2, "long", 0.45], [4, "key1", 0.3]]
peak = [[0, "easy", 0.25], [2, "long", 0.45], [4, "key1", 0.3]]
taper = [[0, "easy", 0.4], [3, "long", 0.6]]

[addons.open_water]
mode = "recommends"
applies = ["triathlon"]
reason = { nl = "Voor triatlon: oriënteren, kijken en starten in open water (SWIMTECH-3).", en = "For triathlon: sighting, looking and starting in open water (SWIMTECH-3)." }
[addons.strength]
mode = "allows"
[addons.core]
mode = "allows"
[addons.mobility]
mode = "recommends"
reason = { nl = "Beweeglijke bovenrug en schouders helpen de zwemslag (mobility_thoracic).", en = "A mobile upper back and shoulders help the swim stroke (mobility_thoracic)." }
[addons.tests]
mode = "includes"
reason = { nl = "Elke 6–8 weken een CSS-test; de tempo's volgen je CSS.", en = "A CSS test every 6–8 weeks; the paces follow your CSS." }
[addons.doubles]
mode = "allows"

[needs]
gear = { required = ["pool"], optional = [] }
thresholds = { required = ["css"], optional = [] }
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
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = ["SWIM-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
]
missed_key = "drop"
ease_to = "easier"
# Swim Smooth: een gemiste week → CSS ~1 s/100 m langzamer aannemen voor de volgende sets.
missed_week = { css_offset_add = 1 }
# Nieuwe CSS pas overnemen na controle van de lap-data (SWIMDQ-1).
new_threshold_check = ["SWIMDQ-1"]

# Signalen voor een herziening (#259). CSS: een nieuwe CSS geeft nieuwe zwemsets (zelfde
# opbouw, nieuwe tijden). In een schema met meer sporten geldt dit alleen voor het zwemmen.
[triggers.new_threshold]
action = "rerender"
metrics = ["css"]
```

## Wat hier interpretatie is
- Het seizoen voor een zwemrace, de weekpatronen, de verdeling bij twee beurten per week en
  de lengtes van de sets (de zwemsjablonen in `workout-method`).
- De verwachte vooruitgang is van Swim Smooth; VS gebruikt die alleen als uitleg bij een
  test, niet om een CSS te voorspellen.
