# Methode: Fit blijven (zonder doelwedstrijd)

**Kernprincipes, zoals VS ze toepast**
- **Geen wedstrijd als ijkpunt**: het plan loopt door in blokken van drie of vier weken,
  zonder piek en zonder taper. Doel is fit, gezond en met plezier blijven trainen, niet op
  één dag zo snel mogelijk zijn.
- **Minstens de gezondheidsdosis**: per week 150–300 minuten rustig tot stevig bewegen of
  75–150 minuten zwaar, of een mix, plus twee keer kracht (FIT-1, FIT-2).
- **Vooral rustig, één echte prikkel**: het meeste werk is rustig; één (hooguit twee)
  stevige of harde sessies per week. Welke vorm dat is, wisselt per blok (FIT-3).
- **Afwisseling met een plan**: sporten, sessievormen en routes wisselen, maar elke sessie
  heeft een doel en de week blijft in balans (FIT-4).
- **Kracht en mobiliteit horen erbij**, het hele jaar door (FIT-2, `mobility-method`).
- **Voortgang zonder wedstrijd**: volhouden, rustig tempo of vermogen bij dezelfde hartslag,
  af en toe een eenvoudige test, sterker worden en hoe de atleet zich voelt (FIT-7).
- **Wat de atleet leuk vindt telt mee**: plezier en zelf kiezen houden het vol (FIT-6).

**Doel:** jaren achter elkaar fit, sterk en gezond blijven met training die past in het leven
en leuk blijft, met genoeg basis om later zonder lange aanloop naar een wedstrijd toe te
werken.

**Voordelen**
- De gezondheidswinst van bewegen en kracht is goed onderbouwd (richtlijnen, grote cohorten).
- Weinig druk: een gemiste week is geen ramp, er is geen wedstrijddag die mislukt.
- Afwisseling en eigen keuzes helpen het volhouden; meerdere sporten spreiden de belasting.
- Een goede brug: wie later een doel kiest, begint met een brede basis.

**Nadelen**
- Zonder doel kan de motivatie zakken; het plan heeft daarom kleine doelen per blok.
- Geen maximale prestatie op één afstand: specifiek wedstrijdwerk ontbreekt bewust.
- Het onderzoek naar afwisseling en naar de beste opbouw voor recreanten zonder wedstrijd is
  dun; veel van de weekindeling is interpretatie van VS.

**Voor wie:** iedereen die fit wil blijven zonder doelwedstrijd: na een wedstrijdseizoen, in
een drukke periode, bij een herstart, of omdat wedstrijden niet de reden zijn om te
sporten. Beginner tot ervaren, ongeveer 2–12 uur per week, één sport of meerdere (lopen,
fietsen, zwemmen, en daarnaast wat de atleet graag doet). Een korte wedstrijd voor de lol
past erin; voor een echt doel (halve of hele marathon, middellange of lange triatlon) is
een wedstrijdmethode beter.

**Bronnen:** Bull et al. 2020 (WHO-richtlijnen, Br J Sports Med 54:1451–1462); Piercy et
al. 2018 (JAMA 320:2020–2028); Garber et al. 2011 (ACSM, Med Sci Sports Exerc
43:1334–1359); Momma et al. 2022 (Br J Sports Med 56:755–763); Spiering et al. 2021 (J
Strength Cond Res 35:1449–1458); Muñoz et al. 2014 (IJSPP 9:265–272); Festa et al. 2020
(Front Sports Act Living 1:70); Sylvester et al. 2016 (J Behav Med 39:214–224); KB:
`evidence-stay-fit`, `evidence-intensity-distribution`, `evidence-concurrent-strength`,
`evidence-training-load-injury`.

## Definitie voor de keten

```toml
[method]
id = "stayfit"
name = { nl = "Fit blijven (zonder wedstrijd)", en = "Stay fit (no race)" }
kind = ["season", "sport"]
sports = ["run", "triathlon", "ride", "swim"]
# Geen afstandslijst: zonder wedstrijd doet de afstand er niet toe (#339 kiest de methode op
# sport en afstand). Met een wedstrijd bouwt de keten er een kort aanloopje naartoe.
level = ["beginner", "intermediate", "advanced"]
hours = [2, 12]                          # interpretatie
evidence = "C"                           # de dosis is A, de weekindeling interpretatie
no_race = true                           # werkt zonder hoofdwedstrijd
sport_methods = { run = "self", ride = "self", swim = "css" }
interpretation = ["season", "pattern", "roles", "intensity", "method.hours", "races", "hard_days"]

# Zonder wedstrijd herhaalt de AI-coach de fase "fit" in blokken (ritme hieronder) en wisselt
# het thema per blok (zie "Hoe de weken over het jaar lopen"). "sharpen" is er alleen voor een
# korte wedstrijd of een zelfgekozen uitdaging. Interpretatie van VS.
[season]
phases = [
  { id = "fit",     maps_to = "base",  weeks = [4, 52], share = 0.75 },
  { id = "sharpen", maps_to = "build", weeks = [2, 6],  share = 0.25 },
  { id = "taper",   maps_to = "taper", weeks = [1, 1] },
  { id = "race",    maps_to = "race",  weeks = [1, 1],  fixed = 1 },
]
min_weeks = 4

[season.rhythm]
options = ["3:1", "2:1"]
default = "3:1"
# Recovery week = recovery_share × the planned hours of the load week right before it (base, build or peak).
recovery_share = 0.7                     # een lichtere week, geen rustweek
recovery_in = ["base", "build"]

# Een wedstrijd binnen fit blijven is een korte, leuke wedstrijd: één week iets minder.
# Taper week = taper_shares × the max hours; race week = race_share × the max hours; a B or C race week = week_hours_share × the planned hours of that week. A load week of base or build is at most [recent] max_ramp above the load week before it (the line before a hit week's share); the peak week is peak_share × the max hours.
[races.A]
taper_weeks = { min = 1, max = 1, default = 1 }
taper_shares = [0.7]
race_share = 0.5
recovery_weeks = 1
[races.B]
taper_weeks = 0
week_hours_share = 0.85
easy_days_before = 2
easy_days_after = 1
[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 1

[intensity]
model = "3zone"
count = "time"
# Vooral rustig, wat stevig, een beetje hard (FIT-3). Getallen = interpretatie; TID-1 (≥ 80 %
# rustig) blijft de ondergrens.
base  = { z1 = 0.85, z2 = 0.10, z3 = 0.05 }
build = { z1 = 0.80, z2 = 0.12, z3 = 0.08 }
peak  = { z1 = 0.80, z2 = 0.12, z3 = 0.08 }
tolerance = 0.05
[intensity_check]                          # how the plan audit reads the split above (#811)
top = "z3"                            # the class that is checked: its key in the split tables
unit = "time"                              # time or sessions
denominator = "planned"                      # planned: every step of the planned sessions; work: only work steps; sessions: the planned sessions
from = { hr_zone = 4, pct_lthr = 95, pct_ftp = 91 }   # a work step is top when its target reaches this (swim steps and steps without a target take the session label); fixed moments are shown apart

[hard_days]
per_week = { base = 1, build = 2, peak = 2, recovery = 0, taper = 1, race = 0 }
min_gap_h = 48
across_sports = true
strength_counts = false
race_counts = true
# Een test telt als harde dag; hooguit één test in een lichtere week.
recovery_tests = 1

[zones.run]
basis = ["hr", "pace", "rpe"]
model = "friel_lthr"
threshold = "lthr"
[zones.ride]
basis = ["power", "hr", "rpe"]
model = "coggan_ftp"
threshold = "ftp"
[zones.swim]
basis = ["pace", "rpe"]
model = "css"
threshold = "css"

# Een eenvoudige test als ijkpunt zonder wedstrijd (FIT-7), in een lichtere week.
[tests.run]
day = 1                                  # weekdag (0 = maandag)
template = "run_test"
every_weeks = [6, 12]                    # interpretatie
when = "recovery"
[tests.ride]
day = 5
template = "ride_ftp_test"
every_weeks = [6, 12]
when = "recovery"

# Per blok wisselt de vorm van de prikkel (FIT-4); de AI-coach kiest per blok uit de rij in
# "Afwisseling" hieronder. De rollen hier zijn het vertrekpunt.
[roles.run]
easy = "run_easy"
long = "run_long"
key1 = "run_tempo"
key2 = "run_intervals"
recovery = "run_recovery"
brick = "run_brick"
[roles.run.base]
key1 = "run_hills"
[roles.ride]
easy = "ride_endurance"
long = "ride_endurance"
key1 = "ride_tempo"
key2 = "ride_sweetspot"
[roles.ride.base]
key1 = "ride_force"

[pattern.run]
base = [[1, "key1"], [3, "easy", 0.3], [6, "long", 0.45]]
build = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
peak = [[1, "key1"], [3, "easy", 0.25], [4, "key2"], [6, "long", 0.45]]
recovery = [[2, "easy", 0.5], [6, "easy", 0.5]]
taper = [[1, "key1"], [3, "easy", 0.5], [5, "easy", 0.5]]
race = [[2, "easy"]]
[pattern.ride]
base = [[2, "key1"], [5, "long", 1.0]]
build = [[2, "key1"], [5, "long", 1.0]]
peak = [[2, "key1"], [5, "long", 1.0]]
recovery = [[5, "long", 1.0]]
taper = [[2, "easy", 0.4], [5, "easy", 0.6]]
race = [[1, "easy"]]

[addons.strength]
mode = "includes"                        # FIT-2
phases = { base = ["strength_mt_a", "strength_mt_b"], build = ["strength_ms"], peak = ["strength_ms"] }
per_week = { base = 2, build = 2, peak = 1 }
days = [1, 4]
# Blijft strength_ms in de opbouw en piek, bewust (afwijking van STR-1): FIT-2 vraagt kracht
# 2x per week het hele jaar, en een stay-fit-plan heeft geen A-wedstrijd om naartoe te pieken.
stop_days_before_A = 7
[addons.core]
mode = "recommends"
[addons.mobility]
mode = "recommends"
[addons.tests]
mode = "allows"                          # FIT-7
[addons.doubles]
mode = "allows"
[addons.bricks]
mode = "allows"
applies = ["triathlon"]
day = 5
phases = ["build", "peak"]
[addons.strides]
mode = "recommends"                      # MAST-3
[addons.hills]
mode = "recommends"
[addons.low_hr_cap]
mode = "allows"
[addons.open_water]
mode = "allows"
[addons.race_pace_blocks]
mode = "excludes"
reason = { nl = "Zonder doelwedstrijd is er geen wedstrijdtempo om op te bouwen.", en = "Without a goal race there is no race pace to build towards." }

[needs]
gear = { required = [], optional = ["hr_strap", "power_meter"] }
thresholds = { required = [], optional = ["lthr", "ftp", "css"] }
data = []

[defaults]
rhythm = "3:1"
taper_weeks = 1
doubles = false
strength = true
tests = false
mobility = true
core = true

[adjust]
rules = [
  { when = "readiness_low", hard = "ease", moderate = "ease", easy = "keep", kb = ["TID-4", "HRV-2"] },
  { when = "sleep_short", hard = "ease", moderate = "keep", easy = "keep", kb = ["SLEEP-2"] },
  { when = "illness", hard = "skip", moderate = "skip", easy = "ease", kb = ["HRV-3"] },
  { when = "pain", hard = "skip", moderate = "ease", easy = "ease", kb = [] },
]
missed_key = "drop"                      # fit blijven haalt niets in (FIT-5)
ease_to = "easier"
```

## Hoe de AI-coach deze methode gebruikt

Deze methode is kennis voor de AI-coach, geen vaste regel. De coach maakt het plan in het
gesprek met de atleet: uit zijn verzoek, de paar keuzes in het formulier, zijn
trainingsgeschiedenis en deze tekst. De waarden hieronder zijn een vertrekpunt; de atleet
mag afwijken als hij een redelijke reden heeft. De coach zegt alleen waarom als een keuze
gevaarlijk of extreem is (bijvoorbeeld vier harde dagen per week zonder lichtere weken, of
maanden zonder kracht bij iemand boven de veertig). De onderbouwing per bewering, met graad
en bron, staat in `evidence-stay-fit`.

## Alleen sporten gekozen: zo maakt de coach de week

Bij "geen wedstrijd" kiest de atleet in het formulier alleen welke sporten hij wil doen. Al
het andere zoekt de coach zelf uit in de data en de instellingen van de atleet: de
trainingsdagen en vaste momenten, de uren van de laatste weken (het vertrekpunt voor de
weekomvang), de drempels die er zijn, klachten en grenzen, kracht en mobiliteit uit de
instellingen, leeftijd en wat hij eerder leuk vond. De coach vraagt alleen iets als het echt
ontbreekt en het plan er wezenlijk anders door wordt (bijvoorbeeld: geen trainingsdagen
bekend en geen recente training om ze uit af te leiden); dan één korte vraag, en tot het
antwoord een redelijke aanname die hij noemt.

**Hoe de week ontstaat**
1. **Omvang.** Uren per week ongeveer zoals de laatste vier tot zes weken (zonder recente
   training: de onderkant van wat bij de dagen past), en minstens de gezondheidsdosis (FIT-1).
2. **Dagen.** De trainingsdagen uit de instellingen; anders zoveel als de recente weken
   laten zien. De indeling volgt de tabel *Weekindeling per aantal dagen*.
3. **Verdeling over de sporten** (tabel hieronder): per sport een aandeel van de duurtijd,
   bijgesteld naar wat de atleet de laatste weken deed. Een sport die hij al lang niet deed,
   begint klein en groeit rustig (LOAD-2, LOAD-3).
4. **De prikkel.** Eén per week (FIT-3), in de sport die de atleet het liefst hard doet of
   die het meest gedaan wordt; bij meerdere sporten wisselt de prikkel per blok van sport.
5. **Kracht en mobiliteit** erbij volgens FIT-2 en `mobility-method`, ook als het niet als
   sport gekozen is; alleen niet als de atleet het in de instellingen heeft uitgezet.
6. **Thema per blok** (tabel *Afwisseling*), en het ritme 3:1, of 2:1 bij veertig plus of
   weinig herstel.

**Verdeling per aantal sporten** (aandeel van de duurtijd, kracht en mobiliteit komen erbij;
interpretatie van VS, bijgesteld naar de recente training en voorkeur van de atleet)

| Gekozen | Verdeling | Sessies per week (bij 4–6 dagen) | Let op |
|---|---|---|---|
| Eén sport | 100 % die sport | 3–5 in die sport, één lang, één prikkel | variatie binnen de sport: routes, ondergrond, vorm van de prikkel; een rustige sessie in een andere sport mag als de atleet dat wil |
| Lopen + fietsen | ongeveer half om half; minder lopen (zo'n 40 %) als lopen nieuw is of klachten geeft | 2–3 lopen, 2 fietsen | lang op de fiets ontlast; loopminuten groeien rustiger dan fietsminuten |
| Lopen + zwemmen | ongeveer 60 % lopen, 40 % zwemmen | 2–3 lopen, 2 zwemmen | zwemmen op de dag na de prikkel; één zwemsessie is techniek |
| Fietsen + zwemmen | ongeveer 60 % fietsen, 40 % zwemmen | 2–3 fietsen, 2 zwemmen | de prikkel op de fiets; zwemmen techniek en rustige duur |
| Lopen + fietsen + zwemmen | ongeveer 35 % lopen, 40 % fietsen, 25 % zwemmen | 2 van elk, verspreid over 5–6 dagen; bij 4 dagen één sport per blok minder | één prikkel per week, niet per sport; een brick alleen als de atleet het leuk vindt |
| Vier of meer sporten | de hoofdsport (meest gedaan of meest gewild) ongeveer 40 %, de rest verdeeld | per sport minstens één sessie per twee weken; per blok twee of drie sporten centraal | een balsport, les of tocht telt als sessie met de belasting die hij heeft, een stevige als prikkel |

Een sport waarvoor geen sjabloon bestaat (bijvoorbeeld roeien, langlaufen, een balsport,
wandelen) plant de coach als een eigen sessie met duur, intensiteit en een korte
beschrijving, en telt hem mee in de belasting.

## Waar het om gaat

| Doel | Wat het plan daarvoor doet | Hoe je het ziet |
|---|---|---|
| Algemene fitheid (uithouding) | vooral rustige duur, één prikkel per week | rustig tempo of vermogen bij dezelfde hartslag; testje om de 6–12 weken |
| Gezondheid | minstens de richtlijndosis, kracht twee keer per week | aantal minuten per week, aantal krachtsessies |
| Sterk blijven | kracht het hele jaar, opbouwend | gewicht of herhalingen per oefening |
| Plezier | eigen sporten en routes, afwisseling, soms samen | of de atleet zin houdt; wat hij zelf zegt |
| Afwisseling | per blok een ander thema en andere sessievormen | geen blok gelijk aan het vorige |

## Weekindeling per aantal dagen

Uitgangspunt: één tot twee rustdagen, de harde dagen minstens twee dagen uit elkaar, kracht
op een harde dag of los van de belangrijkste duursessie (STR-2). "Prikkel" is de stevige of
harde sessie van de week; "lang" is de langste rustige sessie. Bij meerdere sporten mag elke
dag een andere sport zijn; de prikkel staat dan in de sport die de atleet het liefst hard
doet.

| Dagen | Duur | Kracht | Opbouw van de week (voorbeeld) |
|---|---|---|---|
| 3 | 2 duur + 1 combinatie | 2 | ma prikkel + kracht kort; wo rustig; za lang + kracht |
| 4 | 3 duur | 2 | di prikkel + kracht; do rustig; za lang; zo kracht + mobiliteit |
| 5 | 3–4 duur | 2 | ma kracht; di prikkel; do rustig; za lang; zo rustig andere sport of kracht |
| 6 | 4–5 duur | 2 | di prikkel + kracht; wo rustig; do rustig met versnellingen; vr kracht; za lang; zo rustig andere sport |
| 7 | 5–6 duur, één heel korte dag | 2 | als 6 dagen, plus één korte herstelsessie of wandeling; doubles alleen als de atleet dat wil |

Bij 3 dagen is er weinig ruimte: dan is de prikkel kort (20–30 minuten werk) en zit kracht in
dezelfde sessie als de duurtraining (eerst duur, dan kracht, of een kort circuit). Bij 2 dagen
of minder per week gaat het om vasthouden: zie "Weinig tijd".

## Meerdere sporten

| Mix | Voorbeeld van een week met 5 dagen | Waar je op let |
|---|---|---|
| Lopen + fietsen | 2× lopen (één prikkel), 2× fietsen (één lang), 1× kracht | lopen is de zwaarste belasting voor pezen en botten; bouw loopminuten rustiger op dan fietsminuten (LOAD-2) |
| Lopen + zwemmen | 2–3× lopen, 2× zwemmen (techniek, rustige duur) | zwemmen is goed op de dag na een harde loop; de techniekzwemsessie volgt SWIMTECH-1 |
| Triatlon zonder wedstrijd | 2× zwemmen, 2× fietsen, 2× lopen, 2× kracht, verdeeld over 5–6 dagen | één prikkel per week, niet per sport; brick alleen als de atleet het leuk vindt |
| Duursport + andere sport | 3× duur, 1× de andere sport (bijv. tennis, roeien, een balsport, langlaufen), 2× kracht | een balsport of een stevige les telt als prikkel; plan dan geen tweede harde dag |
| Wandelen en fietsen voor wie herstart | 3–5× rustig, 2× kracht (licht, technisch) | eerst gewoonte, dan pas intensiteit |

De uithouding van de ene sport helpt de andere maar deels: hoe meer de sporten op elkaar
lijken, hoe meer het overdraagt (Tanaka 1994, graad C). Wie vooral fit wil blijven, heeft
daar geen last van; wie later een loopwedstrijd wil, houdt minstens twee keer per week
lopen in het plan.

## Intensiteit: hoeveel hard werk

- **Meestal rustig**: praattempo, hartslag Z1–Z2. Ongeveer 80–90 % van de tijd (TID-1,
  FIT-3).
- **Eén prikkel per week**, in blokken met meer energie twee, met minstens 48 uur ertussen
  (TID-3). Een wedstrijd, test of stevige balsport telt als prikkel.
- **Piramidaal of gepolariseerd maakt voor recreanten weinig uit**; kies wat de atleet leuk
  vindt en wat bij zijn week past (FIT-3). Iemand die zware intervallen vervelend vindt,
  krijgt tempo en heuvels; iemand die ze leuk vindt, krijgt ze.
- **Korte snelheid het hele jaar**: versnellingen of korte heuvelsprints in een rustige
  sessie; dat telt niet als harde dag (MAST-3).
- Voor wie net (weer) begint: de eerste vier tot zes weken geen harde prikkel, alleen rustig
  en kracht; daarna eerst tempo, later pas intervallen.

## Afwisseling: blokken met een thema

Elk blok van drie of vier weken (twee of drie zwaardere weken en een lichtere) krijgt een
thema. De prikkel en een deel van de rustige sessies volgen dat thema; de rest blijft
gelijk, zodat de atleet het ritme herkent. Na vier tot zes blokken begint de rij opnieuw, in
de volgorde die bij het seizoen past.

| Thema | Prikkel (lopen) | Prikkel (fietsen) | Rustige variatie | Kracht |
|---|---|---|---|---|
| Heuvels en kracht | heuvelherhalingen (`run_hills`) | lage cadans, zware versnelling (`ride_force`) | heuvelachtige routes, trail | zwaarder, minder herhalingen |
| Tempo | tempoloop (`run_tempo`) | tempo of sweetspot (`ride_tempo`, `ride_sweetspot`) | lange rustige duur | gemengd |
| Snelheid | korte intervallen (`run_intervals`) | korte VO2-blokken (`ride_vo2`) | versnellingen in rustige sessies | sneller bewegen, sprongen licht |
| Duur en avontuur | geen harde prikkel, één langere tocht | lange rit met een doel (een route, een col) | nieuwe routes, andere ondergrond, samen | onderhoud (1–2×) |
| Techniek | korte versnellingen met aandacht voor de pas | cadansoefeningen, één-been | zwemtechniek (`swim_technique`), loopscholing | mobiliteit en balans meer |

De AI-coach kiest het volgende thema op wat de atleet leuk vond, wat het seizoen toelaat en
wat er lang niet was. Hij herhaalt een sessie niet letterlijk van vorige week; elke sessie
staat volledig beschreven, met warming-up en cooling-down (`workout-method`).

## Kracht en mobiliteit

- **Kracht twee keer per week**, het hele jaar (FIT-2, STR-1). De inhoud volgt
  `evidence-concurrent-strength`: grote oefeningen voor benen, heup en romp, kuit en voet
  (STR-3), met een goede warming-up (STR-4). Ongeveer 30–60 minuten per week geeft de meeste
  gezondheidswinst.
- Kracht en duur gaan goed samen; zet zware beenkracht niet vlak voor de prikkel en liefst
  een paar uur na een duursessie (STR-2).
- In een druk blok: één krachtsessie met één tot twee sets per oefening houdt de kracht vast,
  mits het gewicht zwaar blijft (FIT-5). Boven de zestig liever twee sessies.
- **Mobiliteit** volgens `mobility-method`: kort, twee tot drie keer per week, vaak direct na
  kracht of een rustige sessie.

## Hoe de belasting over weken loopt

- **Ritme 3:1** (standaard) of **2:1** (veertig plus, druk leven of weinig herstel, MAST-2):
  twee of drie gewone weken, dan een lichtere week met ongeveer 70 % van de tijd, dezelfde
  sessies korter, geen of één prikkel (of een test).
- **Geen piek en geen taper**. Over een jaar mag het volume langzaam groeien als de atleet
  dat wil; anders blijft het gelijk en wisselt alleen het thema.
- **Groei rustig**: een loop is hooguit ongeveer 10 % langer dan de langste van de laatste
  maand (LOAD-2); de weekbelasting stijgt geleidelijk (LOAD-3). Na ziekte of een pauze van
  meer dan twee weken eerst een week terug op een lager niveau.
- **Gemiste sessies worden niet ingehaald** (FIT-5): de week gaat door zoals gepland, een
  gemiste prikkel vervalt.
- Een drukke week, slecht slapen of veel stress telt als belasting (LOAD-4): dan de prikkel
  eerst lichter of weg (TID-4).

## Aanpassen aan tijd, seizoen en voorkeur

**Weinig tijd.** Minimaal twee duursessies per week waarvan één met wat intensiteit, en één
krachtsessie met zwaar gewicht: zo blijft de fitheid maanden op peil (FIT-5). De atleet
hoort dat dit vasthouden is, geen achteruitgang.

**Meer tijd.** Eerst een rustige sessie of een langere lange sessie erbij, niet meer harde
dagen. Boven ongeveer 8 uur per week is een tweede prikkel in sommige blokken prima.

**Seizoen.** De AI-coach kiest de thema's bij het seizoen en het weer: in de winter meer
kracht, techniek en binnen fietsen, in de zomer langere tochten en buiten zwemmen. Bij hitte
geldt `evidence-heat`; bij kou en gladheid gaat een harde loop naar binnen of naar de fiets.

**Voorkeur.** De atleet zegt welke sporten en sessies hij leuk vindt en welke niet; dat
weegt zwaar. Een sessie die hij niet leuk vindt, komt alleen terug als ze echt iets toevoegt
en dan in een andere vorm. Samen trainen, een vaste loopgroep of een les telt mee als sessie,
met de belasting die het werkelijk is.

**Leeftijd.** Veertig plus: kracht het hele jaar, korte snelheid houden, harde dagen liefst
72 uur uit elkaar (`evidence-masters-athletes`).

## Voortgang zonder wedstrijd

Zonder wedstrijdtijd kijkt de coach naar wat wel te zien is, en zegt het in gewone woorden:

- **Volhouden**: hoeveel weken het plan grotendeels gelukt is; dat is het belangrijkste.
- **Uithouding**: tempo of vermogen bij dezelfde rustige hartslag, op een vergelijkbare
  route en bij vergelijkbaar weer; een stijgende fitheid in de data.
- **Een testje** om de zes tot twaalf weken in een lichtere week, als de atleet dat wil: een
  vaste ronde op gevoel, een korte tijdrit, een drempeltest. Steeds dezelfde test.
- **Kracht**: meer gewicht of herhalingen bij dezelfde oefening.
- **Gevoel**: energie, slaap, zin, hoe makkelijk de rustige sessies voelen.

Elk blok kan een klein doel hebben dat de atleet zelf kiest (een route, een heuvel, een
afstand in het water, een aantal krachtsessies op rij). Dat geeft richting zonder druk.

## Van fit blijven naar een wedstrijd

- **Een korte wedstrijd voor de lol** (C, of B tot ongeveer 10 km lopen of een sprinttriatlon)
  past binnen deze methode: een week iets minder ervoor, een rustige dag erna.
- **Een echt doel** (halve of hele marathon, olympische of langere triatlon, een lange
  fietstocht als doel): de coach stelt voor over te stappen op een wedstrijdmethode zodra er
  genoeg weken zijn voor die methode. De basis uit fit blijven telt mee: het plan begint
  meestal later in de basisfase.
- **Na een wedstrijdseizoen** terug naar fit blijven: eerst één of twee weken rustig en
  vrij, dan het eerste blok met een thema dat anders is dan de wedstrijdtraining.

## Wat hier interpretatie is
- Het blokritme, de thema's en hun volgorde, de weekindelingen per aantal dagen en de
  verhouding rustig, stevig en hard: de bronnen geven de dosis en de richting, geen
  weekindeling.
- De lichtere week op ongeveer 70 % en de test om de zes tot twaalf weken.
- De fasen in de definitie (`fit`, `sharpen`) en de korte aanloop naar een wedstrijd.
