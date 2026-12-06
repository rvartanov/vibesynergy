# Blessuremethode: welke sporten een lichaamsdeel belasten

## Wat dit is
De veiligheidsregels van VibeSynergy (#328) beoordelen elke open klacht apart en per sport.
Hoge pijn (7/10 of hoger) die kort duurt (seconden of minuten), met tussenpozen komt en
alleen bij bepaalde bewegingen optreedt, terwijl de pijn in rust bekend en lager is en er
's nachts geen pijn is (of alleen bij op het gebied liggen), laat alleen de sporten rusten
die dat lichaamsdeel belasten; een sessie die het gebied ontziet, mag wel. De rest van de dag blijft zonder
zware training, en het advies raadt aan de klacht te laten beoordelen door een
fysiotherapeut of arts. Alle andere hoge pijn (continu, vaak, uren, in rust, tijdens of na
inspanning, 's nachts ongeacht de houding, erger wordend, uitstralend of elektrisch zonder
beoordeling door een professional, of een onbekend patroon) geeft zoals altijd rust voor de
hele dag.

Dit artikel geeft de waarden die de code daarvoor leest. Zonder dit artikel, zonder
`[scoped] max_pain` of zonder een tabel voor het lichaamsdeel blijft het rust voor de hele
dag, en het advies noemt de ontbrekende regel. Dit is geen diagnose.

## Vorm
- `[scoped]`: `max_pain`, de hoogste pijnscore (0-10) waarbij de beperking per sport mag
  gelden. Daarboven is het rust voor de hele dag.
- `[regions.<lichaamsdeel>]`: `sports`, de sportfamilies die het deel belasten (`run`,
  `ride`, `swim`, `walk`, `strength`, `core`, `mobility`), `exercises`, oefeningen om weg te
  laten (vrije tekst, zo getoond), en `leave_out`, dezelfde oefeningen als Garmin-
  oefeningcodes van de workoutmethode (`PUSH_UP`, `SHOULDER_PRESS`; dezelfde namen als bij
  Beperkingen). Een lichaamsdeel zonder tabel (hier bewust: hoofd, borst, buik, overig)
  blijft rust voor de hele dag.
- `[regions.<lichaamsdeel>.spare.<sport>]`: een sessie van een rustende sport die het
  gebied ontziet en dus wel mag (alleen benen zwemmen bij een schouder). `words`: wat de
  titel van zo'n sessie zegt, als hele woorden ("kick" telt niet in "Kick-off"); een titel
  met een ontkenning ("no kick", "geen beenslag", "niet alleen benen") telt nooit. Heeft de
  sessie een eigen veld `spares` (de lichaamsdelen die ze ontziet), dan geldt dat veld en
  niet de titel. `nl` en `en`: hoe het advies haar noemt. Een sport zonder deze tabel rust
  helemaal.
- `[regions.<lichaamsdeel>.rehab]` (of de algemene `[rehab]`): `nl` en `en`, revalidatie- en
  mobiliteitswerk dat past.
- `[resume]`: `nl` en `en`, wat waar moet zijn voordat de beperkte sporten terugkomen.

Een sessie waarvan de sport niet in een familie past (bijvoorbeeld "Workout") geldt als
beperkt: ze zou het gebied kunnen belasten.

## Regels
- **INJ-1** Hoge pijn die continu of vaak is, uren duurt, in rust, tijdens of na
  inspanning hoog is, erger wordt, of waarvan het patroon onbekend is: rust voor de hele dag.
- **INJ-2** Hoge pijn die kort duurt, met tussenpozen komt, alleen bij bepaalde bewegingen
  optreedt, in rust bekend en lager is en 's nachts niet (of alleen bij erop liggen) speelt:
  alleen de sporten van het lichaamsdeel rusten, tot en met `max_pain`. De rest van de dag
  geen harde training, en het advies raadt een beoordeling aan.
- **INJ-3** Nachtpijn die alleen optreedt bij op het gebied liggen en zakt bij een andere
  houding (positioneel) maakt de dag niet tot rust. Nachtpijn die wekt ongeacht de houding
  of van onbekende soort wel, tenzij een beoordeling (INJ-4) die pijn dekt. Constante
  nachtpijn is rustpijn: die geeft altijd rust voor de hele dag, ook met een beoordeling.
- **INJ-4** Heeft een fysiotherapeut of arts de klacht beoordeeld met het oordeel
  "doortrainen" of "doortrainen en bepaalde bewegingen vermijden", dan maken uitstralende of
  elektrische pijn en nachtpijn die wekt de dag niet meer tot rust; constante nachtpijn wel
  (INJ-3). Het oordeel dekt alleen de klacht zoals die was tot en met de datum van de
  beoordeling: een latere registratie die erger is (hogere score, nieuwe uitstralende of
  nachtpijn, verloop "erger") wordt zonder het oordeel beoordeeld, en het advies zegt dat
  het nieuw is sinds de beoordeling en opnieuw beoordeeld moet worden. Het oordeel "rust"
  geeft rust voor de hele dag bij elke pijnscore, ook zonder registratie, tot het oordeel
  wordt gewijzigd of beëindigd. Het oordeel versoepelt de regels: de sporter (portaal), zijn
  eigen agent en de primaire AI coach leggen het vast; van een adviserende AI coach wordt
  het een voorstel. Rode vlaggen (ziek, een rode-vlag-notitie, pijn die het bewegen
  verandert, een klacht die erger wordt) gaan altijd voor.
- **INJ-5** Een sessie van een rustende sport die het gebied ontziet zoals `spare` haar
  noemt, mag. Ze moet elke klacht ontzien die die sport laat rusten.
- **INJ-6** Een eerdere periode (een bereik van scores sinds ongeveer een datum) zonder
  nieuwere dagregistratie telt vandaag met haar hoogste score en een onbekend patroon. Een
  periode verlaagt nooit iets: naast een dagregistratie geldt per veld de strengste van de
  twee, ook als de periode later is ingevoerd.
- **INJ-7** Een aangepaste workout noemt alleen de instructie ("Aangepast voor een klacht:
  zwemmen alleen als beenslagsets met een plank; zonder opdrukken"), nooit de klacht zelf.
- **INJ-8** Onbekende pijn tijdens of na inspanning is nooit "geen pijn". Zijn beide
  onbekend, maar is de pijn in rust bekend en laag en komt de pijn met tussenpozen, dan
  rusten de sporten die het gebied belasten (de smalle uitkomst) en blijven de andere
  sporten; het advies zegt dat onbekend is hoe het gebied op belasting reageert.

## Onderbouwing
Interpretatie van VibeSynergy, met een ruime marge: een lichaamsdeel staat bij elke sport
die het merkbaar belast, ook licht (fietsen bij kuit en voet, zwemmen bij heup en knie door
de beenslag). Het pijnmonitoringsmodel bij peesklachten (Silbernagel e.a., 2007) staat
belasting toe zolang de pijn beperkt blijft en de volgende ochtend niet erger is; de
hervattingsregel hieronder is strenger (2/10 in plaats van 5/10). Nachtpijn die niet
verandert met de houding en uitstralende of elektrische pijn zijn waarschuwingssignalen
waarvoor een beoordeling nodig is (red flags in de fysiotherapeutische screening); pas
na zo'n beoordeling vervalt die rust. Sessies die het gebied ontzien (beenslag zonder
armen, armen met een pull buoy) zijn gangbaar bij revalidatie in het zwemmen en houden
de training gaande zonder het gebied te belasten.

```toml
[scoped]
max_pain = 8

[resume]
nl = "de uitlokkende bewegingen doen hooguit 2/10 pijn, de pijn is de volgende ochtend niet erger, gewone dagelijkse bewegingen zijn pijnvrij, en een korte rustige proef van de sport blijft tijdens en de dag erna op of onder 2/10. Bouw dan geleidelijk op. Twijfel je, dan beslist een fysiotherapeut."
en = "the provoking movements hurt at most 2/10, the pain is not worse the next morning, ordinary daily movements are pain-free, and a short easy test of the sport stays at or below 2/10 during it and the day after. Then build up gradually. When in doubt, a physiotherapist decides."

[rehab]
nl = "rustige, pijnvrije bewegingen door de hele bewegingsuitslag van het gebied en statische (isometrische) aanspanningen die op of onder 2/10 blijven; de rest van het lichaam traint gewoon rustig door."
en = "gentle, pain-free movement through the region's full range and static (isometric) holds that stay at or below 2/10; the rest of the body keeps training easily."

[regions.neck]
sports = ["swim", "ride", "strength"]
exercises = ["overhead presses", "shoulder shrugs"]
leave_out = ["SHOULDER_PRESS"]

[regions.neck.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.shoulder]
sports = ["swim", "strength", "core", "ride"]
exercises = ["push-ups", "planks on the hands", "overhead presses", "pull-ups"]
leave_out = ["PUSH_UP", "PLANK", "SHOULDER_PRESS", "PULL_UP", "LATERAL_RAISE"]

[regions.shoulder.spare.swim]
words = ["kick", "legs only", "beenslag", "alleen benen"]
nl = "beenslagsets met een plank"
en = "kick sets with a board"

[regions.shoulder.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.upper_back]
sports = ["swim", "strength", "core", "ride"]
exercises = ["rows", "pull-ups", "deadlifts"]
leave_out = ["ROW", "PULL_UP", "DEADLIFT"]

[regions.upper_back.spare.swim]
words = ["kick", "legs only", "beenslag", "alleen benen"]
nl = "beenslagsets met een plank"
en = "kick sets with a board"

[regions.upper_back.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.elbow]
sports = ["swim", "strength", "core", "ride"]
exercises = ["push-ups", "planks on the hands", "curls", "pull-ups"]
leave_out = ["PUSH_UP", "PLANK", "CURL", "PULL_UP"]

[regions.elbow.spare.swim]
words = ["kick", "legs only", "beenslag", "alleen benen"]
nl = "beenslagsets op de rug, zonder plank"
en = "kick sets on your back, without a board"

[regions.elbow.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.wrist]
sports = ["swim", "strength", "core", "ride", "mobility"]
exercises = ["push-ups", "planks on the hands", "downward dog"]
leave_out = ["PUSH_UP", "PLANK", "CARRY"]

[regions.wrist.spare.swim]
words = ["kick", "legs only", "beenslag", "alleen benen"]
nl = "beenslagsets op de rug, zonder plank"
en = "kick sets on your back, without a board"

[regions.wrist.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.hand]
sports = ["swim", "strength", "core", "ride", "mobility"]
exercises = ["push-ups", "planks on the hands", "grip work"]
leave_out = ["PUSH_UP", "PLANK", "CARRY"]

[regions.hand.spare.swim]
words = ["kick", "legs only", "beenslag", "alleen benen"]
nl = "beenslagsets op de rug, zonder plank"
en = "kick sets on your back, without a board"

[regions.hand.spare.strength]
words = ["lower body", "legs only", "onderlichaam", "alleen benen"]
nl = "een krachttraining alleen voor het onderlichaam"
en = "a lower-body-only strength session"

[regions.lower_back]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["deadlifts", "squats", "sit-ups", "back extensions"]
leave_out = ["DEADLIFT", "SQUAT", "SIT_UP"]

[regions.hip]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["lunges", "squats", "side planks", "breaststroke kick"]
leave_out = ["LUNGE", "SQUAT", "PLANK"]

[regions.hip.spare.swim]
words = ["pull buoy", "pullbuoy", "pull sets", "arms only", "alleen armen"]
nl = "armsets met een pull buoy, zonder beenslag"
en = "pull sets with a pull buoy, without kicking"

[regions.hip.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.groin]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["lunges", "side lunges", "breaststroke kick", "adductor work"]
leave_out = ["LUNGE", "SQUAT"]

[regions.groin.spare.swim]
words = ["pull buoy", "pullbuoy", "pull sets", "arms only", "alleen armen"]
nl = "armsets met een pull buoy, zonder beenslag"
en = "pull sets with a pull buoy, without kicking"

[regions.groin.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.glute]
sports = ["run", "ride", "walk", "strength"]
exercises = ["lunges", "squats", "hip thrusts", "step-ups"]
leave_out = ["LUNGE", "SQUAT", "HIP_RAISE"]

[regions.glute.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.hamstring]
sports = ["run", "ride", "swim", "walk", "strength"]
exercises = ["deadlifts", "hamstring curls", "sprints", "kick sets"]
leave_out = ["DEADLIFT", "LEG_CURL"]

[regions.hamstring.spare.swim]
words = ["pull buoy", "pullbuoy", "pull sets", "arms only", "alleen armen"]
nl = "armsets met een pull buoy, zonder beenslag"
en = "pull sets with a pull buoy, without kicking"

[regions.hamstring.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.quad]
sports = ["run", "ride", "walk", "strength"]
exercises = ["squats", "lunges", "step-ups", "jumps"]
leave_out = ["SQUAT", "LUNGE", "PLYO"]

[regions.quad.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.knee]
sports = ["run", "ride", "swim", "walk", "strength"]
exercises = ["squats", "lunges", "jumps", "breaststroke kick"]
leave_out = ["SQUAT", "LUNGE", "PLYO"]

[regions.knee.spare.swim]
words = ["pull buoy", "pullbuoy", "pull sets", "arms only", "alleen armen"]
nl = "armsets met een pull buoy, zonder beenslag"
en = "pull sets with a pull buoy, without kicking"

[regions.knee.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.it_band]
sports = ["run", "ride", "walk"]
exercises = ["downhill running", "step-downs"]

[regions.shin]
sports = ["run", "walk", "strength"]
exercises = ["jumps", "skipping", "hill sprints"]
leave_out = ["PLYO"]

[regions.shin.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.calf]
sports = ["run", "walk", "ride", "strength"]
exercises = ["calf raises", "jumps", "skipping", "hill sprints"]
leave_out = ["CALF_RAISE", "PLYO"]

[regions.calf.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.achilles]
sports = ["run", "walk", "ride", "strength"]
exercises = ["calf raises", "jumps", "skipping", "hill sprints"]
leave_out = ["CALF_RAISE", "PLYO"]

[regions.achilles.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.ankle]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "balance work on the injured side", "skipping"]
leave_out = ["PLYO"]

[regions.ankle.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.foot]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]
leave_out = ["PLYO", "CALF_RAISE"]

[regions.foot.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.heel]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]
leave_out = ["PLYO", "CALF_RAISE"]

[regions.heel.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"

[regions.toe]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]
leave_out = ["PLYO", "CALF_RAISE"]

[regions.toe.spare.strength]
words = ["upper body", "arms only", "bovenlichaam", "alleen armen"]
nl = "een krachttraining alleen voor het bovenlichaam"
en = "an upper-body-only strength session"
```
