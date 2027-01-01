<!-- Seed of the knowledge-base article `workout-method` (#142). The knowledge base is the live
source: migration 0058 copies this file in once, when the article is missing. A later edit of
this file reaches an install only through the seed sync (`vibesynergy kb sync`, #331), which
merges it with the install's own edits and never overwrites them. It holds the shared templates
of the training methods (#253). The leading comment is not copied. -->
# Trainingsmethode: waarden van de workoutbibliotheek

## Wat dit is
De workoutbibliotheek (`vibesynergy_workout_library`, de planbouwer) bouwt trainingen uit
sjablonen. De code kent alleen de **opbouw**: welke stappen, in welke volgorde, welke herhaling
en hoe dat naar intervals.icu, Zwift en Garmin gaat. **Alle inhoud** staat hier: cadansband,
aanwijzingen (cues), intensiteit (% FTP, % LTHR, hartslag- of tempozone), minuten van
warming-up en cooling-down, afstanden, rust, oefeningen, namen en beschrijvingen.

Een sjabloon leest deze waarden op het moment dat het een training maakt. Een nieuwe versie van
dit artikel geldt dus meteen voor elke nieuwe training, zonder code of update.

## Wijzigen
- Een AI-coach stelt een wijziging voor met `vibesynergy_kb_propose_change` (kind `article`,
  target `workout-method`, de hele nieuwe tekst in `body_md`). Het is een coachingsfeit: de
  atleet keurt het goed onder Wachten op jou, met de wijziging als diff.
- Na goedkeuring gelden de nieuwe waarden voor nieuwe trainingen. Geplande trainingen die uit
  een sjabloon kwamen, worden alleen op verzoek opnieuw opgebouwd
  (`vibesynergy_workout_rerender`, vanaf morgen). Gedane trainingen veranderen nooit.
- Een waarde die hier ontbreekt of niet klopt, komt uit de meegeleverde basiswaarden; de
  lint van de kennisbank noemt haar, en `vibesynergy_explain` (metric `workout:<sjabloon>`)
  laat per waarde zien waar ze vandaan kwam.

## Vorm
Het blok hieronder is TOML, één tabel per sjabloon (de id uit de catalogus):
- `name`, `purpose`, `cue`: tekst in `nl` en `en`; `{minutes}`, `{reps}` enz. vult de
  bibliotheek in. `cue` is de aanwijzing boven de stappen.
- `phases`, `load` (easy, moderate, hard), `easier` (het lichtere sjabloon), `kb_rules`,
  `params` (de standaardwaarden; welke parameters er zijn, bepaalt de opbouw),
  `evaluation` (bij een test: hoe VibeSynergy hem uitrekent, bijv. `ftp_pct`, `lthr_last_minutes`).
- `scale` (#285, optioneel): voor een sjabloon zonder `minutes` de parameter die de lengte
  zet als het schema om minuten vraagt, met zijn kleinste en grootste waarde:
  `scale = { param = "reps", min = 2, max = 8 }`. De planbouwer kiest de grootste waarde
  waarmee de training niet langer wordt dan gevraagd. Zonder `scale` houdt het sjabloon
  zijn eigen lengte.
- `steps`: per stap `minutes`, `seconds` of `metres`; een doel als `ftp_pct`, `lthr_pct`,
  `hr_zone` of `pace_zone` (`[laag, hoog]` of `[waarde]`); `cadence` (`[laag, hoog]`,
  `[]` is geen cadans); `cue` (`""` is geen cue; een tekst in `{ nl, en }`, of één tekst die in
  elke taal zo op het horloge komt). Een stap zonder duur krijgt die van de
  opbouw (de rest van de tijd, of een parameter). `target` noemt alleen het soort doel
  wanneer de grenzen parameters zijn; `min_minutes` is de kortste duur; `cue_repeat` zegt
  hoe vaak een techniekcue achter elkaar komt.
- `exercises` (kracht): per oefening `code` (Garmin), `sets` en `reps` (een getal, of
  `"sets"` / `"reps"` voor de parameter), `reps_max`, `time`, `side`, `rest_s` en `label` (een tekst in `{ nl, en }` of één tekst; de
  Engelse tekst begint met de Engelse naam uit de oefeningenbibliotheek).
- Mobiliteit (`mobility_*`, #126): `name`, `purpose`, `cue`, `phases`, `load`,
  `params = { minutes = … }` (de standaardlengte), `round_minutes` (de minuten van één ronde
  door de oefeningen) en `exercises`. Een langere sessie doet elke oefening met
  `sets = "sets"` vaker: ongeveer één keer per `round_minutes`, of één keer meer als de sessie
  daarmee dichter bij de gevraagde tijd komt. De sessie noemt de tijd die haar oefeningen duren. `code` is een Garmin-oefening (de
  rekoefeningen staan onder `WARM_UP`) of `timed` voor een stap zonder Garmin-oefening (een
  tijd en de tekst, zoals foamrollen). Materiaal (matje, band, foamroller) noem je in `cue`
  of `label`; het komt als regel "Materiaal: …" bovenaan. Elk `mobility_*`-sjabloon met
  oefeningen is een sessie van de bibliotheek. Er zijn vier soorten (#292): een blok in of na
  kracht (`mobility_block_*`), een korte losse sessie (`mobility_hips`, `_ankle`,
  `_thoracic`, `_general`, `_run`, `_ride`, `_swim`, `_after_hard`, `_rest_day`), activatie
  vóór een training (`mobility_activate_*`) en een focussessie op één gebied
  (`mobility_focus_*`). Elk label geeft de aanwijzing, een lichtere en een zwaardere variant.
  Wanneer welke past, staat in `mobility-method`; de onderbouwing in evidence-mobility.
- `[mobility]`: de standaard van de planbouwer als de atleet mobiliteit aanzet en zelf niets
  kiest: `per_week` (sessies per week), `minutes` (lengte per sessie), `placement`
  (`after_easy`: na een rustige training; `rest_day`: op een rustdag; `before_run`: vóór
  een loop) en `rotation`: per sport van het plan (`run`, `triathlon`) de sjablonen die de
  weken om de beurt krijgen. `change_over_s` (optioneel, 0–60): de seconden wisseltijd na elke
  set van een oefening in een mobiliteitssessie, als ruststap op het horloge; na de laatste
  oefening geen. Een oefening met een eigen `rest_s` houdt die.
- Core en stabiliteit (`core_*`, #250): dezelfde vorm als mobiliteit: `name`, `purpose`,
  `cue`, `phases`, `load` (`easy` of `moderate`: core is lichte tot gemiddelde belasting),
  `params = { minutes = … }`, `round_minutes` en `exercises`. `code` is een Garmin-oefening
  (onder meer `PLANK`, `CORE`, `HIP_STABILITY`, `HIP_RAISE`, `HYPEREXTENSION`) of `timed`
  voor een stap zonder Garmin-oefening. Op Garmin is het een krachtworkout die zonder
  lap-pauze van oefening naar oefening gaat.
- Opbouw van een core-sessie: zes tot acht oefeningen in ongeveer drie rondes, 8 tot 12
  herhalingen of 25 tot 30 seconden vasthouden per kant, zodat 20 minuten ook ongeveer 20
  minuten werk is. Drie rondes en 5 tot 10 herhalingen per kant komen overeen met de sessies die
  U.S. Masters Swimming beschrijft (usms.org, "How Swimmers Can Build Core Strength"). Kleine
  onderzoeken vonden winst op 5 km hardlopen (doi:10.1519/JSC.0b013e31818eb0c5) en 50 m zwemmen
  (doi:10.1123/ijspp.2013-0488, doi:10.1371/journal.pone.0227394); een groot onderzoek met 10
  minuten per keer vond geen effect op blessures (doi:10.1177/1941738119877180). Het aantal
  oefeningen en minuten is een eigen keuze.
- `[core]`: de standaard van de planbouwer als de atleet core en stabiliteit aanzet en zelf
  niets kiest: `per_week`, `minutes`, `placement` (`after_easy`: na een rustige training;
  `rest_day`: op een rustdag; `with_strength`: op een dag met krachttraining, erachteraan),
  `rotation` (per sport van het plan de `core_*`-sjablonen om de beurt) en `strength_counts`
  (`true`: elke krachttraining van de week telt als één coresessie, omdat er al core-oefeningen
  in zitten; `false`: ze tellen niet mee).
- `[garmin_swim]` (#244): hoe de intensiteit van een zwemstap op een Garmin-horloge staat,
  als Garmins zwemintensiteit (`recovery`, `very_easy`, `easy`, `moderate`, `hard`,
  `very_hard`, `all_out`, `fast`, `ascend`, `descend`). `words`: per woord waarmee de cue
  van een stap begint (`Licht`, `Middel`, `Zwaar`, `Easy`, `Moderate`, `Hard`), ook
  met een leesteken erachter (`Zwaar: op CSS-tempo`); `pace_zone`: per tempozone, voor een stap
  zonder zo'n woord. Het woord gaat voor. Ook deze tabel komt alleen uit dit artikel:
  zonder haar gaat een zwemstap zonder doel naar Garmin, met alleen zijn tekst; nooit als
  snelheid.
- `[group_training]` (#447): hoe een groepstraining uit het schema van de loopgroep op het
  horloge komt. `easy_words`: de woorden (hoofdletters maken niet uit; een woord telt ook als
  begin van een langer woord, `dribbel` vindt `dribbelen`) waaraan VibeSynergy een rustig deel
  tussen twee blokken herkent: een dribbel of wandeling tussen piramideblokken, het rustige
  deel van een herhaling (`7x (3 min DL3 + 1 min DL1)`), de rest van een klokherhaling en een
  rustig stuk tussen twee kernblokken. Dat deel is een herstelstap; het werk blijft een
  werkstap. Warming-up en cooling-down blijven elk één stap tot Lap. Een rustig stuk helemaal
  aan het eind van de kern blijft een werkstap (het horloge slaat een herstelstap vlak voor
  Lap over). Zonder deze tabel in het artikel geldt die van de meegeleverde basiswaarden.
- `[profiles.<sport>]` (#443): per sport (`run`, `ride`, `swim`, `strength`, `pilates`, `yoga`,
  `mobility`, `core`) welke velden een stap kan hebben, in `fields`: `time`, `distance`,
  `reps`, `lap` (tot Lap), `pace`, `heart_rate`, `power`, `cadence`, `stroke`, `rest`,
  `exercise`, `weight`. Hardlopen heeft tempo, hartslag en cadans; fietsen vermogen, hartslag
  en cadans; zwemmen afstand, slag en rust; kracht, pilates, yoga en mobiliteit oefening,
  herhalingen, gewicht of tijd. De bibliotheek controleert er de stappen van een eigen
  training mee en zet een veld dat niet past grijs, met de reden; het blokkeert niets. Een
  sport die hier ontbreekt of niet klopt, komt uit de meegeleverde basiswaarden.
- `[fixed_kinds]` (#249): als welke categorie een soort vast moment uit de planbouwer telt.
  `mobility`: die week één mobiliteitssessie minder; `strength`: het vaste moment neemt de
  plaats in van de krachttraining van die dag; `core`: die week één coresessie minder (#250),
  en op die dag komt geen coresessie. Soorten: `pilates`, `yoga`,
  `core`, `mobility`, `strength`, `group_class`, `workout`. Een soort die hier niet staat,
  telt als niets: het vaste moment komt erbij en de rest van de week blijft.
- `[fixed_templates]` (#249, optioneel): per sport (`run`, `ride`, `swim`) en belasting
  (`easy`, `moderate`, `hard`) het sjabloon waaruit een vast sportmoment wordt opgebouwd,
  op de lengte van het moment (`minutes` of `scale`). Zonder sjabloon, of als het sjabloon
  niet binnen 5 minuten van die lengte komt, is een vast sportmoment één open stap op tijd,
  met zijn naam en belasting.
- `[run_power]` (#327): de zones van het loopvermogen. `model` (een naam), `upper_pct`
  (de bovengrens van elke zone in % van de vermogensdrempel uit de looptest, oplopend; de
  laatste zone is open) en optioneel `names` (een naam per zone). Hoe de looptest de
  vermogensdrempel geeft, staat bij `run_test`: `evaluation.power_pct` is het deel van het
  gemiddelde vermogen over hetzelfde testdeel als het tempo (het hele testdeel). Loopvermogen
  is een schatting die per merk en apparaat verschilt (horloge aan de pols, voetpod,
  borstband): een drempel geldt alleen voor de bron waarmee hij is gemeten. Bronnen:
  Friel (de 30'-test: drempeltempo en -vermogen over de hele 30', LTHR over de laatste 20')
  en Stryd (vijf vermogenszones als % van Critical Power). Ook deze tabel komt alleen uit dit
  artikel: zonder haar of zonder `power_pct` geeft de looptest geen vermogensdrempel en zijn
  er geen loopvermogenszones.
- `[swim_drills]` (#155): de techniekzwemsessie (`swim_technique`). `foci` is de rotatie, één
  focus per ISO-week in die volgorde; `equipment` het materiaal van de atleet; `easy` hoe de
  100's gaan als het materiaal van hun manier ontbreekt; `intro` de tekst bovenaan de
  training (`{focus}` wordt de naam van de focus) en `drills_label` het kopje boven de uitleg.
  Per focus staat in `[swim_drills.focus.<id>]` de `name`, de `hundred` (tekst en materiaal)
  en de lijst `drills`: per drill de `cue` voor het horloge, het `equipment` dat hij nodig
  heeft, de `plain` cue zonder dat materiaal en de uitleg `how`. Hoe vaak elke drill achter
  elkaar komt, staat in `drill.cue_repeat` van `[swim_technique.steps]`. Een focus of waarde die
  ontbreekt of niet klopt, komt uit de meegeleverde basiswaarden en wordt gemeld.
- `[strength_kit]` (#256): welk materiaal een krachtoefening nodig heeft. `equipment` zijn de
  items die de atleet kan uitvinken. Per Garmin-code staat in `[strength_kit.needs]` met `any`
  welk materiaal volstaat (één ervan is genoeg) en met `instead` de oefening die ervoor in de
  plaats komt, met eigen herhalingen en optioneel eigen rust (`rest_s`); de sets blijven die
  van de training. De vervangers
  zijn de lichtere varianten uit de oefeningenbibliotheek (`exercises-strength`). Een vervanger
  kan zelf ook materiaal nodig hebben. Zonder `instead`, of als de vervanger al in de training
  zit, valt de oefening weg. Ontbreekt een waarde of klopt ze niet, dan geldt die uit de
  meegeleverde basiswaarden.
- `[variation]`: oefeningen die elkaars plaats kunnen innemen, voor een atleet die afwisseling
  wil (VAR-1 tot en met VAR-8, evidence-exercise-variation). Per groep in
  `[[variation.groups]]`: `id`, `kind` (`strength`, `core` of `mobility`: in welke soort sessie
  de groep geldt), `weeks` (na hoeveel weken de volgende aan de beurt is), `loaded` (`true`: een
  zware beenoefening, dus niets nieuws vlak voor een wedstrijd), `name`, `note` (het verschil
  tussen de oefeningen, ook voor de onderrug) en `exercises`: elke oefening met haar
  Garmin-code, `label` en eigen `reps` of `time`, en zo nodig `side`, `rest_s` en `kit`; de sets
  blijven die van de training. `most` is hoeveel oefeningen van een krachtsessie hooguit
  afwijken, `intro_sets` het hoogste aantal sets in de eerste week van een nieuwe zware
  oefening, `quiet_days` hoeveel dagen voor een A- of B-wedstrijd niets nieuws meer begint. De
  tabel geldt in haar geheel; ontbreekt ze of klopt ze niet, dan gelden de meegeleverde
  basiswaarden.
- `[ride_power]` (#256): fietsen zonder vermogensmeter. `equipment` is wat de atleet kan
  uitvinken. `heart_rate` zijn punten (% FTP, % LTHR), oplopend; een doel ertussen ligt op de
  lijn ertussen. Boven `above` (% FTP) gaat een stap op gevoel, met `rpe`. `band` is hoeveel %
  FTP onder één enkele waarde de marge begint, `note` hoe de training het zegt. Een test die FTP
  meet, wordt niet omgezet: die plant de planbouwer dan niet, en een al geplande wordt de rit
  `test`, even lang.
- `[feel]`: hoe elke zone voelt, om een training in gewone taal te lezen. `effort` is per zone
  (1 tot en met 7) de inspanning van 1 tot 10, dezelfde schaal als na een training; `words` per
  taal het woord bij die zone en `talk` hoe goed je nog kunt praten. Een stap van minstens
  `other_from_s` seconden noemt naast zijn eigen doel ook de andere maten van die zone
  (hartslag, tempo; bij fietsen de hartslag bij het vermogen, volgens `[ride_power]`); in een kortere stap loopt de hartslag achter. Onder de eerste
  drempel kun je makkelijk praten, rond de eerste drempel twijfel je, boven de tweede gaat het
  niet meer (doi:10.1007/s40279-022-01690-3). Trainingen onder de eerste drempel krijgen
  meestal een 4 of lager, trainingen boven de tweede een 7 of hoger
  (doi:10.1111/j.1600-0838.2004.00418.x). De verdeling over zeven zones is onze eigen keuze. De
  tabel geldt in haar geheel; ontbreekt ze of klopt ze niet, dan gelden de meegeleverde
  basiswaarden.
- `[run_flat]` (#256): heuveltraining zonder heuvel. `equipment` is wat de atleet kan
  uitvinken, `templates` zijn de sjablonen die een heuvel nodig hebben. Die houden hun stappen,
  hartslag en rust en krijgen de `name`, `cue` en stapteksten (`work`, `recovery`) uit deze
  tabel; `note` is hoe de training het zegt.
- `[swim_pool]` (#256): `equipment` is wat een zwemtraining nodig heeft. Kan de atleet dat op
  een dag niet gebruiken, dan vervalt de zwemtraining; open water en vaste momenten blijven.
  Heeft de atleet een badlengte gekozen, dan rondt VibeSynergy de afstanden van de sjablonen af
  op hele banen; een sjabloon met de fase `test` houdt zijn afstanden.
- `kit` bij een oefening van een `mobility_*`- of `core_*`-sjabloon (#256): hetzelfde, maar
  bij de oefening zelf: `any` is het materiaal (`band`, `foam_roller`), `instead` de vervanger
  met `reps` of `time`. De vervanger mag dezelfde Garmin-code hebben, voor de uitvoering zonder
  dat materiaal. `cue_plain` bij het sjabloon is de `cue` zodra een oefening is vervangen of
  weggelaten. Noemt een label een band of foamroller, geef de oefening dan ook een `kit`.
- Mobiliteit, core en stabiliteit en de tabellen voor vaste momenten komen **alleen** uit dit
  artikel, nooit uit de meegeleverde basiswaarden: zonder de mobiliteitstabellen maakt de
  planbouwer geen mobiliteitssessies, zonder `[core]` en de `core_*`-sjablonen geen
  coresessies, en hij noemt de ontbrekende regel.

```toml
[run_recovery]
name = { nl = "Herstelloop {minutes}'", en = "Recovery run {minutes}'" }
purpose = { nl = "Herstel na een zware dag, heel rustig.", en = "Recovery after a hard day, very easy." }
cue = { nl = "Heel rustig, Z1; je kunt praten.", en = "Very easy, Z1; you can talk." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 25 }
kb_rules = ["TID-1"]

[run_recovery.steps]
work = { hr_zone = [1] }

[run_easy]
name = { nl = "Korte duurloop {minutes}'", en = "Short easy run {minutes}'" }
purpose = { nl = "Aerobe basis, praattempo.", en = "Aerobic base at talking pace." }
cue = { nl = "Rustig, praattempo.", en = "Easy, talking pace." }
phases = ["base", "build", "peak", "recovery"]
load = "easy"
params = { minutes = 40 }
kb_rules = ["TID-1"]

[run_easy.steps]
work = { hr_zone = [2] }

[run_long]
name = { nl = "Lange duurloop {minutes}'", en = "Long run {minutes}'" }
purpose = { nl = "Duurvermogen en vetverbranding.", en = "Endurance and fat use." }
cue = { nl = "Eerste 10' rustig inlopen, daarna gelijkmatig Z2.", en = "First 10' easy, then steady Z2." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { minutes = 90 }
easier = "run_easy"

[run_long.steps]
warmup = { minutes = 10, hr_zone = [1] }
work = { hr_zone = [2], min_minutes = 10 }

[run_brick]
name = { nl = "Brickloop Z2 {minutes}'", en = "Brick run Z2 {minutes}'" }
purpose = { nl = "Lopen op vermoeide benen direct na de rit.", en = "Running off the bike." }
cue = { nl = "Direct na de rit, snel omkleden. Soepel, korte passen.", en = "Straight off the bike. Short, light steps." }
phases = ["build", "peak"]
load = "moderate"
params = { minutes = 20 }
easier = "run_easy"
kb_rules = ["BRICK-1"]

[run_brick.steps]
work = { hr_zone = [2] }

[run_intervals]
name = { nl = "Intervallen {reps}x{work_min}'", en = "Intervals {reps}x{work_min}'" }
purpose = { nl = "Drempel en VO2max.", en = "Threshold and VO2max." }
cue = { nl = "Alleen bij goed herstel; anders duurloop.", en = "Only when recovered; otherwise an easy run." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 4, work_min = 4, rest_min = 2, low = 95, high = 100 }
easier = "run_easy"
kb_rules = ["TID-4"]

[run_intervals.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { target = "lthr_pct" }
recovery = { hr_zone = [1] }
cooldown = { minutes = 10, hr_zone = [1] }

[run_test]
name = { nl = "Looptest {minutes}'", en = "Run test {minutes}'" }
purpose = { nl = "Drempel bepalen: gemiddelde HR van de laatste 20'.", en = "Threshold: average HR of the last 20'." }
cue = { nl = "Uitgerust starten, vlak parcours.", en = "Start rested, flat course." }
phases = ["test"]
load = "hard"
params = { minutes = 30 }
evaluation = { lthr_last_minutes = 20, power_pct = 100 }

[run_test.steps]
warmup = { minutes = 15, hr_zone = [1, 2] }
work = { cue = { nl = "Volle bak, gelijkmatig", en = "All-out, even" } }
cooldown = { minutes = 10, hr_zone = [1] }

[ride_endurance]
name = { nl = "Duurrit Z2 {minutes}'", en = "Endurance ride Z2 {minutes}'" }
purpose = { nl = "Aerobe basis op de fiets.", en = "Aerobic base on the bike." }
cue = { nl = "Gelijkmatig, drink elk kwartier.", en = "Steady, drink every 15 minutes." }
phases = ["base", "build", "peak", "recovery"]
load = "easy"
params = { minutes = 60 }

[ride_endurance.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [80, 95] }
work = { ftp_pct = [62, 72], cadence = [80, 95], cue = { nl = "cadans 80-95 (eigen keuze binnen die band)", en = "cadence 80-95 (your own choice within that band)" }, min_minutes = 10 }
cooldown = { minutes = 10, ftp_pct = [55] }

[ride_brick]
name = { nl = "Lange rit Z2 {minutes}' (brick)", en = "Long ride Z2 {minutes}' (brick)" }
purpose = { nl = "De rit van een brick: Z2 tot het eind, geen cooling down (BRICK-4).", en = "The ride of a brick: Z2 to the end, no cool-down (BRICK-4)." }
cue = { nl = "Geen cooling down: ga direct door naar de brickloop. Eet en drink zoals in de race, op racetempo (FUEL-2), en noteer hoe je maag het doet.", en = "No cool-down: go straight into the brick run. Eat and drink as in the race, at race rate (FUEL-2), and log how your stomach copes." }
phases = ["base", "build", "peak"]
load = "easy"
params = { minutes = 105, reps = 2, work_min = 30 }   # racetempo-blokken alleen in een lange rit (BRICK-2); lengtes interpretatie
kb_rules = ["BRICK-2", "FUEL-2"]

[ride_brick.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [80, 95] }
work = { ftp_pct = [62, 72], cadence = [80, 95], cue = { nl = "cadans 80-95 (eigen keuze binnen die band)", en = "cadence 80-95 (your own choice within that band)" }, min_minutes = 10 }
race = { ftp_pct = [65, 75], cadence = [80, 95], cue = { nl = "Racetempo, gelijkmatig", en = "Race pace, steady" } }   # evenwichtig IM-vermogen, IF 0,65-0,75 (PACE-1)
recovery = { minutes = 10, ftp_pct = [55, 65], cadence = [80, 95] }

[ride_force]
name = { nl = "Kracht op de fiets {reps}x{work_min}'", en = "Force on the bike {reps}x{work_min}'" }
purpose = { nl = "Spierkracht met lage cadans.", en = "Muscular force at low cadence." }
cue = { nl = "Lage cadans, zittend, rustig bovenlichaam.", en = "Low cadence, seated, quiet upper body." }
phases = ["base", "build"]
load = "moderate"
params = { reps = 4, work_min = 5, minutes = 60 }
easier = "ride_endurance"

[ride_force.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [90, 90] }
work = { ftp_pct = [75, 85], cadence = [50, 60] }
recovery = { minutes = 3, ftp_pct = [55], cadence = [90, 90] }
cooldown = { min_minutes = 5, ftp_pct = [50, 60], cadence = [90, 90] }

[ride_sweetspot]
name = { nl = "Sweetspot {reps}x{work_min}'", en = "Sweet spot {reps}x{work_min}'" }
purpose = { nl = "Drempelvermogen opbouwen.", en = "Building threshold power." }
cue = { nl = "Alleen bij goed herstel.", en = "Only when recovered." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 3, work_min = 12 }
easier = "ride_endurance"
kb_rules = ["TID-4"]

[ride_sweetspot.steps]
warmup = { minutes = 15, ftp_pct = [50, 65], cadence = [90, 90] }
work = { ftp_pct = [88, 93] }
recovery = { minutes = 5, ftp_pct = [55] }
cooldown = { minutes = 10, ftp_pct = [50, 60] }

[ride_ftp_test]
name = { nl = "FTP-test {minutes}'", en = "FTP test {minutes}'" }
purpose = { nl = "FTP = 95% van het gemiddelde vermogen.", en = "FTP = 95% of the average power." }
cue = { nl = "Uitgerust, liefst op Zwift of de trainer.", en = "Rested, ideally on the trainer." }
phases = ["test"]
load = "hard"
params = { minutes = 20 }
evaluation = { ftp_pct = 95 }

[ride_ftp_test.steps]
warmup = { minutes = 20, ftp_pct = [50, 70], cadence = [90, 90] }
opener = { minutes = 5, ftp_pct = [105, 110] }
recovery = { minutes = 10, ftp_pct = [50] }
work = { cue = { nl = "Volle bak, gelijkmatig", en = "All-out, even" } }
cooldown = { minutes = 15, ftp_pct = [50] }

[mtb]
name = { nl = "MTB {minutes}'", en = "MTB {minutes}'" }
purpose = { nl = "Duur en techniek in het terrein.", en = "Endurance and skills off road." }
cue = { nl = "Stuur op hartslag, niet op vermogen.", en = "Ride by heart rate, not power." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { minutes = 75 }
easier = "ride_endurance"

[mtb.steps]
work = { hr_zone = [1, 2] }

[swim_technique]
name = { nl = "Zwemmen techniek", en = "Swim technique" }
purpose = { nl = "Techniek en waterligging.", en = "Technique and body position." }
cue = { nl = "Licht = RPE 3-4, Middel = RPE 5-6.", en = "Easy = RPE 3-4, Moderate = RPE 5-6." }
phases = ["base", "build", "peak", "recovery"]
load = "easy"
params = { drills = 8, sets = 5, week = 1 }
scale = { param = "sets", min = 3, max = 12 }   # de 100's nemen de minuten van de training op (#285)

[swim_technique.steps]
warmup = { metres = 300, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
drill = { metres = 50, pace_zone = [2], cue_repeat = 2 }
drill_rest = { seconds = 20 }
hundred = { metres = 100, pace_zone = [2] }
hundred_rest = { seconds = 20 }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

[swim_endurance]
name = { nl = "Zwemmen duur", en = "Swim endurance" }
purpose = { nl = "Aerobe zwemduur.", en = "Aerobic swim endurance." }
cue = { nl = "Middel = RPE 5-6, gelijkmatig.", en = "Moderate = RPE 5-6, steady." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { reps = 4, metres = 300 }
scale = { param = "reps", min = 2, max = 8 }
easier = "swim_technique"

[swim_endurance.steps]
warmup = { metres = 300, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
work = { pace_zone = [2], cue = { nl = "Middel", en = "Moderate" } }
rest = { seconds = 30 }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

[swim_css_test]
name = { nl = "CSS-test 400/200", en = "CSS test 400/200" }
purpose = { nl = "CSS = (400 m - 200 m) / (t400 - t200).", en = "CSS = (400 m - 200 m) / (t400 - t200)." }
cue = { nl = "Beide stukken voluit, rust 5'.", en = "Both efforts all out, 5' rest." }
phases = ["test"]
load = "hard"
params = {}

[swim_css_test.steps]
warmup = { metres = 400, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
long_effort = { metres = 400, cue = { nl = "Zwaar 400 voluit", en = "Hard 400 all-out" } }
rest = { minutes = 5 }
short_effort = { metres = 200, cue = { nl = "Zwaar 200 voluit", en = "Hard 200 all-out" } }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

[garmin_swim]
words = { Licht = "easy", Middel = "moderate", Zwaar = "hard", Easy = "easy", Moderate = "moderate", Hard = "hard" }
pace_zone = { 1 = "easy", 2 = "moderate", 3 = "hard" }

[group_training]
# Groepstrainingen uit het schema van de loopgroep (#447): welke woorden in een stap een
# rustig deel tussen twee blokken aanwijzen (DL1, dribbelen, wandelen, rust). Zo'n deel
# wordt op het horloge een herstelstap, geen looptempo. Een woord telt als begin van een
# woord in de tekst van de stap.
easy_words = ["dl1", "dribbel", "jog", "wandel", "rust", "herstel", "uitdribbel", "walk", "easy"]

[profiles.run]
# Sportprofielen (#443): welke velden een stap van een training in deze sport kan hebben. De
# bibliotheek leest ze om de stappen van een eigen training te controleren; een veld dat niet
# past, staat grijs met de reden. De waarden zelf (tempo, cadans, zones) staan in de sjablonen.
fields = ["time", "distance", "lap", "pace", "heart_rate", "cadence"]

[profiles.ride]
fields = ["time", "distance", "lap", "power", "heart_rate", "cadence"]

[profiles.swim]
fields = ["distance", "time", "lap", "pace", "stroke", "rest"]

[profiles.strength]
fields = ["exercise", "reps", "weight", "time", "lap", "rest"]

[profiles.pilates]
fields = ["exercise", "reps", "weight", "time", "lap", "rest"]

[profiles.yoga]
fields = ["exercise", "reps", "time", "lap", "rest"]

[profiles.mobility]
fields = ["exercise", "reps", "time", "lap", "rest"]

[profiles.core]
fields = ["exercise", "reps", "weight", "time", "lap", "rest"]

[swim_drills]
# De techniekzwemsessie (`swim_technique`): welke drills in welke volgorde per weekfocus, met welk
# materiaal (#155). Eén focus per ISO-week, de rotatie loopt in de volgorde van `foci`. Per
# focus de drills (elke drill `cue_repeat` keer achter elkaar, zie [swim_technique.steps]) en
# één manier om de 100's te zwemmen. Een drill waarvan het materiaal ontbreekt, valt terug op
# `plain`. De cue is kort, want hij staat op het horloge; `how` is de uitleg in de beschrijving.
# Waarom en bronnen: swim-technique-drills.
foci = ["balance", "catch", "open_water", "breathing", "length"]
equipment = ["pull_buoy", "kickboard", "fins", "snorkel", "paddles"]   # de tas van de atleet
easy = { nl = "Rustig", en = "Relaxed" }   # de 100's als het materiaal ontbreekt
drills_label = { nl = "Drills:", en = "Drills:" }
intro = { nl = "Techniek, focus deze week: {focus}. Per drill 2x50; daarna de 100's rustig en pas toe wat je voelde. Licht = RPE 3-4, Middel = RPE 5-6.", en = "Technique, this week's focus: {focus}. Each drill 2x50; then the 100s easy, applying what you felt. Easy = RPE 3-4, Moderate = RPE 5-6." }   # {focus} wordt de naam van de focus

[swim_drills.focus.balance]
name = { nl = "balans en rotatie", en = "balance and rotation" }
hundred = { nl = "Rustig · rotatie", en = "Relaxed · rotation", equipment = [] }

[[swim_drills.focus.balance.drills]]
cue = { nl = "Superman · snorkel", en = "Superman · snorkel" }
equipment = ["snorkel"]
plain = { nl = "Superman glijden", en = "Superman glide" }
how = { nl = "Op je buik, beide armen gestrekt vooruit, gezicht naar beneden. Rustig trappen; hoofd laag, borst iets omlaag, heupen hoog.", en = "On your front, both arms forward, face down. Kick easy; head low, chest slightly down, hips high." }

[[swim_drills.focus.balance.drills]]
cue = { nl = "Zijkick · zoomers", en = "Side kick · fins" }
equipment = ["fins"]
plain = { nl = "Zijkick", en = "Side kick" }
how = { nl = "Op je zij, onderste arm vooruit, bovenste arm langs je lichaam. Trap rustig; draai alleen je hoofd mee om te ademen.", en = "On your side, lower arm forward, top arm along your body. Kick easy; turn only your head to breathe." }

[[swim_drills.focus.balance.drills]]
cue = { nl = "6-1-6 · zoomers", en = "6-1-6 · fins" }
equipment = ["fins"]
plain = { nl = "6-1-6", en = "6-1-6" }
how = { nl = "6 trappen op je zij, één slag naar de andere zij, weer 6 trappen. Draai je hele lijf in één keer, vanuit de heup.", en = "6 kicks on your side, one stroke to the other side, 6 kicks again. Rotate your whole body at once, from the hips." }

[[swim_drills.focus.balance.drills]]
cue = { nl = "Rotatie · boei", en = "Rotation · buoy" }
equipment = ["pull_buoy"]
plain = { nl = "Rotatie, 3 slagen", en = "Rotation, 3 strokes" }
how = { nl = "Gewoon zwemmen met de boei tussen je benen; voel bij elke slag je schouder en heup samen naar boven draaien.", en = "Swim normally with the buoy between your legs; feel shoulder and hip roll up together on each stroke." }

[swim_drills.focus.catch]
name = { nl = "catch en trek", en = "catch and pull" }
hundred = { nl = "Rustig · vroege grip", en = "Relaxed · early catch", equipment = [] }

[[swim_drills.focus.catch.drills]]
cue = { nl = "Vuist / open hand", en = "Fist / open hand" }
equipment = []
plain = { nl = "Vuist / open hand", en = "Fist / open hand" }
how = { nl = "25 m met gesloten vuisten, 25 m met open hand. Zoek met de vuist steun met je onderarm; voel daarna hoeveel meer water je hand pakt.", en = "25 m with closed fists, 25 m open hand. With fists, grip the water with your forearm; then feel how much more water your hand holds." }

[[swim_drills.focus.catch.drills]]
cue = { nl = "Sculling · boei", en = "Sculling · buoy" }
equipment = ["pull_buoy"]
plain = { nl = "Sculling", en = "Sculling" }
how = { nl = "Boei tussen je benen, armen vooruit, handen maken kleine achtjes net onder het water. Voel de druk op je handpalmen; langzaam vooruit is genoeg.", en = "Buoy between your legs, arms forward, hands make small figure-eights just under the water. Feel the pressure on your palms; slow progress is fine." }

[[swim_drills.focus.catch.drills]]
cue = { nl = "Catch-up · snorkel", en = "Catch-up · snorkel" }
equipment = ["snorkel"]
plain = { nl = "Catch-up", en = "Catch-up" }
how = { nl = "Eén arm blijft voor gestrekt tot de andere hand hem aantikt. Zet je hand ver voor in en pak het water vroeg, met de elleboog hoog.", en = "One arm stays forward until the other hand touches it. Enter far forward and catch early, elbow high." }

[[swim_drills.focus.catch.drills]]
cue = { nl = "Eenarmig · zoomers", en = "Single arm · fins" }
equipment = ["fins"]
plain = { nl = "Eenarmig", en = "Single arm" }
how = { nl = "Eén arm zwemt, de andere ligt vooruit. Per 25 m wisselen. Adem naar de kant van de stilliggende arm; let op een lange, rustige trek.", en = "One arm swims, the other stays forward; switch every 25 m. Breathe to the side of the still arm; make each pull long and calm." }

[swim_drills.focus.open_water]
name = { nl = "buitenzwemmen", en = "open water" }
hundred = { nl = "Kijken elke 9", en = "Sight every 9", equipment = [] }

[[swim_drills.focus.open_water.drills]]
cue = { nl = "Kijken elke 6", en = "Sight every 6" }
equipment = []
plain = { nl = "Kijken elke 6", en = "Sight every 6" }
how = { nl = "Elke 6 slagen kort vooruit kijken: ogen net boven water (krokodillenogen), dan opzij ademen. Hoofd zo laag mogelijk houden.", en = "Every 6 strokes look forward briefly: eyes just above water (crocodile eyes), then breathe to the side. Keep the head as low as you can." }

[[swim_drills.focus.open_water.drills]]
cue = { nl = "Tarzan 25 / crawl 25", en = "Tarzan 25 / crawl 25" }
equipment = []
plain = { nl = "Tarzan 25 / crawl 25", en = "Tarzan 25 / crawl 25" }
how = { nl = "25 m crawl met het hoofd boven water en kijkend vooruit (sterke beenslag), dan 25 m gewone crawl. Goed voor oriënteren en drukte bij de start.", en = "25 m front crawl with your head up, looking ahead (strong kick), then 25 m normal crawl. Good for sighting and a busy start." }

[[swim_drills.focus.open_water.drills]]
cue = { nl = "Start diep water", en = "Deep-water start" }
equipment = []
plain = { nl = "Start diep water", en = "Deep-water start" }
how = { nl = "Begin elke 50 vanuit stil liggen in het diepe, zonder afzet: 6-8 snelle slagen om op gang te komen, dan rustig door.", en = "Start each 50 from still in deep water, no push-off: 6-8 quick strokes to get going, then settle." }

[[swim_drills.focus.open_water.drills]]
cue = { nl = "Keren zonder muur", en = "Turn without wall" }
equipment = []
plain = { nl = "Keren zonder muur", en = "Turn without wall" }
how = { nl = "Keer halverwege en aan het eind zonder de muur te raken, zoals rond een boei: korte draai op je rug of zij en direct doorzwemmen.", en = "Turn midway and at the end without touching the wall, as round a buoy: a short roll on your back or side and swim straight on." }

[swim_drills.focus.breathing]
name = { nl = "ademhaling", en = "breathing" }
hundred = { nl = "Rustig · ademen 3", en = "Relaxed · breathe 3", equipment = [] }

[[swim_drills.focus.breathing.drills]]
cue = { nl = "Ademen 3-5-7", en = "Breathe 3-5-7" }
equipment = []
plain = { nl = "Ademen 3-5-7", en = "Breathe 3-5-7" }
how = { nl = "Per 25 m: adem om de 3, dan om de 5 slagen (of 7 als het lukt). Blaas rustig en volledig uit onder water.", en = "Per 25 m: breathe every 3, then every 5 strokes (or 7 if you can). Exhale calmly and fully under water." }

[[swim_drills.focus.breathing.drills]]
cue = { nl = "Bilateraal 3", en = "Bilateral 3" }
equipment = []
plain = { nl = "Bilateraal 3", en = "Bilateral 3" }
how = { nl = "Adem steeds om de 3 slagen, dus om en om links en rechts. Eén oog blijft in het water; niet optillen.", en = "Breathe every 3 strokes, so left and right in turn. One eye stays in the water; do not lift." }

[[swim_drills.focus.breathing.drills]]
cue = { nl = "Uitademen · snorkel", en = "Exhale · snorkel" }
equipment = ["snorkel"]
plain = { nl = "Bubbels uitademen", en = "Bubble exhale" }
how = { nl = "Met snorkel: adem continu uit door je neus onder water en adem in door de snorkel. Ontspan je nek en schouders.", en = "With the snorkel: exhale steadily through your nose under water and inhale through the snorkel. Relax neck and shoulders." }

[[swim_drills.focus.breathing.drills]]
cue = { nl = "Kick plank · ademen", en = "Board kick · breathe" }
equipment = ["kickboard"]
plain = { nl = "Benen, ademen opzij", en = "Kick, breathe side" }
how = { nl = "Plank in één hand vooruit, op je zij trappen; draai je hoofd om opzij te ademen en terug naar het water.", en = "Board in one hand forward, kick on your side; turn your head to breathe to the side and back into the water." }

[swim_drills.focus.length]
name = { nl = "slaglengte", en = "stroke length" }
hundred = { nl = "Pull · boei", en = "Pull · buoy", equipment = ["pull_buoy"] }

[[swim_drills.focus.length.drills]]
cue = { nl = "Slagen tellen", en = "Count strokes" }
equipment = []
plain = { nl = "Slagen tellen", en = "Count strokes" }
how = { nl = "Tel je slagen per 25 m. Probeer bij de tweede 25 er één minder te maken, zonder langzamer te gaan.", en = "Count your strokes per 25 m. On the second 25 try one fewer, without going slower." }

[[swim_drills.focus.length.drills]]
cue = { nl = "Catch-up · zoomers", en = "Catch-up · fins" }
equipment = ["fins"]
plain = { nl = "Catch-up", en = "Catch-up" }
how = { nl = "Eén arm blijft voor gestrekt tot de andere hand hem aantikt. Zet je hand ver voor in en pak het water vroeg, met de elleboog hoog.", en = "One arm stays forward until the other hand touches it. Enter far forward and catch early, elbow high." }

[[swim_drills.focus.length.drills]]
cue = { nl = "Glijfase lang", en = "Long glide" }
equipment = []
plain = { nl = "Glijfase lang", en = "Long glide" }
how = { nl = "Laat na elke slag je voorste arm even gestrekt liggen en glijd; begin de trek pas als de andere hand bijna vooraan is.", en = "After each stroke let the front arm stay stretched and glide; start the pull only when the other hand is almost forward." }

[[swim_drills.focus.length.drills]]
cue = { nl = "Pull · boei+paddles", en = "Pull · buoy+paddles" }
equipment = ["pull_buoy", "paddles"]
plain = { nl = "Pull", en = "Pull" }
how = { nl = "Boei tussen je benen (en paddles als je schouders goed voelen). Lange trek tot langs je heup, rustig tempo.", en = "Buoy between your legs (and paddles if your shoulders feel fine). Long pull to your hip, easy pace." }

[run_power]
# Loopvermogen (#327): zone 1-5 als % van de drempel uit de looptest. Interpretatie van
# Stryds vijf zones (Easy, Moderate, Threshold, Interval, Repetition; % van Critical Power).
# Alleen vergelijkbaar met vermogen van dezelfde bron (horloge, voetpod, borstband).
model = "stryd_cp"
upper_pct = [80, 90, 100, 115]

[fixed_kinds]
yoga = "mobility"
mobility = "mobility"
pilates = "core"
core = "core"
strength = "strength"

[fixed_templates]
run = { easy = "run_easy", moderate = "run_easy", hard = "run_intervals" }
ride = { easy = "ride_endurance", moderate = "ride_endurance", hard = "ride_sweetspot" }
swim = { easy = "swim_technique", moderate = "swim_endurance", hard = "swim_endurance" }

# Wat een krachtoefening nodig heeft (#256): één van de items in `any` is genoeg. Kan de
# atleet geen ervan gebruiken, dan komt `instead` ervoor in de plaats, met eigen herhalingen en rust.
[strength_kit]
equipment = ["barbell", "dumbbells", "cable_machine", "pull_up_bar"]

[strength_kit.needs]
"SQUAT/BARBELL_BACK_SQUAT" = { any = ["barbell"], instead = { code = "SQUAT/GOBLET_SQUAT", reps = 12, rest_s = 90, label = { nl = "Goblet squat", en = "Goblet squat" } } }
"SQUAT/GOBLET_SQUAT" = { any = ["dumbbells"], instead = { code = "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS", reps = 15, rest_s = 60, label = { nl = "Step-ups kniehoogte", en = "Step-ups to knee height" } } }
"DEADLIFT/ROMANIAN_DEADLIFT" = { any = ["barbell", "dumbbells"], instead = { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", reps = 12, rest_s = 45, side = "both", label = { nl = "Heupbrug op een been", en = "Single-leg glute bridge" } } }
"DEADLIFT/SINGLE_LEG_ROMANIAN_DEADLIFT_WITH_DUMBBELL" = { any = ["dumbbells"], instead = { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", reps = 12, rest_s = 45, side = "both", label = { nl = "Heupbrug op een been", en = "Single-leg glute bridge" } } }
"HIP_RAISE/BARBELL_HIP_THRUST_WITH_BENCH" = { any = ["barbell", "dumbbells"], instead = { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", reps = 12, rest_s = 45, side = "both", label = { nl = "Heupbrug op een been", en = "Single-leg glute bridge" } } }
"LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT" = { any = ["barbell"], instead = { code = "LUNGE/WALKING_LUNGE", reps = 20, rest_s = 75, label = { nl = "Walking lunge, 10 per been", en = "Walking lunge, 10 per leg" } } }
"PULL_UP/LAT_PULLDOWN" = { any = ["cable_machine"], instead = { code = "ROW/INVERTED_ROW", reps = 10, rest_s = 75, label = { nl = "Inverted row", en = "Inverted row" } } }
"ROW/INVERTED_ROW" = { any = ["barbell"], instead = { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", reps = 12, rest_s = 45, label = { nl = "Y-raise op de buik", en = "Prone Y raise" } } }
"LEG_RAISE/HANGING_KNEE_RAISE" = { any = ["pull_up_bar"], instead = { code = "HIP_STABILITY/DEAD_BUG", reps = 10, rest_s = 30, label = { nl = "Dead bug", en = "Dead bug" } } }
"CALF_RAISE/STANDING_BARBELL_CALF_RAISE" = { any = ["barbell"], instead = { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", reps = 12, rest_s = 45, side = "both", label = { nl = "Kuitheffing op één been", en = "Single-leg calf raise" } } }
"CALF_RAISE/WEIGHTED_SEATED_CALF_RAISE" = { any = ["barbell", "dumbbells"], instead = { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", reps = 12, rest_s = 45, side = "both", label = { nl = "Kuitheffing op één been", en = "Single-leg calf raise" } } }

# Oefeningen die elkaars plaats kunnen innemen (VAR-3): zelfde beweging, niet hetzelfde gewicht.
# Zittend kuitheffen vervangt staand niet (VAR-6); `weeks`, `most` en `quiet_days` zijn oordeel.
[variation]
most = 2
intro_sets = 2
quiet_days = { A = 28, B = 14 }

[[variation.groups]]
id = "hinge"
kind = "strength"
weeks = 8
loaded = true
name = { nl = "Heupscharnier", en = "Hip hinge" }
note = { nl = "Op één been: minder gewicht en meer balans, waarschijnlijk minder last op de onderrug. Op twee benen: zwaarder te laden.", en = "On one leg: less weight and more balance, probably less load on the lower back. On two legs: can be loaded more heavily." }
exercises = [
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", reps = 8, rest_s = 120, label = { nl = "Roemeense deadlift, rug neutraal", en = "Romanian deadlift, neutral back" } },
  { code = "DEADLIFT/SINGLE_LEG_ROMANIAN_DEADLIFT_WITH_DUMBBELL", reps = 8, side = "both", rest_s = 90, label = { nl = "Roemeense deadlift op één been, tot kniehoogte, rug neutraal", en = "Single-leg Romanian deadlift, to knee height, neutral back" } },
]

[[variation.groups]]
id = "single_leg_knee"
kind = "strength"
weeks = 4
loaded = true
name = { nl = "Benen, één voor één", en = "Legs, one at a time" }
note = { nl = "De split squat laat het meeste gewicht toe; de step-up geeft weinig spierpijn; de lunge vraagt de meeste balans en remkracht.", en = "The split squat allows the most weight; the step-up gives little soreness; the lunge asks the most balance and braking." }
exercises = [
  { code = "LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT", reps = 8, side = "both", rest_s = 90, label = { nl = "Bulgaarse split squat met stang", en = "Barbell Bulgarian split squat" } },
  { code = "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS", reps = 16, rest_s = 75, label = { nl = "Step-ups kniehoogte, 8 per been", en = "Step-ups to knee height, 8 per leg" } },
  { code = "LUNGE/WALKING_LUNGE", reps = 20, rest_s = 75, label = { nl = "Walking lunge, 10 per been", en = "Walking lunge, 10 per leg" } },
]

[[variation.groups]]
id = "calf_straight"
kind = "strength"
weeks = 4
loaded = false
name = { nl = "Kuit, gestrekte knie", en = "Calf, straight knee" }
note = { nl = "Op één been draagt de kuit twee keer zoveel zonder stang en vraagt hij meer balans.", en = "On one leg the calf carries twice as much without a bar and needs more balance." }
exercises = [
  { code = "CALF_RAISE/STANDING_BARBELL_CALF_RAISE", reps = 15, rest_s = 45, label = { nl = "Kuitheffing staand", en = "Standing calf raise" } },
  { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", reps = 12, side = "both", rest_s = 45, label = { nl = "Kuitheffing op één been", en = "Single-leg calf raise" } },
]

[[variation.groups]]
id = "anti_rotation"
kind = "core"
weeks = 3
loaded = false
name = { nl = "Romp stil houden", en = "Keeping the trunk still" }
note = { nl = "De bird dog is lichter; de schoudertik vraagt meer van polsen en schouders.", en = "The bird dog is lighter; the shoulder tap asks more of wrists and shoulders." }
exercises = [
  { code = "PLANK/STRAIGHT_ARM_PLANK_WITH_SHOULDER_TOUCH", reps = 10, rest_s = 15, label = { nl = "Hoge plank met schoudertik: voeten breed, heupen draaien niet mee", en = "High plank with shoulder tap: feet wide, hips do not rotate" } },
  { code = "HYPEREXTENSION/BACK_EXTENSION_WITH_OPPOSITE_ARM_AND_LEG_REACH", reps = 8, side = "both", rest_s = 15, label = { nl = "Bird dog: tegenovergestelde arm en been lang, bekken stil", en = "Bird dog: opposite arm and leg long, pelvis still" } },
]

[[variation.groups]]
id = "anti_extension"
kind = "core"
weeks = 3
loaded = false
name = { nl = "Voorkant van de romp", en = "Front of the trunk" }
note = { nl = "De dead bug is het lichtst en vraagt de meeste controle; de plank belast ook de schouders.", en = "The dead bug is the lightest and asks the most control; the plank also loads the shoulders." }
exercises = [
  { code = "PLANK/PLANK", time = "30s", rest_s = 15, label = { nl = "Plank op de onderarmen: lijn van hoofd tot hielen", en = "Forearm plank: a line from head to heels" } },
  { code = "HIP_STABILITY/DEAD_BUG", reps = 10, rest_s = 15, label = { nl = "Dead bug: onderrug blijft op de mat", en = "Dead bug: lower back stays on the mat" } },
]

[[variation.groups]]
id = "bridge"
kind = "core"
weeks = 3
loaded = false
name = { nl = "Heupbrug", en = "Glute bridge" }
note = { nl = "Marcheren vraagt meer controle van het bekken.", en = "Marching asks more pelvic control." }
exercises = [
  { code = "HIP_RAISE/HIP_RAISE", reps = 12, rest_s = 15, label = { nl = "Heupbrug: knieën heupbreed, druk door de hielen, bekken recht", en = "Glute bridge: knees hip-width, push through your heels, pelvis level" } },
  { code = "HIP_RAISE/MARCHING_HIP_RAISE", reps = 10, rest_s = 15, label = { nl = "Heupbrug met marcheren: bekken blijft hoog en recht", en = "Marching glute bridge: pelvis stays high and level" } },
]

[[variation.groups]]
id = "lateral_hip"
kind = "core"
weeks = 3
loaded = false
name = { nl = "Zijkant van de heup", en = "Side of the hip" }
note = { nl = "Het been heffen gaat zonder materiaal; zijwaarts stappen is staand en vraagt een band.", en = "The leg raise needs no equipment; the band walk is done standing and needs a band." }
exercises = [
  { code = "HIP_STABILITY/SIDE_LYING_LEG_RAISE", reps = 12, side = "both", rest_s = 15, label = { nl = "Been heffen in zijlig: tenen naar voren, been iets achter de romp", en = "Side-lying leg raise: toes forward, leg slightly behind your body" } },
  { code = "BANDED_EXERCISES/LATERAL_BAND_WALKS", reps = 12, rest_s = 15, kit = { any = ["band"] }, label = { nl = "Zijwaarts stappen met miniband: licht door de knieën, knieën naar buiten", en = "Lateral band walk: knees soft, knees pushed out" } },
]

[[variation.groups]]
id = "hip_flexor"
kind = "mobility"
weeks = 2
loaded = false
name = { nl = "Heupbuigers", en = "Hip flexors" }
note = { nl = "Met het bovenbeen erbij is er meer druk op de knie.", en = "With the thigh included there is more pressure on the knee." }
exercises = [
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", time = "30s", side = "both", label = { nl = "Heupbuiger in halfgeknielde stand: bil aan, bekken recht", en = "Half-kneeling hip flexor stretch: glute on, pelvis level" } },
  { code = "WARM_UP/STRETCH_HIP_FLEXOR_AND_QUAD", time = "30s", side = "both", label = { nl = "Heupbuiger en bovenbeen: knie op de mat, pak de achterste voet, bil aan", en = "Hip flexor and quad stretch: knee on the mat, take the back foot, glute on" } },
]

[[variation.groups]]
id = "hip_rotation"
kind = "mobility"
weeks = 2
loaded = false
name = { nl = "Heuprotatie en billen", en = "Hip rotation and glutes" }
note = { nl = "De 90/90 oefent ook naar binnen draaien; de duif gaat dieper en is zwaarder voor de knie.", en = "The 90/90 also trains turning inwards; the pigeon goes deeper and is harder on the knee." }
exercises = [
  { code = "WARM_UP/STRETCH_90_90", time = "30s", side = "both", label = { nl = "90/90-heup: borst hoog, kantel rustig over de voorste knie", en = "90/90 hip stretch: chest up, tip gently over the front knee" } },
  { code = "WARM_UP/STRETCH_PIGEON_POSE", time = "30s", side = "both", label = { nl = "Duif: heup recht naar de mat, rustig uitademen", en = "Pigeon: hip straight down to the mat, breathe out slowly" } },
]

[[variation.groups]]
id = "hamstrings"
kind = "mobility"
weeks = 2
loaded = false
name = { nl = "Hamstrings", en = "Hamstrings" }
note = { nl = "Liggend is de rug gesteund; staand gaat zonder mat of band.", en = "Lying down the back is supported; standing needs no mat or band." }
exercises = [
  { code = "WARM_UP/STRETCH_HAMSTRING", time = "30s", side = "both", kit = { any = ["band"] }, label = { nl = "Hamstring met band: knie licht gebogen, rug lang", en = "Hamstring stretch with band: knee slightly bent, long back" } },
  { code = "WARM_UP/STANDING_HAMSTRING_STRETCH", time = "30s", side = "both", label = { nl = "Hamstring staand, hiel op een verhoging: rug lang, kantel vanuit de heup", en = "Standing hamstring stretch, heel raised: long back, hinge from the hip" } },
]

[[variation.groups]]
id = "upper_back_rotation"
kind = "mobility"
weeks = 2
loaded = false
name = { nl = "Bovenrug draaien", en = "Upper back rotation" }
note = { nl = "In zijlig is het makkelijkst; met de uitvalspas doen heupen en balans mee.", en = "Lying on your side is easiest; the lunge adds hips and balance." }
exercises = [
  { code = "WARM_UP/THORACIC_ROTATION", reps = 6, side = "both", label = { nl = "Open boek in zijlig: volg je hand met je ogen", en = "Open book: follow your hand with your eyes" } },
  { code = "WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST", reps = 5, side = "both", label = { nl = "Uitvalspas met draai: elleboog naar de voet, dan arm open naar het plafond", en = "Lunge with spinal twist: elbow to the foot, then arm open to the ceiling" } },
]

[[variation.groups]]
id = "lower_back_easy"
kind = "mobility"
weeks = 2
loaded = false
name = { nl = "Onderrug, rustig", en = "Lower back, easy" }
note = { nl = "Beide zijn licht en passen na een zware dag.", en = "Both are light and suit the day after hard work." }
exercises = [
  { code = "WARM_UP/STRETCH_LYING_KNEE_TO_CHEST", time = "30s", side = "both", label = { nl = "Knie naar de borst op je rug: andere been lang op de mat", en = "Knee to chest on your back: other leg long on the mat" } },
  { code = "WARM_UP/STRETCH_LYING_SPINAL_TWIST", time = "30s", side = "both", label = { nl = "Liggende draai: schouders op de mat, knie rustig over", en = "Lying spinal twist: shoulders on the mat, knee gently across" } },
]

# Fietsen zonder vermogensmeter (#256). `heart_rate` zijn punten (% FTP, % LTHR) op de grenzen van
# Coggans niveaus: 55/68, 75/83, 90/94, 105/105 (Coggan, Power Training Levels). Daartussen loopt
# de waarde recht door; het punt 45/55 en `band` zijn interpretatie. Boven `above` loopt de
# hartslag te ver achter en stuurt de rit op gevoel (`rpe`).
[ride_power]
equipment = ["power_meter"]
heart_rate = [[45, 55], [55, 68], [75, 83], [90, 94], [105, 105]]
above = 105
rpe = [8, 9]
band = 5
note = { nl = "op hartslag in plaats van vermogen", en = "by heart rate instead of power" }
test = "ride_endurance"

[feel]
effort = [2, 3, 5, 7, 8, 9, 10]
other_from_s = 180

[feel.words]
nl = ["rustig", "rustig", "vlot", "stevig", "hard", "heel hard", "voluit"]
en = ["easy", "easy", "brisk", "firm", "hard", "very hard", "all out"]

[feel.talk]
nl = ["je kunt makkelijk praten", "je kunt hele zinnen praten", "korte zinnen lukken nog", "nog een paar woorden", "praten lukt niet meer", "praten lukt niet meer", "praten lukt niet meer"]
en = ["you can talk easily", "you can talk in full sentences", "short sentences still work", "just a few words", "too hard to talk", "too hard to talk", "too hard to talk"]

[strength_aa]
name = { nl = "Kracht basis: pezen en techniek {minutes} min", en = "Strength base: tendons and technique {minutes} min" }
purpose = { nl = "Anatomische adaptatie: pezen en techniek.", en = "Anatomical adaptation: tendons and technique." }
cue = { nl = "Licht gewicht, techniek eerst, nooit tot falen.", en = "Light weights, technique first, never to failure." }
phases = ["base"]
load = "moderate"
params = { sets = 2, reps = 15, minutes = 40 }
kb_rules = ["STR-1"]
exercises = [
  { code = "SQUAT/GOBLET_SQUAT", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Goblet squat", en = "Goblet squat" } },
  { code = "SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Step-ups kniehoogte", en = "Step-ups to knee height" } },
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Roemeense deadlift", en = "Romanian deadlift" } },
  { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", sets = 4, reps = "reps", rest_s = 20, label = { nl = "Heupbrug op een been", en = "Single-leg glute bridge" } },
  { code = "PULL_UP/LAT_PULLDOWN", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Lat pulldown", en = "Lat pulldown" } },
  { code = "CALF_RAISE/STANDING_CALF_RAISE", sets = "sets", reps = 20, rest_s = 45, label = { nl = "Kuitheffing, gestrekte knie", en = "Calf raise, straight knee" } },
  { code = "HIP_STABILITY/DEAD_BUG", sets = 2, reps = 10, rest_s = 30, label = { nl = "Dead bug", en = "Dead bug" } },
  { code = "PLANK/SIDE_PLANK", sets = 3, time = "30s", side = "both", rest_s = 30, label = { nl = "Zijplank", en = "Side plank" } },
]

[strength_aa.steps]
warmup = { minutes = 5, cue = { nl = "Rustig fietsen of roeien", en = "Easy cycling or rowing" } }

[strength_mt_a]
name = { nl = "Kracht opbouw: squat {minutes} min", en = "Strength build: squat {minutes} min" }
purpose = { nl = "Maximale transitie, squat-focus.", en = "Maximum transition, squat focus." }
cue = { nl = "Zwaar, maar je houdt 1 tot 3 herhalingen over; nooit tot falen.", en = "Hard, but keep 1 to 3 reps in reserve; never to failure." }
phases = ["base", "build"]
load = "hard"
params = { sets = 3, reps = 10, minutes = 55 }
easier = "strength_sm"
kb_rules = ["STR-1"]
# De derde beenoefening na squat en RDL: hooguit 8 per been, elk been een eigen stap zodat het
# horloge per been telt (3x10 per been te veel, 3x8 met 20 kg goed).
exercises = [
  { code = "CORE/INCHWORM", sets = 1, reps = 6, rest_s = 30, label = { nl = "Inchworm", en = "Inchworm" } },
  { code = "SQUAT/BARBELL_BACK_SQUAT", sets = "sets", reps = "reps", rest_s = 120, label = { nl = "Back squat", en = "Back squat" } },
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", sets = "sets", reps = "reps", rest_s = 120, label = { nl = "Roemeense deadlift", en = "Romanian deadlift" } },
  { code = "LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT", sets = "sets", reps = "reps", reps_max = 8, side = "both", rest_s = 90, label = { nl = "Bulgaarse split squat met stang", en = "Barbell Bulgarian split squat" } },
  { code = "ROW/INVERTED_ROW", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Inverted row", en = "Inverted row" } },
  { code = "LEG_RAISE/HANGING_KNEE_RAISE", sets = "sets", reps = 10, rest_s = 45, label = { nl = "Hangend knieheffen", en = "Hanging knee raise" } },
  { code = "CALF_RAISE/STANDING_BARBELL_CALF_RAISE", sets = "sets", reps = 15, rest_s = 45, label = { nl = "Kuitheffing staand", en = "Standing calf raise" } },
  { code = "PLANK/SIDE_PLANK", sets = 2, time = "40s", side = "both", rest_s = 30, label = { nl = "Zijplank", en = "Side plank" } },
]

[strength_mt_a.steps]
warmup = { minutes = 5, cue = { nl = "Rustig fietsen of roeien", en = "Easy cycling or rowing" } }

[strength_mt_b]
name = { nl = "Kracht opbouw: heup {minutes} min", en = "Strength build: hips {minutes} min" }
purpose = { nl = "Maximale transitie, heup-focus met de Roemeense deadlift.", en = "Maximum transition, hip focus with the Romanian deadlift." }
cue = { nl = "Stevig, rug neutraal, nooit tot falen.", en = "Firm effort, neutral back, never to failure." }
phases = ["base", "build"]
load = "hard"
params = { sets = 3, reps = 8, minutes = 50 }
easier = "strength_sm"
kb_rules = ["STR-1"]
# De Roemeense deadlift, niet de deadlift vanaf de vloer: lichter voor de onderrug.
exercises = [
  { code = "CORE/INCHWORM", sets = 1, reps = 6, rest_s = 30, label = { nl = "Inchworm", en = "Inchworm" } },
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", sets = "sets", reps = "reps", rest_s = 120, label = { nl = "Roemeense deadlift, rug neutraal", en = "Romanian deadlift, neutral back" } },
  { code = "HIP_RAISE/BARBELL_HIP_THRUST_WITH_BENCH", sets = "sets", reps = 12, rest_s = 90, label = { nl = "Hip thrust tegen bank", en = "Hip thrust against a bench" } },
  { code = "LUNGE/WALKING_LUNGE", sets = "sets", reps = 20, rest_s = 75, label = { nl = "Walking lunge, 10 per been", en = "Walking lunge, 10 per leg" } },
  { code = "PULL_UP/LAT_PULLDOWN", sets = "sets", reps = "reps", rest_s = 75, label = { nl = "Lat pulldown", en = "Lat pulldown" } },
  { code = "PUSH_UP/PUSH_UP", sets = "sets", reps = 12, rest_s = 60, label = { nl = "Push-up, romp recht", en = "Push-up, body straight" } },
  { code = "CALF_RAISE/WEIGHTED_SEATED_CALF_RAISE", sets = "sets", reps = 15, rest_s = 45, label = { nl = "Kuitheffing zittend", en = "Seated calf raise" } },
  { code = "CORE/RUSSIAN_TWIST", sets = 2, reps = 20, rest_s = 30, label = { nl = "Russian twist", en = "Russian twist" } },
]

[strength_mt_b.steps]
warmup = { minutes = 5, cue = { nl = "Rustig fietsen of roeien", en = "Easy cycling or rowing" } }

[strength_ms]
name = { nl = "Kracht maximaal {minutes} min", en = "Strength maximum {minutes} min" }
purpose = { nl = "Maximale kracht: zwaar en weinig herhalingen.", en = "Maximum strength: heavy, few reps." }
cue = { nl = "Lange rust, perfecte techniek.", en = "Long rests, perfect technique." }
phases = ["build"]
load = "hard"
params = { sets = 4, reps = 5, minutes = 50 }
easier = "strength_sm"
kb_rules = ["STR-1"]
exercises = [
  { code = "SQUAT/BARBELL_BACK_SQUAT", sets = "sets", reps = "reps", rest_s = 180, label = { nl = "Back squat, zwaar", en = "Back squat, heavy" } },
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", sets = "sets", reps = "reps", rest_s = 180, label = { nl = "Roemeense deadlift, zwaar, rug neutraal", en = "Romanian deadlift, heavy, neutral back" } },
  { code = "PULL_UP/LAT_PULLDOWN", sets = "sets", reps = 8, rest_s = 90, label = { nl = "Lat pulldown", en = "Lat pulldown" } },
  { code = "CALF_RAISE/STANDING_BARBELL_CALF_RAISE", sets = "sets", reps = 10, rest_s = 60, label = { nl = "Kuitheffing staand", en = "Standing calf raise" } },
  { code = "PLANK/SIDE_PLANK", sets = 2, time = "40s", side = "both", rest_s = 30, label = { nl = "Zijplank", en = "Side plank" } },
]

[strength_ms.steps]
warmup = { minutes = 5, cue = { nl = "Rustig fietsen of roeien", en = "Easy cycling or rowing" } }

[strength_sm]
name = { nl = "Kracht onderhoud {minutes} min", en = "Strength maintenance {minutes} min" }
purpose = { nl = "Onderhoud van kracht in de wedstrijdfase.", en = "Strength maintenance in race season." }
cue = { nl = "Kort en fris, geen spierpijn.", en = "Short and fresh, no soreness." }
phases = ["build", "peak"]
load = "moderate"
params = { sets = 2, reps = 8, minutes = 35 }
kb_rules = ["STR-1"]
exercises = [
  { code = "SQUAT/BARBELL_BACK_SQUAT", sets = "sets", reps = "reps", rest_s = 120, label = { nl = "Back squat, onderhoud", en = "Back squat, maintenance" } },
  { code = "DEADLIFT/ROMANIAN_DEADLIFT", sets = "sets", reps = "reps", rest_s = 120, label = { nl = "Roemeense deadlift", en = "Romanian deadlift" } },
  { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", sets = 2, reps = 12, rest_s = 20, label = { nl = "Heupbrug op een been", en = "Single-leg glute bridge" } },
  { code = "CALF_RAISE/STANDING_CALF_RAISE", sets = "sets", reps = 15, rest_s = 45, label = { nl = "Kuitheffing", en = "Calf raise" } },
  { code = "PLANK/SIDE_PLANK", sets = 2, time = "30s", side = "both", rest_s = 30, label = { nl = "Zijplank", en = "Side plank" } },
]

[strength_sm.steps]
warmup = { minutes = 5, cue = { nl = "Rustig fietsen of roeien", en = "Easy cycling or rowing" } }

[mobility]
per_week = 2
minutes = 15
placement = "after_easy"
change_over_s = 15
rotation = { run = ["mobility_hips", "mobility_ankle", "mobility_general"], triathlon = ["mobility_hips", "mobility_thoracic", "mobility_ankle", "mobility_general"] }

[mobility_hips]
name = { nl = "Mobiliteit heupen en hamstrings {minutes}'", en = "Mobility hips and hamstrings {minutes}'" }
purpose = { nl = "Beweeglijkheid van heupen en hamstrings voor een vrije pas.", en = "Hip and hamstring mobility for a free stride." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 15 }
round_minutes = 8
exercises = [
  { code = "WARM_UP/FORWARD_AND_BACKWARD_LEG_SWINGS", sets = 1, reps = 10, side = "both", label = { nl = "Beenzwaai voor-achter, gecontroleerd", en = "Front-to-back leg swing, controlled" } },
  { code = "WARM_UP/STRETCH_90_90", sets = "sets", time = "45s", side = "both", label = { nl = "90/90-heup: borst hoog, draai rustig", en = "90/90 hip stretch: chest up, turn slowly" } },
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", sets = "sets", time = "45s", side = "both", label = { nl = "Heupbuiger in uitvalspas: bil aanspannen, bekken recht", en = "Half-kneeling hip flexor stretch in a lunge: squeeze the glute, pelvis level" } },
  { code = "WARM_UP/STRETCH_PIGEON_POSE", sets = "sets", time = "45s", side = "both", label = { nl = "Duif: heup recht naar de mat, rustig uitademen", en = "Pigeon: hip straight down to the mat, breathe out slowly" } },
  { code = "WARM_UP/STRETCH_HAMSTRING", sets = "sets", time = "45s", side = "both", label = { nl = "Hamstring met band: knie licht gebogen, rug lang", en = "Hamstring stretch with band: knee slightly bent, long back" }, kit = { any = ["band"], instead = { code = "WARM_UP/STRETCH_HAMSTRING", time = "45s", side = "both", label = { nl = "Hamstring met handdoek: knie licht gebogen, rug lang", en = "Hamstring stretch with a towel: knee slightly bent, long back" } } } },
]

[mobility_ankle]
name = { nl = "Mobiliteit enkel en kuit {minutes}'", en = "Mobility ankle and calf {minutes}'" }
purpose = { nl = "Beweeglijke enkels en soepele kuiten voor de afzet.", en = "Mobile ankles and supple calves for the push-off." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 15 }
round_minutes = 8
exercises = [
  { code = "timed", sets = "sets", time = "60s", side = "both", label = { nl = "Foamroller kuit: langzaam rollen, even stil op een gevoelige plek", en = "Foam roll calf: roll slowly, pause on a tender spot" }, kit = { any = ["foam_roller"], instead = { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", reps = 10, side = "both", label = { nl = "Kuitheffing op één been: rustig omhoog, langzaam zakken", en = "Single-leg calf raise: up gently, lower slowly" } } } },
  { code = "WARM_UP/ANKLE_CIRCLES", sets = 1, reps = 10, side = "both", label = { nl = "Enkelcirkels, beide richtingen", en = "Ankle circles, both directions" } },
  { code = "WARM_UP/ANKLE_DORSIFLEXION_WITH_BAND", sets = "sets", reps = 12, side = "both", label = { nl = "Enkel met band: knie over de tenen naar voren, hiel blijft neer", en = "Knee to wall with a band on the ankle: knee forward over the toes, heel stays down" }, kit = { any = ["band"], instead = { code = "WARM_UP/ANKLE_DORSIFLEXION_WITH_BAND", reps = 12, side = "both", label = { nl = "Knie naar de muur: knie over de tenen naar voren, hiel blijft neer", en = "Knee to wall: knee forward over the toes, heel stays down" } } } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "45s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie gestrekt", en = "Calf stretch against the wall, back knee straight" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "45s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie gebogen", en = "Calf stretch against the wall, back knee bent" } },
]

[mobility_thoracic]
name = { nl = "Mobiliteit bovenrug en schouders {minutes}'", en = "Mobility upper back and shoulders {minutes}'" }
purpose = { nl = "Draaien en reiken in bovenrug en schouders voor de zwemslag.", en = "Rotation and reach in the upper back and shoulders for the swim stroke." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 15 }
round_minutes = 8
exercises = [
  { code = "timed", sets = "sets", time = "60s", label = { nl = "Foamroller bovenrug: armen gekruist, rol van schouderbladen tot midden rug", en = "Foam roll upper back: arms crossed, roll from shoulder blades to mid back" }, kit = { any = ["foam_roller"], instead = { code = "WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST", reps = 5, side = "both", label = { nl = "Uitvalspas met draai: elleboog naar de voet, dan open naar het plafond", en = "Lunge with spinal twist: elbow to the foot, then open to the ceiling" } } } },
  { code = "WARM_UP/STRETCH_CAT_COW", sets = 1, reps = 10, label = { nl = "Kat-koe: wervel voor wervel", en = "Cat-cow: one vertebra at a time" } },
  { code = "WARM_UP/THORACIC_ROTATION", sets = "sets", reps = 8, side = "both", label = { nl = "Open boek in zijlig: volg je hand met je ogen", en = "Open book: follow your hand with your eyes" } },
  { code = "WARM_UP/STRETCH_LAT", sets = "sets", time = "45s", side = "both", label = { nl = "Lat: heupen naar achteren, arm lang vooruit", en = "Lat stretch: hips back, arms long forward" } },
  { code = "BANDED_EXERCISES/PULL_APART", sets = "sets", reps = 15, label = { nl = "Band uit elkaar trekken: schouderbladen samen, schouders laag", en = "Band pull-apart: shoulder blades together, shoulders low" }, kit = { any = ["band"], instead = { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", reps = 10, label = { nl = "Y-heffen op de buik: duimen omhoog, borst blijft laag", en = "Prone Y raise: thumbs up, chest stays low" } } } },
  { code = "WARM_UP/STRETCH_PECTORAL", sets = "sets", time = "45s", side = "both", label = { nl = "Borst in een deuropening, elleboog op schouderhoogte", en = "Chest stretch in a doorway, elbow at shoulder height" } },
]

[mobility_general]
name = { nl = "Mobiliteit algemeen {minutes}'", en = "Mobility general {minutes}'" }
purpose = { nl = "Een korte ronde langs heupen, rug, kuiten en schouders.", en = "A short round of hips, back, calves and shoulders." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 15 }
round_minutes = 8
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = 1, reps = 8, label = { nl = "Kat-koe: wervel voor wervel", en = "Cat-cow: one vertebra at a time" } },
  { code = "WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST", sets = "sets", reps = 5, side = "both", label = { nl = "Uitvalspas met draai: elleboog naar de voet, dan open naar het plafond", en = "Lunge with spinal twist: elbow to the foot, then open to the ceiling" } },
  { code = "WARM_UP/STRETCH_90_90", sets = "sets", time = "45s", side = "both", label = { nl = "90/90-heup: borst hoog", en = "90/90 hip stretch: chest up" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "45s", side = "both", label = { nl = "Kuit tegen de muur", en = "Calf stretch against the wall" } },
  { code = "WARM_UP/STRETCH_CHILDS_POSE", sets = "sets", time = "60s", label = { nl = "Kindhouding: adem naar je onderrug", en = "Child's pose: breathe into your lower back" } },
  { code = "WARM_UP/STRETCH_LYING_SPINAL_TWIST", sets = "sets", time = "45s", side = "both", label = { nl = "Liggende draai: schouders op de mat", en = "Lying spinal twist: shoulders on the mat" } },
]

# Mobiliteit per soort sessie (#292); waarom, wanneer en hoe zwaar staat in mobility-method,
# de onderbouwing in evidence-mobility. A: blok in of na kracht. B: korte losse sessie (ook
# mobility_hips, _ankle, _thoracic en _general hierboven). C: activatie vóór een training.
# D: focussessie op één gebied.

[mobility_block_lower]
name = { nl = "Mobiliteitsblok heupen en benen {minutes}'", en = "Mobility block hips and legs {minutes}'" }
purpose = { nl = "Kort blok na de krachtoefeningen: heupbuigers, hamstrings, kuiten en heuprotatie, de ruimte die de pas en de trap vragen.", en = "Short block after the lifts: hip flexors, hamstrings, calves and hip rotation, the range the stride and the pedal stroke need." }
cue = { nl = "Na de laatste krachtoefening, op een matje. Houd vast op lichte spanning, nooit pijn; adem rustig door.", en = "After the last lift, on a mat. Hold at light tension, never pain; keep breathing calmly." }
phases = ["base", "build", "peak", "recovery"]
load = "easy"
params = { minutes = 10 }
round_minutes = 5
kb_rules = ["MOB-1", "MOB-4"]
exercises = [
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", sets = "sets", time = "30s", side = "both", label = { nl = "Heupbuiger in halfgeknielde stand: bil aan, bekken recht, schuif licht naar voren. Lichter: kleinere pas. Zwaarder: arm van de knielende kant omhoog en licht opzij", en = "Half-kneeling hip flexor stretch: glute on, pelvis level, shift gently forward. Easier: smaller step. Harder: arm of the kneeling side up and slightly to the side" } },
  { code = "WARM_UP/STANDING_HAMSTRING_STRETCH", sets = "sets", time = "30s", side = "both", label = { nl = "Hamstring staand, hiel op een verhoging: rug lang, kantel vanuit de heup. Lichter: lagere verhoging, knie licht gebogen. Zwaarder: hogere verhoging", en = "Standing hamstring stretch, heel raised: long back, hinge from the hip. Easier: lower step, knee slightly bent. Harder: higher step" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "30s", side = "both", label = { nl = "Kuit tegen de muur: eerst achterste knie gestrekt, de tweede set gebogen; hiel blijft neer. Lichter: kleinere pas. Zwaarder: grotere pas", en = "Calf stretch against the wall: first back knee straight, the second set bent; heel stays down. Easier: smaller step. Harder: bigger step" } },
  { code = "WARM_UP/STRETCH_90_90", sets = "sets", time = "30s", side = "both", label = { nl = "90/90-heup: borst hoog, kantel rustig over de voorste knie. Lichter: handen achter je op de mat. Zwaarder: zonder handen rechtop", en = "90/90 hip stretch: chest up, tip gently over the front knee. Easier: hands behind you on the mat. Harder: upright without hands" } },
]

[mobility_block_upper]
name = { nl = "Mobiliteitsblok bovenrug en schouders {minutes}'", en = "Mobility block upper back and shoulders {minutes}'" }
purpose = { nl = "Kort blok na de krachtoefeningen: draaien en strekken in de bovenrug en reiken met de schouders, voor de zwemslag en een open houding op de fiets.", en = "Short block after the lifts: rotation and extension in the upper back and reach in the shoulders, for the swim stroke and an open position on the bike." }
cue = { nl = "Na de laatste krachtoefening, op een matje. Houd vast op lichte spanning, nooit pijn; adem rustig door.", en = "After the last lift, on a mat. Hold at light tension, never pain; keep breathing calmly." }
phases = ["base", "build", "peak", "recovery"]
load = "easy"
params = { minutes = 10 }
round_minutes = 4
kb_rules = ["MOB-1", "MOB-4"]
exercises = [
  { code = "WARM_UP/THORACIC_ROTATION", sets = "sets", reps = 6, side = "both", label = { nl = "Open boek in zijlig, knieën op elkaar: volg je hand met je ogen, 2 s open en uitademen. Lichter: kleinere boog. Zwaarder: 3 s vasthouden en de bovenste knie op de mat houden", en = "Open book: knees together, follow your hand with your eyes, 2 s open and breathe out. Easier: smaller arc. Harder: hold 3 s and keep the top knee on the mat" } },
  { code = "WARM_UP/STRETCH_LAT", sets = "sets", time = "30s", side = "both", label = { nl = "Lat: handen op een bank, heupen naar achteren, arm lang. Lichter: hogere steun. Zwaarder: lagere steun, borst iets naar de vloer", en = "Lat stretch: hands on a bench, hips back, arms long. Easier: higher support. Harder: lower support, chest towards the floor" } },
  { code = "WARM_UP/STRETCH_PECTORAL", sets = "sets", time = "30s", side = "both", label = { nl = "Borst in een deuropening, elleboog op schouderhoogte, draai rustig weg. Lichter: elleboog lager. Zwaarder: een kleine stap verder door", en = "Chest stretch in a doorway, elbow at shoulder height, turn slowly away. Easier: elbow lower. Harder: a small step further through" } },
  { code = "WARM_UP/STRETCH_TRICEPS", sets = "sets", time = "30s", side = "both", label = { nl = "Triceps boven het hoofd: elleboog naar het plafond, ribben laag. Lichter: hand op de schouder. Zwaarder: elleboog iets verder achter het hoofd", en = "Overhead triceps stretch: elbow to the ceiling, ribs down. Easier: hand on your shoulder. Harder: elbow a little further behind your head" } },
  { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", sets = "sets", reps = 8, label = { nl = "Y-heffen op de buik: armen in een Y, duimen omhoog, til 2 s en zak rustig. Lichter: kleinere boog. Zwaarder: 3 s boven vasthouden", en = "Prone Y raise: arms in a Y, thumbs up, lift for 2 s and lower slowly. Easier: smaller arc. Harder: hold 3 s at the top" } },
]

[mobility_after_hard]
name = { nl = "Rustige mobiliteit na een zware dag {minutes}'", en = "Gentle mobility after a hard day {minutes}'" }
purpose = { nl = "Een rustige ronde voor een los gevoel na een zware training. Het versnelt het herstel niet; daarom alleen lichte houdingen, geen PNF en geen nieuwe diepte.", en = "A gentle round for a loose feeling after a hard session. It does not speed recovery; so only light holds, no PNF and no new depth." }
cue = { nl = "Op een matje, op lichte spanning, nooit pijn. Adem langzaam uit in elke houding.", en = "On a mat, at light tension, never pain. Breathe out slowly in every hold." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 6 }
round_minutes = 6
kb_rules = ["MOB-3"]
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = "sets", reps = 8, label = { nl = "Kat-koe: wervel voor wervel, rustig in je adem. Lichter: kleinere beweging. Zwaarder: langzamer, 2 s in elke stand", en = "Cat-cow: one vertebra at a time, with your breath. Easier: smaller movement. Harder: slower, 2 s in each position" } },
  { code = "WARM_UP/STRETCH_LYING_KNEE_TO_CHEST", sets = "sets", time = "30s", side = "both", label = { nl = "Knie naar de borst op je rug: andere been lang op de mat. Lichter: hand achter de knie. Zwaarder: beide knieën samen", en = "Knee to chest on your back: other leg long on the mat. Easier: hand behind the knee. Harder: both knees together" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "30s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie gestrekt, hiel neer. Lichter: kleinere pas. Zwaarder: grotere pas", en = "Calf stretch against the wall, back knee straight, heel down. Easier: smaller step. Harder: bigger step" } },
  { code = "WARM_UP/STRETCH_LYING_SPINAL_TWIST", sets = "sets", time = "30s", side = "both", label = { nl = "Liggende draai: schouders op de mat, knie rustig over. Lichter: kussen onder de knie. Zwaarder: bovenste been gestrekt", en = "Lying spinal twist: shoulders on the mat, knee gently across. Easier: pillow under the knee. Harder: top leg straight" } },
  { code = "WARM_UP/STRETCH_CHILDS_POSE", sets = "sets", time = "45s", label = { nl = "Kindhouding: billen naar de hielen, adem naar je onderrug. Lichter: knieën wijder. Zwaarder: handen verder vooruit", en = "Child's pose: hips to heels, breathe into your lower back. Easier: knees wider. Harder: hands further forward" } },
]

[mobility_rest_day]
name = { nl = "Mobiliteit hele lichaam {minutes}'", en = "Full-body mobility {minutes}'" }
purpose = { nl = "Een gemengde sessie voor een rustdag: heupen, rug, kuiten en schouders. Ze geeft bewegingsruimte en een los gevoel; ze versnelt het herstel niet en voorkomt geen blessures.", en = "A mixed session for a rest day: hips, back, calves and shoulders. It gives range of motion and a loose feeling; it does not speed recovery or prevent injuries." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 20 }
round_minutes = 7
kb_rules = ["MOB-1", "MOB-3"]
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = 1, reps = 8, label = { nl = "Kat-koe: wervel voor wervel. Lichter: kleinere beweging. Zwaarder: 2 s in elke stand", en = "Cat-cow: one vertebra at a time. Easier: smaller movement. Harder: 2 s in each position" } },
  { code = "WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST", sets = "sets", reps = 5, side = "both", label = { nl = "Uitvalspas met draai: elleboog naar de voet, dan arm open naar het plafond. Lichter: achterste knie op de mat. Zwaarder: 2 s open vasthouden", en = "Lunge with spinal twist: elbow to the foot, then arm open to the ceiling. Easier: back knee on the mat. Harder: hold 2 s open" } },
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", sets = "sets", time = "30s", side = "both", label = { nl = "Heupbuiger in halfgeknielde stand: bil aan, bekken recht. Lichter: kleinere pas. Zwaarder: arm omhoog en licht opzij", en = "Half-kneeling hip flexor stretch: glute on, pelvis level. Easier: smaller step. Harder: arm up and slightly to the side" } },
  { code = "WARM_UP/STRETCH_90_90", sets = "sets", time = "30s", side = "both", label = { nl = "90/90-heup: borst hoog, kantel rustig over de voorste knie. Lichter: handen achter je. Zwaarder: zonder handen", en = "90/90 hip stretch: chest up, tip gently over the front knee. Easier: hands behind you. Harder: no hands" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "30s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie gestrekt, hiel neer. Lichter: kleinere pas. Zwaarder: grotere pas", en = "Calf stretch against the wall, back knee straight, heel down. Easier: smaller step. Harder: bigger step" } },
  { code = "WARM_UP/STRETCH_LAT", sets = "sets", time = "30s", side = "both", label = { nl = "Lat: handen op een stoel, heupen naar achteren, arm lang. Lichter: hogere steun. Zwaarder: lagere steun", en = "Lat stretch: hands on a chair, hips back, arms long. Easier: higher support. Harder: lower support" } },
]

[mobility_run]
name = { nl = "Mobiliteit voor lopers {minutes}'", en = "Mobility for runners {minutes}'" }
purpose = { nl = "Enkel, kuit, heupbuiger, hamstring en heuprotatie: de ruimte die een vrije pas en een goede afzet vragen.", en = "Ankle, calf, hip flexor, hamstring and hip rotation: the range a free stride and a good push-off need." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 15 }
round_minutes = 5
kb_rules = ["MOB-1"]
exercises = [
  { code = "WARM_UP/FORWARD_AND_BACKWARD_LEG_SWINGS", sets = 1, reps = 10, side = "both", label = { nl = "Beenzwaai voor-achter, gecontroleerd, romp stil. Lichter: kleinere zwaai, hand tegen de muur. Zwaarder: grotere zwaai zonder steun", en = "Front-to-back leg swing, controlled, trunk still. Easier: smaller swing, hand on the wall. Harder: bigger swing without support" } },
  { code = "WARM_UP/STRETCH_CALF", sets = "sets", time = "30s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie licht gebogen, hiel neer. Lichter: kleinere pas. Zwaarder: grotere pas", en = "Calf stretch against the wall, back knee slightly bent, heel down. Easier: smaller step. Harder: bigger step" } },
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", sets = "sets", time = "30s", side = "both", label = { nl = "Heupbuiger in halfgeknielde stand: bil aan, bekken recht. Lichter: kleinere pas. Zwaarder: arm omhoog en licht opzij", en = "Half-kneeling hip flexor stretch: glute on, pelvis level. Easier: smaller step. Harder: arm up and slightly to the side" } },
  { code = "WARM_UP/STANDING_HAMSTRING_STRETCH", sets = "sets", time = "30s", side = "both", label = { nl = "Hamstring staand, hiel op een verhoging: rug lang, kantel vanuit de heup. Lichter: lagere verhoging. Zwaarder: hogere verhoging", en = "Standing hamstring stretch, heel raised: long back, hinge from the hip. Easier: lower step. Harder: higher step" } },
  { code = "WARM_UP/STRETCH_90_90", sets = "sets", time = "30s", side = "both", label = { nl = "90/90-heup: borst hoog, kantel rustig over de voorste knie. Lichter: handen achter je. Zwaarder: zonder handen", en = "90/90 hip stretch: chest up, tip gently over the front knee. Easier: hands behind you. Harder: no hands" } },
]

[mobility_ride]
name = { nl = "Mobiliteit voor fietsers {minutes}'", en = "Mobility for cyclists {minutes}'" }
purpose = { nl = "Heupbuigers, hamstrings, bilspieren, bovenrug en nek: de ruimte voor een open houding op de fiets.", en = "Hip flexors, hamstrings, glutes, upper back and neck: the range for an open position on the bike." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 15 }
round_minutes = 5
kb_rules = ["MOB-1"]
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = 1, reps = 8, label = { nl = "Kat-koe: wervel voor wervel. Lichter: kleinere beweging. Zwaarder: 2 s in elke stand", en = "Cat-cow: one vertebra at a time. Easier: smaller movement. Harder: 2 s in each position" } },
  { code = "WARM_UP/STRETCH_HIP_FLEXOR_AND_QUAD", sets = "sets", time = "30s", side = "both", label = { nl = "Heupbuiger en bovenbeen: knie op de mat, pak de achterste voet, bil aan. Lichter: voet niet vastpakken. Zwaarder: voet tegen een bank", en = "Hip flexor and quad stretch: knee on the mat, take the back foot, glute on. Easier: do not hold the foot. Harder: foot against a bench" } },
  { code = "WARM_UP/STANDING_HAMSTRING_STRETCH", sets = "sets", time = "30s", side = "both", label = { nl = "Hamstring staand, hiel op een verhoging: rug lang, kantel vanuit de heup. Lichter: lagere verhoging. Zwaarder: hogere verhoging", en = "Standing hamstring stretch, heel raised: long back, hinge from the hip. Easier: lower step. Harder: higher step" } },
  { code = "WARM_UP/STRETCH_PIGEON_POSE", sets = "sets", time = "30s", side = "both", label = { nl = "Duif: heup recht naar de mat, rustig uitademen. Lichter: figuur-4 op je rug. Zwaarder: romp naar voren over het voorste been", en = "Pigeon: hip straight down to the mat, breathe out slowly. Easier: figure-4 on your back. Harder: trunk forward over the front leg" } },
  { code = "WARM_UP/STRETCH_COBRA", sets = "sets", time = "30s", label = { nl = "Cobra: handen onder de schouders, borst omhoog, bekken op de mat. Lichter: op de onderarmen. Zwaarder: armen verder gestrekt", en = "Cobra: hands under your shoulders, chest up, pelvis on the mat. Easier: on your forearms. Harder: arms straighter" } },
  { code = "WARM_UP/STRETCH_NECK", sets = "sets", time = "20s", side = "both", label = { nl = "Nek: oor rustig naar de schouder, andere schouder laag. Lichter: kleiner. Zwaarder: hand licht op het hoofd", en = "Neck stretch: ear gently towards your shoulder, other shoulder low. Easier: smaller. Harder: hand lightly on your head" } },
]

[mobility_swim]
name = { nl = "Mobiliteit voor zwemmers {minutes}'", en = "Mobility for swimmers {minutes}'" }
purpose = { nl = "Draaien in de bovenrug en reiken boven het hoofd: de ruimte voor een lange zwemslag.", en = "Rotation in the upper back and reach overhead: the range for a long swim stroke." }
cue = { nl = "Op een matje. Rustig tot lichte spanning, nooit pijn; adem door.", en = "On a mat. Easy to light tension, never pain; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 15 }
round_minutes = 5
kb_rules = ["MOB-1"]
exercises = [
  { code = "WARM_UP/THORACIC_ROTATION", sets = "sets", reps = 6, side = "both", label = { nl = "Open boek in zijlig: volg je hand met je ogen, 2 s open en uitademen. Lichter: kleinere boog. Zwaarder: 3 s vasthouden", en = "Open book: follow your hand with your eyes, 2 s open and breathe out. Easier: smaller arc. Harder: hold 3 s" } },
  { code = "WARM_UP/STRETCH_LAT", sets = "sets", time = "30s", side = "both", label = { nl = "Lat: handen op een bank, heupen naar achteren, arm lang. Lichter: hogere steun. Zwaarder: lagere steun", en = "Lat stretch: hands on a bench, hips back, arms long. Easier: higher support. Harder: lower support" } },
  { code = "WARM_UP/STRETCH_TRICEPS", sets = "sets", time = "30s", side = "both", label = { nl = "Triceps boven het hoofd: elleboog naar het plafond, ribben laag. Lichter: hand op de schouder. Zwaarder: elleboog iets verder achter het hoofd", en = "Overhead triceps stretch: elbow to the ceiling, ribs down. Easier: hand on your shoulder. Harder: elbow a little further behind your head" } },
  { code = "WARM_UP/STRETCH_PECTORAL", sets = "sets", time = "30s", side = "both", label = { nl = "Borst in een deuropening, elleboog op schouderhoogte. Lichter: elleboog lager. Zwaarder: kleine stap verder door", en = "Chest stretch in a doorway, elbow at shoulder height. Easier: elbow lower. Harder: small step further through" } },
  { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", sets = "sets", reps = 8, label = { nl = "Y-heffen op de buik: armen in een Y, duimen omhoog, til 2 s. Lichter: kleinere boog. Zwaarder: 3 s boven vasthouden", en = "Prone Y raise: arms in a Y, thumbs up, lift for 2 s. Easier: smaller arc. Harder: hold 3 s at the top" } },
]

[mobility_activate_run]
name = { nl = "Activatie voor het lopen {minutes}'", en = "Activation before running {minutes}'" }
purpose = { nl = "Dynamisch losmaken vlak voor een loop: geen lange houdingen, zodat de benen hun kracht houden.", en = "Dynamic loosening just before a run: no long holds, so the legs keep their power." }
cue = { nl = "Staand, vlak voor de training. Vloeiend en gecontroleerd, groter per herhaling.", en = "Standing, just before the session. Smooth and controlled, bigger with every rep." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 5 }
round_minutes = 5
kb_rules = ["MOB-2"]
exercises = [
  { code = "WARM_UP/FORWARD_AND_BACKWARD_LEG_SWINGS", sets = "sets", reps = 10, side = "both", label = { nl = "Beenzwaai voor-achter, romp stil. Lichter: kleinere zwaai, hand tegen de muur. Zwaarder: grotere zwaai zonder steun", en = "Front-to-back leg swing, trunk still. Easier: smaller swing, hand on the wall. Harder: bigger swing without support" } },
  { code = "WARM_UP/SIDE_TO_SIDE_LEG_SWINGS", sets = "sets", reps = 10, side = "both", label = { nl = "Beenzwaai zijwaarts voor het standbeen langs. Lichter: kleinere zwaai. Zwaarder: grotere zwaai", en = "Side-to-side leg swing across the standing leg. Easier: smaller swing. Harder: bigger swing" } },
  { code = "WARM_UP/ELBOW_TO_FOOT_LUNGE", sets = "sets", reps = 4, side = "both", label = { nl = "Uitvalspas, elleboog naar de voet, 1 s en door. Lichter: achterste knie op de grond. Zwaarder: draai de arm open naar het plafond", en = "Lunge with elbow to instep, 1 s and on. Easier: back knee on the floor. Harder: rotate the arm open to the ceiling" } },
  { code = "CALF_RAISE/STANDING_CALF_RAISE", sets = "sets", reps = 12, label = { nl = "Kuitheffen: vlot omhoog, rustig omlaag. Lichter: hand tegen de muur. Zwaarder: op één been", en = "Calf raise: up briskly, down slowly. Easier: hand on the wall. Harder: on one leg" } },
]

[mobility_activate_ride]
name = { nl = "Activatie voor het fietsen {minutes}'", en = "Activation before riding {minutes}'" }
purpose = { nl = "Heupen en rug losmaken vlak voor een rit, vooral voor een harde of een lange.", en = "Loosen the hips and back just before a ride, above all a hard or a long one." }
cue = { nl = "Staand of op een matje, vlak voor de training. Vloeiend en gecontroleerd.", en = "Standing or on a mat, just before the session. Smooth and controlled." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 5 }
round_minutes = 5
kb_rules = ["MOB-2"]
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = "sets", reps = 6, label = { nl = "Kat-koe: wervel voor wervel. Lichter: kleinere beweging. Zwaarder: langzamer", en = "Cat-cow: one vertebra at a time. Easier: smaller movement. Harder: slower" } },
  { code = "HIP_STABILITY/HIP_CIRCLES", sets = "sets", reps = 5, side = "both", label = { nl = "Heupcirkels staand: knie hoog, maak langzaam een grote cirkel naar buiten, romp stil. Lichter: hand tegen de muur. Zwaarder: zonder steun", en = "Hip circles standing: knee high, draw a big circle outwards slowly, trunk still. Easier: hand on the wall. Harder: no support" } },
  { code = "WARM_UP/FORWARD_AND_BACKWARD_LEG_SWINGS", sets = "sets", reps = 10, side = "both", label = { nl = "Beenzwaai voor-achter, romp stil. Lichter: kleinere zwaai. Zwaarder: grotere zwaai", en = "Front-to-back leg swing, trunk still. Easier: smaller swing. Harder: bigger swing" } },
  { code = "WARM_UP/WALKING_KNEE_HUGS", sets = "sets", reps = 5, side = "both", label = { nl = "Knie naar de borst, op de tenen van het standbeen. Lichter: met steun. Zwaarder: 2 s vasthouden", en = "Walking knee hug, up on the toes of the standing leg. Easier: with support. Harder: hold 2 s" } },
]

[mobility_activate_swim]
name = { nl = "Activatie voor het zwemmen {minutes}'", en = "Activation before swimming {minutes}'" }
purpose = { nl = "Schouders en bovenrug opwarmen op de kant, vlak voor het zwemmen.", en = "Warm up the shoulders and upper back on the side, just before swimming." }
cue = { nl = "Staand, op de kant of thuis, met een lichte band. Vloeiend en gecontroleerd.", en = "Standing, on the pool side or at home, with a light band. Smooth and controlled." }
cue_plain = { nl = "Staand, op de kant of thuis. Vloeiend en gecontroleerd.", en = "Standing, on the pool side or at home. Smooth and controlled." }
phases = ["base", "build", "peak", "recovery", "taper", "race"]
load = "easy"
params = { minutes = 5 }
round_minutes = 5
kb_rules = ["MOB-2"]
exercises = [
  { code = "WARM_UP/ARM_CIRCLES", sets = "sets", reps = 10, label = { nl = "Armcirkels, groot en rustig, 5 vooruit en 5 achteruit. Lichter: kleiner. Zwaarder: één arm tegelijk, zo groot mogelijk", en = "Arm circles, big and slow, 5 forward and 5 back. Easier: smaller. Harder: one arm at a time, as big as you can" } },
  { code = "BANDED_EXERCISES/PULL_APART", sets = "sets", reps = 12, label = { nl = "Band uit elkaar trekken: schouderbladen samen, schouders laag. Lichter: lichtere band. Zwaarder: zwaardere band", en = "Band pull-apart: shoulder blades together, shoulders low. Easier: lighter band. Harder: heavier band" }, kit = { any = ["band"], instead = { code = "BANDED_EXERCISES/WALL_CRAWL_WITH_EXTERNAL_ROTATION", reps = 8, label = { nl = "Langs de muur omhoog: onderarmen tegen de muur, ribben laag. Lichter: minder hoog. Zwaarder: 2 s boven, handen even van de muur", en = "Wall slide: forearms on the wall, ribs down. Easier: less high. Harder: 2 s at the top, hands briefly off the wall" } } } },
  { code = "BANDED_EXERCISES/EXTERNAL_ROTATION", sets = "sets", reps = 10, side = "both", label = { nl = "Buitenwaarts draaien met de band, elleboog tegen de zij. Lichter: lichtere band. Zwaarder: 2 s buiten vasthouden", en = "Band external rotation, elbow against your side. Easier: lighter band. Harder: hold 2 s out" }, kit = { any = ["band"] } },
  { code = "WARM_UP/THORACIC_ROTATION", sets = "sets", reps = 5, side = "both", label = { nl = "Bovenrug draaien, staand: handen op de borst, heupen stil. Lichter: kleinere draai. Zwaarder: armen gestrekt", en = "Upper back rotation, standing: hands on your chest, hips still. Easier: smaller turn. Harder: arms straight" } },
]

[mobility_focus_hips]
name = { nl = "Focus heupen {minutes}'", en = "Focus hips {minutes}'" }
purpose = { nl = "Eén gebied, in vier stappen: losmaken, ruimte winnen, ruimte vasthouden met PNF en kracht in de nieuwe ruimte.", en = "One area, in four steps: loosen, gain range, keep it with PNF and strength in the new range." }
cue = { nl = "Op een matje, op een rustige dag. Lichte spanning, nooit pijn. PNF: licht aanspannen tegen de rek in (ongeveer een vijfde van je kracht), 5 s, ontspannen, uitademen en iets dieper.", en = "On a mat, on an easy day. Light tension, never pain. PNF: tense lightly against the stretch (about a fifth of your strength), 5 s, relax, breathe out and go a little deeper." }
phases = ["base", "build", "recovery"]
load = "easy"
params = { minutes = 15 }
round_minutes = 15
kb_rules = ["MOB-1", "MOB-2", "MOB-5"]
exercises = [
  { code = "HIP_STABILITY/HIP_CIRCLES", sets = 1, reps = 5, side = "both", label = { nl = "Heupcirkels op handen en knieën: langzaam, zo groot als gaat, alleen de heup beweegt. Lichter: kleiner. Zwaarder: 3 s per cirkel", en = "Hip circles on hands and knees: slow, as big as you can, only the hip moves. Easier: smaller. Harder: 3 s per circle" } },
  { code = "WARM_UP/STRETCH_LUNGING_HIP_FLEXOR", sets = 2, time = "30s", side = "both", label = { nl = "Heupbuiger in halfgeknielde stand: bil aan, bekken recht. Lichter: kleinere pas. Zwaarder: arm omhoog en licht opzij", en = "Half-kneeling hip flexor stretch: glute on, pelvis level. Easier: smaller step. Harder: arm up and slightly to the side" } },
  { code = "WARM_UP/STRETCH_90_90", sets = 3, time = "30s", side = "both", label = { nl = "90/90 met PNF: 5 s de voorste knie licht in de mat drukken, ontspan en kantel iets verder. Lichter: zonder PNF, handen achter je. Zwaarder: zonder handen", en = "90/90 with PNF: press the front knee lightly into the mat for 5 s, relax and tip a little further. Easier: without PNF, hands behind you. Harder: no hands" } },
  { code = "HIP_STABILITY/QUADRUPED_HIP_EXTENSION", sets = 2, reps = 8, side = "both", label = { nl = "Heupstrekken op handen en knieën: bil aan, onderrug stil, 2 s boven. Lichter: kleinere beweging. Zwaarder: 3 s boven, knie gebogen", en = "Quadruped hip extension: glute on, lower back still, 2 s at the top. Easier: smaller movement. Harder: 3 s at the top, knee bent" } },
  { code = "SQUAT/GOBLET_SQUAT", sets = 2, reps = 6, label = { nl = "Diepe squat met gewicht voor de borst: 3 s onder, knieën over de tenen, rug lang. Lichter: zonder gewicht, aan een paal. Zwaarder: 5 s onder", en = "Goblet squat, deep, weight in front of your chest: 3 s at the bottom, knees over toes, long back. Easier: no weight, holding a post. Harder: 5 s at the bottom" }, kit = { any = ["dumbbells"], instead = { code = "SQUAT/GOBLET_SQUAT", reps = 6, label = { nl = "Diepe squat zonder gewicht: 3 s onder, knieën over de tenen, rug lang. Lichter: aan een paal. Zwaarder: 5 s onder", en = "Deep squat without weight: 3 s at the bottom, knees over toes, long back. Easier: hold on to a post. Harder: 5 s at the bottom" } } } },
]

[mobility_focus_ankle]
name = { nl = "Focus enkel en kuit {minutes}'", en = "Focus ankle and calf {minutes}'" }
purpose = { nl = "Eén gebied, in vier stappen: losmaken, ruimte winnen, ruimte vasthouden met PNF en kracht in de nieuwe ruimte.", en = "One area, in four steps: loosen, gain range, keep it with PNF and strength in the new range." }
cue = { nl = "Op een matje en bij een muur en een traptrede, op een rustige dag. Lichte spanning, nooit pijn. PNF: licht aanspannen tegen de rek in (ongeveer een vijfde van je kracht), 5 s, ontspannen, uitademen en iets dieper.", en = "On a mat, by a wall and a stair, on an easy day. Light tension, never pain. PNF: tense lightly against the stretch (about a fifth of your strength), 5 s, relax, breathe out and go a little deeper." }
phases = ["base", "build", "recovery"]
load = "easy"
params = { minutes = 15 }
round_minutes = 15
kb_rules = ["MOB-1", "MOB-2", "MOB-5"]
exercises = [
  { code = "WARM_UP/ANKLE_CIRCLES", sets = 1, reps = 10, side = "both", label = { nl = "Enkelcirkels, langzaam en zo groot als gaat, beide richtingen. Lichter: kleiner. Zwaarder: staand op het andere been", en = "Ankle circles, slow and as big as you can, both directions. Easier: smaller. Harder: standing on the other leg" } },
  { code = "WARM_UP/STRETCH_CALF", sets = 2, time = "30s", side = "both", label = { nl = "Kuit tegen de muur, achterste knie gestrekt, hiel neer. Lichter: kleinere pas. Zwaarder: grotere pas", en = "Calf stretch against the wall, back knee straight, heel down. Easier: smaller step. Harder: bigger step" } },
  { code = "WARM_UP/STRETCH_CALF", sets = 3, time = "30s", side = "both", label = { nl = "Kuit met gebogen knie en PNF: 5 s de bal van de voet licht in de grond drukken, ontspan, knie iets verder. Lichter: zonder PNF. Zwaarder: knie verder voor de tenen", en = "Calf stretch against the wall, bent knee, with PNF: press the ball of the foot lightly into the floor for 5 s, relax, knee a little further. Easier: without PNF. Harder: knee further past the toes" } },
  { code = "WARM_UP/ANKLE_DORSIFLEXION_WITH_BAND", sets = 2, reps = 10, side = "both", label = { nl = "Knie naar de muur: voet een hand van de muur, knie over de tweede teen naar voren, hiel neer, 2 s. Lichter: voet dichter bij de muur. Zwaarder: verder van de muur", en = "Knee to wall: foot a hand from the wall, knee forward over the second toe, heel down, 2 s. Easier: foot closer to the wall. Harder: further from the wall" } },
  { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", sets = 2, reps = 10, side = "both", label = { nl = "Kuitheffen op één been op een trede: 1 s omhoog, 3 s zakken tot onder de trede. Lichter: op twee benen. Zwaarder: 5 s zakken", en = "Single-leg calf raise on a step: 1 s up, 3 s down below the step. Easier: on two legs. Harder: 5 s down" } },
]

[mobility_focus_thoracic]
name = { nl = "Focus bovenrug {minutes}'", en = "Focus upper back {minutes}'" }
purpose = { nl = "Eén gebied, in vier stappen: losmaken, ruimte winnen, ruimte vasthouden en kracht in de nieuwe ruimte.", en = "One area, in four steps: loosen, gain range, keep it and strength in the new range." }
cue = { nl = "Op een matje met een foamroller, op een rustige dag. Lichte spanning, nooit pijn; adem uit aan het eind van elke beweging.", en = "On a mat with a foam roller, on an easy day. Light tension, never pain; breathe out at the end of every movement." }
cue_plain = { nl = "Op een matje, op een rustige dag. Lichte spanning, nooit pijn; adem uit aan het eind van elke beweging.", en = "On a mat, on an easy day. Light tension, never pain; breathe out at the end of every movement." }
phases = ["base", "build", "recovery"]
load = "easy"
params = { minutes = 15 }
round_minutes = 15
kb_rules = ["MOB-1", "MOB-5"]
exercises = [
  { code = "WARM_UP/STRETCH_CAT_COW", sets = 1, reps = 8, label = { nl = "Kat-koe: wervel voor wervel. Lichter: kleinere beweging. Zwaarder: 2 s in elke stand", en = "Cat-cow: one vertebra at a time. Easier: smaller movement. Harder: 2 s in each position" } },
  { code = "timed", sets = 2, time = "60s", label = { nl = "Foamroller bovenrug in strekking: roller onder de schouderbladen, handen achter het hoofd, 5 keer rustig achterover. Lichter: alleen rollen. Zwaarder: 3 s achterover vasthouden", en = "Foam roll upper back into extension: roller under your shoulder blades, hands behind your head, lean back slowly 5 times. Easier: rolling only. Harder: hold 3 s back" }, kit = { any = ["foam_roller"], instead = { code = "WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST", reps = 5, side = "both", label = { nl = "Uitvalspas met draai: elleboog naar de voet, dan arm open naar het plafond. Lichter: achterste knie op de mat. Zwaarder: 2 s open vasthouden", en = "Lunge with spinal twist: elbow to the foot, then arm open to the ceiling. Easier: back knee on the mat. Harder: hold 2 s open" } } } },
  { code = "WARM_UP/THORACIC_ROTATION", sets = 3, reps = 6, side = "both", label = { nl = "Open boek in zijlig: 3 s open, uitademen, bovenste knie blijft op de mat. Lichter: kleinere boog. Zwaarder: 5 s vasthouden", en = "Open book: 3 s open, breathe out, top knee stays on the mat. Easier: smaller arc. Harder: hold 5 s" } },
  { code = "LUNGE/REVERSE_LUNGE_WITH_TWIST_AND_OVERHEAD_REACH", sets = 2, reps = 5, side = "both", label = { nl = "Uitvalspas achteruit met draai en reiken boven het hoofd: draai naar het voorste been. Lichter: zonder reiken. Zwaarder: 2 s vasthouden", en = "Reverse lunge with twist and overhead reach: turn towards the front leg. Easier: no reach. Harder: hold 2 s" } },
  { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", sets = 3, reps = 8, label = { nl = "Y-heffen op de buik: duimen omhoog, borst blijft laag, 2 s boven. Lichter: kleinere boog. Zwaarder: 3 s boven", en = "Prone Y raise: thumbs up, chest stays low, 2 s at the top. Easier: smaller arc. Harder: 3 s at the top" } },
]

[mobility_focus_shoulders]
name = { nl = "Focus schouders {minutes}'", en = "Focus shoulders {minutes}'" }
purpose = { nl = "Eén gebied, in vier stappen: losmaken, ruimte winnen, ruimte vasthouden met PNF en kracht in de nieuwe ruimte.", en = "One area, in four steps: loosen, gain range, keep it with PNF and strength in the new range." }
cue = { nl = "Op een matje met een lichte band, op een rustige dag. Lichte spanning, nooit pijn. PNF: licht aanspannen tegen de rek in (ongeveer een vijfde van je kracht), 5 s, ontspannen, uitademen en iets dieper.", en = "On a mat with a light band, on an easy day. Light tension, never pain. PNF: tense lightly against the stretch (about a fifth of your strength), 5 s, relax, breathe out and go a little deeper." }
cue_plain = { nl = "Op een matje, op een rustige dag. Lichte spanning, nooit pijn. PNF: licht aanspannen tegen de rek in (ongeveer een vijfde van je kracht), 5 s, ontspannen, uitademen en iets dieper.", en = "On a mat, on an easy day. Light tension, never pain. PNF: tense lightly against the stretch (about a fifth of your strength), 5 s, relax, breathe out and go a little deeper." }
phases = ["base", "build", "recovery"]
load = "easy"
params = { minutes = 15 }
round_minutes = 15
kb_rules = ["MOB-1", "MOB-2", "MOB-5"]
exercises = [
  { code = "WARM_UP/ARM_CIRCLES", sets = 1, reps = 10, label = { nl = "Schoudercirkels: arm gestrekt, langzaam zo groot als gaat, romp stil; 5 per richting. Lichter: kleiner. Zwaarder: 3 s per cirkel", en = "Arm circles from the shoulder: arm straight, slow and as big as you can, trunk still; 5 each way. Easier: smaller. Harder: 3 s per circle" } },
  { code = "WARM_UP/STRETCH_PECTORAL", sets = 2, time = "30s", side = "both", label = { nl = "Borst in een deuropening, elleboog op schouderhoogte. Lichter: elleboog lager. Zwaarder: kleine stap verder door", en = "Chest stretch in a doorway, elbow at shoulder height. Easier: elbow lower. Harder: small step further through" } },
  { code = "WARM_UP/STRETCH_LAT", sets = 3, time = "30s", side = "both", label = { nl = "Lat met PNF: handen op een bank, 5 s licht in de bank drukken, ontspan, borst iets dieper. Lichter: zonder PNF, hogere steun. Zwaarder: lagere steun", en = "Lat stretch with PNF: hands on a bench, press lightly into the bench for 5 s, relax, chest a little deeper. Easier: without PNF, higher support. Harder: lower support" } },
  { code = "BANDED_EXERCISES/WALL_CRAWL_WITH_EXTERNAL_ROTATION", sets = 2, reps = 8, label = { nl = "Langs de muur omhoog met een band om de polsen: duw de band iets uit elkaar, ribben laag. Lichter: zonder band. Zwaarder: 2 s boven, handen even van de muur", en = "Banded wall slide, band around your wrists: push the band slightly apart, ribs down. Easier: no band. Harder: 2 s at the top, hands briefly off the wall" }, kit = { any = ["band"], instead = { code = "BANDED_EXERCISES/WALL_CRAWL_WITH_EXTERNAL_ROTATION", reps = 8, label = { nl = "Langs de muur omhoog: onderarmen tegen de muur, ribben laag. Lichter: minder hoog. Zwaarder: 2 s boven, handen even van de muur", en = "Wall slide: forearms on the wall, ribs down. Easier: less high. Harder: 2 s at the top, hands briefly off the wall" } } } },
  { code = "SHOULDER_STABILITY/LYING_EXTERNAL_ROTATION", sets = 2, reps = 12, side = "both", label = { nl = "Buitenwaarts draaien in zijlig, elleboog tegen de zij, rustig 3 s terug. Lichter: zonder gewicht. Zwaarder: een licht gewicht", en = "Side-lying external rotation, elbow against your side, 3 s slowly back. Easier: no weight. Harder: a light weight" } },
]

[core]
per_week = 2
minutes = 20
placement = "after_easy"
strength_counts = false
rotation = { run = ["core_runner", "core_hip_stability", "core_anti_rotation"], triathlon = ["core_runner", "core_swimmer", "core_hip_stability", "core_anti_rotation"] }

[core_anti_rotation]
name = { nl = "Core anti-rotatie {minutes}'", en = "Core anti-rotation {minutes}'" }
purpose = { nl = "Een romp die niet meedraait: stabiel bekken en rechte lijn bij elke pas en slag.", en = "A trunk that does not twist along: a steady pelvis and a straight line with every stride and stroke." }
cue = { nl = "Op een matje, met een band. Rustig en gecontroleerd; adem door, onderrug neutraal. Stop een oefening als je de houding verliest.", en = "On a mat, with a band. Slow and controlled; keep breathing, lower back neutral. Stop an exercise when you lose the position." }
cue_plain = { nl = "Op een matje. Rustig en gecontroleerd; adem door, onderrug neutraal. Stop een oefening als je de houding verliest.", en = "On a mat. Slow and controlled; keep breathing, lower back neutral. Stop an exercise when you lose the position." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "moderate"
params = { minutes = 20 }
round_minutes = 10
exercises = [
  { code = "PLANK/PLANK", sets = "sets", time = "30s", rest_s = 15, label = { nl = "Plank op de onderarmen: lijn van hoofd tot hielen, buik en billen aan", en = "Forearm plank: a line from head to heels, abs and glutes on" } },
  { code = "PLANK/SIDE_PLANK", sets = "sets", time = "25s", side = "both", rest_s = 15, label = { nl = "Zijplank: heup hoog, schouder boven de elleboog", en = "Side plank: hips high, shoulder above the elbow" } },
  { code = "timed", sets = "sets", time = "30s", side = "both", rest_s = 15, label = { nl = "Pallof-hold met band: armen gestrekt voor de borst, laat de band je niet draaien", en = "Pallof hold with band: arms straight in front of your chest, do not let the band turn you" }, kit = { any = ["band"], instead = { code = "HIP_RAISE/MARCHING_HIP_RAISE", reps = 10, label = { nl = "Heupbrug met marcheren: bekken blijft hoog en recht terwijl je de knieën om de beurt optilt", en = "Marching glute bridge: pelvis stays high and level as you lift your knees in turn" } } } },
  { code = "HIP_STABILITY/DEAD_BUG", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Dead bug: onderrug blijft op de mat, arm en been langzaam uitstrekken", en = "Dead bug: lower back stays on the mat, extend arm and leg slowly" } },
  { code = "HYPEREXTENSION/BACK_EXTENSION_WITH_OPPOSITE_ARM_AND_LEG_REACH", sets = "sets", reps = 8, side = "both", rest_s = 15, label = { nl = "Bird dog: tegenovergestelde arm en been lang, bekken stil", en = "Bird dog: opposite arm and leg long, pelvis still" } },
  { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", sets = "sets", reps = 10, side = "both", rest_s = 15, label = { nl = "Heupbrug op een been: bekken zakt niet weg", en = "Single-leg glute bridge: pelvis does not drop" } },
  { code = "PLANK/STRAIGHT_ARM_PLANK_WITH_SHOULDER_TOUCH", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Hoge plank met schoudertik: voeten breed, heupen draaien niet mee", en = "High plank with shoulder tap: feet wide, hips do not rotate" } },
]

[core_hip_stability]
name = { nl = "Heupstabiliteit {minutes}'", en = "Hip stability {minutes}'" }
purpose = { nl = "Sterke bilspieren en een stabiele heup, zodat de knie recht blijft bij de landing.", en = "Strong glutes and a stable hip, so the knee stays in line on landing." }
cue = { nl = "Op een matje, met een miniband. Langzaam, voel de zijkant van je bil werken; nooit pijn.", en = "On a mat, with a mini band. Slowly, feel the side of your glute work; never pain." }
cue_plain = { nl = "Op een matje. Langzaam, voel de zijkant van je bil werken; nooit pijn.", en = "On a mat. Slowly, feel the side of your glute work; never pain." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "easy"
params = { minutes = 20 }
round_minutes = 10
exercises = [
  { code = "HIP_RAISE/HIP_RAISE", sets = "sets", reps = 12, rest_s = 15, label = { nl = "Heupbrug: knieën heupbreed, druk door de hielen, bekken recht", en = "Glute bridge: knees hip-width, push through your heels, pelvis level" } },
  { code = "HIP_RAISE/SINGLE_LEG_HIP_RAISE", sets = "sets", reps = 8, side = "both", rest_s = 15, label = { nl = "Heupbrug op een been: bekken zakt niet weg", en = "Single-leg glute bridge: pelvis does not drop" } },
  { code = "BANDED_EXERCISES/CLAM_SHELLS", sets = "sets", reps = 15, side = "both", rest_s = 15, label = { nl = "Clamshell met miniband: voeten tegen elkaar, bekken rolt niet terug", en = "Clamshell with mini band: feet together, pelvis does not roll back" }, kit = { any = ["band"], instead = { code = "BANDED_EXERCISES/CLAM_SHELLS", reps = 15, side = "both", label = { nl = "Clamshell: voeten tegen elkaar, bekken rolt niet terug", en = "Clamshell: feet together, pelvis does not roll back" } } } },
  { code = "HIP_STABILITY/SIDE_LYING_LEG_RAISE", sets = "sets", reps = 12, side = "both", rest_s = 15, label = { nl = "Been heffen in zijlig: tenen naar voren, been iets achter de romp", en = "Side-lying leg raise: toes forward, leg slightly behind your body" } },
  { code = "BANDED_EXERCISES/LATERAL_BAND_WALKS", sets = "sets", reps = 12, rest_s = 15, label = { nl = "Zijwaarts stappen met miniband: licht door de knieën, knieën naar buiten", en = "Lateral band walk: knees soft, knees pushed out" }, kit = { any = ["band"], instead = { code = "HIP_RAISE/MARCHING_HIP_RAISE", reps = 10, label = { nl = "Heupbrug met marcheren: bekken blijft hoog en recht terwijl je de knieën om de beurt optilt", en = "Marching glute bridge: pelvis stays high and level as you lift your knees in turn" } } } },
  { code = "timed", sets = "sets", time = "30s", side = "both", rest_s = 15, label = { nl = "Op één been staan: knie licht gebogen, bekken recht; lukt het, doe dan je ogen dicht", en = "Single-leg balance: knee slightly bent, pelvis level; if that works, close your eyes" } },
]

[core_runner]
name = { nl = "Core-ronde voor lopers {minutes}'", en = "Runner's core round {minutes}'" }
purpose = { nl = "Romp, heupen en kuiten die een rechte, ontspannen looppas dragen, ook als je moe wordt.", en = "Trunk, hips and calves that carry a straight, relaxed stride, also when you tire." }
cue = { nl = "Op een matje. Gecontroleerd en met goede houding; adem door. Stop een oefening als je de houding verliest.", en = "On a mat. Controlled and with good posture; keep breathing. Stop an exercise when you lose the position." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "moderate"
params = { minutes = 20 }
round_minutes = 10
exercises = [
  { code = "PLANK/PLANK", sets = "sets", time = "30s", rest_s = 15, label = { nl = "Plank op de onderarmen: lijn van hoofd tot hielen", en = "Forearm plank: a line from head to heels" } },
  { code = "PLANK/SIDE_PLANK", sets = "sets", time = "25s", side = "both", rest_s = 15, label = { nl = "Zijplank: heup hoog, lijf in één lijn", en = "Side plank: hips high, body in one line" } },
  { code = "HIP_STABILITY/DEAD_BUG", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Dead bug: onderrug blijft op de mat", en = "Dead bug: lower back stays on the mat" } },
  { code = "HIP_RAISE/MARCHING_HIP_RAISE", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Heupbrug met marcheren: bekken blijft hoog en recht terwijl je de knieën om de beurt optilt", en = "Marching glute bridge: pelvis stays high and level as you lift your knees in turn" } },
  { code = "HYPEREXTENSION/BACK_EXTENSION_WITH_OPPOSITE_ARM_AND_LEG_REACH", sets = "sets", reps = 8, side = "both", rest_s = 15, label = { nl = "Bird dog: tegenovergestelde arm en been lang, bekken stil", en = "Bird dog: opposite arm and leg long, pelvis still" } },
  { code = "HIP_STABILITY/SIDE_LYING_LEG_RAISE", sets = "sets", reps = 12, side = "both", rest_s = 15, label = { nl = "Been heffen in zijlig: tenen naar voren, been iets achter de romp", en = "Side-lying leg raise: toes forward, leg slightly behind your body" } },
  { code = "CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE", sets = "sets", reps = 12, side = "both", rest_s = 15, label = { nl = "Kuitheffing op één been: rustig omhoog, langzaam zakken", en = "Single-leg calf raise: up gently, lower slowly" } },
]

[core_swimmer]
name = { nl = "Core-ronde voor zwemmers {minutes}'", en = "Swimmer's core round {minutes}'" }
purpose = { nl = "Een vaste romp en stabiele schouderbladen voor een hoge ligging en een lange slag.", en = "A firm trunk and stable shoulder blades for a high body position and a long stroke." }
cue = { nl = "Op een matje. Gecontroleerd, schouders laag en weg van de oren; adem door.", en = "On a mat. Controlled, shoulders low and away from the ears; keep breathing." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "moderate"
params = { minutes = 20 }
round_minutes = 10
exercises = [
  { code = "PLANK/PLANK", sets = "sets", time = "30s", rest_s = 15, label = { nl = "Plank op de onderarmen: duw de vloer weg, schouderbladen breed", en = "Forearm plank: push the floor away, shoulder blades wide" } },
  { code = "CRUNCH/HOLLOW_ROCK", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Hollow rock: onderrug op de mat, armen lang naast de oren, klein wiegen", en = "Hollow rock: lower back on the mat, arms long by your ears, small rocking" } },
  { code = "CRUNCH/FLUTTER_KICKS", sets = "sets", time = "30s", rest_s = 15, label = { nl = "Fladderen op de rug: onderrug op de mat, kleine beenslag vanuit de heup", en = "Flutter kicks: lower back on the mat, small kicks from the hip" } },
  { code = "HIP_STABILITY/DEAD_BUG", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Dead bug: onderrug blijft op de mat", en = "Dead bug: lower back stays on the mat" } },
  { code = "HYPEREXTENSION/SUPERMAN_FROM_FLOOR", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Superman: armen en benen een paar centimeter op, kijk naar de mat", en = "Superman: arms and legs a few centimetres up, look at the mat" } },
  { code = "SHOULDER_STABILITY/FLOOR_Y_RAISE", sets = "sets", reps = 10, rest_s = 15, label = { nl = "Y-raise op de buik: duimen omhoog, schouderbladen naar achteren en omlaag", en = "Prone Y raise: thumbs up, shoulder blades back and down" } },
  { code = "HYPEREXTENSION/BACK_EXTENSION_WITH_OPPOSITE_ARM_AND_LEG_REACH", sets = "sets", reps = 8, side = "both", rest_s = 15, label = { nl = "Bird dog: tegenovergestelde arm en been lang, bekken stil", en = "Bird dog: opposite arm and leg long, pelvis still" } },
  { code = "PLANK/SIDE_PLANK", sets = "sets", time = "25s", side = "both", rest_s = 15, label = { nl = "Zijplank: heup hoog, bovenste arm lang naar het plafond", en = "Side plank: hips high, top arm long to the ceiling" } },
]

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
stride = { seconds = 20, rpe = [8, 9], cue = { nl = "Versnelling: soepel snel", en = "Stride: smooth and fast" } }
stride_rest = { seconds = 60, hr_zone = [1], cue = { nl = "Wandelen of uitdribbelen", en = "Walk or jog" } }

# Instappen met wandelen en lopen (WALKRUN-1 tot en met WALKRUN-5, evidence-walk-run): op
# gevoel, want wie begint heeft nog geen drempel. Voor en na 5 minuten wandelen.
[run_walk]
structure = "intervals"
name = { nl = "Lopen en wandelen {reps}x{work_min}'", en = "Run and walk {reps}x{work_min}'" }
purpose = { nl = "Wennen aan hardlopen, met wandelpauzes.", en = "Getting used to running, with walking breaks." }
cue = { nl = "Loop zo rustig dat je nog hele zinnen kunt zeggen. Lukt dat niet, loop dan langzamer.", en = "Run so easily that you can still say whole sentences. If you cannot, slow down." }
phases = ["base"]
load = "easy"
params = { reps = 8, work_min = 1, rest_min = 2 }
kb_rules = ["WALKRUN-1", "WALKRUN-2"]

[run_walk.steps]
warmup = { minutes = 5, rpe = [1, 2], cue = { nl = "Stevig wandelen", en = "Brisk walk" } }
work = { rpe = [3, 4], cue = { nl = "Rustig lopen", en = "Easy run" } }
recovery = { rpe = [1, 2], cue = { nl = "Wandelen", en = "Walk" } }
cooldown = { minutes = 5, rpe = [1, 2], cue = { nl = "Rustig uitwandelen", en = "Easy walk" } }

[run_steady]
structure = "test"
name = { nl = "{minutes}' achter elkaar lopen", en = "Run {minutes}' without a break" }
purpose = { nl = "Achter elkaar lopen zonder wandelpauze.", en = "Running without a walking break." }
cue = { nl = "Begin heel rustig. Een korte wandelpauze mag altijd.", en = "Start very easily. A short walking break is always fine." }
phases = ["base"]
load = "easy"
params = { minutes = 30 }
easier = "run_walk"
kb_rules = ["WALKRUN-1", "WALKRUN-2"]

[run_steady.steps]
warmup = { minutes = 5, rpe = [1, 2], cue = { nl = "Stevig wandelen", en = "Brisk walk" } }
work = { rpe = [3, 4], cue = { nl = "Rustig lopen", en = "Easy run" } }
cooldown = { minutes = 5, rpe = [1, 2], cue = { nl = "Rustig uitwandelen", en = "Easy walk" } }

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
work = { target = "lthr_pct", cue = { nl = "Bergop", en = "Uphill" } }
recovery = { hr_zone = [1], cue = { nl = "Terug naar beneden", en = "Back down" } }
cooldown = { minutes = 10, hr_zone = [1] }

# Heuveltraining zonder heuvel (#256): dezelfde stappen, hartslag en rust, op het vlakke.
# Interpretatie: de hartslagprikkel blijft, de extra kracht van bergop niet.
[run_flat]
equipment = ["hills"]
templates = ["run_hills", "lydiard_hills", "nor_hills"]
name = { nl = "Vlakke intervallen {reps}x{work_min}'", en = "Flat intervals {reps}x{work_min}'" }
cue = { nl = "Stevig en gelijkmatig met een vlotte pas, niet sprinten; ertussen dribbelen.", en = "Strong and even with a quick step, not a sprint; jog in between." }
work = { nl = "Stevig, gelijkmatig", en = "Strong, even" }
recovery = { nl = "Dribbelen", en = "Jog" }
note = { nl = "op het vlakke in plaats van bergop", en = "on the flat instead of uphill" }

# Zwemmen zonder zwembad (#256): de zwemtrainingen op die dagen vervallen.
[swim_pool]
equipment = ["pool"]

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
part_b = { race_pace = ["marathon"], cue = { nl = "Racetempo", en = "Race pace" } }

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
warmup = { metres = 400, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
work = { css_offset = [0], pace_zone = [4], cue = { nl = "Zwaar", en = "Hard" } }   # zone 4: van CSS-tempo tot 6 % trager
rest = { seconds = 15 }                        # interpretatie
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

[swim_steady]
structure = "swim_sets"
name = { nl = "Zwemmen steady {reps}x{metres}", en = "Swim steady {reps}x{metres}" }
purpose = { nl = "Aerobe duur net onder CSS (zone 3: 6 tot 14 % trager dan je CSS-tempo).", en = "Aerobic endurance just below CSS (zone 3: 6 to 14 % slower than your CSS pace)." }
cue = { nl = "Middel = 6 tot 14 % trager dan je CSS-tempo.", en = "Moderate = 6 to 14 % slower than your CSS pace." }
phases = ["base", "build", "peak"]
load = "moderate"
params = { reps = 4, metres = 400 }
scale = { param = "reps", min = 2, max = 8 }   # #285
easier = "swim_technique"

[swim_steady.steps]
warmup = { metres = 300, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
work = { css_offset = [6], pace_zone = [3], cue = { nl = "Middel", en = "Moderate" } }   # Swim Smooth: steady = CSS + 6 s/100 m; zone 3 (6 tot 14 % trager dan CSS) is het tempo van de stap, de cue volgt de zone (#782)
rest = { seconds = 20 }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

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
warmup = { metres = 300, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
work = { pace_zone = [2], cue = { nl = "Middel", en = "Moderate" } }
rest = { seconds = 20 }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

# De doorlopende zwemtraining (#738): één aaneengesloten zwemstuk in duurtempo, zoals de
# open-waterwedstrijd (geen rust). De lengte volgt de zwemminuten van de week (`scale`, in
# honderden meters: 1,5 tot 3,8 km), binnen [limits.swim.long] van season-method, dus tot ongeveer
# de wedstrijdafstand. Interpretatie van VS binnen Friel (lange zwemtraining tot de wedstrijdafstand).
[swim_continuous]
structure = "swim_continuous"
name = { nl = "Zwemmen doorlopend {hundreds}00 m", en = "Continuous swim {hundreds}00 m" }
purpose = { nl = "Open-waterduur: één aaneengesloten zwemstuk zonder rust.", en = "Open-water endurance: one continuous swim without rest." }
cue = { nl = "Middel = RPE 5-6: gelijkmatig; zwem rechtuit en kijk om de 8 tot 10 slagen vooruit.", en = "Moderate = RPE 5-6: even; swim straight and sight every 8 to 10 strokes." }
phases = ["build", "peak"]
load = "moderate"
params = { hundreds = 25 }
scale = { param = "hundreds", min = 15, max = 38 }
easier = "swim_long"

[swim_continuous.steps]
warmup = { metres = 300, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }
work = { pace_zone = [2], cue = { nl = "Middel", en = "Moderate" } }
cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }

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
