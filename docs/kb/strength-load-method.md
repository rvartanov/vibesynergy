# Krachtbelasting: hoe de coach een gewicht kiest

## Wat dit is
Een gewicht in een krachtsessie is een onderbouwde keuze, nooit een gok. De AI-coach volgt
de volgorde hieronder en stopt bij de eerste stap waarvoor er gegevens zijn. VibeSynergy
rekent hem voor (`vibesynergy_strength_loads`) en de plancheck meldt een belaste oefening
zonder gewicht of herkomst, met het voorgestelde gewicht erbij. De getallen staan in het
`toml`-blok onderaan; de code leest ze daar, dus een wijziging hier geldt meteen.

Elke belaste oefening in een `[garmin]`-blok krijgt `weight=` (`22.5kg` of `bw`) en
`src=` (waar het gewicht vandaan komt): `recent`, `older`, `related`, `baseline`, `test`,
`max`, `estimate` of `basic`. `src=` gaat niet naar het horloge.

## De volgorde
1. **Dezelfde oefening, kort geleden** (`recent_weeks`): neem het zwaarste set van de laatste
   keer (gewicht, herhalingen en hoe zwaar het voelde) en reken het om naar het doel van deze
   sessie (herhalingen en reserve) met de tabel *herhalingen tot falen → % 1RM*. Hoe zwaar het
   voelde komt uit de RPE die de atleet gaf (RPE 8 = nog 2 herhalingen over). Zonder RPE gaat
   de coach uit van `unknown_rir`. Nooit meer dan `max_increase_percent` boven het vorige
   gewicht, ook niet als er nu minder herhalingen staan; één stap van `round_kg` (stang: `round_barbell_kg`) mag altijd.
   Een training die je op het horloge volgt, geeft wel het gewicht maar niet de herhalingen: die
   komen dan uit de geplande sessie van die dag. Staan ze daar ook niet, dan telt de set als
   `default_reps` herhalingen en blijft het gewicht hooguit gelijk.
2. **Dezelfde oefening, langer geleden** (tot `history_weeks`): hetzelfde, min
   `percent_per_period` per begonnen `period_weeks` buiten het recente venster, samen
   hooguit `max_percent`.
3. **Een verwante oefening**: de oefeningenbibliotheek noemt per oefening soms een
   `reference` met een `factor`. Het gewicht komt dan uit die oefening, maal de factor, min
   nog `margin_percent`: aan de lage kant en altijd een schatting.
4. **Geen bruikbare geschiedenis**: geen gewicht. De coach begint bij de basis: hij vraagt de
   atleet om een werkgewicht dat hij kent (met herhalingen en hoe zwaar het voelde) of plant
   de begintest hieronder. Tot er een baseline is, staat de oefening op het basisniveau
   (`[basic]`: eigen gewicht of het lichtste gewicht, techniek eerst).

Een baseline van de atleet, een opgegeven maximum of een testuitslag telt als geschiedenis
van dezelfde oefening, met haar eigen datum. Na elke gedane sessie worden gewicht en gevoel
van die sessie het nieuwe startpunt (stap 1): zo groeit de belasting mee met hoe het ging.

## Wanneer het gewicht gelijk blijft
In een week van een soort uit `hold_weeks` (herstel, afbouw, wedstrijd) gaat het gewicht niet
omhoog. Vraagt een beperking van de atleet om voorzichtig te zijn met een oefening, dan ook niet
(`hold_under_limit`). Lager mag altijd.

## Gewichten die je kunt maken
Een gewicht wordt altijd naar beneden afgerond op wat er echt op de stang of in het rek past. Op
een halterstang komen aan beide kanten dezelfde schijven, dus de stap is twee keer de kleinste
schijf: `round_barbell_kg` hoort bij schijven van 2,5 kg, die bijna overal liggen. Heeft de atleet
een andere kleinste schijf ingevuld, dan geldt die (5 kg geeft stappen van 10). Machines en
kabels houden `round_kg`, dumbbells de gewichten die de atleet heeft.

## Geen training zonder gewicht
VibeSynergy vult in elke krachtsessie van de komende `plan_weeks` weken zelf `weight=` en `src=`
in waar ze ontbreken, volgens de volgorde hierboven, en werkt ze bij na elke gedane training. Een
gewicht dat de atleet of de coach zelf invulde, blijft staan. Is een gewicht niet te bepalen, dan
komt `cue` uit `[basic]` bij de oefening: hoe zwaar het moet voelen. Belast is een oefening die
dat in de oefeningenbibliotheek is, die in `[loaded]` staat, of die de atleet de vorige keer met
gewicht deed.

## Het maximum (1RM)
Elke belaste oefening heeft een maximum waaruit de werkgewichten volgen: het gewicht is het
maximum maal het % 1RM voor de herhalingen plus de reserve van de sessie (de tabel
*herhalingen tot falen → % 1RM*), afgerond op `round_kg`. Het maximum komt, beste eerst, uit:
1. **een maximum dat de atleet kent** (`vibesynergy_strength_baseline_set` met `basis=max`,
   het gewicht in kg; geen echt 1RM-poging nodig);
2. **de begintest** hieronder: de set met nog `target_rir` herhalingen over, omgerekend met
   dezelfde tabel (`basis=test`);
3. **een schatting**: uit recente sets met dezelfde tabel, anders uit een verwante oefening
   (stap 3), anders het basisniveau (`basis=estimate`, met in `note` één regel waarom).
Een schatting telt direct mee in het plan; de atleet bevestigt of corrigeert haar met één
tik. Een schatting vervangt nooit echte geschiedenis.

## Wat de coach zelf invult
Komt een belaste oefening in het plan (de komende `plan_weeks` weken) of is ze gedaan in de
laatste `done_weeks` weken, en heeft ze nog geen waarde, dan zet de coach er een schatting in
(`vibesynergy_strength_baseline_set`, `basis=estimate`, met `note`): uit de volgorde hierboven,
aan de lage kant. Vraag de atleet niet eerst; hij ziet de schatting in Training → Zones &
drempels → Startgewichten en bevestigt of past haar aan.

## Begintest
De begintest is een krachttest-sessie voor de gebruikelijkste belaste oefeningen
(`exercises` in `[test]`; de lijst staat daar, niet in code). `vibesynergy_strength_loads` met
`test=true` geeft de sessie met haar `[garmin]`-blok; de coach plant haar, of de atleet start
haar vanuit Startgewichten. Per oefening: opbouwende sets van `target_reps` herhalingen, met `rest_s` rust. Begin licht (het
basisniveau) en maak elke set iets zwaarder (ongeveer 10–20 %) zolang hij makkelijk voelt (4
of meer herhalingen over). Stop bij de set die voelt als `target_rir` herhalingen over, of na
`max_sets` sets. Dat gewicht, met die herhalingen en dat gevoel, is de baseline; het maximum volgt eruit met
de tabel, niemand hoeft een echt 1RM te tillen. Techniek gaat voor: een set die slordig
wordt, telt niet.

## Waarom zo
- De reserve-gebaseerde RPE-schaal (RPE 10 = geen herhaling over, RPE 9 = één, enzovoort) is
  een bruikbare maat voor de zwaarte van een set en voor het bijstellen van de belasting per
  dag (Zourdos 2016; Helms 2016). Hij is minder precies bij lichte sets met veel herhalingen
  over; daarom kapt de coach af op `max_rir`.
- Een maximum schatten uit een submaximale set werkt goed tot ongeveer 10 herhalingen tot
  falen en wordt daarboven onzekerder (Reynolds 2006). De tabel volgt de gangbare
  %1RM-tabel (NSCA, Haff & Triplett 2016) en stopt bij 15.
- Kracht zakt langzaam weg zonder training: na een paar weken weinig, daarna geleidelijk meer
  (Mujika & Padilla 2000; Bosquet 2013). De percentages per periode zijn een voorzichtige
  vertaling daarvan, geen getallen uit die studies.
- De factoren tussen verwante oefeningen zijn schattingen uit de praktijk (graad D) en staan
  bewust aan de lage kant; de eerste sessie stelt ze bij.

## Graad: C
De schaal en de omrekening zijn goed onderbouwd (B); de vensters, percentages en factoren zijn
voorzichtige praktijkkeuzes (C–D).

## Waarden
```toml
[windows]
recent_weeks = 6
history_weeks = 52

[older]
period_weeks = 4
percent_per_period = 5
max_percent = 20

[related]
margin_percent = 10

[effort]
default_reps = 8
target_rir = 2
unknown_rir = 2
max_rir = 5

[effort.rpe_to_rir]
"10" = 0
"9.5" = 0.5
"9" = 1
"8.5" = 1.5
"8" = 2
"7.5" = 2.5
"7" = 3
"6" = 4
"5" = 5

[percent_1rm]
"1" = 100
"2" = 95
"3" = 93
"4" = 90
"5" = 87
"6" = 85
"7" = 83
"8" = 80
"9" = 77
"10" = 75
"12" = 70
"15" = 65

[scope]
plan_weeks = 4
done_weeks = 13

[progression]
max_increase_percent = 10
round_kg = 2.5
round_barbell_kg = 5
hold_weeks = ["recovery", "taper", "race"]
hold_under_limit = true

[loaded]
garmin = ["SQUAT/LEG_PRESS", "LEG_CURL/WEIGHTED_LEG_CURL"]

[basic]
weight = "bw"
text.nl = "Eigen gewicht of het lichtste gewicht, techniek eerst; plan de begintest of vraag de atleet om een werkgewicht dat hij kent."
text.en = "Bodyweight or the lightest weight, technique first; plan the initial test or ask the athlete for a working weight he knows."
cue.nl = "kies een gewicht waarmee je nog {rir} herhalingen over hebt"
cue.en = "pick a weight that leaves {rir} reps in reserve"

[test]
target_reps = 8
target_rir = 2
max_sets = 5
rest_s = 120
exercises = ["back_squat", "romanian_deadlift", "lat_pulldown"]
text.nl = "Begintest: opbouwende sets van 8, elke set iets zwaarder zolang hij makkelijk voelt; stop bij de set met nog 2 herhalingen over (RPE 8)."
text.en = "Initial test: ramping sets of 8, each set a little heavier while it feels easy; stop at the set with 2 reps left (RPE 8)."
```
