# Seizoensmethode: regels van de seizoenslaag

## Wat dit is
De seizoenslaag (de planbouwer en elke schemaherziening, #229) leest hier zijn coachingswaarden.
De code kent alleen de opbouw van het seizoen (segmenten tot elke A-race en de laatste race,
fasen, weken, sessies uit de workoutbibliotheek). Een gewijzigde versie van dit artikel geldt
bij de volgende herziening. Wijzigen gaat via `vibesynergy_kb_propose_change`: onderbouwd of op verzoek van de atleet direct, zichtbaar en terug te draaien (#236); anders keurt de atleet goed.

## Vorm
- `[stability]`: hoe groot een herziening buiten de planhorizon mag zijn voordat de melding
  "grote wijziging buiten de horizon" zegt. Ze wordt hoe dan ook toegepast.
  `max_weeks` (weken met andere fase, soort, uren of doelen), `max_hours_share` (hoeveel de
  uren van een week mogen schuiven, als deel), `max_sessions` (sessies erbij, anders of eruit).
- `[races.A]`, `[races.B]`, `[races.C]`: wat een race van die prioriteit met het schema doet.
  `taper_weeks` (een B- of C-race die het seizoen afsluit), `recovery_weeks` (na een A-race,
  voor het volgende blok), `week_hours_share` (de uren van de raceweek van een B- of C-race,
  als deel van wat de week anders had), `easy_days_before` en `easy_days_after` (dagen rond
  de race met alleen rustige trainingen; een zwaardere wordt zijn lichtere sjabloon),
  `long_share` (de lange trainingen in de raceweek van een B- of C-race houden dit deel van
  hun minuten; 0 laat ze vallen) en `recovery_days` (rijen `{ up_to_minutes, days }`: zoveel
  dagen na een B- of C-race van die lengte geen test, sleutel- of zware training; de laatste
  rij zonder `up_to_minutes` geldt voor langere races), `race_load_share` en
  `race_load_max_share` (#734: de eigen geschatte tijd van de race telt, met dit deel, mee in
  de uren van haar week, zodat de andere trainingen de rest krijgen; hooguit
  `race_load_max_share` van de uren van de week).
  Voor `[races.B]` en `[races.C]` (#730, #783): `recovery_week_over_minutes` (een race die langer
  duurt maakt de week erna een herstelweek in het ritme; de uren zijn `recovery_share` van de
  laadweek ervoor), `recovery_week_long_share` (de lange training van die herstelweek houdt dit
  deel van de langste lange training van die sport tot dan toe) en `recovery_strength` (`false`:
  in de hersteldagen van `recovery_days` geen krachttraining; die vervalt en het schema zegt dat).
  Alleen voor `[races.B]` (#730): `sharpen_per_sport` (in de raceweek hooguit zoveel scherpe
  sessies per sport: sleutel-, harde sessies en tests; de rest wordt zijn lichtere sjabloon of
  vervalt) `heavy_strength_days` (zoveel dagen voor de race geen zware krachttraining) en `give_up`
  (#969: past de raceweek niet in haar uren of is een dag voller dan een gewone dag, dan vervallen
  deze soorten trainingen, in deze volgorde: `easy`, `steady`, `recovery`, `long`, `brick`, `test`,
  `key`, `strength`, `mobility`, `core`; een lijst binnen de lijst gaat samen, de kortste eerst; wat
  er niet in staat blijft; zonder `give_up` blijft alles staan en zegt het plan dat de week te vol is).
- `[race_length]`: `minutes_per_km` per sport, om te schatten hoe lang een race zonder
  doeltijd duurt. Een B- of C-race die minstens zo lang duurt als de lange training van die
  sport in die week is de lange training van die week; de hersteldagen gaan naar de lengte.
- `[events.<soort>]`: `train = false` voor een soort evenement zonder training op die dagen.
  "Niet beschikbaar" betekent dat al. Wat elke soort met de belasting doet (zwaarte, harde
  dag, de dag erna) staat in `event-kinds`.
- `[builder]`: de verdeling van de uren. `recovery_share` (herstelweek als deel van de geplande
  uren van de laadweek er direct voor: basis, opbouw of piek; niet het doel of de werkelijke
  uren), `taper_shares` (per taperweek, als deel van de maximale uren), `race_share`
  (raceweek), `peak_share` (piekweek), `peak_weeks`.
- `[split.<sport>]` (#285): hoe de uren van de week over de sporten gaan bij een schema met
  meer sporten (`[split.triathlon]`: `swim`, `ride`, `run`, samen 1), met
  `by_distance.<afstand>` voor een andere verdeling op die afstand. Een trainingsmethode kan
  de verdeling overschrijven met haar eigen `[split]` (ook per variant). Een schema met één
  sport heeft alle uren voor die sport. Zonder regel gebruikt de bouwer zijn eigen verdeling.
- `[pattern]`: het weekpatroon per sport en soort week: `[weekdag, "sjabloon", deel]`
  (weekdag 0 = maandag; deel = deel van de uren van die sport, weglaten = de eigen lengte
  van het sjabloon). Zwemmen (#738) heeft techniek, `swim_long` (elke week), `swim_css`
  (opbouw en piek) en `swim_steady` (taper).
- `[open_water]` (#738): `applies` (per sport de afstanden van een open-waterwedstrijd),
  `continuous_m` (per afstand de doorlopende zwem in meters die een opbouw- of piekweek
  minstens heeft) en `pattern.swim` (de zwemrijen van opbouw en piek voor zo'n wedstrijd: de
  lange zwemtraining is één doorlopend stuk, `swim_continuous`).
- `[rest]` (#785): `max_streak_days`, het hoogste aantal dagen op rij met duurtraining
  (hardlopen, fietsen, zwemmen). Een langere reeks krijgt een dag vrij: de kortste rustige training
  van de reeks wordt optioneel, met de reden erbij; een vaste training of een sleutelsessie
  verschuift niet. De controle `rest.streak` leest hetzelfde maximum, ook in een opgeslagen schema.
- `[recent]`: verder bouwen op de recente training (#251, het vinkje "Bouw verder op je
  recente training"). Een recente A-race geeft eerst zijn `races.A.recovery_weeks`.
  `lookback_weeks` (hele weken vóór deze week waarover het gemiddelde van de gedane uren per
  week loopt), `max_ramp` (hoeveel een basis- of opbouw-laadweek hoogstens boven de vorige
  laadweek uitkomt, als deel, gerekend op de stijgende lijn van de geplande uren; de piekweek is
  `peak_share` van de maximale uren en valt buiten deze grens; de eerste nieuwe laadweek
  boven dat gemiddelde), `missed_share` (een week met
  minder dan dit deel van zijn geplande uren is een gemiste week; zonder geplande uren een
  week zonder training), `missed_in_average` (telt een gemiste week mee in het gemiddelde; een
  gedeeltelijke week telt altijd mee met de uren die gedaan zijn), `missed_is_recovery` (telt
  een gemiste week in het ritme als herstelweek; zo niet, dan slaat het ritme hem over; als
  gedane basis- of opbouwweek telt hij nooit), `injury_max_ramp` (de stijging per laadweek
  als de atleet voor een rustige start kiest, tot de eerste herstelweek), `hold_below_form_pct` (vorm als % van de
  fitheid; daaronder bouwt de eerste week niet op) en `test_fresh_weeks` (zoveel weken na een
  nieuwe drempel van een sport plant de bouwer voor die sport nog geen nieuwe test). Ontbreekt
  er een, dan noemt de bouwer de ontbrekende regel en bouwt hij alleen vanuit de instellingen.
  Twee optionele regels (#732): `sport_floor` (deel van het recente gemiddelde van een sport dat ze
  in de eerste laadweken minstens houdt) en `sport_floor_weeks` (hoeveel laadweken); zonder een
  van beide geldt geen ondergrens per sport. Past de ondergrens niet in de uren, dan noemt het
  schema dat (`recent_floor`).
- `[blocks]`: raceblokken (#254). Een B- of C-race in een andere sport dan die van de
  A-race krijgt een blok van die sport: het hele seizoen een onderhoudsdosis, bij een B-race
  in de weken ervoor aanscherpen, dan de taper en de rustige dagen van `[races.B]` of
  `[races.C]`. Het blok leent uren binnen je bereik, vooral van de rustige duur van de
  hoofdsport en nooit van zijn sleutelsessies; harde dagen tellen over de sporten heen.
  `max_borrow_share` (hoeveel van de uren van een week een blok hoogstens neemt),
  `taper_share` (de duur van de blokssessies in taper- en raceweek, als deel van de gewone
  onderhoudsduur), `hard_gap_days` (dagen tussen een harde bloksessie en een harde sessie van
  de hoofdsport, als de methode zelf geen `hard_days.min_gap_h` heeft).
  `[blocks.priority.B]` en `[blocks.priority.C]`: `sharpen` (krijgt zo'n race
  aanscherpweken; een C-race alleen onderhoud en de dagen rond de race).
  `[blocks.propose]`: `c_within_days` (een race zonder prioriteit zo dicht bij de A-race
  stelt VS voor als C; anders zegt de dosis het met `propose`).
  Per sport `[blocks.<sport>]` (run, ride, swim): `method` (de sportmethode die VS voorstelt
  als de hoofdmethode er geen noemt), `roles` (welke rol de onderhoudssessie, de lange sessie
  en de specifieke sessie vult; de sportmethode kiest het sjabloon) en `templates` (de
  sjablonen per rol voor een seizoen zonder methode-artikel).
  Per afstand een dosis `[[blocks.<sport>.doses]]`, de eerste waarvan `up_to_km` de afstand
  dekt (zonder `up_to_km`: de rest): `maintenance_sessions` en `maintenance_minutes`
  (onderhoud per week), `sharpen_weeks` (aanscherpweken vóór de taper), `min_sharpen_weeks`
  (minder weken: het blok past niet en je krijgt de keuzes), `sharpen_sessions` (sessies per
  week tijdens het aanscherpen, de lange en de specifieke meegeteld), `long_from_minutes` en
  `long_to_minutes` (de lange sessie bouwt op over de aanscherpweken), `specific_per_week`
  (specifieke sessies per week tijdens het aanscherpen), `finish` (de dosis als het doel
  "uitlopen" is) en `propose` (B of C: wat VS voorstelt voor zo'n race zonder prioriteit).
  Past het blok niet in je uren of weken, dan bouwt het schema wat past en kies je: doel
  "uitlopen", de race naar C, meer uren of het risico accepteren.
- `[limits.<sport>.<rol>]`: de grenzen van één training (#268), in minuten, per sport
  (`run`, `ride`, `swim`) en rol uit het weekpatroon (`easy`, `long`, `brick`; `recovery` en
  `steady` volgen `easy`). `min` en `max` zijn een getal of een tabel per soort week:
  de weeksoort van de methode, `recovery`, `taper` of `race`, de fase van de methode, de
  standaardfase en `default`, de eerste die er staat telt. `by_distance.<afstand>` (de
  afstand uit de planbouwer: `full`, `middle`, `marathon` …) zet andere `min` of `max`
  voor die afstand. Een trainingsmethode kan grenzen overschrijven met haar eigen
  `[limits]` (ook per variant). Komt een training boven zijn `max`, dan gaan de minuten naar
  de andere trainingen van die sport in die week die nog onder hun maximum zitten; kan geen
  enkele ze hebben, dan blijft de week onder zijn uren en zegt de herziening dat. Een rol
  zonder regel noemt de bouwer (`kb_rule_missing`) en die training neemt de minuten op.
  Zonder `[limits]` geldt er geen grens per training.
  `grow` (#285) laat een training opbouwen naar haar maximum:
  `grow = { weeks = 8, from = 0.8, to = 1.0 }` geeft haar in de laatste `weeks` laadweken
  voor de taper minstens `from` keer het `max` van die week, gelijkmatig oplopend tot `to`
  keer in de laatste laadweek. Met `phases = ["build", "peak"]` tellen alleen de laadweken
  van die fasen (standaardfasen of de eigen fasen van de methode); een van de twee moet er
  staan. Ze neemt de minuten van de andere trainingen van die sport (niet onder hun `min`) en
  van uren die de week over heeft, nooit van een andere sport; een vast moment dat meetelt
  voor de uren kort eerst die andere trainingen in. Herstel-, taper- en raceweken volgen hun
  eigen `max`. `grow` kan ook per afstand staan (`by_distance.<afstand>`).
  `reach` (#732) naast `grow`: het deel van het maximum dat de lange sessie voor de taper
  minstens haalt (de opbouw eindigt minstens daar; de planbouwer-audit toetst het). De lange
  sessie begint bij de lange sessie die je nu doet en groeit vanaf de langste tot nu toe in
  het seizoen, ook na een raceweek. Een brick-training groeit met `grow` met `phases` (zonder
  `weeks`) van `from` tot `to` keer haar `max` over de laadweken van die fasen.
  Zwemmen (#285): de grenzen zijn minuten bij het rekentempo van het schema (2:30 per
  100 m): 3800 m is ongeveer 95 minuten. Een zwemtraining met een deel in het weekpatroon
  krijgt haar lengte uit de zwemminuten, via de `scale` van haar sjabloon (`workout-method`).
- `[tests]` (#735): wanneer een test mag. `race_buffer_days` (geen test binnen zoveel dagen
  voor of na een wedstrijd; de test wacht op een latere week), `per_recovery_week` (hooguit
  zoveel testen in een herstelweek, de sport die het langst wachtte eerst), `retest_weeks` (een
  sport waarvan de sleutelsessies in % van haar drempel staan, krijgt na zoveel weken zonder test
  een hertest, in een laad- of herstelweek van de fasen van haar test) en `retest_late_weeks`
  (zoveel weken uitstel accepteert de controle `test.retest_due`). `long_free_days`: in een
  laadweek zoveel dagen voor een lange rit of lange duurloop geen test, als er een andere dag is.
- `[race_sim]` (#290): wat volgt op een wedstrijdsimulatie, een multisporttraining die de
  atleet of de AI-coach inplant. De lange trainingen tot `within_days` dagen erna houden
  `long_share` van hun minuten; `test_free_days`: zoveel dagen erna geen test;
  `test_free_before`: zoveel dagen ervoor geen test (de test wacht op een latere week). Zonder deze regel blijven ze zoals ze zijn en noemt het
  schema de ontbrekende regel. `test_fresh_weeks` in `[recent]` is ook de minste afstand in
  weken tussen twee testen van een sport (#290).
- `[triggers.<id>]`: signalen die een herziening van het schema aanleveren (#259), naast races en
  evenementen, de planinstellingen, een nieuwe blessure, een helemaal gemiste week en een
  opmerking op een herziening. Wat de atleet zelf koos geldt direct; op een klacht, gemiste
  training of slecht herstel volgt alleen een voorstel. Elk signaal geeft hoogstens één herziening (met de wachttijd
  en het daglimiet van de herziening), met een melding, Herstellen en Commentaar. `action`
  is de lichtste stap die werkt: `tune` (de AI-coach stemt af binnen de horizon), `rerender`
  (de geplande trainingen opnieuw opgebouwd met de nieuwe waarden, zelfde opbouw) of
  `replan` (de planbouwer vanaf volgende maandag). `sports = [...]` beperkt een signaal tot
  die sporten; `on = false` zet het uit. Een trainingsmethode (`method-<id>`) kan een
  signaal overschrijven (alleen de sleutels die ze noemt) of een eigen signaal hebben. Een
  signaal zonder (volledige) regel staat uit en VS noemt het.
  - `partial_week`: de gedane uren van vorige week onder `[recent] missed_share` van de
    geplande uren (maar niet nul: dat is de gemiste week).
  - `missed_key`: een training in een van de rollen `roles` van de methode (sleutel- of
    lange training) die `grace_days` na zijn dag nog niet gedaan is: de AI-coach kon hem
    niet binnen de horizon verplaatsen. `lookback_days`: hoe ver terug.
  - `extra_load`: een niet geplande training met minstens `min_load` eigen belasting (een
    uur op drempel is 100) of `min_hours` uur, of een niet geplande wedstrijd (`races`),
    in de laatste `lookback_days` dagen. Geeft herstel, geen extra training.
  - `injury_cleared`: een blessure van de soorten `kinds` is over (opgelost) in de laatste
    `lookback_days` dagen: een opbouw terug naar training.
  - `low_readiness`: `days` dagen op rij een HRV met een z-score onder `hrv_z_below`, een
    rusthartslag `rhr_up_bpm` slagen boven het gemiddelde of een readiness op of onder
    `readiness_below` (elk tegen de `baseline_days` dagen ervoor): een stap terug.
  - `new_threshold`: een bevestigde drempel uit `metrics` (`ftp`, `lthr`, `css`,
    `threshold_pace`) die minstens `min_change_pct` % verschilt van de waarde die het
    schema volgde.
  - `fitness_drift`: de fitheid (CTL) `weeks` weken op rij meer dan `margin_pct` % achter op
    of voor op de lijn van het schema (de belasting van de geplande trainingen vanaf de
    echte fitheid): de uren opnieuw schalen.
  - `race_result`: een race met een prioriteit uit `priorities` is gelopen (een activiteit
    van zijn sport die dag) in de laatste `lookback_days` dagen: voorspelling en doelen bij.
  - `season_end`: een A-race is voorbij (laatste `lookback_days` dagen): eerst herstel; is
    er geen volgende A-race, dan vraagt de melding om het volgende seizoen te plannen.

```toml
[stability]
max_weeks = 2
max_hours_share = 0.15
max_sessions = 6

[races.A]
recovery_weeks = 1

[races.B]
taper_weeks = 1
week_hours_share = 0.8
easy_days_before = 2
easy_days_after = 1
# #290 F30/F32. Interpretatie: de lange trainingen van een B-raceweek op de helft, en
# herstel naar de lengte van de race (tot 75 min 2 dagen, tot 150 min 3, tot 240 min 5, tot 360 min 7, langer 10).
long_share = 0.5
recovery_days = [
  { up_to_minutes = 75, days = 2 },
  { up_to_minutes = 150, days = 3 },
  { up_to_minutes = 240, days = 5 },
  { up_to_minutes = 360, days = 7 },
  { days = 10 },
]
# #734. Interpretatie: de week van een B-race verliest al volume (`week_hours_share`, 0.8, en de
# rustige dagen eromheen); de eigen racetijd komt daar niet nog eens bovenop.
race_load_share = 0
# #730. Interpretatie: na een B-race van meer dan 150 min (de grens van de lange hersteldagen)
# is de week erna een herstelweek met de lange training op de helft van de langste tot dan toe;
# de raceweek heeft hooguit 1 scherpe sessie per sport en 6 dagen voor de race geen zware kracht.
recovery_week_over_minutes = 150
recovery_week_long_share = 0.5
sharpen_per_sport = 1
heavy_strength_days = 6
# Welke trainingen een volle B-raceweek als eerste kwijtraakt (#290 F30, #969), in volgorde; soorten
# in één lijst gaan samen, de kortste eerst. Interpretatie van VS, te controleren.
give_up = ["easy", "steady", ["recovery", "long", "brick", "test", "key"], "strength", ["mobility", "core"]]
# #783. Interpretatie: in de hersteldagen na een B-race geen krachttraining (dezelfde dagen als
# `recovery_days`: geen test, sleutel- of harde training).
recovery_strength = false

[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0
# Interpretatie: een C-race kost de lange training niets; herstel 1 tot 10 dagen naar de lengte.
long_share = 1.0
# Herstel groeit met de lengte (ULTRA-1, ULTRA-2): vanaf ongeveer 40 km 7 dagen zonder
# intensiteit, daarboven ongeveer 1 dag per 10 km.
recovery_days = [
  { up_to_minutes = 75, days = 1 },
  { up_to_minutes = 150, days = 2 },
  { up_to_minutes = 240, days = 3 },
  { up_to_minutes = 360, days = 7 },
  { days = 10 },
]
# #734. Interpretatie: de eigen tijd van een C-race telt mee in de uren van haar week
# (`race_load_share` van de geschatte racetijd gaat van de uren van de week af), hooguit
# `race_load_max_share` van die uren.
race_load_share = 1.0
race_load_max_share = 0.8
# #783. Interpretatie: na een C-race van meer dan 150 min (een trail, een lange tocht) is de week
# erna een herstelweek met de lange training op de helft van de langste tot dan toe, net als na
# een B-race; in de hersteldagen geen krachttraining.
recovery_week_over_minutes = 150
recovery_week_long_share = 0.5
recovery_strength = false

[race_length]
# #290 F31/F32: hoe lang een race zonder doeltijd duurt, in minuten per km per sport.
# Interpretatie: een rustig recreatief racetempo (lopen 6:00/km, fietsen ~27 km/u,
# zwemmen 2:30/100 m, triathlon gemiddeld over de drie onderdelen ~20 km/u).
minutes_per_km = { run = 6.0, ride = 2.2, swim = 25.0, triathlon = 3.0 }

[events.camp]
train = true

[events.tocht]
# Op de dag van een tocht staat geen andere training: de tocht is de training (event-kinds).
train = false

# Kracht (STR-1, STR-2, #737): wat een week kracht bevat als geen trainingsmethode het zegt.
# Basis: twee zware sessies; opbouw en piek: één onderhoudssessie; geen kracht in de laatste
# 10 dagen voor een A-wedstrijd. De sessie staat op de dag van een sleutelsessie, erna.
[strength]
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
per_week = { base = 2, build = 1, peak = 1 }
place = ["hard_day"]
stop_days_before_A = 10

[builder]
recovery_share = 0.65
taper_shares = [0.7, 0.5, 0.5, 0.5]
race_share = 0.4
peak_share = 0.9
peak_weeks = 2

# Verdeling van de uren over de sporten (#285); de waarden zijn die de planbouwer al had.
[split.triathlon]
swim = 0.25
ride = 0.4
run = 0.35
by_distance.middle = { swim = 0.2, ride = 0.5, run = 0.3 }
by_distance.full = { swim = 0.2, ride = 0.5, run = 0.3 }

[pattern.run]
base = [[1, "run_easy", 0.3], [2, "run_easy", 0.25], [6, "run_long", 0.45]]
build = [[1, "run_intervals"], [2, "run_easy", 0.3], [6, "run_long", 0.45]]
peak = [[1, "run_intervals"], [2, "run_easy", 0.3], [6, "run_long", 0.45]]
recovery = [[2, "run_easy", 0.5], [6, "run_easy", 0.5]]
taper = [[1, "run_easy", 0.5], [5, "run_easy", 0.5]]
race = [[2, "run_easy"]]

[pattern.ride]
base = [[1, "ride_force"], [5, "ride_endurance", 1.0]]
build = [[1, "ride_sweetspot"], [5, "ride_endurance", 1.0]]
peak = [[1, "ride_sweetspot"], [5, "ride_endurance", 1.0]]
recovery = [[5, "ride_endurance", 1.0]]
taper = [[1, "ride_endurance", 0.4], [5, "ride_endurance", 0.6]]
race = [[1, "ride_endurance"]]

# Zwemmen (#738): techniek en de lange zwemtraining met echte duur in de basis (twee zwembeurten,
# zodat een week met weinig uren past), de CSS-set (herhalingen op CSS-tempo, korte rust) erbij
# in opbouw en piek, en in de taper een gelijkmatige duurset net onder CSS (steady). De zwemuren van de week worden over de trainingen verdeeld (het
# derde getal), binnen [limits.swim.*]. De verdeling is interpretatie van VS, onderbouwd met
# Swim Smooth (CSS-sessies) en Friel (de lange zwemtraining bouwt op naar de wedstrijdafstand).
[pattern.swim]
base = [[0, "swim_technique", 0.35], [2, "swim_long", 0.65]]
build = [[0, "swim_technique", 0.25], [1, "swim_long", 0.45], [2, "swim_css", 0.3]]
peak = [[0, "swim_technique", 0.25], [1, "swim_long", 0.45], [2, "swim_css", 0.3]]
recovery = [[0, "swim_technique"]]
taper = [[0, "swim_technique", 0.4], [2, "swim_steady", 0.6]]
race = [[0, "swim_technique"]]

# Vóór een open-waterwedstrijd (#738) is de lange zwemtraining in opbouw en piek één doorlopend
# zwemstuk (`swim_continuous`, 1,5 tot 3,8 km, zonder rust), tot ongeveer de wedstrijdafstand
# binnen [limits.swim.long]. Geldt voor de afstanden in `applies`. `continuous_m`: de doorlopende
# zwem (m) die een opbouw- of piekweek minstens heeft, per afstand (de invariant
# `swim.continuous`). Interpretatie van VS.
[open_water]
applies = { triathlon = ["middle", "full"], swim = ["3800m", "5k"] }
continuous_m = { middle = 1500, full = 2500, "3800m" = 2500, "5k" = 2500 }
[open_water.pattern.swim]
build = [[0, "swim_technique", 0.25], [1, "swim_continuous", 0.45], [2, "swim_css", 0.3]]
peak = [[0, "swim_technique", 0.25], [1, "swim_continuous", 0.45], [2, "swim_css", 0.3]]

# Hoeveel dagen op rij met duurtraining (#785). Interpretatie van VS, te controleren: een week
# houdt een dag zonder duurtraining; een schema met meer dan 7 dagen op rij krijgt een dag vrij.
[rest]
max_streak_days = 7

[recent]
lookback_weeks = 4
max_ramp = 0.1
missed_share = 0.5
missed_in_average = false
missed_is_recovery = true
injury_max_ramp = 0.0
hold_below_form_pct = -30
test_fresh_weeks = 6
# Een sport begint niet ver onder haar recente gemiddelde (#732): in de eerste laadweken krijgt
# elke sport minstens dit deel van haar gemiddelde minuten van de laatste weken. Interpretatie
# van VS, te controleren.
sport_floor = 0.8
sport_floor_weeks = 4

[tests]
# #735. Interpretatie van VS, te controleren:
# geen test binnen 7 dagen voor of na een wedstrijd; een herstelweek heeft hooguit 1 test;
# een sport waarvan de sleutelsessies in % van haar drempel staan, wordt na 12 weken opnieuw
# getest (de controle geeft 2 weken uitstel voor wedstrijden en weken zonder ruimte).
race_buffer_days = 7
per_recovery_week = 1
retest_weeks = 12
retest_late_weeks = 2
# Interpretatie van VS, te controleren: in een laadweek geen test op de dag voor een lange rit
# of lange duurloop, zodat die training met frisse benen begint. Geen bron met een getal.
long_free_days = 1

[progression]
# #789. Interpretatie van VS, te controleren. Hoe een sleuteltraining opbouwt over de
# laadweken van een fase: per sjabloon en parameter een lijst stappen, de laatste in de
# laatste laadweek van de fase; een langere fase begint op de eerste. `share` is het deel
# van het aantal dat de zwemminuten van de week geven. Herstel-, taper- en raceweken en een
# methode met `[variety] repeat = true` houden de gewone waarden. De laatste stap is de gewone
# training (params): de opbouw begint eronder en vraagt nooit meer dan die.
run_intervals = { reps = [2, 2, 3, 3, 4, 4] }
run_vo2 = { reps = [3, 3, 4, 4, 5, 5] }
run_threshold = { reps = [2, 2, 3, 3, 4, 4] }
run_tempo = { minutes = [40, 40, 45, 45, 50, 50] }
run_strides = { reps = [4, 4, 5, 5, 6, 6], minutes = [37, 37, 38, 38, 40, 40] }
run_hills = { reps = [4, 4, 6, 6, 8, 8] }
run_mp = { block_minutes = [20, 20, 30, 30, 40, 40] }
ride_force = { reps = [2, 2, 3, 3, 4, 4] }
ride_sweetspot = { work_min = [8, 8, 10, 10, 12, 12] }
ride_tempo = { work_min = [12, 12, 15, 15, 20, 20] }
ride_threshold = { work_min = [15, 15, 18, 18, 20, 20] }
ride_vo2 = { reps = [2, 2, 3, 3, 4, 4] }
daniels_i = { reps = [3, 3, 4, 4, 5, 5] }
daniels_t = { reps = [2, 2, 3, 3, 4, 4] }
hansons_speed = { reps = [6, 6, 7, 7, 8, 8] }
hansons_strength = { reps = [2, 2, 3, 3, 4, 4] }
hansons_tempo = { minutes = [50, 50, 60, 60, 70, 70] }
lydiard_hills = { reps = [4, 4, 5, 5, 6, 6] }
lydiard_anaerobic = { reps = [4, 4, 5, 5, 6, 6] }
lydiard_sharpening = { reps = [6, 6, 7, 7, 8, 8] }
pfitz_lt = { minutes = [45, 45, 50, 50, 55, 55] }
swim_css = { share = [0.8, 0.8, 0.9, 0.9, 1.0, 1.0] }
swim_steady = { share = [0.8, 0.8, 0.9, 0.9, 1.0, 1.0] }
swim_endurance = { share = [0.8, 0.8, 0.9, 0.9, 1.0, 1.0] }

[blocks]
max_borrow_share = 0.3
taper_share = 0.6
hard_gap_days = 2

[blocks.priority.B]
sharpen = true

[blocks.priority.C]
sharpen = false

[blocks.propose]
c_within_days = 21

[blocks.run]
method = "pyramidal"
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "run_easy", long = "run_long", key1 = "run_intervals" }

[[blocks.run.doses]]
name = "5-10 km"
up_to_km = 10.5
maintenance_sessions = 2
maintenance_minutes = 40
sharpen_weeks = 4
min_sharpen_weeks = 2
sharpen_sessions = 3
long_from_minutes = 50
long_to_minutes = 70
specific_per_week = 1
finish = { specific_per_week = 0, sharpen_sessions = 2, long_to_minutes = 60, min_sharpen_weeks = 1 }
propose = "C"

[[blocks.run.doses]]
name = "halve marathon"
up_to_km = 21.5
maintenance_sessions = 2
maintenance_minutes = 40
sharpen_weeks = 6
min_sharpen_weeks = 3
sharpen_sessions = 3
long_from_minutes = 60
long_to_minutes = 105
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 90, min_sharpen_weeks = 2 }
propose = "B"

[[blocks.run.doses]]
name = "marathon"
up_to_km = 42.5
maintenance_sessions = 2
maintenance_minutes = 45
sharpen_weeks = 10
min_sharpen_weeks = 6
sharpen_sessions = 3
long_from_minutes = 75
long_to_minutes = 150
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 135, min_sharpen_weeks = 5 }
propose = "B"

[[blocks.run.doses]]
name = "ultra"
maintenance_sessions = 2
maintenance_minutes = 50
sharpen_weeks = 10
min_sharpen_weeks = 6
sharpen_sessions = 3
long_from_minutes = 90
long_to_minutes = 180
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 150, min_sharpen_weeks = 5 }
propose = "B"

[blocks.ride]
method = "coggan"
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "ride_endurance", long = "ride_endurance", key1 = "ride_sweetspot" }

[[blocks.ride.doses]]
name = "tot 60 km"
up_to_km = 60
maintenance_sessions = 1
maintenance_minutes = 60
sharpen_weeks = 3
min_sharpen_weeks = 2
sharpen_sessions = 2
long_from_minutes = 75
long_to_minutes = 105
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 90, min_sharpen_weeks = 1 }
propose = "C"

[[blocks.ride.doses]]
name = "tot 130 km"
up_to_km = 130
maintenance_sessions = 1
maintenance_minutes = 75
sharpen_weeks = 6
min_sharpen_weeks = 3
sharpen_sessions = 3
long_from_minutes = 120
long_to_minutes = 210
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 180, min_sharpen_weeks = 2 }
propose = "B"

[[blocks.ride.doses]]
name = "langer"
maintenance_sessions = 1
maintenance_minutes = 90
sharpen_weeks = 8
min_sharpen_weeks = 4
sharpen_sessions = 3
long_from_minutes = 150
long_to_minutes = 300
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 240, min_sharpen_weeks = 3 }
propose = "B"

[blocks.swim]
method = "css"
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "swim_technique", long = "swim_endurance", key1 = "swim_endurance" }

[[blocks.swim.doses]]
name = "tot 1500 m"
up_to_km = 1.6
maintenance_sessions = 1
maintenance_minutes = 40
sharpen_weeks = 4
min_sharpen_weeks = 2
sharpen_sessions = 2
long_from_minutes = 45
long_to_minutes = 60
specific_per_week = 1
finish = { specific_per_week = 0, min_sharpen_weeks = 1 }
propose = "C"

[[blocks.swim.doses]]
name = "tot 4 km"
up_to_km = 4
maintenance_sessions = 2
maintenance_minutes = 45
sharpen_weeks = 6
min_sharpen_weeks = 3
sharpen_sessions = 3
long_from_minutes = 60
long_to_minutes = 90
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 75, min_sharpen_weeks = 2 }
propose = "B"

[[blocks.swim.doses]]
name = "langer"
maintenance_sessions = 2
maintenance_minutes = 50
sharpen_weeks = 8
min_sharpen_weeks = 4
sharpen_sessions = 3
long_from_minutes = 75
long_to_minutes = 120
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 105, min_sharpen_weeks = 3 }
propose = "B"

# Grenzen per training (#268). Interpretatie van VS binnen de bronnen: Friel (The Triathlete's
# Training Bible, 2016) laat de lange rit voor een hele triatlon oplopen tot ongeveer 5-6 uur en
# de lange duurloop tot ongeveer 2,5-3 uur; voor kortere afstanden minder. Een hersteltweek en
# de taper houden de lange training kort (evidence-tapering). De atleet keurt de getallen goed.
[limits.ride.long]
min = 60
# Stap per belastingsweek (#290): de lange rit wordt van week tot week hooguit 30 minuten
# langer, ook over een fasegrens. Interpretatie van VS, te controleren.
grow = { step = 30 }
# De lange sessie haalt voor de taper minstens dit deel van het maximum van de afstand (#732).
reach = 0.9
max = { base = 180, build = 210, peak = 240, recovery = 120, taper = 150, race = 60 }
by_distance.middle = { max = { base = 210, build = 240, peak = 270, recovery = 120, taper = 150, race = 60 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.full = { max = { base = 240, build = 300, peak = 330, recovery = 150, taper = 180, race = 60 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.gran_fondo = { grow = { weeks = 8, from = 0.8, to = 1.0 } }

[limits.ride.easy]
min = 45
max = 120
by_distance.full = { max = 150 }

[limits.run.long]
min = 45
# Stap per belastingsweek (#290): de lange loop wordt van week tot week hooguit 15 minuten
# langer, ook over een fasegrens. Interpretatie van VS, te controleren.
grow = { step = 15 }
# De lange sessie haalt voor de taper minstens dit deel van het maximum van de afstand (#732).
reach = 0.9
max = { default = 120, recovery = 75, taper = 90, race = 45 }
by_distance.half = { grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.middle = { max = { default = 135, recovery = 75, taper = 90, race = 45 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.full = { max = { default = 150, recovery = 90, taper = 90, race = 45 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.marathon = { max = { default = 150, recovery = 90, taper = 105, race = 45 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.ultra = { max = { default = 210, recovery = 105, taper = 120, race = 45 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }

[limits.run.easy]
min = 30
max = 75

[limits.run.brick]
min = 15
max = 45
# De brick-loop groeit met de fase (#732): van 0,6 keer het maximum in de eerste opbouwweek tot
# 1,0 keer in de laatste piekweek. Interpretatie van VS, te controleren.
grow = { phases = ["build", "peak"], from = 0.6, to = 1.0 }

# De lange brick van een hele triatlon (BRICK-2, #786): 2 tot 3 paren van een lange rit
# (4 tot 5,5 uur, met racetempo-blokken en zonder cooling down, sjabloon ride_brick) en
# direct daarna een loop van 30 tot 45 minuten, in de laatste 10 weken; het laatste paar
# uiterlijk 14 dagen voor de A-wedstrijd. De planbouwer maakt het paar van de lange rit van
# de laatste weken; de plancontrole telt alleen geldige paren. Interpretatie van VS, te controleren.
[brick_pair.full]
last_weeks = 10
count_min = 2
count_max = 3
ride_min = 240
ride_max = 330
run_min = 30
run_max = 45
days_before_race = 14
ride_templates = ["ride_brick"]

# Sleutelsessies (#290): key1, key2 en key3 zonder eigen tabel. Een sleutelsessie houdt de
# lengte van haar structuur; minuten die elders niet passen gaan naar de rustige en lange
# sessies, nooit naar een sleutelsessie. Interpretatie van VS, te controleren.
[limits.run.key]
min = 30
max = 100

[limits.ride.key]
min = 45
max = 120

# Zwemmen (#285). Minuten bij het rekentempo van het schema (2:30 per 100 m). De lange
# zwemtraining bouwt op de lange afstand op tot ongeveer de wedstrijdafstand: 100 minuten is
# ongeveer 3700 m (8 x 400 m met in- en uitzwemmen). Interpretatie van VS binnen de bronnen:
# Friel (The Triathlete's Training Bible, 2016) laat de langste zwemtraining voor een hele
# triatlon oplopen tot ongeveer de wedstrijdafstand; in herstelweek en taper korter
# (evidence-tapering).
[limits.swim.easy]
min = 30
max = 50
by_distance.full = { max = 60 }
by_distance."3800m" = { max = 60 }
by_distance."5k" = { max = 60 }

[limits.swim.key1]
min = 30
max = 60
by_distance.full = { max = 75 }
by_distance."3800m" = { max = 75 }
by_distance."5k" = { max = 75 }

[limits.swim.long]
min = 40
# Stap per belastingsweek (#290): hooguit 10 minuten (ongeveer 400 m) langer per week.
# Interpretatie van VS, te controleren.
grow = { step = 10 }
# De lange sessie haalt voor de taper minstens dit deel van het maximum van de afstand (#732).
reach = 0.9
max = { default = 45, race = 30 }
by_distance.middle = { max = { default = 65, recovery = 45, taper = 45, race = 30 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance.full = { max = { default = 100, recovery = 60, taper = 60, race = 30 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance."3800m" = { max = { default = 100, recovery = 60, taper = 60, race = 30 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }
by_distance."5k" = { max = { default = 130, recovery = 75, taper = 75, race = 30 }, grow = { weeks = 8, from = 0.8, to = 1.0 } }

# Signalen voor een herziening (#259). Waarden: interpretatie van VS, onderbouwd waar een
# regel staat (HRV-2/HRV-3 voor readiness, TID-4 voor de stap terug); de atleet keurt goed.
[race_sim]
# Wat volgt op een wedstrijdsimulatie (#290 F26): een multisporttraining (bijvoorbeeld
# zwemmen, fietsen en lopen achter elkaar) die de atleet of de AI-coach inplant. De lange
# trainingen tot within_days dagen erna houden long_share van hun minuten, zodat de week
# na de simulatie niet nog een volle lange training stapelt.
# Interpretatie: 0,7 en 1 dag. Geen bron met een getal; gekozen als "de dag erna een
# kortere lange training", in lijn met de easy_days_after van een C-wedstrijd.
long_share = 0.7
within_days = 1
# #784. Interpretatie: na een wedstrijdsimulatie (een zware dag) 3 dagen geen test; geen bron met een
# getal, gekozen in lijn met de 3 hersteldagen na een B-race van 75 tot 150 minuten.
test_free_days = 3
# Interpretatie van VS, te controleren: ook 3 dagen ervoor geen test, zodat de simulatie laat
# zien wat je fris kunt; geen bron met een getal, even lang als erna.
test_free_before = 3

[triggers.partial_week]
action = "tune"

[triggers.missed_key]
action = "tune"
roles = ["key1", "key2", "key3", "long"]
grace_days = 2
lookback_days = 7

[triggers.extra_load]
action = "tune"
lookback_days = 3
min_load = 200
min_hours = 3.0
races = true

[triggers.injury_cleared]
action = "replan"
kinds = ["injury"]
lookback_days = 7

[triggers.low_readiness]
action = "tune"
days = 3
baseline_days = 28
hrv_z_below = -1.0
rhr_up_bpm = 5
readiness_below = 25

[triggers.new_threshold]
action = "rerender"
metrics = ["ftp", "lthr", "css", "threshold_pace"]
min_change_pct = 2.0

[triggers.fitness_drift]
action = "replan"
weeks = 3
margin_pct = 15.0

[triggers.race_result]
action = "tune"
priorities = ["B", "C"]
lookback_days = 3

[triggers.season_end]
action = "replan"
lookback_days = 3
```
