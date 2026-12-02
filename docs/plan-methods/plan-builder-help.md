# Uitleg bij de keuzes in de planbouwer

Eén zin per keuze, voor onder de keuze in de planbouwer (#252). De planbouwer leest de
regels uit het TOML-blok hieronder, zodat de tekst niet in de code staat. `[modes]` zegt wat
het betekent als een methode een onderdeel erbij heeft, aanraadt, toestaat of uitsluit.

```toml
[options]
rhythm_3_1 = { nl = "3:1: drie weken opbouwen, dan één lichtere herstelweek (ongeveer twee derde van de uren); de standaard voor de meeste duursporters." }
rhythm_2_1 = { nl = "2:1: twee weken opbouwen, dan een herstelweek; vaker herstel, prettig voor masters (40+) of wie trager herstelt." }
rhythm_block = { nl = "Blok: één week met vijf zware sessies, dan drie weken met één zware sessie; alleen bij blokperiodisering." }
rhythm_none = { nl = "Geen vast ritme: de methode zelf bepaalt wanneer het lichter is (zoals Hansons en Lydiard)." }
taper_weeks = { nl = "Taperweken: de laatste weken voor je A-race gaat het volume stap voor stap omlaag (zo'n 40–60 %) terwijl de intensiteit blijft, zodat je fris en fit aan de start staat; meestal 2 weken." }
doubles = { nl = "Dubbele dagen: twee trainingen op één dag (bijvoorbeeld ochtend en avond), met minstens 4 uur ertussen; zo past meer training in de week zonder extra dagen." }
tests = { nl = "Testen: elke paar weken, aan het eind van een herstelweek, een korte test (loop, FTP, CSS) zodat je zones meegroeien met je vorm." }
strength = { nl = "Kracht: twee keer per week in de basis, één keer in opbouw en piek; zware kracht maakt je zuiniger en sterker laat in de race en ligt op een harde dag." }
mobility = { nl = "Mobiliteit: korte sessies (zo'n 15 minuten) voor heupen, enkels, rug en schouders, na een rustige training of op een rustdag; telt niet als training." }
core = { nl = "Core en stabiliteit: romp, heupen en voeten sterk en stabiel voor een betere houding en minder kans op blessures; kort en vaak." }
bricks = { nl = "Bricks: direct na de fietsrit gaan lopen, zodat je went aan lopen op vermoeide benen; vanaf de opbouw één keer per week." }
strides = { nl = "Versnellingen: aan het eind van een rustige loop een paar keer 20 seconden soepel snel; houdt je snel en telt niet als harde dag." }
hills = { nl = "Heuvels: korte krachtige stukken bergop voor kracht in de afzet en een zuiniger pas." }
lactate_testing = { nl = "Lactaat meten: met een druppel bloed controleren of een drempeltraining in het goede bereik blijft; vraagt een lactaatmeter." }
low_hr_cap = { nl = "Hartslagplafond: elke training blijft onder één vaste hartslag (MAF: 180 min je leeftijd, aangepast); zo bouw je je basis zonder overbelasting." }
race_pace_blocks = { nl = "Racetempo-blokken: in de laatste weken stukken op je geplande racetempo in de lange training, inclusief voeding." }
open_water = { nl = "Open water: oriënteren, kijken, starten en zwemmen in een groep, voor triatlon; altijd met begeleiding of een zwemboei." }

[modes]
includes = { nl = "Hoort bij de methode." }
recommends = { nl = "Aanbevolen bij deze methode; je kunt het uitzetten." }
allows = { nl = "Kan, maar hoort niet bij de methode." }
excludes = { nl = "Past niet bij deze methode." }
```

Bronnen: `evidence-tapering` (Bosquet 2007: 2 weken, volume −41–60 %, intensiteit
behouden), `evidence-concurrent-strength` (STR-1, STR-2), `evidence-brick-training`,
`evidence-masters-athletes` (2:1), `season-method`, `workout-method` (`[mobility]`),
8020endurance.com (dubbele dagen ≥ 4 u), philmaffetone.com (180-formule), Casado et al. 2023
(lactaat), Rønnestad et al. 2014 (blok).
