# Oefeningenbibliotheek: romp en heupstabiliteit

## Wat dit is
De rompoefeningen en de oefeningen voor heupstabiliteit die een workout kan noemen, elk met
hoe je haar doet, het aandachtspunt, veelgemaakte fouten, een lichtere en een zwaardere
variant en wanneer je voorzichtig bent. De vorm van een oefening staat in
`exercises-strength`; de rest van de bibliotheek in `exercises-mobility` en
`exercises-activation`. Waarom en hoeveel romptraining staat in de methode (de `core_*`-sjablonen
in `workout-method`). "Voorzichtig" is een signaal, geen verbod: bij een klacht past de coach de
oefening aan volgens `injury-method`.

```toml
[plank]
category = "core"
name.nl = "Plank op de onderarmen"
name.en = "Forearm plank"
aliases = ["plank", "planken"]
garmin = ["PLANK/PLANK"]
area.nl = "buikspieren, diepe rompspieren, schouders"
area.en = "abdominals, deep trunk muscles, shoulders"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een stevige romp die niet doorzakt, als basis voor elke pas en slag."
summary.en = "A firm trunk that does not sag, the base of every stride and stroke."
steps.nl = [
  "Lig op je buik met je ellebogen onder je schouders en je onderarmen op de mat.",
  "Zet je tenen neer, span buik en billen aan en til je lijf op.",
  "Houd een rechte lijn van hoofd tot hielen en adem rustig door.",
  "Zak terug zodra je de lijn niet meer kunt houden.",
]
steps.en = [
  "Lie on your front with your elbows under your shoulders and forearms on the mat.",
  "Set your toes, tighten your trunk and glutes and lift your body.",
  "Hold a straight line from head to heels and keep breathing calmly.",
  "Lower as soon as you can no longer hold the line.",
]
cue.nl = "Lijn van hoofd tot hielen, duw de vloer weg met je onderarmen."
cue.en = "Line from head to heels, push the floor away with your forearms."
mistakes.nl = ["Heupen die doorzakken, zodat je het in de onderrug voelt.", "Billen hoog in de lucht.", "De adem inhouden."]
mistakes.en = ["Hips sagging, so you feel it in the lower back.", "Hips piked high.", "Holding your breath."]
lighter.nl = "Op je knieën, of korter vasthouden in meer rondes."
lighter.en = "On your knees, or shorter holds over more rounds."
harder.nl = "Langer vasthouden, of om de beurt een voet een paar centimeter optillen."
harder.en = "Hold longer, or lift one foot a few centimetres in turn."
careful.nl = "Rug- of schouderklachten: de lichte variant en kortere houdingen; stop als je de onderrug voelt."
careful.en = "Back or shoulder complaints: the easier version and shorter holds; stop when you feel your lower back."

[side_plank]
category = "core"
name.nl = "Zijplank"
name.en = "Side plank"
aliases = ["zijplank op de onderarm", "side bridge"]
garmin = ["PLANK/SIDE_PLANK"]
area.nl = "schuine buikspieren, zijkant van de heup, schouder"
area.en = "obliques, side of the hip, shoulder"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Zijwaartse stevigheid van romp en heup, zodat het bekken niet wegzakt bij de landing."
summary.en = "Side-to-side stability of trunk and hip, so the pelvis does not drop on landing."
steps.nl = [
  "Lig op je zij met je elleboog onder je schouder en je benen gestrekt op elkaar.",
  "Til je heupen op tot je lijf van hoofd tot voeten één rechte lijn is.",
  "Houd vast en adem rustig; je bovenste arm op je zij of lang naar het plafond.",
  "Zak rustig en doe daarna de andere kant.",
]
steps.en = [
  "Lie on your side with your elbow under your shoulder and legs straight, stacked.",
  "Lift your hips until your body is one straight line from head to feet.",
  "Hold and breathe calmly; top arm on your side or reaching to the ceiling.",
  "Lower slowly, then do the other side.",
]
cue.nl = "Heup hoog, schouder boven de elleboog."
cue.en = "Hips high, shoulder over the elbow."
mistakes.nl = ["De heup die zakt.", "Naar voren of achteren kantelen.", "De schouder die naar je oor kruipt."]
mistakes.en = ["The hip dropping.", "Rolling forward or back.", "The shoulder creeping up to your ear."]
lighter.nl = "Met de onderste knie gebogen op de mat."
lighter.en = "With the lower knee bent on the mat."
harder.nl = "Het bovenste been optillen, of langer vasthouden."
harder.en = "Lift the top leg, or hold longer."
careful.nl = "Schouderklachten: de lichte variant of tegen de muur; liesklachten: de knie gebogen."
careful.en = "Shoulder complaints: the easier version or against a wall; groin complaints: knee bent."

[plank_shoulder_tap]
category = "core"
name.nl = "Hoge plank met schoudertik"
name.en = "High plank with shoulder tap"
aliases = ["schoudertik", "plank shoulder tap"]
garmin = ["PLANK/STRAIGHT_ARM_PLANK_WITH_SHOULDER_TOUCH"]
area.nl = "diepe rompspieren (anti-rotatie), schouders"
area.en = "deep trunk muscles (anti-rotation), shoulders"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een romp die niet meedraait als één arm loslaat."
summary.en = "A trunk that does not twist when one arm lets go."
steps.nl = [
  "Kom in een hoge plank: handen onder je schouders, armen gestrekt, voeten iets breder dan heupbreed.",
  "Til één hand op en tik de andere schouder aan.",
  "Zet de hand terug en wissel; elke tik telt.",
]
steps.en = [
  "Get into a high plank: hands under your shoulders, arms straight, feet a little wider than hip width.",
  "Lift one hand and tap the opposite shoulder.",
  "Put the hand back and switch; each tap counts.",
]
cue.nl = "Heupen stil: ze draaien niet mee."
cue.en = "Hips still: they do not rotate."
mistakes.nl = ["Heupen die van links naar rechts zwaaien.", "Snel tikken en de controle kwijt.", "Een doorzakkende onderrug."]
mistakes.en = ["Hips swaying side to side.", "Tapping fast and losing control.", "A sagging lower back."]
lighter.nl = "Voeten breder, of handen op een bank."
lighter.en = "Feet wider, or hands on a bench."
harder.nl = "Voeten dichter bij elkaar, of 2 s bij elke tik."
harder.en = "Feet closer together, or 2 s on each tap."
careful.nl = "Pols- of schouderklachten: handen op een verhoging of de plank op de onderarmen."
careful.en = "Wrist or shoulder complaints: hands on a raised surface or the forearm plank."

[dead_bug]
category = "core"
name.nl = "Dead bug"
name.en = "Dead bug"
aliases = ["dode kever"]
garmin = ["HIP_STABILITY/DEAD_BUG"]
area.nl = "diepe buikspieren, romp, heupbuigers"
area.en = "deep abdominals, trunk, hip flexors"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Armen en benen bewegen terwijl de onderrug stil blijft."
summary.en = "Move arms and legs while the lower back stays still."
steps.nl = [
  "Lig op je rug, armen recht omhoog, heupen en knieën in een hoek van 90 graden.",
  "Druk je onderrug licht tegen de mat en adem uit.",
  "Strek langzaam één arm achter je hoofd en het tegenovergestelde been vooruit, net boven de grond.",
  "Kom terug en wissel van kant.",
]
steps.en = [
  "Lie on your back, arms straight up, hips and knees at 90 degrees.",
  "Press your lower back gently into the mat and breathe out.",
  "Slowly reach one arm behind your head and the opposite leg forward, just above the floor.",
  "Return and switch sides.",
]
cue.nl = "Onderrug blijft op de mat."
cue.en = "Lower back stays on the mat."
mistakes.nl = ["Een holle rug als het been uitstrekt.", "Te snel bewegen.", "De adem inhouden."]
mistakes.en = ["Arching the back as the leg reaches out.", "Moving too fast.", "Holding your breath."]
lighter.nl = "Alleen de benen bewegen, of het been minder ver uitstrekken."
lighter.en = "Move only the legs, or reach the leg less far."
harder.nl = "Langzamer (3 s per kant), of een licht gewicht in de handen."
harder.en = "Slower (3 s per side), or a light weight in the hands."
careful.nl = "Rugklachten: een kleiner bereik zodat de onderrug zeker op de mat blijft."
careful.en = "Back complaints: a smaller range so the lower back surely stays on the mat."

[bird_dog]
category = "core"
name.nl = "Bird dog"
name.en = "Bird dog"
aliases = ["vogel-hond", "quadruped arm and leg reach"]
garmin = ["HYPEREXTENSION/BACK_EXTENSION_WITH_OPPOSITE_ARM_AND_LEG_REACH"]
area.nl = "rugstrekkers, bilspieren, diepe rompspieren"
area.en = "back extensors, glutes, deep trunk muscles"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een stil bekken terwijl arm en been tegelijk werken."
summary.en = "A still pelvis while an arm and a leg work together."
steps.nl = [
  "Sta op handen en knieën: handen onder je schouders, knieën onder je heupen.",
  "Strek tegelijk één arm vooruit en het tegenovergestelde been naar achteren.",
  "Houd 1 tot 2 s vast met je lijf als een tafelblad.",
  "Kom rustig terug en wissel van kant.",
]
steps.en = [
  "Kneel on hands and knees: hands under your shoulders, knees under your hips.",
  "Reach one arm forward and the opposite leg back at the same time.",
  "Hold 1 to 2 s with your back flat as a table top.",
  "Return slowly and switch sides.",
]
cue.nl = "Arm en been lang, bekken stil."
cue.en = "Arm and leg long, pelvis still."
mistakes.nl = ["Het been te hoog tillen, zodat de rug hol wordt.", "Het bekken dat opzij kantelt."]
mistakes.en = ["Lifting the leg too high, so the back arches.", "The pelvis tilting to the side."]
lighter.nl = "Alleen een arm of alleen een been."
lighter.en = "Only an arm or only a leg."
harder.nl = "Langer vasthouden, of elleboog en knie onder je lijf naar elkaar toe en weer uit."
harder.en = "Hold longer, or bring elbow and knee together under you and reach out again."
careful.nl = "Pols- of knieklachten: een kussen onder de knie of op je vuisten."
careful.en = "Wrist or knee complaints: a cushion under the knee, or on your fists."

[pallof_hold]
category = "core"
name.nl = "Pallof-hold met band"
name.en = "Pallof hold with band"
aliases = ["pallof-hold", "pallof hold", "pallof press"]
garmin_near = "CORE/CABLE_CORE_PRESS"
area.nl = "schuine buikspieren, diepe rompspieren (anti-rotatie)"
area.en = "obliques, deep trunk muscles (anti-rotation)"
equipment.nl = "elastische band, vast op borsthoogte"
equipment.en = "resistance band, anchored at chest height"
summary.nl = "Weerstand bieden tegen draaien: de romp houdt de lijn."
summary.en = "Resist twisting: the trunk holds its line."
steps.nl = [
  "Sta zijwaarts naast het anker van de band en houd de band met beide handen tegen je borst.",
  "Stap opzij tot de band goed trekt; voeten heupbreed, knieën licht gebogen.",
  "Duw je armen recht vooruit en houd ze stil voor je borstbeen.",
  "Houd vast, adem rustig, en doe daarna de andere kant.",
]
steps.en = [
  "Stand side-on to the band's anchor and hold the band against your chest with both hands.",
  "Step away until the band pulls well; feet hip width, knees slightly bent.",
  "Press your arms straight forward and keep them still in front of your breastbone.",
  "Hold, breathe calmly, then do the other side.",
]
cue.nl = "Laat de band je niet draaien."
cue.en = "Do not let the band turn you."
mistakes.nl = ["Meedraaien met de band.", "De schouders die omhoog trekken.", "Achterover leunen."]
mistakes.en = ["Turning with the band.", "Shoulders hitching up.", "Leaning back."]
lighter.nl = "Dichter bij het anker, of armen minder ver uitgestrekt."
lighter.en = "Closer to the anchor, or arms less far out."
harder.nl = "Verder van het anker, of in halfgeknielde stand."
harder.en = "Further from the anchor, or half-kneeling."
careful.nl = "Schouderklachten: armen dichter bij de borst houden."
careful.en = "Shoulder complaints: keep the arms closer to the chest."

[russian_twist]
category = "core"
name.nl = "Russian twist"
name.en = "Russian twist"
aliases = ["russische draai"]
garmin = ["CORE/RUSSIAN_TWIST"]
area.nl = "schuine buikspieren, romp"
area.en = "obliques, trunk"
equipment.nl = "matje, eventueel een licht gewicht"
equipment.en = "mat, optionally a light weight"
summary.nl = "Draaikracht in de romp, gecontroleerd."
summary.en = "Controlled rotational strength in the trunk."
steps.nl = [
  "Zit met gebogen knieën, hielen op de grond, en leun iets achterover met een lange rug.",
  "Houd je handen of een licht gewicht voor je borst.",
  "Draai je borst rustig naar links en dan naar rechts; elke kant telt.",
]
steps.en = [
  "Sit with knees bent, heels on the floor, and lean back slightly with a long spine.",
  "Hold your hands or a light weight in front of your chest.",
  "Turn your chest slowly to the left, then to the right; each side counts.",
]
cue.nl = "Draai vanuit je borst, rug lang."
cue.en = "Turn from your chest, spine long."
mistakes.nl = ["Een ronde rug.", "Alleen de armen bewegen.", "Te snel heen en weer zwaaien."]
mistakes.en = ["A rounded back.", "Moving only the arms.", "Swinging fast from side to side."]
lighter.nl = "Zonder gewicht, en minder ver achterover."
lighter.en = "No weight, and lean back less."
harder.nl = "Voeten van de grond, of een zwaarder gewicht."
harder.en = "Feet off the floor, or a heavier weight."
careful.nl = "Rugklachten: de lichte variant of een Pallof-hold in plaats van draaien onder belasting."
careful.en = "Back complaints: the easier version, or a Pallof hold instead of loaded twisting."

[hollow_rock]
category = "core"
name.nl = "Hollow rock"
name.en = "Hollow rock"
aliases = ["hollow hold", "holle houding"]
garmin = ["CRUNCH/HOLLOW_ROCK"]
area.nl = "buikspieren, heupbuigers"
area.en = "abdominals, hip flexors"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een gespannen, lange romp, zoals een hoge ligging in het water."
summary.en = "A tight, long trunk, like a high body position in the water."
steps.nl = [
  "Lig op je rug en druk je onderrug tegen de mat.",
  "Til armen (lang naast je oren), schouders en gestrekte benen een stukje op; je lijf is een flauwe banaan.",
  "Wieg klein heen en weer zonder dat de vorm verandert.",
]
steps.en = [
  "Lie on your back and press your lower back into the mat.",
  "Lift your arms (long beside your ears), shoulders and straight legs a little; your body is a shallow banana.",
  "Rock gently back and forth without the shape changing.",
]
cue.nl = "Onderrug op de mat, klein wiegen."
cue.en = "Lower back on the mat, small rocks."
mistakes.nl = ["De onderrug die loskomt.", "Te groot wiegen en de vorm kwijt."]
mistakes.en = ["The lower back lifting off.", "Rocking too big and losing the shape."]
lighter.nl = "Knieën gebogen, armen naast je lijf, of alleen vasthouden zonder wiegen."
lighter.en = "Knees bent, arms by your sides, or just hold without rocking."
harder.nl = "Langer, of armen en benen lager."
harder.en = "Longer, or arms and legs lower."
careful.nl = "Rug- of nekklachten: de lichte variant, hoofd op de mat."
careful.en = "Back or neck complaints: the easier version, head on the mat."

[flutter_kicks]
category = "core"
name.nl = "Fladderen op de rug"
name.en = "Flutter kicks"
aliases = ["fladderen", "flutter kick"]
garmin = ["CRUNCH/FLUTTER_KICKS"]
area.nl = "onderbuik, heupbuigers"
area.en = "lower abdominals, hip flexors"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een stille romp onder een snelle beenslag, zoals bij zwemmen."
summary.en = "A still trunk under a quick kick, as in swimming."
steps.nl = [
  "Lig op je rug, handen naast of licht onder je billen.",
  "Druk je onderrug tegen de mat en til je gestrekte benen een stukje op.",
  "Maak kleine, snelle op-en-neerbewegingen vanuit de heup.",
]
steps.en = [
  "Lie on your back, hands beside or slightly under your hips.",
  "Press your lower back into the mat and lift your straight legs a little.",
  "Make small, quick up-and-down kicks from the hip.",
]
cue.nl = "Onderrug op de mat, kleine slag vanuit de heup."
cue.en = "Lower back on the mat, small kicks from the hip."
mistakes.nl = ["Een holle onderrug.", "Grote, trage bewegingen vanuit de knie."]
mistakes.en = ["An arched lower back.", "Big, slow movements from the knee."]
lighter.nl = "Benen hoger, of korter."
lighter.en = "Legs higher, or shorter."
harder.nl = "Benen lager, of langer."
harder.en = "Legs lower, or longer."
careful.nl = "Rug- of liesklachten: benen hoger en korter; stop als de onderrug loskomt."
careful.en = "Back or groin complaints: legs higher and shorter; stop when the lower back lifts."

[superman]
category = "core"
name.nl = "Superman"
name.en = "Superman"
aliases = ["superman op de buik", "superman from floor"]
garmin = ["HYPEREXTENSION/SUPERMAN_FROM_FLOOR"]
area.nl = "rugstrekkers, bilspieren, achterkant schouders"
area.en = "back extensors, glutes, back of the shoulders"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "De achterkant van het lijf sterk, voor houding en ligging."
summary.en = "A strong back of the body, for posture and body position."
steps.nl = [
  "Lig op je buik met armen lang vooruit en benen gestrekt.",
  "Til armen, borst en benen een paar centimeter op; je blik blijft op de mat.",
  "Houd 1 tot 2 s vast en zak rustig.",
]
steps.en = [
  "Lie on your front with arms reaching forward and legs straight.",
  "Lift arms, chest and legs a few centimetres; your eyes stay on the mat.",
  "Hold 1 to 2 s and lower slowly.",
]
cue.nl = "Een paar centimeter is genoeg; kijk naar de mat."
cue.en = "A few centimetres is enough; look at the mat."
mistakes.nl = ["Zo hoog mogelijk komen en de onderrug knellen.", "Het hoofd in de nek."]
mistakes.en = ["Lifting as high as possible and pinching the lower back.", "Tipping the head back."]
lighter.nl = "Alleen de armen, of alleen de benen."
lighter.en = "Only the arms, or only the legs."
harder.nl = "Langer vasthouden, of armen in een Y en zwemmend bewegen."
harder.en = "Hold longer, or arms in a Y with a swimming motion."
careful.nl = "Rugklachten: kleiner bereik, of de bird dog in plaats daarvan."
careful.en = "Back complaints: a smaller range, or the bird dog instead."

[glute_bridge]
category = "core"
name.nl = "Heupbrug"
name.en = "Glute bridge"
aliases = ["bilbrug", "hip raise", "bridge"]
garmin = ["HIP_RAISE/HIP_RAISE"]
area.nl = "bilspieren, hamstrings"
area.en = "glutes, hamstrings"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Bilspieren aanzetten en de heup leren strekken."
summary.en = "Wake up the glutes and learn to extend the hip."
steps.nl = [
  "Lig op je rug, knieën gebogen, voeten heupbreed plat op de mat.",
  "Druk door je hielen en til je heupen tot schouders, heupen en knieën één lijn zijn.",
  "Knijp boven je billen samen, houd even vast en zak rustig.",
]
steps.en = [
  "Lie on your back, knees bent, feet flat and hip width on the mat.",
  "Push through your heels and lift your hips until shoulders, hips and knees are in line.",
  "Squeeze your glutes at the top, hold briefly and lower slowly.",
]
cue.nl = "Druk door de hielen, bekken recht."
cue.en = "Push through the heels, pelvis level."
mistakes.nl = ["Een holle onderrug boven.", "Knieën die naar binnen vallen."]
mistakes.en = ["Arching the lower back at the top.", "Knees falling inwards."]
lighter.nl = "Een kleiner bereik."
lighter.en = "A smaller range."
harder.nl = "Een miniband boven de knieën, op één been, of een hip thrust."
harder.en = "A mini band above the knees, on one leg, or a hip thrust."
careful.nl = "Hamstringkramp: voeten iets dichter bij je billen."
careful.en = "Hamstring cramp: feet a little closer to your hips."
kb = ["STR-4"]

[single_leg_glute_bridge]
category = "core"
name.nl = "Heupbrug op een been"
name.en = "Single-leg glute bridge"
aliases = ["heupbrug op één been", "single leg hip raise"]
garmin = ["HIP_RAISE/SINGLE_LEG_HIP_RAISE"]
area.nl = "bilspieren, hamstrings, heupstabiliteit"
area.en = "glutes, hamstrings, hip stability"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Heupstrekking per been, met een bekken dat recht blijft."
summary.en = "Hip extension per leg, with a pelvis that stays level."
steps.nl = [
  "Lig op je rug met één voet plat op de mat en het andere been gestrekt of de knie naar je borst.",
  "Druk door de hiel van het standbeen en til je heupen op.",
  "Houd je bekken recht, zak rustig en doe alle herhalingen voor je wisselt.",
]
steps.en = [
  "Lie on your back with one foot flat on the mat and the other leg straight or its knee to your chest.",
  "Push through the heel of the working leg and lift your hips.",
  "Keep your pelvis level, lower slowly and do all reps before you switch.",
]
cue.nl = "Bekken zakt niet weg aan de vrije kant."
cue.en = "The pelvis does not drop on the free side."
mistakes.nl = ["Het bekken dat kantelt.", "Duwen met de tenen.", "Een holle onderrug."]
mistakes.en = ["The pelvis tilting.", "Pushing through the toes.", "An arched lower back."]
lighter.nl = "Heupbrug op twee benen, of het vrije been licht op de grond."
lighter.en = "A two-leg bridge, or the free foot resting lightly on the floor."
harder.nl = "Schouders op een bank, of 2 s boven vasthouden."
harder.en = "Shoulders on a bench, or a 2 s hold at the top."
careful.nl = "Hamstringklachten: kleiner bereik en de voet dichterbij."
careful.en = "Hamstring complaints: a smaller range and the foot closer in."

[marching_glute_bridge]
category = "core"
name.nl = "Heupbrug met marcheren"
name.en = "Marching glute bridge"
aliases = ["marching hip raise", "marcheren in heupbrug"]
garmin = ["HIP_RAISE/MARCHING_HIP_RAISE"]
area.nl = "bilspieren, diepe rompspieren, heupstabiliteit"
area.en = "glutes, deep trunk muscles, hip stability"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Het bekken stil houden terwijl de benen wisselen, zoals bij lopen."
summary.en = "Keep the pelvis still while the legs alternate, as in running."
steps.nl = [
  "Kom in een heupbrug: voeten heupbreed, heupen omhoog.",
  "Til één knie op tot boven je heup, zonder dat je heupen zakken of kantelen.",
  "Zet de voet terug en wissel; elke knie telt.",
]
steps.en = [
  "Get into a glute bridge: feet hip width, hips up.",
  "Lift one knee up over your hip without your hips dropping or tilting.",
  "Put the foot back and switch; each knee counts.",
]
cue.nl = "Bekken blijft hoog en recht."
cue.en = "Pelvis stays high and level."
mistakes.nl = ["De heup zakt aan de kant van het opgetilde been.", "Snel marcheren."]
mistakes.en = ["The hip dropping on the side of the lifted leg.", "Marching fast."]
lighter.nl = "Alleen de hiel een paar centimeter optillen."
lighter.en = "Lift only the heel a few centimetres."
harder.nl = "Langzamer, of 2 s met de knie boven."
harder.en = "Slower, or 2 s with the knee up."
careful.nl = "Rugklachten: houd de ribben laag en het bereik klein."
careful.en = "Back complaints: keep the ribs down and the range small."

[clamshell]
category = "core"
name.nl = "Clamshell met miniband"
name.en = "Clamshell with mini band"
aliases = ["clamshell", "schelp"]
garmin = ["BANDED_EXERCISES/CLAM_SHELLS"]
area.nl = "zijkant van de bil (heupabductoren en buitenwaartse draaiers)"
area.en = "side of the glute (hip abductors and outward rotators)"
equipment.nl = "matje, miniband"
equipment.en = "mat, mini band"
summary.nl = "De zijkant van de bil sterk, zodat de knie recht blijft bij de landing."
summary.en = "A strong side of the glute, so the knee stays in line on landing."
steps.nl = [
  "Lig op je zij met de miniband boven je knieën, heupen en knieën licht gebogen, voeten op elkaar.",
  "Til de bovenste knie op zonder dat je bekken naar achteren rolt.",
  "Zak rustig terug; doe alle herhalingen en wissel dan.",
]
steps.en = [
  "Lie on your side with the mini band above your knees, hips and knees slightly bent, feet together.",
  "Lift the top knee without your pelvis rolling back.",
  "Lower slowly; do all reps, then switch.",
]
cue.nl = "Voeten tegen elkaar, bekken rolt niet terug."
cue.en = "Feet together, pelvis does not roll back."
mistakes.nl = ["Het bekken dat naar achteren draait.", "De knie te hoog en snel optillen."]
mistakes.en = ["The pelvis rolling back.", "Lifting the knee too high and fast."]
lighter.nl = "Zonder band."
lighter.en = "Without the band."
harder.nl = "Een zwaardere band, of 2 s boven vasthouden."
harder.en = "A heavier band, or a 2 s hold at the top."
careful.nl = "Heupklachten aan de zijkant: zonder band en een kleiner bereik."
careful.en = "Pain at the side of the hip: no band and a smaller range."

[side_lying_leg_raise]
category = "core"
name.nl = "Been heffen in zijlig"
name.en = "Side-lying leg raise"
aliases = ["zijwaarts been heffen", "side lying leg raise"]
garmin = ["HIP_STABILITY/SIDE_LYING_LEG_RAISE"]
area.nl = "zijkant van de bil (middelste bilspier)"
area.en = "side of the glute (gluteus medius)"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een sterke middelste bilspier voor een bekken dat niet wegzakt."
summary.en = "A strong gluteus medius for a pelvis that does not drop."
steps.nl = [
  "Lig op je zij in één lijn, onderste knie licht gebogen voor balans.",
  "Til het bovenste, gestrekte been schuin omhoog, tenen naar voren, been iets achter je romp.",
  "Zak rustig; doe alle herhalingen en wissel dan.",
]
steps.en = [
  "Lie on your side in one line, lower knee slightly bent for balance.",
  "Lift the straight top leg up and slightly back, toes facing forward, leg a little behind your trunk.",
  "Lower slowly; do all reps, then switch.",
]
cue.nl = "Tenen naar voren, been iets achter de romp."
cue.en = "Toes forward, leg slightly behind the trunk."
mistakes.nl = ["De tenen naar het plafond draaien.", "Het been naar voren laten komen.", "Te hoog tillen en meekantelen."]
mistakes.en = ["Turning the toes to the ceiling.", "Letting the leg drift forward.", "Lifting too high and tilting along."]
lighter.nl = "Een kleiner bereik."
lighter.en = "A smaller range."
harder.nl = "Een miniband om de enkels, of 2 s boven vasthouden."
harder.en = "A mini band around the ankles, or a 2 s hold at the top."
careful.nl = "Heupklachten aan de zijkant: zonder band en rustig."
careful.en = "Pain at the side of the hip: no band and slow."

[lateral_band_walk]
category = "core"
name.nl = "Zijwaarts stappen met miniband"
name.en = "Lateral band walk"
aliases = ["zijwaarts stappen", "band walk", "monster walk"]
garmin = ["BANDED_EXERCISES/LATERAL_BAND_WALKS"]
area.nl = "zijkant van de bil, heupstabiliteit"
area.en = "side of the glute, hip stability"
equipment.nl = "miniband"
equipment.en = "mini band"
summary.nl = "De bil aan de zijkant laten werken in een staande houding."
summary.en = "Work the side of the glute in a standing position."
steps.nl = [
  "Zet de miniband boven je knieën of om je enkels en sta heupbreed, licht door de knieën.",
  "Stap opzij met één voet en zet de andere er rustig achteraan, zonder dat de band slap wordt.",
  "Tel de stappen naar één kant en loop dan terug.",
]
steps.en = [
  "Place the mini band above your knees or around your ankles and stand hip width, knees slightly bent.",
  "Step sideways with one foot and bring the other after it slowly, keeping tension on the band.",
  "Count the steps one way, then walk back.",
]
cue.nl = "Knieën naar buiten, romp stil."
cue.en = "Knees out, trunk still."
mistakes.nl = ["Knieën die naar binnen vallen.", "Zwaaien met de romp.", "De voeten tegen elkaar laten tikken."]
mistakes.en = ["Knees caving in.", "Swaying the trunk.", "Letting the feet click together."]
lighter.nl = "Een lichtere band, boven de knieën."
lighter.en = "A lighter band, above the knees."
harder.nl = "Een zwaardere band om de enkels, of dieper door de knieën."
harder.en = "A heavier band around the ankles, or a deeper knee bend."
careful.nl = "Knieklachten: band boven de knieën en minder diep."
careful.en = "Knee complaints: band above the knees and less depth."

[single_leg_balance]
category = "core"
name.nl = "Op één been staan"
name.en = "Single-leg balance"
aliases = ["balans op een been", "stand on one leg", "single leg stance"]
garmin_near = "POSE/TREE"
area.nl = "enkel, voet, heupstabiliteit"
area.en = "ankle, foot, hip stability"
equipment.nl = "geen; een muur binnen bereik"
equipment.en = "none; a wall within reach"
summary.nl = "Balans en een stabiele enkel en heup, de basis van elke landing."
summary.en = "Balance and a stable ankle and hip, the base of every landing."
steps.nl = [
  "Sta op één been met de knie licht gebogen; een muur binnen bereik.",
  "Houd je bekken recht en je knie boven je voet.",
  "Houd de tijd vast; lukt dat rustig, doe dan je ogen dicht.",
  "Wissel van been.",
]
steps.en = [
  "Stand on one leg with the knee slightly bent; a wall within reach.",
  "Keep your pelvis level and your knee over your foot.",
  "Hold for the time; once that is easy, close your eyes.",
  "Switch legs.",
]
cue.nl = "Bekken recht, knie boven de voet."
cue.en = "Pelvis level, knee over the foot."
mistakes.nl = ["De heup die opzij uitzakt.", "Een gestrekte knie op slot."]
mistakes.en = ["The hip sagging out to the side.", "A locked, straight knee."]
lighter.nl = "Met een vinger tegen de muur."
lighter.en = "With a finger on the wall."
harder.nl = "Ogen dicht, op een kussen, of met kleine reikbewegingen van het vrije been."
harder.en = "Eyes closed, on a cushion, or with small reaches of the free leg."
careful.nl = "Na een enkelverzwikking: begin met steun en bouw rustig op."
careful.en = "After an ankle sprain: start with support and build up gradually."
kb = ["STR-3"]
```
