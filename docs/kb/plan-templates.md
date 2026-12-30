# Sjablonen: van methode en doel naar een compleet schema

## Wat dit is
Een sjabloon is een compleet seizoen voor één methode, één doel en één maat (uren per week). De app stelt het samen uit deze waarden en rekent het na, voordat iemand het gebruikt (`docs/design/plan-templates.md`). De code kent alleen de opbouw; elke coachingwaarde staat hier.

Sjablonen worden nog niet gebruikt voor schema's in de app.

## Inspanning en maat
Een sjabloon legt de **inspanning** vast: herstel, rustig, tempo, racetempo, drempel of vlot. Pas bij het maken van de workout wordt dat een doel in **tempo, hartslag of vermogen**. Het schema verandert dus niet als iemand van maat wisselt.

- Alle waarden zijn percentages van de eigen drempel in die maat.
- Hartslag loopt achter. Korte snelle stukken gaan daarom op gevoel als hartslag de maat is.
- De belasting volgt uit de inspanning, niet uit de maat. Dezelfde workout telt dus altijd even zwaar.
- Loopvermogen is alleen vergelijkbaar met een drempel uit dezelfde meter.
- Met een doeltijd komt het racetempo uit die tijd, maar nooit sneller dan wat haalbaar is.
- Zonder drempel in een maat gaat de workout op gevoel (RPE).

## Herkomst
- Tempo voor de halve marathon (95 tot 98 % van het tempo dat je een uur volhoudt): uitgerekend met de formules van Daniels en Gilbert, voor lopers van ongeveer 1:18 tot 2:20 uur.
- Drempel op hartslag: Friel. Vermogen: interpretatie van de vijf zones in `workout-method`. Overige grenzen: interpretatie.
- Verdeling van de intensiteit: `evidence-intensity-distribution`. Taper: `evidence-tapering`. De weekindeling, de minuten en de grens voor een zware dag zijn praktijk en oordeel, geen bewezen getallen.

## Vorm
- `[efforts]`: wat elke inspanning meetelt. `[measures.<sport>.<inspanning>]`: het doel per maat.
- `[steps.<workout>]`: de inspanning per stap. `[workouts]`: extra workouts voor sjablonen.
- `[goal_time]`: hoe een doeltijd beoordeeld wordt. De winst per 12 weken is oordeel.
- `[rules]`: grenzen voor elk sjabloon. `[goals]`: wat een doel vraagt, per maat. `[methods]`: hoe een methode traint.
- Sleutelsessies staan als workout, herhalingen, minuten. Weken tellen terug vanaf de race.
- Wie de sport helemaal niet doet (nul, iets anders dan niet opgegeven) begint bij de eerste stappen uit `[rules]` en nooit bij de eerste week van een sjabloon alsof die al gedaan is. Het schema is compleet en het oordeel zegt erbij dat dit geen schema voor een eerste loop is (`from_nothing`, hooguit krap).
- Een rustige loop met versnellingen is een derde van de week lang, minstens 20 minuten, en in een belastingsweek hooguit 10 minuten langer dan de kortste rustige loop (`[rules] strides`). Praktijk en oordeel.

```toml
# Inspanning is hoe zwaar een stuk is. `above_easy`: telt als werk (alles boven rustig).
# `counts`: telt mee voor een zware dag als drempelwerk of als racetempo.
# `load`: belasting per uur; een uur op de drempel is 100. Zo telt een workout in elke maat even zwaar.
[efforts.recovery]
load = 40
above_easy = false
[efforts.easy]
load = 60
above_easy = false
[efforts.strides]
load = 70
above_easy = false
[efforts.tempo]
load = 88
above_easy = true
counts = "race"
[efforts.race]
load = 92
above_easy = true
counts = "race"
[efforts.threshold]
load = 98
above_easy = true
counts = "threshold"
[efforts.fast]
load = 110
above_easy = true
counts = "threshold"
[efforts.test]
load = 102
above_easy = true
counts = "threshold"

# Elke maat als % van de eigen drempel; een hoger percentage tempo is sneller. Ontbreekt een
# maat, dan gaat dat stuk op gevoel (RPE).
[measures.run.recovery]
pace = [65, 77]
heart_rate = [70, 84]
power = [60, 75]
rpe = [1, 2]
[measures.run.easy]
pace = [75, 87]
heart_rate = [75, 89]
power = [68, 80]
rpe = [2, 3]
[measures.run.strides]
rpe = [8, 9]
[measures.run.tempo]
pace = [93, 97]
heart_rate = [90, 95]
power = [90, 95]
rpe = [5, 6]
[measures.run.threshold]
pace = [97, 101]
heart_rate = [95, 100]
power = [95, 100]
rpe = [6, 7]
[measures.run.fast]
pace = [104, 108]
power = [103, 110]
rpe = [8, 9]
[measures.run.test]
rpe = [9, 10]
[measures.run.race.half]
pace = [95, 98]
heart_rate = [92, 97]
power = [92, 97]
rpe = [6, 7]

# De inspanning van elke stap van een workout uit `workout-method`.
[steps.run_easy]
work = "easy"
[steps.run_long]
warmup = "easy"
work = "easy"
[steps.run_strides]
work = "easy"
stride = "strides"
stride_rest = "recovery"
[steps.run_threshold]
warmup = "easy"
work = "threshold"
recovery = "recovery"
cooldown = "easy"
[steps.run_vo2]
warmup = "easy"
work = "fast"
recovery = "recovery"
cooldown = "easy"
[steps.run_test]
warmup = "easy"
work = "test"
cooldown = "easy"
[steps.run_tempo_blocks]
warmup = "easy"
work = "tempo"
recovery = "recovery"
cooldown = "easy"
[steps.run_race_blocks]
warmup = "easy"
work = "race"
recovery = "recovery"
cooldown = "easy"
[steps.run_long_race]
warmup = "easy"
part_a = "easy"
work = "race"
recovery = "easy"
cooldown = "easy"

# Workouts die alleen de sjablonen gebruiken.
[workouts.run_tempo_blocks]
sport = "run"
structure = "intervals"
name = { nl = "Tempoblokken {reps}x{work_min}'", en = "Tempo blocks {reps}x{work_min}'" }
purpose = { nl = "Wennen aan sneller lopen, net onder de drempel.", en = "Getting used to faster running, just below threshold." }
cue = { nl = "Vlot maar beheerst; je kunt nog korte zinnen zeggen.", en = "Brisk but controlled; you can still say short sentences." }
phases = ["base"]
load = "moderate"
params = { reps = 2, work_min = 10, rest_min = 2 }
easier = "run_easy"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_race_blocks]
sport = "run"
structure = "intervals"
name = { nl = "Racetempo {reps}x{work_min}'", en = "Race pace {reps}x{work_min}'" }
purpose = { nl = "Het racetempo in je benen houden zonder vermoeid te raken.", en = "Keeping race pace in your legs without fatigue." }
cue = { nl = "Precies je racetempo, niet sneller. Je moet fris eindigen.", en = "Exactly race pace, no faster. You should finish fresh." }
phases = ["taper"]
load = "moderate"
params = { reps = 2, work_min = 8, rest_min = 2 }
easier = "run_easy"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_long_race]
sport = "run"
structure = "long_blocks"
name = { nl = "Lange duurloop {minutes}' met racetempo {reps}x{work_min}'", en = "Long run {minutes}' with race pace {reps}x{work_min}'" }
purpose = { nl = "Racetempo leren lopen op vermoeide benen.", en = "Learning race pace on tired legs." }
cue = { nl = "Eerst rustig, de blokken op racetempo, rustig ertussen. Oefen drinken en eten zoals in de race.", en = "Easy first, the blocks at race pace, easy between. Practise drinking and eating as in the race." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 110, reps = 2, work_min = 10, rest_min = 5 }
easier = "run_long"
steps = { warmup = { minutes = 10 }, part_a = {}, work = {}, recovery = {}, cooldown = { minutes = 10 } }

# Doeltijd. `gain` is wat 12 goede weken kunnen opleveren (voorzichtig, normaal, gunstig):
# een scenario, geen belofte. `band` is de bandbreedte van de voorspelling per zekerheid.
[goal_time]
gain_weeks = 12
gain_weeks_max = 18
gain = { cautious = 0.01, normal = 0.03, favourable = 0.05 }
band = { high = 0.02, medium = 0.04 }
# Zover boven of onder de gewone waarde mag een eigen doeltijd het racetempo zetten.
shift_max = 3

# Regels voor elk sjabloon.
[rules]
hard_threshold_minutes = 15
hard_race_minutes = 20
long_day_run_minutes = 120
hours_between = 48
long_growth = 0.10
# Korte lopen mogen met zoveel minuten groeien, ook als dat meer is dan het percentage.
long_step_minutes = 5
long_window_weeks = 4
week_growth = 0.10
week_step_minutes = 15
# Na een maand zonder lopen: verder op dit deel van de langste loop en de week ervoor.
after_break_share = 0.5
# Krap is onder wat genoeg is voor het doel, te weinig is onder dit deel daarvan.
tight_share = 0.85
# Alleen de laatste zoveel weken voor de race tellen daarvoor.
enough_weeks = 8
# Een week telt als gemist onder dit deel van wat zo'n week zou zijn. Vanaf zoveel gemiste
# weken in de laatste weken is het krap, en vanaf zoveel te weinig. Oordeel.
missed_share = 0.25
missed_tight = 2
missed_most = 3
round_minutes = 5
# Een rustige loop met versnellingen: één van zoveel delen van de week (3 is een derde), minstens
# zoveel minuten, en in een belastingsweek hooguit zoveel minuten boven de kortste rustige loop.
# Praktijk en oordeel.
strides = { week_parts = 3, least_minutes = 20, above_easy_minutes = 10 }
# De tijd voluit in een looptest.
test_minutes = 30
# Deed iemand niets: de langste sessie en de week om vandaan te groeien. Oordeel.
first_long_minutes = 20
first_week_minutes = 60

# Wat het doel vraagt.
[goals.half]
sport = "run"
race = "half"
taper_weeks = 2
# Racetempo in de lange loop, voor de laatste belastings- en piekweken [herhalingen, minuten].
long_race = [[2, 10], [2, 15], [3, 10]]
taper_keys = [["run_race_blocks", 2, 8], ["run_race_blocks", 3, 3]]
[goals.half.long]
peak_share = 0.83
taper_share = 0.52
# Wat genoeg is om de afstand goed uit te lopen: langste loop en zwaarste week. Oordeel.
[goals.half.enough]
long = 100
minutes = 180
[goals.half.sizes.small]
days_min = 3
long_from = 50
long_to = 100
week_minutes = [155, 235]
long_race = [[2, 8], [2, 10], [2, 12]]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 3 }
easy_minutes = { load = [25, 50], recovery = [25, 40], peak = [30, 45], taper = [25, 35], race = [20, 25] }
[goals.half.sizes.middle]
days_min = 5
long_from = 60
long_to = 115
week_minutes = [250, 315]
[goals.half.sizes.large]
days_min = 6
long_from = 80
long_to = 120
week_minutes = [380, 480]
long_race = [[2, 15], [2, 20], [3, 15]]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [50, 75], recovery = [40, 60], peak = [45, 65], taper = [30, 50], race = [20, 30] }

# Hoe de methode traint.
[methods.pyramidal]
basis = ["heart_rate", "pace", "power"]
weeks = 16
build_weeks = 5
peak_weeks = 1
recovery_every = 4
easy_share_phase = 80
easy_share_week = 78
hard_days_max = 2
recovery_long_share = 0.7
week_shares = { recovery = 0.65, peak = 0.87, taper = 0.55, race = 0.25 }
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [40, 55], recovery = [30, 40], peak = [35, 50], taper = [25, 40], race = [20, 25] }
tests = [12, 4]
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
# Wie de laatste maand niets snellers deed, begint met zoveel weken versnellingen.
intro_weeks = 3
# Hooguit dit deel van een lange loop is racetempo.
long_race_share = 0.5
# Een test telt alleen in een week waarin hij hooguit dit deel van de tijd is.
test_share_max = 0.2
[methods.pyramidal.week]
long = "sun"
key = "tue"
second = "fri"
easy = ["wed", "sat", "fri", "thu", "mon"]
# Wie een vorm nooit wil: wat ervoor in de plaats komt. Wat hier niet staat, kan niet weg.
[methods.pyramidal.instead]
run_vo2 = ["run_threshold", 3, 7]
run_test = ["run_strides"]
run_tempo_blocks = ["run_threshold", 3, 6]
# Vormen met dezelfde prikkel en ongeveer evenveel werk, voor afwisseling en ruilen.
[methods.pyramidal.swaps]
same_work = 0.12
longest_block = 1.6
run_threshold = [[4, 6], [3, 8], [5, 5], [4, 7], [2, 14], [3, 10], [5, 6], [4, 8], [2, 16], [3, 11], [3, 12], [4, 9], [6, 6], [4, 10], [5, 8], [3, 14], [5, 9], [4, 11]]
run_vo2 = [[5, 3], [4, 4], [6, 3], [5, 4], [7, 3], [4, 5]]
[methods.pyramidal.keys.run.small]
base = [["run_tempo_blocks", 2, 8], ["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 4, 6], ["run_threshold", 3, 8], ["run_threshold", 4, 7]]
build = [["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 3, 9], ["run_threshold", 3, 8]]
second = []
peak = ["run_vo2", 5, 3]
[methods.pyramidal.keys.run.large]
base = [["run_tempo_blocks", 3, 10], ["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 3, 14], ["run_threshold", 4, 11]]
build = [["run_threshold", 4, 9], ["run_threshold", 4, 10], ["run_threshold", 4, 10], ["run_threshold", 3, 12]]
second = [["run_vo2", 5, 4], ["run_vo2", 6, 4]]
peak = ["run_vo2", 5, 4]
[methods.pyramidal.keys.run.middle]
base = [["run_tempo_blocks", 2, 10], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8], ["run_threshold", 3, 11], ["run_threshold", 3, 12]]
build = [["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 3, 11], ["run_threshold", 3, 10]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3]]
peak = ["run_vo2", 5, 3]
```
