# intervals.icu: workouts bouwen voor Garmin en trainingsapps

## Doel
Elke geplande sessie in intervals.icu is een WORKOUT-event met gestructureerde stappen, zodat intervals.icu er load/zones van berekent en hem automatisch naar Garmin (horloge of fietscomputer) en naar gekoppelde trainingsapps (bijvoorbeeld Zwift of MyWhoosh) pusht (intervals pusht ~7 dagen vooruit). Kracht en pilates zijn de uitzondering: die brengt VibeSynergy zelf naar Garmin, met echte oefenstappen (zie Kracht en pilates).

## Binnenfietsen in een trainingsapp
Welke app de atleet binnen gebruikt, staat in zijn voorkeuren (coachgeheugen), niet in deze tekst. Een app rekent %FTP om met zijn eigen FTP-instelling: die moet gelijk zijn aan intervals.icu (lees de FTP live met vibesynergy_thresholds; na elke FTP-test ook in de app aanpassen). Fietsworkouts blijven in %FTP, zonder ramps waar het kan. Een rit in een app die ook met een horloge of fietscomputer is opgenomen geeft een dubbele activiteit: melden en laten opruimen.

## Event-categorieën
- WORKOUT: geplande training (sport: Ride, VirtualRide, MountainBikeRide, Run, TrailRun, Swim, OpenWaterSwim, WeightTraining, Workout/Pilates).
- NOTE: info/instructie zonder load (bijv. weekdoel, fase-uitleg). `for_week=true` → weeknotitie.
- RACE_A/B/C: wedstrijden, met de prioriteit uit de wedstrijdregistratie.
- TARGET: weekdoel per sport (`time_target` in s, `load_target`, `distance_target` in m); `for_week=true`, maandag.
- HOLIDAY / SICK / INJURED: afwezigheid.

## Syntax (in description)
- Stap: `- <duur|afstand> <doel> [cadans]`. Duur eerst, doel erna.
- Tijd: `h`, `m` (= minuten), `s`. Afstand: `mtr`, `km`. Nooit `m` voor meters.
- Herhaling: regel `4x` direct boven het blok (lege regel ervoor en erna).
- Secties: kopregel zonder `-` (Warmup / Main set / Cooldown).
- Tekst vóór de duur = cue op het apparaat.
- Fiets: `%` van FTP (bijv. `- 12m 88-92% 90rpm`), ramps `ramp 50-70%`. Niet elke app leest absolute watts of ramps goed → voor binnen bij voorkeur blokken in %FTP.
- Loop: altijd een HR- of pace-doel, anders geen load: `- 40m Z2 HR` of `80-88% LTHR`.
- Zwem: label + pace-zone, bijv. `- Licht 300mtr Z1 Pace`. Rust: `- 20s intensity=rest` (tekst na de duur valt weg; zonder `intensity=rest` komt de rust als gewone stap op Garmin en wacht het horloge op een lap).
- Kracht/pilates: zie hieronder.
- MTB zonder vermogensmeter: HR-doel (`Z2 HR`, `% LTHR`).

## Kracht en pilates (#175)
intervals.icu kan geen Garmin-oefeningen meesturen. Daarom krijgt elke kracht- en pilatessessie (WeightTraining) een `[garmin]`-blok in de beschrijving. VibeSynergy bouwt daar de Garmin-workout van, zet die op de dag in Garmin en haalt de lege kopie van intervals.icu weg. Een wijziging of verplaatsing in intervals.icu volgt VibeSynergy vanzelf.

Opbouw van de beschrijving:
1. Eerste alinea: de uitleg voor de atleet (die toont Garmin als beschrijving).
2. Lege regel, dan de regel `[garmin]`, dan één stap per regel, en een lege regel als einde van het blok.
3. Daarna de intervals-stap voor de duur/load: `- 40m free` (pilates `- 60m free`).

Regels in het blok (sleutel=waarde, tekst tussen dubbele aanhalingstekens):
- `warmup time=5m "…"` / `cooldown time=5m "…"`
- Oefening: `CATEGORIE/NAAM sets=2 reps=15 rest=75s "Nederlandse naam"` met Garmins eigen sleutels (`vibesynergy_exercises` en Garmins oefenbibliotheek). Een naam zonder categorie mag als die maar in één categorie voorkomt. Optioneel `weight=16kg` / `27.5kg` / `35lb` / `bw` per oefening: Garmin vult het gewicht per set in (#190). Een belaste oefening krijgt `weight=` en `src=` (waar het gewicht vandaan komt: `recent`, `older`, `related`, `baseline`, `test` of `basic`), uit `vibesynergy_strength_loads` volgens `strength-load-method` (SLOAD-1); `src=` gaat niet naar het horloge.
- Houdingen op tijd: `time=30s` in plaats van `reps=`; per kant: `side=both` (links en rechts als aparte stap per set).
- Pilates/yoga (enige regel in het blok): `pilates time=60m "Pilatesles"` → Garmin Pilates-sessie, niet 'Anders'.
- De naam tussen aanhalingstekens is wat de atleet op het horloge en in de portal leest: voluit, zonder afkortingen (niet "RDL" of "DB", wel "Roemeense deadlift" of "met dumbbells"), en de naam van de sessie ook ("Kracht opbouw: squat 45 min", niet "Kracht MT-A 45'"); zie `coach-writing-style`.
- Voorbeeld basisblok (pezen en techniek): `SQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s weight=12.5kg src=recent "Goblet squat"`, `HIP_STABILITY/DEAD_BUG sets=2 reps=10 rest=45s "Dead bug, per kant"`, `PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Zijplank"`.
- Geen `4x` of regels die met `-` beginnen in het blok. Een onbekende oefening of fout in het blok wordt bij het schrijven geweigerd: verbeter de regel.

## Drempels en zones in intervals.icu
Eén zonemodel: Friel, op LTHR. Ingesteld in intervals.icu (sport-settings) en leidend voor workouts; Garmin-eigen zones kunnen afwijken.
- Fiets: FTP en LTHR fiets: lees live met vibesynergy_thresholds. HR-zones volgens Friel op die LTHR; vermogenszones: intervals-standaard (Coggan) op die FTP.
- Loop: LTHR en HRmax: lees live met vibesynergy_thresholds. HR-zones volgens Friel op die LTHR.
- Zwem: drempeltempo (CSS) en LTHR zwem: lees live met vibesynergy_thresholds.

## Werkwijze
1. Globaal plan als weeknotities (fase, focus, uren per sport) plus weekdoelen (TARGET) per sport.
2. Gedetailleerde workouts alleen voor de komende 9 dagen; dagelijks één dag erbij.
3. Een eigen wijziging van de AI-coach aan het afgesproken plan is eerst een voorstel aan de atleet (ICU-4); herzieningen en wijzigingen waar de atleet zelf om vraagt gelden direct.
