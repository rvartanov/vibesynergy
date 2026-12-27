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

De code geeft de uitkomst door als signaal (``pain_7``, ``pain_scoped``) met de reden; de
AI-coach mag er met een uitgeschreven afweging van afwijken. Dit artikel geeft de waarden die
de code daarvoor leest. Zonder dit artikel, zonder
`[scoped] max_pain` of zonder een tabel voor het lichaamsdeel blijft het rust voor de hele
dag, en het advies noemt de ontbrekende regel. Dit is geen diagnose.

## Wat een pijnscore betekent: 3 en 4 zijn twee grenzen
Dezelfde laatste pijnscore heeft op twee plekken een andere, bedoelde drempel. De waarden
staan op één plek in de code (`injury_assessment`) en deze tekst, de hulpteksten en de tests
lezen ze daar.

| Pijn | Waarschuwing bij de klacht (dagboek) | Advies van de dag |
|---|---|---|
| onbekend | geen (onbekend is nooit "geen pijn") | niets uit de score |
| 0–2 | geen | geen beperking uit de score |
| 3 | geen | een overweging voor zwaar werk; de atleet beslist |
| 4–6 | ja, "boven 3" | een overweging voor zwaar werk; de atleet beslist |
| 7–10 | ja | rust, of alleen de belaste sporten rusten bij een kort, wisselend, bewegingsgebonden patroon |

De waarschuwing in het dagboek meldt een klacht die opvalt (boven 3, drie dagen erger, geen
score meer). De dagbeoordeling is bewust gevoeliger, omdat zij bepaalt wat vandaag verstandig
is. Het advies legt dit uit: bij 3/10 staat er dat de pijn al meetelt voor vandaag, een stap
eerder dan de waarschuwing. De dagmaximumscore en het bewegingspatroon blijven gelden zoals
hierboven. Elke wijziging van deze grenzen is een bewuste keuze van de maintainer.

## Hoe de AI-coach dit weegt
Alles hieronder is kennis die de AI-coach samen met de atleet en de context weegt. Het zijn
geen regels die blokkeren: de code geeft signalen (het pijnpatroon, de soort nachtpijn, een
beoordeling door een professional, hoe de klacht na belasting reageert) en de coach weegt ze, legt
uit waarom, en stelt voor wat kan: eromheen trainen, het gebied ontzien, een sessie
aanpassen. Een klacht is een dagboekregel: het plan verandert pas als de atleet ja zegt. Een
beperking die hij zelf instelt, volgen de trainingen wel meteen. Alleen gevaar blijft hard en krijgt altijd zijn reden: ziekte, een rode-vlag-notitie,
een klacht die het bewegen verandert en een klacht die erger wordt. Wat niet is ingevuld, is
onbekend en nooit "geen klachten".

### Nachtpijn: houdingsafhankelijk of niet
- Pijn 's nachts die alleen optreedt als je op het gebied ligt en die afneemt als je van
  houding wisselt, is meestal mechanisch (bijvoorbeeld bij een schouder). Dat is een
  aanwijzing om de belasting van dat gebied te beperken, geen reden voor rust van de hele
  dag.
- Pijn die je 's nachts wakker maakt ongeacht de houding, of die constant is, is een
  waarschuwingssignaal. Reden om de klacht snel te laten beoordelen, en tot die tijd
  voorzichtig: geen harde training, en de coach vraagt door (koorts, onverklaard gewichtsverlies,
  gevoelsverlies of krachtverlies maken het een rode vlag).
- Weet je niet welke van de twee het is, vraag het dan positief na ("wordt het beter als je
  van kant draait?") en behandel het tot het antwoord er is als de tweede.

### Wanneer laten beoordelen door een professional
Raad een fysiotherapeut of arts aan bij: pijn van 7/10 of hoger die terugkomt, nachtpijn die
niet van de houding afhangt, uitstraling, tintelingen of krachtverlies, een klacht die na twee
weken niet beter is of eerder erger wordt, en een klacht na een val of klap. Dat is zorgadvies
en staat los van de trainingsbeperking: ook zonder beperking kan de coach een beoordeling
aanraden. De coach stelt nooit een diagnose.

Heeft een professional de klacht beoordeeld, dan weegt het advies van die professional
zwaar: "blijf trainen, vermijd deze bewegingen" maakt een beperking per beweging of sport
mogelijk, ook bij uitstraling of nachtpijn die de professional heeft beoordeeld. Een rode vlag
weegt altijd zwaarder dan dat advies.

### Sessies die het gebied ontzien
Een sessie die het gebied aantoonbaar ontziet, mag blijven terwijl de sport zelf beperkt is:
zwemmen met alleen beenslag bij een bovenlichaamsklacht, fietsen of lopen bij een
armklacht, rompstabiliteit zonder steun op de handen, mobiliteit van het andere lichaamsdeel.
De coach noemt in de notitie bij de sessie waarom ze het gebied ontziet. Bij twijfel kiest
ze de zachtere variant en vraagt ze na hoe de klacht tijdens en de dag na de sessie was.

### Terugblik: een periode zonder exacte dagen
Vertelt de atleet over een klacht van vorige weken, leg dan een reeks scores over een periode
en een ongeveer-begin vast ("sinds ongeveer drie weken, meestal 3 tot 5, soms 7") en
verzin geen exacte data of dagscores. Een bereik is onzekerder dan een meting en weegt ook
zo: het geeft het verloop (beter, stabiel, erger) en de duur, maar bewijst geen dagelijkse
pijn. Zachtere sessies die de coach om een oude klacht heeft overgeslagen, bekijkt ze opnieuw
zodra de klacht afneemt.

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
