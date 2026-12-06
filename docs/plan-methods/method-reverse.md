# Methode: Omgekeerde periodisering

**Kernprincipes, zoals VS ze toepast**
- **Eerst snelheid, dan volume**: het seizoen begint met korte, zware sessies bij weinig
  uren (intensiteitsblok) en eindigt met lange, racespecifieke duur (volumeblok), dicht bij
  de race.
- Het weekvolume **stijgt** naar de race toe; de intensiteit wordt juist meer racetempo.
- Taper van 2 weken. Ritme 3:1 of 2:1.
- Zones op LTHR (hartslag), FTP (vermogen), CSS (zwemmen).

**Doel:** in de winter (of bij weinig tijd) snelheid en drempel opbouwen, en het lange,
specifieke werk zo dicht mogelijk bij een lange race leggen.

**Voordelen**
- Past bij een seizoen met weinig tijd of slecht weer aan het begin en meer tijd later.
- Het racespecifieke duurwerk ligt vlak voor de lange race.
- In één studie hielden recreanten zich beter aan het plan.

**Nadelen**
- Onderzoek laat **geen voordeel** zien boven traditionele of blokperiodisering.
- Zwaar werk vroeg in het seizoen, met minder fundament: meer risico voor beginners.
- Weinig beschreven in de methodeboeken.

**Voor wie:** ervaren recreant, 5–15 u per week; halve en hele triatlon, marathon en ultra.
Een alternatief, niet de standaard.

**Bronnen:** González-Ravé et al. 2022 (Sports Med Open 8:56, doi:10.1186/s40798-022-00445-8);
Clemente-Suárez & Ramos-Campo 2019 (Int J Environ Res Public Health 16:2807,
doi:10.3390/ijerph16152807; 4 wk intensiteit + 4 wk volume + 2 wk taper bij
amateurtriatleten); Bradbury et al. 2020 (J Strength Cond Res 34:1345–1353); Clemente-Suárez
et al. 2021 (Int J Environ Res Public Health 18:12973, therapietrouw).

## Definitie voor de keten

```toml
[method]
id = "reverse"
name = { nl = "Omgekeerde periodisering", en = "Reverse periodisation" }
kind = ["season"]
sports = ["run", "triathlon"]
distances = { run = ["marathon", "ultra", "custom"], triathlon = ["middle", "full", "custom"] }
level = ["intermediate", "advanced"]
hours = [5, 15]
evidence = "C"
sport_methods = { run = "pyramidal", ride = "coggan", swim = "css" }
interpretation = ["season.phases.weeks", "races", "pattern", "intensity", "method.distances", "hard_days"]

[season]
# Clemente-Suárez 2019: 4 wk intensiteit, 4 wk volume, 2 wk taper. Voor een langer seizoen
# rekt VS beide blokken op met dezelfde verhouding (interpretatie).
phases = [
  { id = "intensity", maps_to = "build", weeks = [4, 12], share = 0.5 },
  { id = "volume",    maps_to = "base",  weeks = [4, 12], share = 0.5, limits_as = "peak" },  # de lange sessies volgen hier de grenzen van de piek (#290, interpretatie)
  { id = "taper",     maps_to = "taper", weeks = [2, 2] },
  { id = "race",      maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 10
hours_curve = "rising"                   # uren stijgen van het intensiteitsblok naar het volumeblok

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
recovery_share = 0.65
recovery_in = ["intensity", "volume"]

[races.A]
taper_weeks = { min = 2, max = 2, default = 2 }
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
model = "3zone"
count = "time"
intensity = { z1 = 0.75, z2 = 0.10, z3 = 0.15 }
volume = { z1 = 0.80, z2 = 0.17, z3 = 0.03 }   # racetempo (z2) voor de lange afstand
tolerance = 0.05

[hard_days]
per_week = { intensity = 2, volume = 2, recovery = 0, taper = 1, race = 0 }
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

[pattern.run]
intensity = [[1, "key1"], [3, "easy", 0.4], [4, "key2"], [6, "easy", 0.6]]
volume = [[1, "key2"], [3, "easy", 0.25], [6, "long", 0.55]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key2"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
intensity = [[2, "key1"], [5, "easy", 1.0]]
volume = [[2, "key2"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

[roles.run.intensity]
key1 = "run_vo2"
key2 = "run_threshold"
[roles.run.volume]
key2 = "run_mp"
long = "run_long"
[roles.ride.intensity]
key1 = "ride_vo2"
[roles.ride.volume]
key2 = "ride_tempo"
long = "ride_endurance"

[addons.strength]
mode = "recommends"
phases = { intensity = ["strength_ms"], volume = ["strength_sm"] }   # Clemente-Suárez 2019: sprongkracht verbeterde meer bij omgekeerd
per_week = { intensity = 2, volume = 1 }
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
phases = ["volume"]
[addons.race_pace_blocks]
mode = "includes"
phases = ["volume"]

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
missed_key = "drop"
ease_to = "easier"
```

## Wat hier interpretatie is
- Alles boven de 4 + 4 + 2 weken uit de studie: de oprekking voor een langer seizoen, de
  weekpatronen, de verdelingen en de keuze voor lange afstanden.
- Advies: in de builder tonen met de waarschuwing dat onderzoek geen voordeel laat zien.
