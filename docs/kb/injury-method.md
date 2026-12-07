# Blessuremethode: welke sporten een lichaamsdeel belasten

## Wat dit is
De veiligheidsregels van VibeSynergy (#328) beoordelen elke open klacht apart en per sport.
Hoge pijn (7/10 of hoger) die kort duurt (seconden of minuten), met tussenpozen komt en
alleen bij bepaalde bewegingen optreedt, terwijl de pijn in rust bekend en lager is en er
's nachts geen pijn is, laat
alleen de sporten rusten die dat lichaamsdeel belasten. De rest van de dag blijft zonder
zware training, en het advies raadt aan de klacht te laten beoordelen door een
fysiotherapeut of arts. Alle andere hoge pijn (continu, vaak, uren, in rust, tijdens of na
inspanning, 's nachts, erger wordend, uitstralend of elektrisch, of een onbekend patroon)
geeft zoals altijd rust voor de hele dag.

Dit artikel geeft de waarden die de code daarvoor leest. Zonder dit artikel, zonder
`[scoped] max_pain` of zonder een tabel voor het lichaamsdeel blijft het rust voor de hele
dag, en het advies noemt de ontbrekende regel. Dit is geen diagnose.

## Vorm
- `[scoped]`: `max_pain`, de hoogste pijnscore (0-10) waarbij de beperking per sport mag
  gelden. Daarboven is het rust voor de hele dag.
- `[regions.<lichaamsdeel>]`: `sports`, de sportfamilies die het deel belasten (`run`,
  `ride`, `swim`, `walk`, `strength`, `core`, `mobility`), en `exercises`, oefeningen om
  weg te laten (vrije tekst, zo getoond). Een lichaamsdeel zonder tabel (hier bewust: hoofd,
  borst, buik, overig) blijft rust voor de hele dag.
- `[resume]`: `nl` en `en`, wat waar moet zijn voordat de beperkte sporten terugkomen.

Een sessie waarvan de sport niet in een familie past (bijvoorbeeld "Workout") geldt als
beperkt: ze zou het gebied kunnen belasten.

## Onderbouwing
Interpretatie van VibeSynergy, met een ruime marge: een lichaamsdeel staat bij elke sport
die het merkbaar belast, ook licht (fietsen bij kuit en voet, zwemmen bij heup en knie door
de beenslag). Het pijnmonitoringsmodel bij peesklachten (Silbernagel e.a., 2007) staat
belasting toe zolang de pijn beperkt blijft en de volgende ochtend niet erger is; de
hervattingsregel hieronder is strenger (2/10 in plaats van 5/10).

```toml
[scoped]
max_pain = 8

[resume]
nl = "de uitlokkende bewegingen doen hooguit 2/10 pijn, de pijn is de volgende ochtend niet erger, gewone dagelijkse bewegingen zijn pijnvrij, en een korte rustige proef van de sport blijft tijdens en de dag erna op of onder 2/10. Bouw dan geleidelijk op. Twijfel je, dan beslist een fysiotherapeut."
en = "the provoking movements hurt at most 2/10, the pain is not worse the next morning, ordinary daily movements are pain-free, and a short easy test of the sport stays at or below 2/10 during it and the day after. Then build up gradually. When in doubt, a physiotherapist decides."

[regions.neck]
sports = ["swim", "ride", "strength"]
exercises = ["overhead presses", "shoulder shrugs"]

[regions.shoulder]
sports = ["swim", "strength", "core", "ride"]
exercises = ["push-ups", "planks on the hands", "overhead presses", "pull-ups"]

[regions.upper_back]
sports = ["swim", "strength", "core", "ride"]
exercises = ["rows", "pull-ups", "deadlifts"]

[regions.elbow]
sports = ["swim", "strength", "core", "ride"]
exercises = ["push-ups", "planks on the hands", "curls", "pull-ups"]

[regions.wrist]
sports = ["swim", "strength", "core", "ride", "mobility"]
exercises = ["push-ups", "planks on the hands", "downward dog"]

[regions.hand]
sports = ["swim", "strength", "core", "ride", "mobility"]
exercises = ["push-ups", "planks on the hands", "grip work"]

[regions.lower_back]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["deadlifts", "squats", "sit-ups", "back extensions"]

[regions.hip]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["lunges", "squats", "side planks", "breaststroke kick"]

[regions.groin]
sports = ["run", "ride", "swim", "walk", "strength", "core"]
exercises = ["lunges", "side lunges", "breaststroke kick", "adductor work"]

[regions.glute]
sports = ["run", "ride", "walk", "strength"]
exercises = ["lunges", "squats", "hip thrusts", "step-ups"]

[regions.hamstring]
sports = ["run", "ride", "swim", "walk", "strength"]
exercises = ["deadlifts", "hamstring curls", "sprints", "kick sets"]

[regions.quad]
sports = ["run", "ride", "walk", "strength"]
exercises = ["squats", "lunges", "step-ups", "jumps"]

[regions.knee]
sports = ["run", "ride", "swim", "walk", "strength"]
exercises = ["squats", "lunges", "jumps", "breaststroke kick"]

[regions.it_band]
sports = ["run", "ride", "walk"]
exercises = ["downhill running", "step-downs"]

[regions.shin]
sports = ["run", "walk", "strength"]
exercises = ["jumps", "skipping", "hill sprints"]

[regions.calf]
sports = ["run", "walk", "ride", "strength"]
exercises = ["calf raises", "jumps", "skipping", "hill sprints"]

[regions.achilles]
sports = ["run", "walk", "ride", "strength"]
exercises = ["calf raises", "jumps", "skipping", "hill sprints"]

[regions.ankle]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "balance work on the injured side", "skipping"]

[regions.foot]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]

[regions.heel]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]

[regions.toe]
sports = ["run", "walk", "ride", "strength"]
exercises = ["jumps", "skipping", "calf raises"]
```
