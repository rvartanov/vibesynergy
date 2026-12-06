# Methode: Daniels (VDOT)

**Kernprincipes, zoals VS ze toepast**
- **Tempo's uit je VDOT**: één getal, berekend uit een recente wedstrijd, geeft vijf
  trainingstempo's: **E** (rustig), **M** (marathon), **T** (drempel), **I** (interval,
  VO2max) en **R** (herhalingen, snelheid en economie).
- **Vier fasen** van idealiter zes weken: I fundament (E en versnellingen), II eerste
  kwaliteit (R, wat I), III overgangskwaliteit (I en T; de zwaarste), IV eindkwaliteit (T
  en racetempo). Minstens drie weken per fase; bij weinig tijd gaan fase I en IV voor.
- **Twee tot drie kwaliteitssessies (Q) per week**, met rustige dagen ertussen; de eerste
  Q van de week is de belangrijkste.
- **Grenzen per sessie**: T hooguit 10 % van het weekvolume, I hooguit 8 % (en ≤ 10 km),
  R hooguit 5 % (en ≤ 8 km).
- Een gemiste Q-sessie wordt niet ingehaald.
- Nieuwe VDOT pas na een wedstrijd of na een paar weken op dezelfde tempo's.

**Doel:** elke sessie een duidelijk fysiologisch doel geven, met precies het juiste tempo,
zodat je niet te hard traint en elke week vooruitgaat.

**Voordelen**
- Heel precies en bewezen bij hardlopers van 1500 m tot marathon.
- Duidelijke grenzen per sessie voorkomen te veel zwaar werk.
- Werkt voor elk niveau; plannen voor beginner tot elite.

**Nadelen**
- Op tempo, niet op hartslag: lastig in heuvels, wind, hitte of op trail.
- Vraagt een recente wedstrijd of tijdrit voor de VDOT.
- Alleen voor lopen (bij triatlon is het de loopmethode onder een andere seizoensmethode).

**Voor wie:** alle niveaus, 3–12 u lopen per week; 5 km tot marathon op de weg.

**Bronnen:** Daniels, *Daniels' Running Formula* (4e druk, Human Kinetics 2021); Human
Kinetics, excerpt "Sample running program from Daniels' Running Formula".

## Definitie voor de keten

```toml
[method]
id = "daniels"
name = { nl = "Daniels (VDOT)", en = "Daniels (VDOT)" }
kind = ["season", "sport"]
sports = ["run", "triathlon"]            # bij triatlon alleen als loopmethode
distances = { run = ["5k", "10k", "half", "marathon", "custom"] }
level = ["beginner", "intermediate", "advanced"]
hours = [3, 12]
evidence = "C"
sport_methods = { run = "self" }
interpretation = ["season.rhythm", "races", "pattern", "templates.*.params", "intensity", "zones.run.fallback"]

[season]
# Daniels: 4 fasen, ideaal 6 wk elk (24 wk), minstens 3 wk per fase; volgorde van
# belangrijkheid I, IV, II, III (bij weinig weken worden II en III korter).
phases = [
  { id = "phase1", maps_to = "base",  weeks = [3, 6], share = 0.25, priority = 1 },
  { id = "phase2", maps_to = "base",  weeks = [3, 6], share = 0.25, priority = 3 },
  { id = "phase3", maps_to = "build", weeks = [3, 6], share = 0.25, priority = 4 },
  { id = "phase4", maps_to = "peak",  weeks = [3, 6], share = 0.25, priority = 2 },
  { id = "taper",  maps_to = "taper", weeks = [1, 2] },
  { id = "race",   maps_to = "race",  weeks = [1, 1], fixed = 1 },
]
min_weeks = 12
skip_phase1_if_trained = true            # Daniels: wie al regelmatig loopt, mag fase I overslaan

[season.rhythm]
options = ["3:1", "2:1", "none"]         # Daniels gebruikt geen vaste herstelweken; VS biedt ze aan (interpretatie)
default = "3:1"
recovery_share = 0.75
recovery_in = ["phase1", "phase2", "phase3", "phase4"]

[races.A]
taper_weeks = { min = 1, max = 2, default = 2 }
taper_shares = [0.75, 0.55]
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
model = "daniels_vdot"
count = "volume"                         # Daniels telt in afstand per tempo
caps = { T = 0.10, I = 0.08, R = 0.05 }  # deel van het weekvolume per sessie
cap_km = { I = 10, R = 8 }
phase1 = { E = 1.0 }                     # plus versnellingen
phase2 = { E = 0.90, R = 0.05, I = 0.05 }
phase3 = { E = 0.82, I = 0.08, T = 0.10 }
phase4 = { E = 0.80, T = 0.10, M = 0.10 }
tolerance = 0.03

[hard_days]
per_week = { phase1 = 0, phase2 = 2, phase3 = 3, phase4 = 2, recovery = 1, taper = 1, race = 0 }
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
basis = ["pace", "hr"]
model = "daniels_vdot"
threshold = "vdot"
# Daniels' % HRmax per tempo (Running Formula): E 65–79, M 80–90, T 88–92, I 98–100; R op tempo.
hr_max_pct = { E = [65, 79], M = [80, 90], T = [88, 92], I = [98, 100] }
fallback = { E = { hr_zone = [2] }, M = { lthr_pct = [88, 94] }, T = { lthr_pct = [95, 100] }, I = { lthr_pct = [103, 106] } }   # zonder VDOT: interpretatie op Friel-zones

[tests.run]
day = 1                                  # weekdag (0 = maandag); zoals de planbouwer nu
template = "daniels_time_trial"
every_weeks = [6, 6]                     # interpretatie: aan het eind van elke fase, of een wedstrijd
when = "phase_end"
counts_as_race = true

[roles.run]
easy = "daniels_e"
long = "daniels_l"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.phase1]
key1 = "run_strides"
key2 = "run_strides"
[roles.run.phase2]
key1 = "daniels_r"
key2 = "daniels_r"
key3 = "daniels_i"
[roles.run.phase3]
key1 = "daniels_i"
key2 = "daniels_t"
key3 = "daniels_l"
[roles.run.phase4]
key1 = "daniels_t"
key2 = "daniels_m"
key3 = "daniels_r"

[pattern.run]
phase1 = [[1, "key1", 0.15], [2, "easy", 0.15], [3, "easy", 0.15], [4, "key2", 0.15], [6, "long", 0.25]]
phase2 = [[1, "key1"], [2, "easy", 0.2], [4, "key2"], [5, "easy", 0.2], [6, "long", 0.3]]
phase3 = [[1, "key1"], [2, "easy", 0.2], [3, "easy", 0.15], [4, "key2"], [6, "key3", 0.3]]
phase4 = [[1, "key1"], [2, "easy", 0.2], [4, "key2"], [5, "easy", 0.15], [6, "long", 0.3]]
recovery = [[1, "easy", 0.3], [3, "easy", 0.3], [6, "long", 0.4]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]

# Fase III: de lange duurloop (L) is de derde kwaliteitssessie. Daniels (Running Formula):
# een L-loop is hooguit 150 minuten (en 25–30% van de weekomvang: het aandeel hierboven).
# De andere sleutelsessies volgen [limits.run.key] van season-method.
[limits.run.key3]
max = { phase3 = 150, default = 100 }

[addons.strides]
mode = "includes"
reason = { nl = "Versnellingen horen bij fase I en bij veel E-lopen." }
[addons.strength]
mode = "recommends"                      # Daniels: aanvullende oefeningen in fase I
phases = { phase1 = ["strength_aa"], phase2 = ["strength_mt_a"], phase3 = ["strength_sm"], phase4 = ["strength_sm"] }
per_week = { phase1 = 2, phase2 = 2, phase3 = 1, phase4 = 1 }
stop_days_before_A = 10
[addons.core]
mode = "recommends"
[addons.mobility]
mode = "allows"
[addons.tests]
mode = "recommends"
reason = { nl = "Een tijdrit of wedstrijd geeft een nieuwe VDOT." }
[addons.doubles]
mode = "allows"
[addons.hills]
mode = "allows"

[needs]
gear = { required = [], optional = ["hr_strap", "track"] }
thresholds = { required = ["vdot"], optional = ["lthr", "hr_max"] }
data = ["race_result"]                   # VDOT uit een recente wedstrijd of tijdrit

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
missed_key = "drop"                      # Daniels: een gemiste Q-sessie niet inhalen
ease_to = "easier"
# Daniels: warmte, wind of heuvels → op inspanning lopen, niet op tempo.
conditions = { heat = "effort", wind = "effort", hills = "effort" }

[templates.daniels_e]
sport = "run"
structure = "one_step"
name = { nl = "E-loop {minutes}'", en = "E run {minutes}'" }
purpose = { nl = "Rustig (E): basis, herstel en het hart sterker maken.", en = "Easy (E): base, recovery and a stronger heart." }
cue = { nl = "E-tempo: comfortabel, je kunt praten.", en = "E pace: comfortable, conversational." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 45 }
kb_rules = ["TID-1"]
[templates.daniels_e.steps]
work = { daniels_pace = ["E"], hr_zone = [2] }

[templates.daniels_l]
sport = "run"
structure = "one_step"
name = { nl = "Lange E-loop {minutes}'", en = "Long E run {minutes}'" }
purpose = { nl = "De lange duurloop op E-tempo.", en = "The long run at E pace." }
cue = { nl = "E-tempo; hooguit ~25–30 % van het weekvolume of 2,5 u, wat eerst komt.", en = "E pace; at most ~25–30 % of weekly volume or 2.5 h." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { minutes = 90, max_minutes = 150 }   # Daniels: L ≤ 25–30 % van het weekvolume en ≤ 150' (boek; niet online geverifieerd)
easier = "daniels_e"
[templates.daniels_l.steps]
work = { daniels_pace = ["E"], hr_zone = [2] }

[templates.daniels_m]
sport = "run"
structure = "two_part"
name = { nl = "M-tempo {block_minutes}' in {minutes}'", en = "M pace {block_minutes}' in {minutes}'" }
purpose = { nl = "Marathontempo (M) aan één stuk.", en = "Marathon pace (M), continuous." }
cue = { nl = "M-tempo: gelijkmatig, voeding als in de race.", en = "M pace: steady; fuel as on race day." }
phases = ["peak"]
load = "hard"
params = { minutes = 90, block_minutes = 50 }   # interpretatie
easier = "daniels_e"
[templates.daniels_m.steps]
warmup = { minutes = 10, daniels_pace = ["E"] }
part_a = { daniels_pace = ["E"] }
part_b = { daniels_pace = ["M"] }

[templates.daniels_t]
sport = "run"
structure = "intervals"
name = { nl = "T-intervallen {reps}x{work_min}'", en = "T intervals {reps}x{work_min}'" }
purpose = { nl = "Drempel (T): cruise-intervallen met korte rust.", en = "Threshold (T): cruise intervals with short rest." }
cue = { nl = "T-tempo: comfortabel zwaar; ~1' rust per 5'. Totaal T ≤ 10 % van je weekvolume.", en = "T pace: comfortably hard; ~1' rest per 5'." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 4, work_min = 6, rest_min = 1, low = 95, high = 100 }   # Daniels: cruise intervals, rust ~1' per 5'; ~30' T per sessie als bovengrens
easier = "daniels_e"
kb_rules = ["TID-4"]
[templates.daniels_t.steps]
warmup = { minutes = 15, daniels_pace = ["E"] }
work = { daniels_pace = ["T"] }
recovery = { daniels_pace = ["E"] }
cooldown = { minutes = 10, daniels_pace = ["E"] }

[templates.daniels_i]
sport = "run"
structure = "intervals"
name = { nl = "I-intervallen {reps}x{work_min}'", en = "I intervals {reps}x{work_min}'" }
purpose = { nl = "VO2max (I): 3–5' per herhaling, rust iets korter dan het werk.", en = "VO2max (I): 3–5' reps, rest a bit shorter than work." }
cue = { nl = "I-tempo, niet sneller. Totaal I ≤ 8 % van je weekvolume en ≤ 10 km.", en = "I pace, not faster." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 5, work_min = 4, rest_min = 3, low = 103, high = 106 }   # Daniels: werk 3–5', rust ≤ werk
easier = "daniels_e"
kb_rules = ["TID-4"]
[templates.daniels_i.steps]
warmup = { minutes = 15, daniels_pace = ["E"] }
work = { daniels_pace = ["I"] }
recovery = { cue = "Dribbelen" }
cooldown = { minutes = 10, daniels_pace = ["E"] }

[templates.daniels_r]
sport = "run"
structure = "intervals"
name = { nl = "R-herhalingen {reps}x{work_min}'", en = "R repetitions {reps}x{work_min}'" }
purpose = { nl = "Snelheid en economie (R): kort en snel met volledig herstel.", en = "Speed and economy (R): short and fast with full recovery." }
cue = { nl = "R-tempo, ontspannen; rust 2–3x zo lang als het werk. Totaal R ≤ 5 % van je weekvolume.", en = "R pace, relaxed; rest 2–3x the work." }
phases = ["base", "build", "peak"]
load = "hard"
params = { reps = 8, work_min = 1, rest_min = 2.5, low = 106, high = 120 }   # Daniels: R-herhalingen ≤ 2', rust 2–3x werk
easier = "run_strides"
[templates.daniels_r.steps]
warmup = { minutes = 15, daniels_pace = ["E"] }
work = { daniels_pace = ["R"] }
recovery = { cue = "Wandelen of dribbelen" }
cooldown = { minutes = 10, daniels_pace = ["E"] }

[templates.daniels_time_trial]
sport = "run"
structure = "test"
name = { nl = "Tijdrit {minutes}' (nieuwe VDOT)", en = "Time trial {minutes}' (new VDOT)" }
purpose = { nl = "Een tijdrit of wedstrijd voor een nieuwe VDOT.", en = "A time trial or race for a new VDOT." }
cue = { nl = "Uitgerust, vlak parcours; voluit maar gelijkmatig.", en = "Rested, flat course; all out but even." }
phases = ["test"]
load = "hard"
params = { minutes = 20 }
# evaluatie (beschrijving, nog niet door VS berekend): { vdot_from = "distance_time" }
[templates.daniels_time_trial.steps]
warmup = { minutes = 15, daniels_pace = ["E"] }
work = { cue = "Voluit, gelijkmatig" }
cooldown = { minutes = 10, daniels_pace = ["E"] }

# Signalen voor een herziening (#259). Daniels: een nieuwe VDOT uit een race of test geeft
# nieuwe tempo's. Een B- of C-race herziet daarom het seizoen; een nieuwe drempeltempo
# bouwt de trainingen opnieuw op.
[triggers.race_result]
action = "replan"

[triggers.new_threshold]
action = "rerender"
metrics = ["threshold_pace", "lthr"]
```

## Wat hier interpretatie is
- De herstelweken (Daniels werkt zonder vast 3:1-ritme), de taper, de weekpatronen, de
  lengtes van de sjablonen en de fallback zonder VDOT.
- Het aandeel per tempo per fase is een schatting binnen Daniels' grenzen (T 10 %, I 8 %,
  R 5 %).
- De grenzen per sessie komen uit leesnotities en samenvattingen van het boek; de exacte
  formulering (per sessie of per week) is in de 4e druk te controleren.
