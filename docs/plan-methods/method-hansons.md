# Methode: Hansons (cumulatieve vermoeidheid)

**Kernprincipes, zoals VS ze toepast**
- **Cumulatieve vermoeidheid**: je loopt 6 dagen per week en herstelt nooit helemaal; zo
  leer je lopen op vermoeide benen, zoals in de laatste kilometers van de marathon.
- **Drie sleutelsessies per week (SOS)**: **snelheid** (korte intervallen op 5–10 km-tempo)
  in de eerste helft, daarna **kracht** (langere herhalingen net sneller dan
  marathontempo), plus elke week een **tempoloop op doelmarathontempo** en een **lange
  duurloop** van hooguit ~16 mijl (~26 km) en hooguit 25–30 % van het weekvolume.
- De rustige dagen zijn echt rustig; ze vullen het volume.
- 18 weken naar de marathon, taper van ~10 dagen.

**Doel:** een marathon op het doeltempo lopen door veel volume en vaste sleutelsessies, met
kortere lange duurlopen en minder risico.

**Voordelen**
- Kortere lange duurloop: minder blessurerisico en sneller herstel.
- Veel tijd op doelmarathontempo.
- Duidelijk weekritme.

**Nadelen**
- 6 loopdagen per week: veel tijd en weinig ruimte voor andere sporten.
- Je voelt je vaak moe; dat is bedoeld, maar vraagt goed onderscheid tussen moe en
  overbelast.
- Alleen voor de (halve) marathon op de weg.

**Voor wie:** beginner (met loopervaring) tot gevorderd, 5–10 u lopen per week; halve en
hele marathon op de weg.

**Bronnen:** Humphrey, Hanson & Hanson, *Hansons Marathon Method* (2e druk, VeloPress 2016);
*Hansons Half-Marathon Method* (2014); lukehumphreyrunning.com (cumulatieve vermoeidheid).

## Definitie voor de keten

```toml
[method]
id = "hansons"
name = { nl = "Hansons (cumulatieve vermoeidheid)", en = "Hansons (cumulative fatigue)" }
kind = ["season", "sport"]
sports = ["run"]
distances = { run = ["half", "marathon"] }
level = ["beginner", "intermediate", "advanced"]
hours = [5, 10]
evidence = "D"
sport_methods = { run = "self" }
interpretation = ["season.phases", "races", "pattern", "templates.*.params", "intensity", "season.rhythm"]

[season]
# Hansons: 18 weken; snelheid in de eerste helft, kracht in de tweede; tempo de hele tijd.
phases = [
  { id = "easy_start", maps_to = "base",  weeks = [0, 5], share = 0.2, level = ["beginner"] },
  { id = "speed",      maps_to = "build", weeks = [4, 6], share = 0.35 },
  { id = "strength",   maps_to = "peak",  weeks = [6, 10], share = 0.45 },
  { id = "taper",      maps_to = "taper", weeks = [1, 2] },
  { id = "race",       maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 12
max_weeks = 18

[season.rhythm]
options = ["2:1", "none"]                # samenvattingen: om de week een lichte terugstap (interpretatie)
default = "none"
recovery_share = 0.9
recovery_in = ["speed", "strength"]

[races.A]
taper_weeks = { min = 1, max = 2, default = 1 }   # ~10 dagen
taper_shares = [0.6, 0.5]
race_share = 0.35
recovery_weeks = 2
[races.B]
taper_weeks = 0
week_hours_share = 0.9
easy_days_before = 2
easy_days_after = 2
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 1

[intensity]
model = "race_pace"
count = "time"
speed = { easy = 0.80, mp = 0.12, faster = 0.08 }
strength = { easy = 0.78, mp = 0.12, faster = 0.10 }
tolerance = 0.05

[hard_days]
per_week = { easy_start = 0, speed = 3, strength = 3, recovery = 2, taper = 1, race = 0 }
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
# Interpretatie: een methode voor één sport; het patroon zet nooit twee sleutels op een dag.
hard = 1                                 # harde sessies per dag
hard_per_sport = 1                       # harde sessies van één sport per dag
week_share = 0.5
keep = ["key1", "long", "key2", "test", "brick", "key3", "easy", "recovery", "strength"]

[zones.run]
basis = ["pace"]
model = "race_pace"
threshold = "threshold_pace"
paces = { speed = ["5k", "10k"], strength = { of = "marathon_goal", faster_s_km = 6 }, tempo = ["marathon_goal"], easy = { of = "marathon_goal", slower_s_km = [40, 120] } }   # kracht: MP − 10 s/mijl ≈ −6 s/km; easy-bereik interpretatie
fallback = { speed = { lthr_pct = [100, 106] }, strength = { lthr_pct = [93, 97] }, tempo = { lthr_pct = [88, 94] } }

[roles.run]
easy = "run_easy"
long = "hansons_long"
key2 = "hansons_tempo"
recovery = "run_easy"
[roles.run.easy_start]
key1 = "run_strides"
[roles.run.speed]
key1 = "hansons_speed"
[roles.run.strength]
key1 = "hansons_strength"

[pattern.run]
# Hansons: SOS op di (snelheid/kracht), do (tempo), zo (lang); woensdag rust; 6 loopdagen.
easy_start = [[0, "easy", 0.15], [1, "key1", 0.15], [3, "easy", 0.15], [4, "easy", 0.15], [5, "easy", 0.15], [6, "long", 0.25]]
speed = [[0, "easy", 0.15], [1, "key1"], [3, "key2"], [4, "easy", 0.15], [5, "easy", 0.15], [6, "long", 0.3]]
strength = [[0, "easy", 0.15], [1, "key1"], [3, "key2"], [4, "easy", 0.15], [5, "easy", 0.15], [6, "long", 0.3]]
recovery = [[0, "easy", 0.2], [1, "key1"], [3, "easy", 0.2], [4, "easy", 0.2], [6, "long", 0.25]]
taper = [[0, "easy", 0.25], [1, "key1"], [3, "key2"], [5, "easy", 0.25]]
race = [[0, "easy"], [2, "easy"], [4, "easy"]]

[addons.strides]
mode = "allows"
[addons.strength]
mode = "allows"
reason = { nl = "Niet in de methode; licht en kort op een SOS-dag als je het wilt." }
phases = { speed = ["strength_sm"], strength = ["strength_sm"] }
per_week = { speed = 1, strength = 1 }
[addons.core]
mode = "allows"
[addons.mobility]
mode = "recommends"
reason = { nl = "Bij 6 loopdagen helpt korte mobiliteit na een rustige loop." }
[addons.tests]
mode = "excludes"
reason = { nl = "Hansons rekent met je doeltempo, niet met testen; een halve marathon onderweg mag als controle." }
[addons.doubles]
mode = "excludes"
reason = { nl = "Het volume komt uit 6 enkele loopdagen." }

[needs]
gear = { required = [], optional = ["hr_strap"] }
thresholds = { required = [], optional = ["threshold_pace"] }
data = ["goal_time"]                     # doeltijd voor de marathon

[defaults]
rhythm = "none"
taper_weeks = 1
doubles = false
strength = false
tests = false
mobility = true
core = false

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "keep", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "cumulative_fatigue", hard = "keep", moderate = "keep", easy = "keep", kb = [] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
# Hansons: vermoeide benen zonder rode signalen horen bij de methode; de dagadviezen
# noemen dat in plaats van te verlichten. Rode signalen (pijn, ziekte, HRV-3) gaan altijd voor.
missed_key = "drop"
ease_to = "easier"

[templates.hansons_speed]
sport = "run"
structure = "intervals"
name = { nl = "Snelheid {reps}x{work_min}'", en = "Speed {reps}x{work_min}'" }
purpose = { nl = "SOS snelheid: korte herhalingen op 5–10 km-tempo.", en = "SOS speed: short reps at 5K–10K pace." }
cue = { nl = "5–10 km-tempo; dribbelpauze half tot even lang als het werk.", en = "5K–10K pace; jog recovery half to equal the work." }
phases = ["build"]
load = "hard"
params = { reps = 8, work_min = 2.5, rest_min = 1.5, low = 100, high = 106 }   # bv. 12x400 tot 6x800 m; omgezet naar tijd (interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.hansons_speed.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { race_pace = ["10k"], target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.hansons_strength]
sport = "run"
structure = "intervals"
name = { nl = "Kracht {reps}x{work_min}'", en = "Strength {reps}x{work_min}'" }
purpose = { nl = "SOS kracht: lange herhalingen net sneller dan marathontempo.", en = "SOS strength: long reps just faster than marathon pace." }
cue = { nl = "Doelmarathontempo min ~6 s/km; korte dribbelpauze.", en = "Goal marathon pace minus ~10 s/mile; short jog." }
phases = ["peak"]
load = "hard"
params = { reps = 4, work_min = 10, rest_min = 3, low = 93, high = 97 }   # bv. 6x1 mijl tot 2x3 mijl; omgezet naar tijd (interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]
[templates.hansons_strength.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { race_pace = ["marathon"], offset_s_km = -6, target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.hansons_tempo]
sport = "run"
structure = "endurance"
name = { nl = "Tempo op marathontempo {minutes}'", en = "Marathon-pace tempo {minutes}'" }
purpose = { nl = "SOS tempo: aan één stuk op doelmarathontempo.", en = "SOS tempo: continuous at goal marathon pace." }
cue = { nl = "Precies doelmarathontempo; niet sneller, ook als het makkelijk voelt.", en = "Exactly goal marathon pace; not faster." }
phases = ["build", "peak", "taper"]
load = "hard"
params = { minutes = 70 }                # tempo 5–10 mijl; hier ~45' tempo met in- en uitlopen (interpretatie)
easier = "run_easy"
[templates.hansons_tempo.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { race_pace = ["marathon"] }
cooldown = { minutes = 10, hr_zone = [1] }

[templates.hansons_long]
sport = "run"
structure = "one_step"
name = { nl = "Lange duurloop {minutes}'", en = "Long run {minutes}'" }
purpose = { nl = "Lang op vermoeide benen; hooguit ~26 km en 25–30 % van het weekvolume.", en = "Long on tired legs; at most ~16 miles and 25–30 % of weekly volume." }
cue = { nl = "Rustig tot gematigd, gelijkmatig; voeding als in de race.", en = "Easy to moderate, even; fuel as on race day." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { minutes = 120, max_km = 26, max_share = 0.3 }
easier = "run_easy"
[templates.hansons_long.steps]
work = { hr_zone = [2] }
```

## Wat hier interpretatie is
- De lengte van de fasen bij minder dan 18 weken, de terugstapweken, de taper in weken
  (~10 dagen in de bron), de omzetting van afstanden naar tijd en het easy-tempobereik.
- De bronnen hierboven zijn grotendeels samenvattingen; de schema's zelf staan in het boek.
