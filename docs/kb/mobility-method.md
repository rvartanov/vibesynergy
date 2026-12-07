# Mobiliteitsmethode: wat, hoeveel, wanneer en hoe verder

## Wat dit is
De werkwijze voor mobiliteit bij duursport. De AI-coach weegt deze kennis bij het plannen:
het zijn richtlijnen met hun reden, geen vaste regels, en de code dwingt er niets van af. De
onderbouwing per bewering, met graad en bron, staat in `evidence-mobility`. De sessies zelf
(oefeningen, tijden, herhalingen, aanwijzingen, lichtere en zwaardere varianten) staan als
`mobility_*`-sjablonen in `workout-method`.

De atleet mag afwijken als hij daar een redelijke reden voor heeft (hij voelt zich beter met
een langere sessie, hij doet al yoga, hij wil een gebied extra aandacht geven). De AI-coach
zegt alleen waarom als een keuze gevaarlijk of extreem is: lange houdingen vlak voor een
wedstrijd, doorgaan op pijn, of mobiliteit in plaats van krachttraining als
blessurepreventie.

## Wat mobiliteit doet, en wat niet
- Het geeft bewegingsruimte en een los gevoel, met weinig tijd (MOB-1).
- Het voorkomt geen blessures, versnelt het herstel niet en maakt het lopen niet zuiniger
  (MOB-3). Wie blessures wil voorkomen, doet krachttraining (STR-1, STR-3).
- Een duursporter heeft de ruimte nodig die zijn techniek vraagt (enkel en heupstrekking voor
  de pas, heup en bovenrug voor de houding op de fiets, bovenrug en schouders voor de
  zwemslag), niet zoveel mogelijk lenigheid.

## Principes
1. **Zoek de beperking.** Kies het gebied dat de techniek beperkt of dat de atleet als stijf
   noemt, niet alles tegelijk. Zonder duidelijke beperking volgt de keuze de sport (tabel
   *Per sport*).
2. **Eerst ruimte, dan kracht in die ruimte.** Begin met rustige houdingen (ruimte winnen),
   ga dan naar PNF (ruimte vasthouden) en eindig met actief en belast werk aan het eind van de
   range (kracht in de nieuwe ruimte). Dat is ook de volgorde van de focussessies en de
   opbouw over het seizoen.
3. **Weinig oefeningen.** Drie tot vijf oefeningen per sessie, gericht op één tot drie
   gebieden; een gemengde sessie voor het hele lichaam heeft er zes.
4. **Lichte spanning, nooit pijn** (MOB-5). Rustig ademen; uitademen bij het dieper gaan.
5. **Kracht telt mee** (MOB-4). Squat, Roemeense deadlift, uitvalspas en kuitheffen over de
   volle range bouwen ook ruimte. Staat kracht in het schema, dan volstaat vaak een kort blok
   erachter.

## Dosis
- Ongeveer 10 minuten per week per gebied dat ertoe doet is genoeg; ongeveer 4 minuten per
  gebied per sessie (MOB-1). Meer mag, maar levert weinig extra op.
- Verdeel over minstens twee dagen per week; vaker helpt de winst vast te houden (MOB-6).
- Houdingen: 2–3 × 30 s per kant is de standaard. Tot 60 s per keer mag na of los van harde
  training.
- PNF: 5 s licht aanspannen tegen de rek in (ongeveer een vijfde van de kracht), ontspannen,
  uitademen en iets dieper; 2–3 keer. Eén tot twee keer per week per gebied is genoeg.
- Foamrollen is optioneel: 30–60 s per spiergroep, als warming-up of voor het gevoel. Voor
  meer enkelruimte helpt de kuit rollen niet.

## Vier soorten sessies
| Soort | Sjablonen | Lengte | Wanneer |
|---|---|---|---|
| A. Blok in of na kracht | `mobility_block_lower`, `mobility_block_upper` | 8–10' | na de laatste krachtoefening, de gebieden die de oefeningen niet raken |
| B. Korte losse sessie | `mobility_hips`, `_ankle`, `_thoracic`, `_general`, `_run`, `_ride`, `_swim`, `_after_hard`, `_rest_day` | 6–20' | na een rustige training, na een zware dag (`_after_hard`) of op een rustdag (`_rest_day`) |
| C. Activatie | `mobility_activate_run`, `_ride`, `_swim` | 5' | vlak voor een training, vooral een harde |
| D. Focussessie | `mobility_focus_hips`, `_ankle`, `_thoracic`, `_shoulders` | 15' | op een rustige dag, in de opbouw van het seizoen, voor één beperking |

Per doel:
- **Na een rustige training:** een B-sessie voor de sport of het gebied dat de week nodig
  heeft (`mobility_run`, `_ride`, `_swim` of een gebied).
- **Na een zware training:** `mobility_after_hard`: kort, lichte houdingen, geen PNF. Het is
  voor het gevoel; het versnelt het herstel niet.
- **Op een rustdag:** `mobility_rest_day`, een gemengde sessie voor het hele lichaam. Zelfde
  eerlijkheid: ruimte en een los gevoel, geen sneller herstel en geen blessurepreventie.
- **Vóór een training:** een C-activatie voor die sport.
- **Probleemgebied:** een D-focussessie (heupen, enkels, bovenrug, schouders), één à twee keer
  per week zolang het gebied de beperking is.

## Per sport
| Sport | Gebieden | Sessies |
|---|---|---|
| Lopen | enkel en kuit, heupbuiger en heupstrekking, hamstring, heuprotatie | `mobility_run`, `_hips`, `_ankle`, `mobility_block_lower` |
| Fietsen | heupbuiger, hamstring, bilspieren, bovenrug in strekking, nek | `mobility_ride`, `_hips`, `_thoracic` |
| Zwemmen | bovenrug draaien, schouder reiken boven het hoofd, lat, borst | `mobility_swim`, `_thoracic`, `mobility_block_upper` |
| Triatlon | alle drie; per week afwisselen | de sessies van de drie sporten om de beurt |

## Plaatsing: soort mobiliteit bij soort training
Een richtlijn met haar reden en de graad van het bewijs (zie `evidence-mobility`). De AI-coach
past haar toe en mag afwijken als de week daar reden voor geeft.

| Moment | Dynamisch (zwaaien, activatie) | Korte houding (≤ 45 s) | Lange houding (≥ 60 s) of PNF | Actief of belast eindbereik | Foamrollen |
|---|---|---|---|---|---|
| Vlak vóór rustige duurtraining | goed: warmt op (A) | kan: kost geen prestatie (A) | liever niet: geen winst vooraf, beter erna (C) | kan, licht (C) | kan: kleine winst in ruimte (A) |
| Vlak vóór harde of explosieve training (intervallen, sprint, zware kracht, wedstrijd) | beste keuze: kan kracht en sprint helpen (A) | kan, met daarna dynamisch werk (A) | niet in de uren ervoor: een paar procent minder kracht en snelheid (A) | niet: vermoeit wat je straks nodig hebt (C) | kan, kort (A) |
| Na rustige duurtraining | kan (C) | goed: warm weefsel, geen prestatie meer nodig (C) | goed: het beste moment voor ruimte winnen (C) | goed (C) | kan (A) |
| Na harde training | kan, rustig (C) | goed, licht, voor het gevoel; geen sneller herstel (A) | liever niet: geen herstelwinst, extra prikkel op vermoeide spieren (C) | niet: de spieren zijn al moe (C) | kan: iets minder spierpijn (A) |
| Na kracht (blok A) | kan (C) | goed: de standaard van het blok (A) | kan (C) | niet nodig: de krachtoefeningen deden dat al (A) | kan (C) |
| Rustdag (los) | goed (C) | goed (A) | goed, ook PNF (A) | goed: de focussessies (C) | kan (A) |
| Dag vóór een sleutelsessie of wedstrijd | goed (C) | goed, kort (A) | liever niet: geen nieuwe diepte, mogelijk stijf of moe gevoel (C) | niet: geen nieuwe prikkel (C) | kan (A) |
| Wedstrijddag | alleen activatie (A) | kort, met dynamisch werk erna (A) | niet (A) | niet (C) | kan, kort (A) |

## Opbouw over het seizoen
Niet elke week dezelfde sessie: de sessies wisselen per week en elke oefening kan een stap
lichter of zwaarder (het label noemt beide).

| Fase | Doel | Hoe |
|---|---|---|
| Base | ruimte winnen | B- en D-sessies, rustige houdingen en PNF; na ongeveer 4 weken de zwaardere varianten en actief eindbereik |
| Build | ruimte houden | blok A en B-sessies; meer actief en dynamisch werk, minder lange houdingen; D alleen voor een beperking |
| Peak | houden | kort: blok A of B, dynamisch vooraf; geen lange houdingen vóór sleutelsessies |
| Taper en wedstrijdweek | fris blijven | kort, dynamisch, lichte houdingen; niets nieuws |
| Herstelweek | het aantal houden | zelfde aantal sessies, korter en lichter (MOB-6) |

Een oefening gaat een stap zwaarder als de standaardvariant twee weken makkelijk voelt (de
atleet haalt de diepte zonder moeite en zonder napijn), en een stap lichter bij pijn of als
de houding niet lukt. Dit is een coachingkeuze, geen test.

## Wanneer niet, en wanneer naar een professional
- **Acute pijn of blessure in het gebied:** laat dat gebied rusten en volg `injury-method`;
  rek een acuut verrekte spier niet.
- **Scherpe, tintelende of uitstralende pijn, of gevoelloosheid:** stoppen (MOB-5). Komt het
  terug: laten beoordelen door een fysiotherapeut of arts.
- **Hypermobiliteit (zeer los in de gewrichten):** geen passieve eindhoudingen; kies de
  actieve en belaste varianten (kracht en controle).
- **Zwangerschap, na een operatie of bij een gewrichtsprothese:** niet naar het eind van de
  range duwen; volg het advies van de behandelaar.
- **Een beperking die na 6–8 weken gericht werk niet verandert, of pijn bij een gewone
  beweging:** laten beoordelen; dan is het misschien geen kwestie van mobiliteit.

## Hoe de AI-coach dit gebruikt
- Kies per week de soort sessie bij de training ernaast (tabel *Plaatsing*) en het gebied bij
  de sport en de beperking (tabel *Per sport*). Staat kracht in het schema, dan ligt een blok
  A het meest voor de hand (MOB-4).
- Bouw sessies uit de `mobility_*`-sjablonen met `vibesynergy_workout_library`; elke sessie is
  volledig op zichzelf (oefeningen, tijden of herhalingen, aanwijzingen, lichter en zwaarder),
  nooit "zelfde als vorige week".
- Noem mobiliteit nooit herstel of blessurepreventie. Zeg wat het doet: ruimte en een los
  gevoel.
- Wijkt de atleet af, accepteer het als het redelijk is; noem alleen een risico als de keuze
  gevaarlijk of extreem is, in één zin met de reden.
- Een wijziging in deze tekst stel je voor met `vibesynergy_kb_propose_change`.
