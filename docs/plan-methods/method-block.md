# Methode: Blokperiodisering

**Kernprincipes, zoals VS ze toepast**
- **Eén ding tegelijk**: in plaats van elke week een beetje van alles, krijgt een korte
  periode één duidelijke focus. VS gebruikt de onderzochte vorm: **één week met vijf zware
  intervalsessies**, daarna **drie weken met één zware sessie** per week en verder rustig
  duurwerk. Die cyclus van vier weken herhaalt zich in de opbouw.
- Wat niet de focus is, krijgt een **onderhoudsdosis** (bijvoorbeeld één kracht- of
  tempomoment), zodat het niet wegzakt.
- Seizoen: eerst een gewone basis (rustig + kracht), dan blokken, dan taper. De zware week
  telt als zware week; de week erna is rustig.
- Zware sessies zijn lange intervallen (zoals 4–6 x 4–8 min op het hoogste houdbare niveau).

**Doel:** een sterkere prikkel voor VO2max en drempel door zware sessies te bundelen, gevolgd
door herstel en aanpassing.

**Voordelen**
- In onderzoek (vooral fietsers) een klein tot matig voordeel op VO2max en vermogen ten
  opzichte van traditioneel verdeelde intervallen bij gelijke totale belasting.
- Duidelijk: je weet per blok waar het om gaat.
- Past goed bij een korte opbouw naar een race.

**Nadelen**
- De zware week is echt zwaar: risico op overbelasting zonder goed herstel.
- Studies zijn klein, kort (4–12 weken) en van wisselende kwaliteit.
- Minder geschikt voor beginners en voor drie sporten tegelijk (de zware week in één sport
  laat weinig ruimte voor de andere).

**Voor wie:** gevorderd en goed getraind, 6–20 u per week; fietsen (alle afstanden), lopen
5 km tot halve marathon, olympische triatlon met de zware week per sport om de beurt.

**Bronnen:** Rønnestad, Hansen & Ellefsen 2014 (Scand J Med Sci Sports 24:34–42,
doi:10.1111/j.1600-0838.2012.01485.x); Rønnestad et al. 2014 (Scand J Med Sci Sports
24:327–335, doi:10.1111/sms.12016); Mølmen, Øfsteng & Rønnestad 2019 (Open Access J Sports
Med 10:145–160, doi:10.2147/OAJSM.S180408); Issurin, *Block Periodization* (2008).

## Definitie voor de keten

```toml
[method]
id = "block"
name = { nl = "Blokperiodisering", en = "Block periodisation" }
kind = ["season"]
sports = ["ride", "run", "triathlon"]
distances = { run = ["5k", "10k", "half", "custom"], triathlon = ["sprint", "olympic", "custom"] }
level = ["advanced"]
hours = [6, 20]
evidence = "B"
sport_methods = { run = "pyramidal", ride = "coggan", swim = "css" }
interpretation = ["season.phases.base", "races", "pattern", "method.hours", "method.distances", "intensity"]

[season]
phases = [
  { id = "base",   maps_to = "base",  weeks = [4, 12], share = 0.4 },
  { id = "blocks", maps_to = "build", weeks = [4, 12], share = 0.6, cycle = ["hit_week", "after_hit", "load", "load"] },
  { id = "taper",  maps_to = "taper", weeks = [1, 2] },
  { id = "race",   maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 8
# Rønnestad 2014 (12 wk): elke 4e week 5 HIT-sessies, daarna 3 weken 1 HIT-sessie.
# VS begint de blokken met de HIT-week en laat er een rustige week op volgen (interpretatie).
week_kinds = { hit_week = { hard_sessions = 5, hours_share = 0.9 }, after_hit = { kind = "recovery" } }

[season.rhythm]
options = ["block"]                       # eigen ritme: HIT-week + 3 weken met 1 HIT
default = "block"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.65
recovery_in = ["base"]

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
count = "sessions"
base  = { z1 = 0.85, z2 = 0.10, z3 = 0.05 }
hit_week = { z1 = 0.45, z2 = 0.0, z3 = 0.55 }   # 5 HIT van ~9–11 sessies (interpretatie)
load  = { z1 = 0.85, z2 = 0.05, z3 = 0.10 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "sessions"                              # time or sessions
denominator = "sessions"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { base = 1, hit_week = 5, load = 1, recovery = 0, taper = 1, race = 0 }
min_gap_h = 24                           # alleen in de HIT-week; anders 48
min_gap_h_normal = 48
across_sports = true
strength_counts = true
race_counts = true

[pattern.ride]
base = [[1, "key1"], [3, "easy", 0.3], [5, "long", 0.7]]
hit_week = [[0, "key1"], [1, "key1"], [3, "key1"], [4, "key1"], [6, "key1"], [2, "easy", 0.5], [5, "easy", 0.5]]
load = [[1, "key1"], [3, "easy", 0.3], [5, "long", 0.7]]
recovery = [[2, "easy", 0.4], [5, "long", 0.6]]
taper = [[1, "key1"], [3, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]
[pattern.run]
base = [[1, "key1"], [3, "easy", 0.3], [6, "long", 0.45]]
hit_week = [[0, "key1"], [1, "key1"], [3, "key1"], [4, "key1"], [6, "key1"], [2, "easy", 0.5], [5, "easy", 0.5]]
load = [[1, "key1"], [3, "easy", 0.3], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]

# Rollen komen van de sportmethode; in de blokken is key1 altijd de VO2max-sessie.
[roles.run.hit_week]
key1 = "run_vo2"
[roles.ride.hit_week]
key1 = "ride_vo2"
[roles.run.load]
key1 = "run_vo2"
[roles.ride.load]
key1 = "ride_vo2"

[addons.strength]
mode = "recommends"
reason = { nl = "Onderhoud: 1x per week; in de HIT-week geen zware kracht.", en = "Maintenance: once a week; no heavy strength in the HIT week." }
per_week = { base = 2, hit_week = 0, load = 1 }
phases = { base = ["strength_mt_a", "strength_mt_b"], load = ["strength_sm"] }
stop_days_before_A = 10                   # STR-1: geen kracht in de laatste 10 dagen voor een A-wedstrijd
[addons.core]
mode = "allows"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "recommends"
when = "after_recovery"                  # test na de rustige week die op een HIT-week volgt
[addons.doubles]
mode = "allows"
[addons.bricks]
day = 5                                  # zaterdag, zoals de planbouwer nu
mode = "allows"
applies = ["triathlon"]
# Nog niet in VS (open punt): bij triatlon krijgt per cyclus één sport de HIT-week; de andere
# twee houden onderhoud. Tot dan krijgen alle sporten in de HIT-week hun HIT-sessies.

[needs]
gear = { required = ["hr_strap"], optional = ["power_meter"] }
thresholds = { required = ["lthr"], optional = ["ftp"] }
data = []

[defaults]
rhythm = "block"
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
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
# Interpretatie: in de HIT-week schuift een gemiste zware sessie hooguit één dag; bij twee
# slechte signalen op rij stopt de HIT-week en wordt de rest rustig.
hit_week_abort = { signals_in_a_row = 2, rest_of_week = "easy" }
missed_key = "move"
ease_to = "easier"
```

## Wat hier interpretatie is
- De basis vóór de blokken, de rustige week na de HIT-week, de taper, de rotatie per sport
  bij triatlon en de afbreekregel. De bronnen beschrijven de 1 + 3-cyclus bij fietsers.
- Blokperiodisering is hier alleen een seizoensmethode; de sportmethode levert de
  sjablonen (VO2max-sessies) en de zones.
