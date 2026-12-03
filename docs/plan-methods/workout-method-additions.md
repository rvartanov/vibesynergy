# Aanvulling op `workout-method`: gedeelde sjablonen voor de methodes (#253)

Voorstel om toe te voegen aan het TOML-blok van het artikel `workout-method` (zelfde vorm als
de bestaande sjablonen, plus `structure`, zie `README.md`). Deze sjablonen worden door
meerdere methodes gebruikt; sjablonen van één methode staan in dat methode-artikel.

Bronnen per waarde staan in het commentaar. **Interpretatie** = de keuze van VS (lengte van
warming-up, rust, aantal herhalingen) binnen wat de bron zegt; niet letterlijk uit de bron.

Zones van Friel op LTHR (bron: Friel, Triathlete's Training Bible, 4e druk 2016; zelfde
indeling als ICU-5): lopen Z1 < 85 %, Z2 85–89 %, Z3 90–94 %, Z4 95–99 %, Z5a 100–102 %,
Z5b 103–106 %, Z5c > 106 % van LTHR. Fietsen (hartslag) Z1 < 81 %, Z2 81–89 %, Z3 90–93 %,
Z4 94–99 %, Z5a 100–102 %, Z5b 103–106 %, Z5c > 106 %. Vermogen: Coggan-niveaus op FTP
(L1 < 55 %, L2 56–75 %, L3 76–90 %, L4 91–105 %, L5 106–120 %, L6 > 121 %, L7 maximaal;
Allen & Coggan 2019, TrainingPeaks "Power Training Levels").

```toml
[run_strides]
structure = "strides"
name = { nl = "Duurloop met versnellingen {minutes}'", en = "Easy run with strides {minutes}'" }
purpose = { nl = "Aerobe basis plus loopsnelheid en techniek, zonder dat het een harde dag wordt.", en = "Aerobic base plus speed and form, without making it a hard day." }
cue = { nl = "Rustig lopen; aan het eind de versnellingen: soepel snel, niet sprinten, volledig herstel.", en = "Easy running; strides at the end: fast and relaxed, not a sprint, full recovery." }
phases = ["base", "build", "peak", "taper"]
load = "easy"
params = { minutes = 40, reps = 6 }          # 6 x ~20 s: interpretatie (Daniels/Lydiard: strides 15–20 s)
easier = "run_easy"
kb_rules = ["TID-1"]

[run_strides.steps]
work = { hr_zone = [2] }
stride = { seconds = 20, rpe = [8, 9], cue = "Versnelling: soepel snel" }
stride_rest = { seconds = 60, hr_zone = [1], cue = "Wandelen of uitdribbelen" }

[run_tempo]
structure = "endurance"
name = { nl = "Tempoloop {minutes}'", en = "Tempo run {minutes}'" }
purpose = { nl = "Drempelvermogen: aan één stuk net onder de drempel.", en = "Threshold ability: continuous, just below threshold." }
cue = { nl = "Comfortabel zwaar: je kunt nog een paar woorden zeggen, geen zinnen. Alleen bij goed herstel.", en = "Comfortably hard. Only when recovered." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 50 }                      # tempo-deel 20' bij 50' totaal (Daniels: T aan één stuk ~20'; Pfitzinger: LT-loop 20–40')
easier = "run_easy"
kb_rules = ["TID-4"]

[run_tempo.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { lthr_pct = [95, 100] }                # Friel Z4–Z5a-onderkant; interpretatie voor "tempo/LT"
cooldown = { minutes = 15, hr_zone = [1] }

[run_threshold]
structure = "intervals"
name = { nl = "Drempelintervallen {reps}x{work_min}'", en = "Threshold intervals {reps}x{work_min}'" }
purpose = { nl = "Drempel in blokken met korte rust: veel tijd rond de drempel met weinig vermoeidheid.", en = "Threshold in blocks with short rests." }
cue = { nl = "Gelijkmatig, niet sneller dan gepland. Alleen bij goed herstel.", en = "Even pace, never faster than planned." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 4, work_min = 8, rest_min = 1, low = 95, high = 100 }   # Daniels cruise intervals: korte rust (~1'), T totaal ≤ 10 % van het weekvolume
easier = "run_easy"
kb_rules = ["TID-4"]

[run_threshold.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[run_vo2]
structure = "intervals"
name = { nl = "VO2max-intervallen {reps}x{work_min}'", en = "VO2max intervals {reps}x{work_min}'" }
purpose = { nl = "Maximale zuurstofopname: zwaar, met evenveel of iets minder rust.", en = "VO2max: hard, with equal or slightly shorter rest." }
cue = { nl = "Zwaar maar gelijkmatig; de laatste herhaling even snel als de eerste. Alleen bij goed herstel.", en = "Hard but even. Only when recovered." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 5, work_min = 3, rest_min = 3, low = 103, high = 106 }   # Daniels I: 3–5' per herhaling, rust ≤ werk; Friel Z5b op LTHR (hartslag loopt achter: interpretatie)
easier = "run_easy"
kb_rules = ["TID-4"]

[run_vo2.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[run_hills]
structure = "intervals"
name = { nl = "Heuvelherhalingen {reps}x{work_min}'", en = "Hill repeats {reps}x{work_min}'" }
purpose = { nl = "Kracht in de afzet en loopeconomie, bergop.", en = "Push-off strength and economy, uphill." }
cue = { nl = "Bergop krachtig met hoge knieën en actieve armen; terug wandelend of dribbelend.", en = "Strong uphill; walk or jog back down." }
phases = ["base", "build"]
load = "hard"
params = { reps = 8, work_min = 1, rest_min = 2, low = 100, high = 106 }   # interpretatie
easier = "run_strides"

[run_hills.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct", cue = "Bergop" }
recovery = { hr_zone = [1], cue = "Terug naar beneden" }
cooldown = { minutes = 10, hr_zone = [1] }

[run_mp]
structure = "two_part"
name = { nl = "Duurloop met racetempo {minutes}'", en = "Long run with race pace {minutes}'" }
purpose = { nl = "Racetempo leren lopen op vermoeide benen.", en = "Practise race pace on tired legs." }
cue = { nl = "Eerst rustig, dan het blok op het geplande racetempo; voeding zoals in de race.", en = "Easy first, then the block at goal race pace; fuel as in the race." }
phases = ["build", "peak"]
load = "moderate"
params = { minutes = 100, block_minutes = 40 }   # Pfitzinger: MP-blok in de lange loop; lengtes interpretatie
easier = "run_long"

[run_mp.steps]
warmup = { minutes = 10, hr_zone = [1] }
part_a = { hr_zone = [2] }
part_b = { race_pace = ["marathon"], cue = "Racetempo" }

[ride_tempo]
structure = "intervals"
name = { nl = "Tempo op de fiets {reps}x{work_min}'", en = "Tempo ride {reps}x{work_min}'" }
purpose = { nl = "Gespierd uithoudingsvermogen op Coggan-niveau 3.", en = "Muscular endurance at Coggan level 3." }
cue = { nl = "Gelijkmatig, rustige ademhaling, cadans naar eigen keuze.", en = "Steady, own cadence." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { reps = 2, work_min = 20 }
easier = "ride_endurance"

[ride_tempo.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [85, 95] }
work = { ftp_pct = [76, 90] }                  # Coggan L3
recovery = { minutes = 5, ftp_pct = [55] }
cooldown = { minutes = 10, ftp_pct = [50, 60] }

[ride_threshold]
structure = "intervals"
name = { nl = "Drempel op de fiets {reps}x{work_min}'", en = "Threshold ride {reps}x{work_min}'" }
purpose = { nl = "FTP verhogen: lang rond de drempel (Coggan-niveau 4).", en = "Raise FTP: long efforts at Coggan level 4." }
cue = { nl = "Gelijkmatig rond de drempel; niet harder beginnen. Alleen bij goed herstel.", en = "Even, around threshold. Only when recovered." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 2, work_min = 20 }           # 2x20' is de bekende vorm; interpretatie als standaard
easier = "ride_endurance"
kb_rules = ["TID-4"]

[ride_threshold.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [85, 95] }
work = { ftp_pct = [95, 100] }                 # binnen Coggan L4 (91–105)
recovery = { minutes = 5, ftp_pct = [55] }
cooldown = { minutes = 10, ftp_pct = [50, 60] }

[ride_vo2]
structure = "intervals"
name = { nl = "VO2max op de fiets {reps}x{work_min}'", en = "VO2max ride {reps}x{work_min}'" }
purpose = { nl = "Lange intervallen op het hoogste houdbare niveau (Seiler: 4x8' werkte het best).", en = "Long intervals at the highest sustainable effort (Seiler: 4x8' worked best)." }
cue = { nl = "Zwaarst houdbaar voor alle herhalingen samen, niet voor de eerste. Alleen bij goed herstel.", en = "Hardest you can hold for the whole set. Only when recovered." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 4, work_min = 8 }            # Seiler et al. 2013: 4x8' met 2' rust (~90 % HRmax)
easier = "ride_endurance"
kb_rules = ["TID-4"]

[ride_vo2.steps]
warmup = { minutes = 20, ftp_pct = [50, 70], cadence = [85, 95] }
work = { ftp_pct = [100, 108], rpe = [8, 9] }  # wattbereik = interpretatie; de bron stuurt op "maximaal houdbaar"
recovery = { minutes = 2, ftp_pct = [50] }
cooldown = { minutes = 10, ftp_pct = [50, 60] }

[swim_css]
structure = "swim_sets"
name = { nl = "Zwemmen CSS {reps}x{metres}", en = "Swim CSS {reps}x{metres}" }
purpose = { nl = "Drempel in het water: herhalingen op CSS-tempo met korte rust.", en = "Threshold swimming: repeats at CSS pace with short rest." }
cue = { nl = "Zwaar = op CSS-tempo; gelijkmatig, korte rust.", en = "Hard = CSS pace; even, short rest." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 8, metres = 100 }            # Swim Smooth: drempelsessie op CSS; 8x100 interpretatie
scale = { param = "reps", min = 6, max = 20 }  # #285: de herhalingen volgen de zwemminuten (interpretatie)
easier = "swim_endurance"

[swim_css.steps]
warmup = { metres = 400, pace_zone = [1], cue = "Licht" }
work = { css_offset = [0], pace_zone = [3], cue = "Zwaar" }
rest = { seconds = 15 }                        # interpretatie
cooldown = { metres = 200, pace_zone = [1], cue = "Licht" }

[swim_steady]
structure = "swim_sets"
name = { nl = "Zwemmen steady {reps}x{metres}", en = "Swim steady {reps}x{metres}" }
purpose = { nl = "Aerobe duur net onder CSS (CSS + 6 s/100 m).", en = "Aerobic endurance just below CSS (CSS + 6 s/100 m)." }
cue = { nl = "Middel = CSS + ~6 s per 100 m.", en = "Moderate = CSS + ~6 s per 100 m." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { reps = 4, metres = 400 }
scale = { param = "reps", min = 2, max = 8 }   # #285
easier = "swim_technique"

[swim_steady.steps]
warmup = { metres = 300, pace_zone = [1], cue = "Licht" }
work = { css_offset = [6], pace_zone = [2], cue = "Middel" }   # Swim Smooth: steady = CSS + 6 s/100 m
rest = { seconds = 20 }
cooldown = { metres = 200, pace_zone = [1], cue = "Licht" }

# De lange zwemtraining (#285): lange herhalingen in een gelijkmatig duurtempo, opbouwend tot
# ongeveer de wedstrijdafstand. Het aantal herhalingen volgt de zwemminuten van de week
# (`scale`), binnen [limits.swim.long] van season-method. 400 m per herhaling en de rust zijn
# interpretatie van VS.
[swim_long]
structure = "swim_sets"
name = { nl = "Zwemmen lang {reps}x{metres}", en = "Long swim {reps}x{metres}" }
purpose = { nl = "Zwemduur voor de wedstrijdafstand: lang en gelijkmatig.", en = "Swim endurance for the race distance: long and even." }
cue = { nl = "Middel = RPE 5-6: gelijkmatig duurtempo dat je de hele set vasthoudt; let op je techniek als je moe wordt.", en = "Moderate = RPE 5-6: an even endurance pace you hold for the whole set; mind your technique when tired." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { reps = 4, metres = 400 }
scale = { param = "reps", min = 3, max = 12 }
easier = "swim_technique"

[swim_long.steps]
warmup = { metres = 300, pace_zone = [1], cue = "Licht" }
work = { pace_zone = [2], cue = "Middel" }
rest = { seconds = 20 }
cooldown = { metres = 200, pace_zone = [1], cue = "Licht" }

[run_easy_cap]
structure = "one_step"
name = { nl = "Duurloop onder je hartslagplafond {minutes}'", en = "Easy run under your HR cap {minutes}'" }
purpose = { nl = "Aerobe basis met een harde bovengrens.", en = "Aerobic base with a hard ceiling." }
cue = { nl = "Blijf onder het plafond, ook bergop: wandel als het moet.", en = "Stay under the cap, also uphill: walk if needed." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 45 }
kb_rules = ["TID-1"]

[run_easy_cap.steps]
work = { hr_cap = "lt1", hr_zone = [2] }       # het plafond als woord; op het horloge Friel Z2 tot VS LT1 kent (interpretatie)
```
