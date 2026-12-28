# Oefeningenbibliotheek: kracht

## Wat dit is
Elke krachtoefening die een workout kan noemen, één keer goed uitgelegd: hoe je haar doet, waar
je op let, de fouten die vaak gebeuren, een lichtere en een zwaardere variant en wanneer je
voorzichtig bent. De bibliotheek staat in vier artikelen: `exercises-strength` (kracht),
`exercises-core` (romp en heupstabiliteit), `exercises-mobility` (mobiliteit) en
`exercises-activation` (activatie en dynamische warming-up). De portal toont de uitleg onder de
oefening in een workout; de AI-coach leest haar met `vibesynergy_exercises`.

De uitleg volgt de gangbare lesstof van kracht- en conditietraining. Waarom en hoeveel staat
niet hier maar in de methoden: kracht in `season-method` en `evidence-concurrent-strength`
(STR-1 tot en met STR-4), mobiliteit in `mobility-method` en `evidence-mobility`. "Voorzichtig"
is een signaal voor de coach en de atleet, geen verbod: bij een klacht past de coach de
oefening aan volgens `injury-method`.

## Vorm
Eén tabel per oefening, met als naam een vaste id (kleine letters, cijfers en `_`). Elk veld
heeft een Nederlandse (`nl`) en een Engelse (`en`) tekst:

- `category`: `strength`, `core`, `mobility` of `activation`;
- `name`: de naam; `aliases`: andere namen in beide talen (een workout mag ze gebruiken);
- `garmin`: de Garmin-oefencodes (`CATEGORIE/NAAM`) die deze oefening zijn; een code hoort
  bij één oefening;
- `garmin_near` (optioneel): de Garmin-oefening die er het dichtst bij ligt, als Garmin de
  oefening zelf niet heeft; het horloge toont dan die naam in plaats van "Ga";
- `area`: spieren of gebied; `equipment`: materiaal;
- `summary`: één regel waarvoor de oefening is;
- `steps`: hoe je haar doet, 3 tot 5 korte stappen;
- `cue`: het belangrijkste aandachtspunt;
- `mistakes`: 1 tot 3 veelgemaakte fouten;
- `lighter` en `harder`: een lichtere en een zwaardere variant;
- `careful`: wanneer je voorzichtig bent, als signaal;
- `kb` (optioneel): artikelen of regels die een bewering onderbouwen;
- `loaded` (optioneel): `true` als de oefening met een extern gewicht gaat; een workoutregel
  krijgt dan `weight=` en `src=` (`strength-load-method`);
- `reference` en `factor` (optioneel, samen): een verwante oefening waarvan het gewicht, maal
  de factor, een schatting voor deze oefening geeft (stap 3 van `strength-load-method`). Een
  schatting uit de praktijk, bewust aan de lage kant;

Elke oefening die een sjabloon in `workout-method` noemt, staat hier; een test bewaakt dat.
Afbeeldingen staan niet in deze artikelen: ze komen uit een afbeeldingenset die met de app
meekomt en vinden een oefening op haar id.

```toml
[goblet_squat]
category = "strength"
name.nl = "Goblet squat"
name.en = "Goblet squat"
aliases = ["diepe squat met gewicht voor de borst", "deep goblet squat"]
garmin = ["SQUAT/GOBLET_SQUAT"]
loaded = true
reference = "back_squat"
factor = 0.35
area.nl = "bovenbenen, bilspieren, romp"
area.en = "thighs, glutes, trunk"
equipment.nl = "dumbbell of kettlebell"
equipment.en = "dumbbell or kettlebell"
summary.nl = "De squat leren en sterker worden met een gewicht voor de borst."
summary.en = "Learn the squat and build strength with a weight held at the chest."
steps.nl = [
  "Sta iets breder dan heupbreed, tenen licht naar buiten; houd het gewicht met twee handen tegen je borst.",
  "Adem in, zet je buik vast en zak tussen je knieën door, alsof je op een lage stoel gaat zitten.",
  "Zak zo diep als je kunt met een rechte rug en hielen op de grond.",
  "Duw de vloer weg en kom omhoog tot je rechtop staat; adem uit boven.",
]
steps.en = [
  "Stand a little wider than hip width, toes turned slightly out; hold the weight against your chest with both hands.",
  "Breathe in, brace your trunk and sit down between your knees, as if onto a low chair.",
  "Go as deep as you can with a straight back and heels on the floor.",
  "Push the floor away and stand up tall; breathe out at the top.",
]
cue.nl = "Knieën in de lijn van je tenen, borst omhoog."
cue.en = "Knees in line with your toes, chest up."
mistakes.nl = ["Knieën die naar binnen vallen.", "Hielen die loskomen van de grond.", "Een ronde onderrug onderin."]
mistakes.en = ["Knees caving inwards.", "Heels lifting off the floor.", "A rounding lower back at the bottom."]
lighter.nl = "Zonder gewicht, of zak tot een bank of kist en sta weer op."
lighter.en = "Without a weight, or sit down to a bench or box and stand up again."
harder.nl = "Zwaarder gewicht, of 3 s zakken en 1 s pauze onderin."
harder.en = "A heavier weight, or 3 s down and a 1 s pause at the bottom."
careful.nl = "Knie- of liesklachten: zak minder diep en houd het op hooguit lichte pijn die de volgende ochtend niet erger is."
careful.en = "Knee or groin complaints: go less deep and keep it to mild pain at most that is no worse the next morning."
kb = ["STR-4"]

[back_squat]
category = "strength"
name.nl = "Back squat"
name.en = "Back squat"
aliases = ["squat met stang", "barbell back squat"]
garmin = ["SQUAT/BARBELL_BACK_SQUAT"]
loaded = true
area.nl = "bovenbenen, bilspieren, onderrug, romp"
area.en = "thighs, glutes, lower back, trunk"
equipment.nl = "stang in een rek, met veiligheidssteunen"
equipment.en = "barbell in a rack, with safety bars"
summary.nl = "De hoofdoefening voor kracht in benen en heupen."
summary.en = "The main lift for leg and hip strength."
steps.nl = [
  "Zet de veiligheidssteunen net onder je laagste punt. Leg de stang op je bovenrug, niet op je nek; handen iets breder dan je schouders.",
  "Til de stang uit het rek, stap terug en zet je voeten op schouderbreedte, tenen licht naar buiten.",
  "Adem in, zet je buik vast en zak met heupen naar achteren en knieën naar voren tot ongeveer je dijen horizontaal zijn.",
  "Duw de vloer weg en kom in één beweging omhoog; adem uit boven.",
]
steps.en = [
  "Set the safety bars just below your lowest point. Rest the bar on your upper back, not your neck; hands a little wider than your shoulders.",
  "Lift the bar out of the rack, step back and place your feet shoulder width apart, toes slightly out.",
  "Breathe in, brace and sit down, hips back and knees forward, until your thighs are about level.",
  "Push the floor away and stand up in one movement; breathe out at the top.",
]
cue.nl = "Buik vast, knieën over de tenen, stang boven het midden van je voet."
cue.en = "Brace, knees over the toes, bar over the middle of your foot."
mistakes.nl = ["Knieën die naar binnen vallen bij het omhoogkomen.", "De heupen eerst omhoog, zodat je voorover klapt.", "Doorgaan als de techniek wegvalt."]
mistakes.en = ["Knees caving in on the way up.", "Hips shooting up first, so you fold forward.", "Carrying on when the form breaks down."]
lighter.nl = "Goblet squat, of de stang lichter en minder diep."
lighter.en = "Goblet squat, or a lighter bar and less depth."
harder.nl = "Zwaarder in kleine stappen, of 1 s pauze onderin."
harder.en = "Heavier in small steps, or a 1 s pause at the bottom."
careful.nl = "Rugklachten of een zware beendag vóór een sleutelsessie: kies de goblet squat of minder gewicht. Stop een set als de techniek wegvalt; nooit tot falen."
careful.en = "Back complaints, or heavy legs before a key session: choose the goblet squat or less weight. End a set when the form goes; never to failure."
kb = ["STR-1", "STR-2", "STR-4"]

[romanian_deadlift]
category = "strength"
name.nl = "Roemeense deadlift"
name.en = "Romanian deadlift"
aliases = ["rdl", "roemeense deadlift met stang"]
garmin = ["DEADLIFT/ROMANIAN_DEADLIFT"]
loaded = true
area.nl = "hamstrings, bilspieren, rugstrekkers"
area.en = "hamstrings, glutes, back extensors"
equipment.nl = "stang of twee dumbbells"
equipment.en = "barbell or two dumbbells"
summary.nl = "De heupscharnier: sterke hamstrings en bilspieren met een neutrale rug."
summary.en = "The hip hinge: strong hamstrings and glutes with a neutral back."
steps.nl = [
  "Sta heupbreed met het gewicht voor je dijen, knieën licht gebogen; schouders laag.",
  "Duw je heupen naar achteren en laat het gewicht langs je benen zakken; je rug blijft recht.",
  "Zak tot je de hamstrings stevig voelt of je rug zou gaan krommen, meestal net onder de knie.",
  "Duw je heupen naar voren en kom rechtop; span boven je bilspieren aan zonder achterover te hangen.",
]
steps.en = [
  "Stand hip width with the weight in front of your thighs, knees slightly bent; shoulders down.",
  "Push your hips back and let the weight slide down along your legs; your back stays straight.",
  "Go down until you feel your hamstrings firmly or your back would start to round, usually just below the knee.",
  "Drive your hips forward and stand tall; squeeze your glutes at the top without leaning back.",
]
cue.nl = "Heupen naar achteren, rug neutraal, gewicht dicht bij je benen."
cue.en = "Hips back, neutral back, weight close to your legs."
mistakes.nl = ["Een ronde rug om dieper te komen.", "Het gewicht dat ver voor je benen hangt.", "Een squat maken door de knieën ver te buigen."]
mistakes.en = ["Rounding the back to get deeper.", "The weight drifting away from your legs.", "Turning it into a squat by bending the knees a lot."]
lighter.nl = "Heupscharnier met een stok langs je rug, of lichte dumbbells en minder diep."
lighter.en = "Hip hinge with a stick along your back, or light dumbbells and less depth."
harder.nl = "Zwaarder, of op één been met een dumbbell."
harder.en = "Heavier, or on one leg with a dumbbell."
careful.nl = "Rugklachten: zak alleen tot waar de rug neutraal blijft en kies minder gewicht. Hamstringklachten: korter bereik en langzaam."
careful.en = "Back complaints: go down only as far as your back stays neutral, with less weight. Hamstring complaints: shorter range and slow."
kb = ["STR-1"]

[single_leg_romanian_deadlift]
category = "strength"
name.nl = "Roemeense deadlift op één been"
name.en = "Single-leg Romanian deadlift"
aliases = ["single-leg rdl", "eenbenige roemeense deadlift", "eenbenige rdl"]
garmin = ["DEADLIFT/SINGLE_LEG_ROMANIAN_DEADLIFT_WITH_DUMBBELL"]
loaded = true
reference = "romanian_deadlift"
factor = 0.25
area.nl = "hamstrings, bilspieren, zijkant van de heup, balans"
area.en = "hamstrings, glutes, side of the hip, balance"
equipment.nl = "dumbbell of kettlebell"
equipment.en = "dumbbell or kettlebell"
summary.nl = "De heupscharnier op één been: kracht en balans met minder gewicht."
summary.en = "The hip hinge on one leg: strength and balance with less weight."
steps.nl = [
  "Sta op één been, knie licht gebogen; houd de dumbbell in de hand aan de kant van het vrije been.",
  "Duw je heup naar achteren en laat het vrije been in één lijn met je romp naar achteren komen.",
  "Zak tot de dumbbell op kniehoogte is of tot je rug zou gaan krommen; je heupen blijven recht naar de vloer.",
  "Duw je heup naar voren, kom rustig rechtop en maak alle herhalingen op dit been af.",
]
steps.en = [
  "Stand on one leg, knee slightly bent; hold the dumbbell in the hand on the side of the free leg.",
  "Push your hip back and let the free leg move back in one line with your trunk.",
  "Go down until the dumbbell is at knee height or your back would start to round; your hips stay square to the floor.",
  "Drive your hip forward, stand up calmly and finish all reps on this leg.",
]
cue.nl = "Heup naar achteren, rug neutraal, heupen recht naar de vloer."
cue.en = "Hip back, neutral back, hips square to the floor."
mistakes.nl = ["De heup van het vrije been die opendraait.", "Een ronde rug om dieper te komen.", "Meteen zwaar beginnen terwijl de balans nog niet goed is."]
mistakes.en = ["The hip of the free leg opening up.", "Rounding the back to get deeper.", "Starting heavy before the balance is there."]
lighter.nl = "Zonder gewicht, met een hand aan de muur of de tenen van het vrije been licht op de grond."
lighter.en = "No weight, with a hand on the wall or the toes of the free leg lightly on the floor."
harder.nl = "Zwaardere dumbbell, of 3 s zakken."
harder.en = "A heavier dumbbell, or 3 s on the way down."
careful.nl = "Rugklachten: zak alleen tot waar de rug neutraal blijft. Hamstringklachten: korter bereik en langzaam. Weinig balans: houd je vast."
careful.en = "Back complaints: go down only as far as your back stays neutral. Hamstring complaints: shorter range and slow. Little balance: hold on to something."
kb = ["STR-1", "VAR-3"]

[step_up]
category = "strength"
name.nl = "Step-up"
name.en = "Step-up"
aliases = ["step-ups kniehoogte", "opstap", "box step-up"]
garmin = ["SQUAT/ALTERNATING_BOX_DUMBBELL_STEP_UPS"]
area.nl = "bovenbenen, bilspieren, balans"
area.en = "thighs, glutes, balance"
equipment.nl = "stevige kist of bank op kniehoogte, eventueel dumbbells"
equipment.en = "sturdy box or bench at knee height, optionally dumbbells"
summary.nl = "Kracht op één been, zoals bij lopen en klimmen."
summary.en = "Single-leg strength, as in running and climbing."
steps.nl = [
  "Zet één voet helemaal op de kist; houd eventueel een dumbbell in elke hand.",
  "Leun iets voorover en duw je via de voet op de kist omhoog tot je rechtop staat.",
  "Zet de andere voet erbij of houd hem in de lucht, en stap rustig weer af.",
  "Wissel van been of doe eerst alle herhalingen met hetzelfde been.",
]
steps.en = [
  "Place one whole foot on the box; hold a dumbbell in each hand if you use them.",
  "Lean slightly forward and push up through the foot on the box until you stand tall.",
  "Bring the other foot up or keep it in the air, then step down slowly.",
  "Switch legs, or do all reps on one leg first.",
]
cue.nl = "Duw met het been op de kist, niet af met het onderste been."
cue.en = "Drive with the leg on the box, not off the bottom leg."
mistakes.nl = ["Afzetten met het been op de grond.", "De knie die naar binnen valt.", "Snel en ongecontroleerd afstappen."]
mistakes.en = ["Pushing off with the leg on the floor.", "The knee caving inwards.", "Stepping down fast and uncontrolled."]
lighter.nl = "Lagere kist en zonder gewicht."
lighter.en = "A lower box and no weight."
harder.nl = "Hogere kist, zwaardere dumbbells of 3 s afstappen."
harder.en = "A higher box, heavier dumbbells or 3 s on the way down."
careful.nl = "Knieklachten aan de voorkant: lagere kist; houd het op hooguit lichte pijn."
careful.en = "Pain at the front of the knee: a lower box; keep it to mild pain at most."

[bulgarian_split_squat]
category = "strength"
name.nl = "Bulgaarse split squat"
name.en = "Bulgarian split squat"
aliases = ["bulgaarse split squat met stang", "rear-foot elevated split squat"]
garmin = ["LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT"]
loaded = true
reference = "back_squat"
factor = 0.4
area.nl = "bovenbenen, bilspieren, heupbuiger van het achterste been"
area.en = "thighs, glutes, hip flexor of the back leg"
equipment.nl = "bank, stang of dumbbells"
equipment.en = "bench, barbell or dumbbells"
summary.nl = "Zware kracht op één been, met een eerlijk verschil tussen links en rechts."
summary.en = "Heavy single-leg strength that shows any difference between left and right."
steps.nl = [
  "Sta een grote stap voor een bank en leg de wreef van je achterste voet op de bank.",
  "Houd het gewicht op je rug of in je handen; romp rechtop of licht voorover.",
  "Zak recht naar beneden tot de achterste knie net boven de grond is.",
  "Duw via de hiel van je voorste voet omhoog; doe alle herhalingen en wissel dan.",
]
steps.en = [
  "Stand a big step in front of a bench and rest the top of your back foot on it.",
  "Hold the weight on your back or in your hands; trunk upright or leaning slightly forward.",
  "Lower straight down until the back knee is just above the floor.",
  "Push up through the heel of your front foot; do all reps, then switch.",
]
cue.nl = "Voorste knie boven de voet, bekken recht."
cue.en = "Front knee over the foot, hips square."
mistakes.nl = ["De voet te dicht bij de bank, zodat de knie ver over de tenen schuift.", "Wiebelen omdat de voeten op één lijn staan; zet ze heupbreed.", "Afzetten met het achterste been."]
mistakes.en = ["The foot too close to the bench, so the knee travels far past the toes.", "Wobbling because the feet are on one line; set them hip width apart.", "Pushing off the back leg."]
lighter.nl = "Zonder gewicht, of een gewone split squat met de achterste voet op de grond."
lighter.en = "No weight, or a plain split squat with the back foot on the floor."
harder.nl = "Meer gewicht, of 3 s zakken."
harder.en = "More weight, or 3 s on the way down."
careful.nl = "Knie- of liesklachten: minder diep en lichter. Zware beenoefening, dus niet de dag vóór een sleutelsessie."
careful.en = "Knee or groin complaints: less deep and lighter. A heavy leg lift, so not the day before a key session."
kb = ["STR-2"]

[walking_lunge]
category = "strength"
name.nl = "Walking lunge"
name.en = "Walking lunge"
aliases = ["lopende uitvalspas", "uitvalspas lopend"]
garmin = ["LUNGE/WALKING_LUNGE"]
area.nl = "bovenbenen, bilspieren, balans"
area.en = "thighs, glutes, balance"
equipment.nl = "eigen gewicht of dumbbells, een vrije strook vloer"
equipment.en = "bodyweight or dumbbells, a clear strip of floor"
summary.nl = "Kracht en balans op één been, in beweging."
summary.en = "Single-leg strength and balance on the move."
steps.nl = [
  "Sta rechtop, eventueel met een dumbbell in elke hand.",
  "Zet een grote stap vooruit en zak tot de achterste knie net boven de grond is.",
  "Duw je op via de voorste hiel en stap met het achterste been door naar de volgende pas.",
  "Tel elke pas; de helft per been.",
]
steps.en = [
  "Stand tall, holding a dumbbell in each hand if you use them.",
  "Take a long step forward and lower until the back knee is just above the floor.",
  "Push up through the front heel and step the back leg through into the next lunge.",
  "Count every step; half per leg.",
]
cue.nl = "Romp rechtop, voorste knie boven de voet."
cue.en = "Trunk upright, front knee over the foot."
mistakes.nl = ["Te kleine stappen, zodat de knie ver voorbij de tenen gaat.", "Op één lijn lopen en wiebelen.", "De achterste knie hard op de grond zetten."]
mistakes.en = ["Steps too short, so the knee goes far past the toes.", "Walking on one line and wobbling.", "Dropping the back knee hard onto the floor."]
lighter.nl = "Uitvalspas op de plaats, of zonder gewicht."
lighter.en = "Lunges on the spot, or no weight."
harder.nl = "Zwaardere dumbbells, of het gewicht boven je hoofd."
harder.en = "Heavier dumbbells, or the weight held overhead."
careful.nl = "Knie- of liesklachten: kleinere passen en minder diep."
careful.en = "Knee or groin complaints: shorter steps and less depth."

[hip_thrust]
category = "strength"
name.nl = "Hip thrust"
name.en = "Hip thrust"
aliases = ["hip thrust tegen bank", "barbell hip thrust"]
garmin = ["HIP_RAISE/BARBELL_HIP_THRUST_WITH_BENCH"]
loaded = true
reference = "romanian_deadlift"
factor = 0.9
area.nl = "bilspieren, hamstrings"
area.en = "glutes, hamstrings"
equipment.nl = "bank, stang met een kussen of een dumbbell"
equipment.en = "bench, barbell with a pad, or a dumbbell"
summary.nl = "Sterke bilspieren voor de heupstrekking bij lopen en fietsen."
summary.en = "Strong glutes for hip extension in running and cycling."
steps.nl = [
  "Zit op de grond met je schouderbladen tegen de rand van een bank; de stang met kussen ligt op je heupen.",
  "Zet je voeten heupbreed plat, zo dat je schenen boven verticaal staan.",
  "Duw door je hielen en til je heupen tot je lijf van schouders tot knieën één lijn is.",
  "Houd 1 s vast met je bilspieren aan en zak rustig.",
]
steps.en = [
  "Sit on the floor with your shoulder blades against the edge of a bench; the padded bar rests on your hips.",
  "Place your feet flat, hip width, so your shins are vertical at the top.",
  "Drive through your heels and lift your hips until shoulders, hips and knees form one line.",
  "Hold 1 s with your glutes tight, then lower slowly.",
]
cue.nl = "Kin licht naar de borst, ribben laag, knijp boven je billen samen."
cue.en = "Chin slightly tucked, ribs down, squeeze your glutes at the top."
mistakes.nl = ["Een holle onderrug boven in plaats van strekken vanuit de heup.", "Voeten te ver weg, zodat de hamstrings het werk doen.", "Duwen met de tenen."]
mistakes.en = ["Arching the lower back at the top instead of extending at the hip.", "Feet too far away, so the hamstrings take over.", "Pushing through the toes."]
lighter.nl = "Heupbrug op de grond, of zonder gewicht tegen de bank."
lighter.en = "Glute bridge on the floor, or no weight against the bench."
harder.nl = "Meer gewicht, of op één been."
harder.en = "More weight, or on one leg."
careful.nl = "Rugklachten: houd de ribben laag en stop zodra je de onderrug voelt in plaats van de billen."
careful.en = "Back complaints: keep the ribs down and stop once you feel your lower back instead of your glutes."

[lat_pulldown]
category = "strength"
name.nl = "Lat pulldown"
name.en = "Lat pulldown"
aliases = ["latpulldown", "pulldown"]
garmin = ["PULL_UP/LAT_PULLDOWN"]
loaded = true
area.nl = "brede rugspier (lat), biceps, schouderbladen"
area.en = "lats, biceps, shoulder blades"
equipment.nl = "kabelapparaat met stang, of een elastische band boven je"
equipment.en = "cable machine with a bar, or a band anchored above you"
summary.nl = "Trekkracht voor de zwemslag en een stevige schouder."
summary.en = "Pulling strength for the swim stroke and a stable shoulder."
steps.nl = [
  "Ga zitten met je dijen onder de steun; pak de stang iets breder dan je schouders.",
  "Leun een klein beetje achterover en trek eerst je schouderbladen omlaag.",
  "Trek de stang naar je bovenborst, ellebogen naar beneden en langs je zij.",
  "Laat de stang rustig terug tot je armen gestrekt zijn.",
]
steps.en = [
  "Sit with your thighs under the pad; grip the bar a little wider than your shoulders.",
  "Lean back slightly and first draw your shoulder blades down.",
  "Pull the bar to your upper chest, elbows down and along your sides.",
  "Let the bar return slowly until your arms are straight.",
]
cue.nl = "Schouders weg van je oren, ellebogen naar je broekzakken."
cue.en = "Shoulders away from your ears, elbows to your back pockets."
mistakes.nl = ["Ver achterover hangen en zwaaien.", "De stang achter je nek trekken.", "Schouders die omhoog kruipen."]
mistakes.en = ["Leaning far back and swinging.", "Pulling the bar behind your neck.", "Shoulders creeping up."]
lighter.nl = "Minder gewicht, of met een elastische band."
lighter.en = "Less weight, or with a band."
harder.nl = "Meer gewicht, of optrekken (pull-up) met hulp van een band."
harder.en = "More weight, or band-assisted pull-ups."
careful.nl = "Schouderklachten: smallere greep, kleiner bereik en lichter."
careful.en = "Shoulder complaints: a narrower grip, smaller range and lighter."

[inverted_row]
category = "strength"
name.nl = "Inverted row"
name.en = "Inverted row"
aliases = ["omgekeerd roeien", "australian pull-up"]
garmin = ["ROW/INVERTED_ROW"]
area.nl = "bovenrug, schouderbladen, biceps, romp"
area.en = "upper back, shoulder blades, biceps, trunk"
equipment.nl = "stang in een rek op heuphoogte, of ringen of een TRX"
equipment.en = "bar in a rack at hip height, or rings or a suspension trainer"
summary.nl = "Roeien met eigen gewicht: sterke bovenrug en houding."
summary.en = "Bodyweight rowing: a strong upper back and posture."
steps.nl = [
  "Ga onder de stang liggen en pak haar iets breder dan je schouders.",
  "Strek je lijf van hielen tot hoofd; billen en buik aan.",
  "Trek je borst naar de stang door je schouderbladen samen te knijpen.",
  "Zak rustig tot je armen gestrekt zijn, zonder dat je heupen zakken.",
]
steps.en = [
  "Lie under the bar and grip it a little wider than your shoulders.",
  "Straighten your body from heels to head; glutes and trunk tight.",
  "Pull your chest to the bar by squeezing your shoulder blades together.",
  "Lower slowly until your arms are straight, without letting your hips sag.",
]
cue.nl = "Lijf als een plank, borst naar de stang."
cue.en = "Body like a plank, chest to the bar."
mistakes.nl = ["Heupen die doorzakken.", "Met de kin naar de stang reiken.", "Schouders die naar voren rollen."]
mistakes.en = ["Hips sagging.", "Reaching for the bar with your chin.", "Shoulders rolling forward."]
lighter.nl = "Stang hoger, zodat je schuiner staat, of knieën gebogen."
lighter.en = "A higher bar so you stand more upright, or knees bent."
harder.nl = "Stang lager, voeten op een verhoging of 2 s boven vasthouden."
harder.en = "A lower bar, feet raised or a 2 s hold at the top."
careful.nl = "Elleboog- of schouderklachten: hogere stang en kleiner bereik."
careful.en = "Elbow or shoulder complaints: a higher bar and smaller range."

[push_up]
category = "strength"
name.nl = "Push-up"
name.en = "Push-up"
aliases = ["opdrukken", "push-up romp recht"]
garmin = ["PUSH_UP/PUSH_UP"]
area.nl = "borst, triceps, voorkant schouder, romp"
area.en = "chest, triceps, front of the shoulder, trunk"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Duwkracht en een stevige romp met alleen eigen gewicht."
summary.en = "Pushing strength and a firm trunk with bodyweight only."
steps.nl = [
  "Handen iets breder dan je schouders op de grond, armen gestrekt, lijf in één lijn.",
  "Zak met de ellebogen schuin naar achteren (ongeveer 45 graden) tot je borst net boven de grond is.",
  "Duw de vloer weg en kom terug tot je armen gestrekt zijn.",
]
steps.en = [
  "Hands a little wider than your shoulders on the floor, arms straight, body in one line.",
  "Lower with your elbows angled back (about 45 degrees) until your chest is just above the floor.",
  "Push the floor away and return until your arms are straight.",
]
cue.nl = "Romp recht: billen en buik aan, heupen zakken niet."
cue.en = "Straight trunk: glutes and trunk tight, hips do not sag."
mistakes.nl = ["Doorhangende heupen of billen omhoog.", "Ellebogen recht opzij.", "Hoofd dat vooruit naar de grond reikt."]
mistakes.en = ["Sagging hips or hips piked up.", "Elbows flared straight out.", "The head reaching down to the floor."]
lighter.nl = "Handen op een bank of tegen de muur, of op je knieën."
lighter.en = "Hands on a bench or against a wall, or on your knees."
harder.nl = "Voeten op een verhoging, of 3 s zakken."
harder.en = "Feet raised, or 3 s on the way down."
careful.nl = "Pols-, elleboog- of schouderklachten: handen op een verhoging of op je vuisten, en kleiner bereik."
careful.en = "Wrist, elbow or shoulder complaints: hands on a raised surface or on your fists, and a smaller range."

[chest_press]
category = "strength"
name.nl = "Borstpers op de machine"
name.en = "Machine chest press"
aliases = ["borstpers", "chest press", "borstpers machine", "chest press machine", "seated chest press"]
loaded = true
area.nl = "borst, triceps, voorkant schouder"
area.en = "chest, triceps, front of the shoulder"
equipment.nl = "borstpersmachine"
equipment.en = "chest press machine"
summary.nl = "Duwkracht met steun in je rug; de machine houdt de beweging stabiel."
summary.en = "Pushing strength with your back supported; the machine keeps the movement stable."
steps.nl = [
  "Stel de stoel zo in dat de handvatten op de hoogte van het midden van je borst zitten.",
  "Rug tegen de leuning, voeten plat op de grond, schouders laag.",
  "Duw de handvatten rustig naar voren tot je armen bijna gestrekt zijn.",
  "Kom in 2 tot 3 s terug, zonder dat de gewichten neerkomen.",
]
steps.en = [
  "Set the seat so that the handles are level with the middle of your chest.",
  "Back against the pad, feet flat on the floor, shoulders low.",
  "Push the handles forward smoothly until your arms are almost straight.",
  "Return in 2 to 3 s, without letting the weights touch down.",
]
cue.nl = "Schouders laag en naar achteren, ellebogen iets onder schouderhoogte."
cue.en = "Shoulders low and back, elbows a little below shoulder height."
mistakes.nl = ["Schouders die naar voren komen.", "Ellebogen recht opzij.", "Te ver terug tot de schouder trekt."]
mistakes.en = ["Shoulders rolling forward.", "Elbows flared straight out.", "Going back so far that the shoulder pulls."]
lighter.nl = "Minder gewicht of een kleiner bereik, of een push-up met de handen tegen de muur."
lighter.en = "Less weight or a smaller range, or a push-up with your hands against a wall."
harder.nl = "Eén arm tegelijk, of 3 s terugkomen."
harder.en = "One arm at a time, or 3 s on the way back."
careful.nl = "Schouderklachten: smalle of neutrale greep, kleiner bereik en minder gewicht; stop als het pijn doet."
careful.en = "Shoulder complaints: a narrow or neutral grip, a smaller range and less weight; stop when it hurts."

[calf_raise]
category = "strength"
name.nl = "Kuitheffing staand"
name.en = "Standing calf raise"
aliases = ["kuitheffing", "kuitheffen", "kuitheffing gestrekte knie", "calf raise"]
garmin = ["CALF_RAISE/STANDING_CALF_RAISE", "CALF_RAISE/STANDING_BARBELL_CALF_RAISE"]
area.nl = "kuit (vooral de buitenste kuitspier), achillespees, voet"
area.en = "calf (mostly the outer calf muscle), Achilles tendon, foot"
equipment.nl = "een trede of verhoging; eventueel een stang of dumbbells"
equipment.en = "a step or raised edge; optionally a barbell or dumbbells"
summary.nl = "Sterke kuiten en pezen voor de afzet bij het lopen."
summary.en = "Strong calves and tendons for the push-off in running."
steps.nl = [
  "Sta met de bal van je voeten op de rand van een trede, knieën gestrekt maar niet op slot.",
  "Kom in 1 tot 2 s zo hoog mogelijk op je tenen.",
  "Houd boven even vast.",
  "Zak in ongeveer 3 s tot je hielen iets onder de trede zijn.",
]
steps.en = [
  "Stand with the balls of your feet on the edge of a step, knees straight but not locked.",
  "Rise as high as you can onto your toes in 1 to 2 s.",
  "Hold briefly at the top.",
  "Lower in about 3 s until your heels are slightly below the step.",
]
cue.nl = "Langzaam zakken, druk over de grote teen."
cue.en = "Lower slowly, pressure over the big toe."
mistakes.nl = ["Stuiteren onderin.", "Half omhoog komen.", "Enkels die naar buiten rollen."]
mistakes.en = ["Bouncing at the bottom.", "Only coming halfway up.", "Ankles rolling outwards."]
lighter.nl = "Op de vlakke grond, of op twee benen zonder gewicht."
lighter.en = "On the flat floor, or on two legs without weight."
harder.nl = "Meer gewicht, of op één been."
harder.en = "More weight, or on one leg."
careful.nl = "Kuit- of achillesklachten: lagere dosis maar niet schrappen; pijn tijdens hooguit 3 op 10 en de volgende ochtend niet erger. Bij een gevoelige pees eerst niet onder de trede zakken."
careful.en = "Calf or Achilles complaints: lower the dose but keep it in; pain during at most 3 out of 10 and no worse the next morning. With a sensitive tendon, do not drop below the step at first."
kb = ["STR-3"]

[seated_calf_raise]
category = "strength"
name.nl = "Kuitheffing zittend"
name.en = "Seated calf raise"
aliases = ["kuitheffing met gebogen knie", "bent-knee calf raise"]
garmin = ["CALF_RAISE/WEIGHTED_SEATED_CALF_RAISE"]
loaded = true
area.nl = "diepe kuitspier (soleus), achillespees"
area.en = "deep calf muscle (soleus), Achilles tendon"
equipment.nl = "bank en een gewicht op de knieën, of een kuitapparaat"
equipment.en = "bench and a weight on the knees, or a calf machine"
summary.nl = "De diepe kuitspier sterk maken, die bij lopen het meeste werk doet."
summary.en = "Strengthen the deep calf muscle, which does most of the work in running."
steps.nl = [
  "Zit op een bank met je knieën in een hoek van ongeveer 90 graden en de ballen van je voeten op een verhoging.",
  "Leg een gewicht op je knieën.",
  "Duw je hielen zo hoog mogelijk omhoog en houd even vast.",
  "Zak in ongeveer 3 s tot je hielen onder de verhoging zijn.",
]
steps.en = [
  "Sit on a bench with your knees at about 90 degrees and the balls of your feet on a raised edge.",
  "Rest a weight on your knees.",
  "Push your heels up as high as you can and hold briefly.",
  "Lower in about 3 s until your heels are below the edge.",
]
cue.nl = "Volle range, langzaam terug."
cue.en = "Full range, slow on the way down."
mistakes.nl = ["Te snel en met stuiteren.", "Een te klein bereik."]
mistakes.en = ["Too fast, with bouncing.", "Too small a range."]
lighter.nl = "Zonder gewicht, of zonder verhoging."
lighter.en = "No weight, or without the raised edge."
harder.nl = "Meer gewicht, of één been tegelijk."
harder.en = "More weight, or one leg at a time."
careful.nl = "Achillesklachten: dosis omlaag, hooguit lichte pijn die de volgende ochtend niet erger is."
careful.en = "Achilles complaints: lower the dose, mild pain at most that is no worse the next morning."
kb = ["STR-3"]

[single_leg_calf_raise]
category = "strength"
name.nl = "Kuitheffing op één been"
name.en = "Single-leg calf raise"
aliases = ["kuitheffen op een been", "kuitheffen op een been op een trede", "single leg calf raise"]
garmin = ["CALF_RAISE/SINGLE_LEG_STANDING_CALF_RAISE"]
area.nl = "kuit, achillespees, enkelstabiliteit"
area.en = "calf, Achilles tendon, ankle stability"
equipment.nl = "een trede; een muur of leuning voor je balans"
equipment.en = "a step; a wall or rail for balance"
summary.nl = "Kuitkracht per been, zoals elke landing bij het lopen."
summary.en = "Calf strength per leg, as in every running landing."
steps.nl = [
  "Sta op één been met de bal van je voet op een trede; houd een vinger tegen de muur.",
  "Kom rustig zo hoog mogelijk op je tenen.",
  "Zak in ongeveer 3 s tot je hiel iets onder de trede is.",
  "Doe alle herhalingen en wissel dan van been.",
]
steps.en = [
  "Stand on one leg with the ball of your foot on a step; keep a finger on the wall.",
  "Rise slowly as high as you can onto your toes.",
  "Lower in about 3 s until your heel is slightly below the step.",
  "Do all reps, then switch legs.",
]
cue.nl = "Rustig omhoog, langzaam zakken, enkel recht."
cue.en = "Up steadily, down slowly, ankle straight."
mistakes.nl = ["Op de muur leunen in plaats van je balans te houden.", "De enkel naar buiten laten rollen."]
mistakes.en = ["Leaning on the wall instead of balancing.", "Letting the ankle roll outwards."]
lighter.nl = "Op twee benen omhoog en op één been zakken."
lighter.en = "Up on two legs, down on one."
harder.nl = "Met een dumbbell in de hand, of met gebogen knie."
harder.en = "With a dumbbell in hand, or with a bent knee."
careful.nl = "Kuit- of achillesklachten: eerst op de vlakke grond, pijn hooguit 3 op 10 en de volgende ochtend niet erger."
careful.en = "Calf or Achilles complaints: first on the flat floor, pain at most 3 out of 10 and no worse the next morning."
kb = ["STR-3"]

[hanging_knee_raise]
category = "strength"
name.nl = "Hangend knieheffen"
name.en = "Hanging knee raise"
aliases = ["knieheffen hangend"]
garmin = ["LEG_RAISE/HANGING_KNEE_RAISE"]
area.nl = "buikspieren, heupbuigers, grip"
area.en = "abdominals, hip flexors, grip"
equipment.nl = "optrekstang"
equipment.en = "pull-up bar"
summary.nl = "Een sterke romp en heupbuigers, met een stille hang."
summary.en = "A strong trunk and hip flexors, from a still hang."
steps.nl = [
  "Hang aan de stang met je handen op schouderbreedte, schouders iets actief.",
  "Til je knieën naar je borst door je bekken licht te kantelen.",
  "Laat je benen rustig zakken zonder te zwaaien.",
]
steps.en = [
  "Hang from the bar with hands shoulder width apart, shoulders slightly engaged.",
  "Lift your knees towards your chest by curling your pelvis up slightly.",
  "Lower your legs slowly without swinging.",
]
cue.nl = "Geen zwaai: rustig omhoog, rustig omlaag."
cue.en = "No swing: up steadily, down steadily."
mistakes.nl = ["Zwaaien om omhoog te komen.", "Alleen de heupen buigen zonder het bekken te kantelen."]
mistakes.en = ["Swinging to get up.", "Only bending at the hips without curling the pelvis."]
lighter.nl = "Knieheffen in een steun met de onderarmen, of liggend op je rug."
lighter.en = "Knee raises in a forearm support frame, or lying on your back."
harder.nl = "Benen gestrekt omhoog, of 2 s boven vasthouden."
harder.en = "Straight legs, or a 2 s hold at the top."
careful.nl = "Schouder- of gripklachten: de liggende variant. Rugklachten: klein bereik en rustig."
careful.en = "Shoulder or grip complaints: the lying version. Back complaints: small range and slow."
```
