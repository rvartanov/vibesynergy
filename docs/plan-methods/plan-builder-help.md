# Uitleg bij de keuzes in de planbouwer

Eén zin per keuze, voor onder de keuze in de planbouwer (#252). De planbouwer leest de
regels uit het TOML-blok hieronder, zodat de tekst niet in de code staat. `[modes]` zegt wat
het betekent als een methode een onderdeel erbij heeft, aanraadt, toestaat of uitsluit.

```toml
[options]
rhythm_3_1 = { nl = "3:1: drie weken opbouwen, dan één lichtere herstelweek (ongeveer twee derde van de uren); de standaard voor de meeste duursporters.", en = "3:1: build for three weeks, then one lighter recovery week (about two thirds of the hours); the default for most endurance athletes." }
rhythm_2_1 = { nl = "2:1: twee weken opbouwen, dan een herstelweek; vaker herstel, prettig voor masters (40+) of wie trager herstelt.", en = "2:1: build for two weeks, then a recovery week; more frequent recovery, pleasant for masters (40+) or anyone who recovers more slowly." }
rhythm_block = { nl = "Blok: één week met vijf zware sessies, dan drie weken met één zware sessie; alleen bij blokperiodisering.", en = "Block: one week with five hard sessions, then three weeks with one hard session; only for block periodisation." }
rhythm_none = { nl = "Geen vast ritme: de methode zelf bepaalt wanneer het lichter is (zoals Hansons en Lydiard).", en = "No fixed rhythm: the method itself decides when it gets lighter (as with Hansons and Lydiard)." }
taper_weeks = { nl = "Taperweken: de laatste weken voor je A-race gaat het volume stap voor stap omlaag (zo'n 40–60 %) terwijl de intensiteit blijft, zodat je fris en fit aan de start staat; meestal 2 weken.", en = "Taper weeks: in the last weeks before your A race the volume comes down step by step (roughly 40–60%) while the intensity stays, so that you start fresh and fit; usually 2 weeks." }
doubles = { nl = "Dubbele dagen: twee trainingen op één dag (bijvoorbeeld ochtend en avond), met minstens 4 uur ertussen; zo past meer training in de week zonder extra dagen.", en = "Double days: two sessions on one day (for example morning and evening), at least 4 hours apart; this fits more training into the week without extra days." }
tests = { nl = "Testen: elke paar weken, aan het eind van een herstelweek, een korte test (loop, FTP, CSS) zodat je zones meegroeien met je vorm.", en = "Tests: every few weeks, at the end of a recovery week, a short test (run, FTP, CSS) so that your zones grow with your form." }
strength = { nl = "Kracht: twee keer per week in de basis, één keer in opbouw en piek; zware kracht maakt je zuiniger en sterker laat in de race en ligt op een harde dag.", en = "Strength: twice a week in the base, once in build and peak; heavy strength makes you more economical and stronger late in the race, and goes on a hard day." }
mobility = { nl = "Mobiliteit: korte sessies (zo'n 15 minuten) voor heupen, enkels, rug en schouders, na een rustige training of op een rustdag; telt niet als training.", en = "Mobility: short sessions (about 15 minutes) for hips, ankles, back and shoulders, after an easy session or on a rest day; does not count as training." }
core = { nl = "Core en stabiliteit: romp, heupen en voeten sterk en stabiel voor een betere houding en minder kans op blessures; kort en vaak.", en = "Core and stability: trunk, hips and feet strong and stable for better posture and less chance of injury; short and often." }
bricks = { nl = "Bricks: direct na de fietsrit gaan lopen, zodat je went aan lopen op vermoeide benen; vanaf de opbouw één keer per week.", en = "Bricks: running straight after the bike ride, so that you get used to running on tired legs; once a week from the build." }
strides = { nl = "Versnellingen: aan het eind van een rustige loop een paar keer 20 seconden soepel snel; houdt je snel en telt niet als harde dag.", en = "Strides: at the end of an easy run a few times 20 seconds smoothly fast; keeps you quick and does not count as a hard day." }
hills = { nl = "Heuvels: korte krachtige stukken bergop voor kracht in de afzet en een zuiniger pas.", en = "Hills: short powerful stretches uphill for strength in the push-off and a more economical stride." }
lactate_testing = { nl = "Lactaat meten: met een druppel bloed controleren of een drempeltraining in het goede bereik blijft; vraagt een lactaatmeter.", en = "Measuring lactate: use a drop of blood to check that a threshold session stays in the right range; needs a lactate meter." }
low_hr_cap = { nl = "Hartslagplafond: elke training blijft onder één vaste hartslag (MAF: 180 min je leeftijd, aangepast); zo bouw je je basis zonder overbelasting.", en = "Heart rate ceiling: every session stays below one fixed heart rate (MAF: 180 minus your age, adjusted); this builds your base without overloading." }
race_pace_blocks = { nl = "Racetempo-blokken: in de laatste weken stukken op je geplande racetempo in de lange training, inclusief voeding.", en = "Race-pace blocks: in the last weeks, stretches at your planned race pace in the long session, including fuelling." }
open_water = { nl = "Open water: oriënteren, kijken, starten en zwemmen in een groep, voor triatlon; altijd met begeleiding of een zwemboei.", en = "Open water: sighting, starting and swimming in a group, for triathlon; always with supervision or a swim buoy." }

[modes]
includes = { nl = "Hoort bij de methode.", en = "Part of the method." }
recommends = { nl = "Aanbevolen bij deze methode; je kunt het uitzetten.", en = "Recommended with this method; you can turn it off." }
allows = { nl = "Kan, maar hoort niet bij de methode.", en = "Possible, but not part of the method." }
excludes = { nl = "Past niet bij deze methode.", en = "Does not fit this method." }
```

Bronnen: `evidence-tapering` (Bosquet 2007: 2 weken, volume −41–60 %, intensiteit
behouden), `evidence-concurrent-strength` (STR-1, STR-2), `evidence-brick-training`,
`evidence-masters-athletes` (2:1), `season-method`, `workout-method` (`[mobility]`),
8020endurance.com (dubbele dagen ≥ 4 u), philmaffetone.com (180-formule), Casado et al. 2023
(lactaat), Rønnestad et al. 2014 (blok).
