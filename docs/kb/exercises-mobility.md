# Oefeningenbibliotheek: mobiliteit

## Wat dit is
De rekoefeningen en houdingen die een mobiliteitssessie kan noemen, elk met hoe je haar doet,
het aandachtspunt, veelgemaakte fouten, een lichtere en een zwaardere variant en wanneer je
voorzichtig bent. De vorm van een oefening staat in `exercises-strength`. Hoeveel, wanneer en
waarom staat in `mobility-method`, de onderbouwing in `evidence-mobility`: rustig tot lichte
spanning, nooit pijn (MOB-5); lange houdingen en PNF na of los van harde training (MOB-2).
PNF betekent hier: 5 s licht aanspannen tegen de rek in, ontspannen, uitademen en iets dieper.
"Voorzichtig" is een signaal, geen verbod: bij een klacht past de coach de oefening aan volgens
`injury-method`.

```toml
[stretch_90_90]
category = "mobility"
name.nl = "90/90-heup"
name.en = "90/90 hip stretch"
aliases = ["90/90", "90/90 met pnf", "90-90 heup"]
garmin = ["WARM_UP/STRETCH_90_90"]
area.nl = "heup: binnen- en buitenwaarts draaien, bilspieren"
area.en = "hip: inward and outward rotation, glutes"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Draairuimte in beide heupen tegelijk, voor een vrije pas."
summary.en = "Rotation in both hips at once, for a free stride."
steps.nl = [
  "Zit op de mat met je voorste been voor je en je achterste been opzij, beide knieën in een hoek van ongeveer 90 graden.",
  "Zet je handen achter je of naast je en kom met je borst hoog rechtop.",
  "Kantel rustig vanuit de heup over je voorste scheenbeen tot je lichte spanning in de bil voelt.",
  "Houd vast en adem door; draai dan de knieën naar de andere kant en doe de andere zijde.",
]
steps.en = [
  "Sit on the mat with your front leg in front and your back leg to the side, both knees at about 90 degrees.",
  "Place your hands behind or beside you and sit tall with your chest up.",
  "Tilt slowly from the hip over your front shin until you feel light tension in the glute.",
  "Hold and keep breathing; then turn the knees to the other side and do the other side.",
]
cue.nl = "Borst hoog, kantel vanuit de heup."
cue.en = "Chest up, tilt from the hip."
mistakes.nl = ["De rug krommen om verder te komen.", "Op één bil hangen in plaats van beide zitbotten op de mat."]
mistakes.en = ["Rounding the back to get further.", "Sinking onto one hip instead of both sit bones on the mat."]
lighter.nl = "Handen achter je op de mat, of een kussen onder je billen."
lighter.en = "Hands behind you on the mat, or a cushion under your hips."
harder.nl = "Zonder handen rechtop, of met PNF: 5 s de voorste knie in de mat drukken, ontspannen en iets dieper."
harder.en = "Upright without hands, or with PNF: press the front knee into the mat for 5 s, relax and go slightly deeper."
careful.nl = "Knie- of liesklachten: een kleinere hoek in de knieën; houd het op lichte spanning. PNF na of los van harde training."
careful.en = "Knee or groin complaints: a smaller knee angle; keep it to light tension. PNF after or apart from hard training."
kb = ["MOB-2", "MOB-5"]

[half_kneeling_hip_flexor]
category = "mobility"
name.nl = "Heupbuiger in halfgeknielde stand"
name.en = "Half-kneeling hip flexor stretch"
aliases = ["heupbuiger in uitvalspas", "heupbuiger", "hip flexor stretch"]
garmin = ["WARM_UP/STRETCH_LUNGING_HIP_FLEXOR"]
area.nl = "heupbuigers aan de voorkant van de heup"
area.en = "hip flexors at the front of the hip"
equipment.nl = "matje of een kussen onder de knie"
equipment.en = "mat or a cushion under the knee"
summary.nl = "Ruimte in de heupstrekking voor de afzet bij lopen en een open houding op de fiets."
summary.en = "Hip extension range for the running push-off and an open position on the bike."
steps.nl = [
  "Kniel op één knie met de andere voet voor je, beide knieën in een hoek van ongeveer 90 graden.",
  "Span de bil van het knielende been aan en kantel je bekken licht naar achteren.",
  "Schuif je heup rustig naar voren tot je de rek aan de voorkant van de heup voelt.",
  "Houd vast en adem door; wissel dan van kant.",
]
steps.en = [
  "Kneel on one knee with the other foot in front, both knees at about 90 degrees.",
  "Squeeze the glute of the kneeling leg and tilt your pelvis slightly back.",
  "Shift your hip slowly forward until you feel the stretch at the front of the hip.",
  "Hold and keep breathing; then switch sides.",
]
cue.nl = "Bil aan, bekken recht, een kleine schuif is genoeg."
cue.en = "Glute on, pelvis level, a small shift is enough."
mistakes.nl = ["Een holle onderrug in plaats van rek in de heup.", "Ver naar voren hangen zonder de bil aan te spannen."]
mistakes.en = ["Arching the lower back instead of stretching the hip.", "Lunging far forward without squeezing the glute."]
lighter.nl = "Een kleinere pas, of staand met de achterste voet op de grond."
lighter.en = "A shorter step, or standing with the back foot on the floor."
harder.nl = "De arm van de knielende kant omhoog en licht opzij."
harder.en = "Raise the arm on the kneeling side and lean slightly away."
careful.nl = "Knieklachten: een dik kussen onder de knie. Liesklachten: alleen lichte spanning."
careful.en = "Knee complaints: a thick cushion under the knee. Groin complaints: light tension only."
kb = ["MOB-5"]

[hip_flexor_quad_stretch]
category = "mobility"
name.nl = "Heupbuiger en bovenbeen"
name.en = "Hip flexor and quad stretch"
aliases = ["heupbuiger en quadriceps", "couch stretch"]
garmin = ["WARM_UP/STRETCH_HIP_FLEXOR_AND_QUAD"]
area.nl = "heupbuigers en voorkant van het bovenbeen"
area.en = "hip flexors and front of the thigh"
equipment.nl = "matje, een muur of bank"
equipment.en = "mat, a wall or bench"
summary.nl = "Rek voor de voorkant van heup en dij, die op de fiets lang gebogen staan."
summary.en = "A stretch for the front of the hip and thigh, which stay bent long on the bike."
steps.nl = [
  "Kniel in halfgeknielde stand en pak de enkel van het knielende been, of leg de voet tegen een bank.",
  "Span de bil van dat been aan en houd je bekken recht.",
  "Trek de hiel rustig naar je bil tot je rek in dij en heup voelt.",
  "Houd vast en adem door; wissel dan van kant.",
]
steps.en = [
  "Half-kneel and hold the ankle of the kneeling leg, or rest the foot against a bench.",
  "Squeeze the glute of that leg and keep your pelvis level.",
  "Draw the heel gently towards your glute until you feel the stretch in thigh and hip.",
  "Hold and keep breathing; then switch sides.",
]
cue.nl = "Bil aan, niet hol in de rug."
cue.en = "Glute on, no arch in the back."
mistakes.nl = ["De rug hol trekken.", "Te ver doortrekken aan de enkel."]
mistakes.en = ["Arching the back.", "Pulling too hard on the ankle."]
lighter.nl = "Liggend op je zij en de hiel naar je bil, of met een band om de voet."
lighter.en = "Lying on your side, heel to glute, or with a band around the foot."
harder.nl = "Romp rechter op, met de voet hoger tegen de bank."
harder.en = "Trunk more upright, with the foot higher on the bench."
careful.nl = "Knieklachten: kleinere kniebuiging en een kussen onder de knie."
careful.en = "Knee complaints: less knee bend and a cushion under the knee."

[pigeon]
category = "mobility"
name.nl = "Duif"
name.en = "Pigeon"
aliases = ["duifhouding", "pigeon pose"]
garmin = ["WARM_UP/STRETCH_PIGEON_POSE"]
area.nl = "bilspieren, buitenwaartse heupdraaiers"
area.en = "glutes, outward hip rotators"
equipment.nl = "matje, eventueel een kussen"
equipment.en = "mat, optionally a cushion"
summary.nl = "Rek diep in de bil, voor heupen die stijf zijn van lopen en fietsen."
summary.en = "A deep glute stretch for hips stiff from running and cycling."
steps.nl = [
  "Begin op handen en knieën en breng één knie naar voren achter je pols, het scheenbeen schuin voor je.",
  "Schuif het andere been gestrekt naar achteren.",
  "Houd je heupen recht naar de mat en zak rustig met je romp naar voren.",
  "Houd vast, adem uit bij het zakken, en wissel van kant.",
]
steps.en = [
  "Start on hands and knees and bring one knee forward behind your wrist, the shin angled in front of you.",
  "Slide the other leg straight back.",
  "Keep your hips square to the mat and lower your trunk forward slowly.",
  "Hold, breathe out as you sink, then switch sides.",
]
cue.nl = "Heupen recht naar de mat, rustig uitademen."
cue.en = "Hips square to the mat, breathe out slowly."
mistakes.nl = ["Opzij vallen op de bil van het voorste been.", "Doorrekken met een pijnlijke knie."]
mistakes.en = ["Falling onto the hip of the front leg.", "Pushing on with a painful knee."]
lighter.nl = "Een kussen onder de bil van het voorste been, of de figuur-4 op je rug."
lighter.en = "A cushion under the hip of the front leg, or the figure-4 on your back."
harder.nl = "Het scheenbeen meer dwars, of romp lager naar de mat."
harder.en = "The shin more across, or the trunk lower to the mat."
careful.nl = "Knieklachten: kies de figuur-4 op je rug; de duif zet de knie onder draaispanning."
careful.en = "Knee complaints: choose the figure-4 on your back; the pigeon puts the knee under twisting strain."

[hamstring_band]
category = "mobility"
name.nl = "Hamstring met band"
name.en = "Hamstring stretch with band"
aliases = ["hamstring liggend", "lying hamstring stretch"]
garmin = ["WARM_UP/STRETCH_HAMSTRING"]
area.nl = "achterkant van het bovenbeen"
area.en = "back of the thigh"
equipment.nl = "matje, band of handdoek"
equipment.en = "mat, band or towel"
summary.nl = "Rek voor de hamstrings, liggend met een rustige rug."
summary.en = "A hamstring stretch lying down, with a relaxed back."
steps.nl = [
  "Lig op je rug en leg een band om de bal van één voet.",
  "Til dat been op met de knie licht gebogen; het andere been ligt lang of gebogen.",
  "Trek het been rustig naar je toe tot je lichte spanning achter in de dij voelt.",
  "Houd vast en adem door; wissel dan van been.",
]
steps.en = [
  "Lie on your back and loop a band around the ball of one foot.",
  "Lift that leg with the knee slightly bent; the other leg lies long or bent.",
  "Draw the leg gently towards you until you feel light tension at the back of the thigh.",
  "Hold and keep breathing; then switch legs.",
]
cue.nl = "Knie licht gebogen, rug lang op de mat."
cue.en = "Knee slightly bent, back long on the mat."
mistakes.nl = ["Hard trekken aan de band.", "De heup van de mat laten komen."]
mistakes.en = ["Pulling hard on the band.", "Letting the hip lift off the mat."]
lighter.nl = "Knie meer gebogen."
lighter.en = "Knee more bent."
harder.nl = "Knie meer gestrekt, of met PNF: 5 s de hiel licht in de band duwen, ontspannen en iets verder."
harder.en = "Knee straighter, or with PNF: press the heel into the band for 5 s, relax and go slightly further."
careful.nl = "Tintelingen of pijn die naar het been uitstraalt: stoppen (zenuwspanning); minder ver en de voet niet optrekken."
careful.en = "Tingling or pain spreading down the leg: stop (nerve tension); go less far and do not pull the foot up."
kb = ["MOB-5"]

[standing_hamstring]
category = "mobility"
name.nl = "Hamstring staand, hiel op een verhoging"
name.en = "Standing hamstring stretch, heel raised"
aliases = ["hamstring staand", "standing hamstring stretch"]
garmin = ["WARM_UP/STANDING_HAMSTRING_STRETCH"]
area.nl = "achterkant van het bovenbeen"
area.en = "back of the thigh"
equipment.nl = "een traptree, bank of stoep"
equipment.en = "a step, bench or kerb"
summary.nl = "Hamstringrek die je overal staand kunt doen."
summary.en = "A hamstring stretch you can do standing, anywhere."
steps.nl = [
  "Zet één hiel op een lage verhoging, been gestrekt maar niet op slot, tenen omhoog.",
  "Houd je rug lang en je handen op je heupen.",
  "Kantel vanuit de heup naar voren tot je spanning achter in de dij voelt.",
  "Houd vast en adem door; wissel dan van been.",
]
steps.en = [
  "Place one heel on a low raised surface, leg straight but not locked, toes up.",
  "Keep your back long and your hands on your hips.",
  "Tilt forward from the hip until you feel tension at the back of the thigh.",
  "Hold and keep breathing; then switch legs.",
]
cue.nl = "Rug lang, kantel vanuit de heup."
cue.en = "Back long, tilt from the hip."
mistakes.nl = ["De rug krommen om met je handen bij de voet te komen.", "Een te hoge verhoging."]
mistakes.en = ["Rounding the back to reach the foot with your hands.", "Too high a surface."]
lighter.nl = "Lagere verhoging, knie licht gebogen."
lighter.en = "A lower surface, knee slightly bent."
harder.nl = "Hogere verhoging."
harder.en = "A higher surface."
careful.nl = "Uitstralende pijn of tintelingen: stoppen en minder ver."
careful.en = "Spreading pain or tingling: stop and go less far."
kb = ["MOB-5"]

[calf_wall_stretch]
category = "mobility"
name.nl = "Kuit tegen de muur"
name.en = "Calf stretch against the wall"
aliases = ["kuitrek", "kuit met gebogen knie", "kuit met gebogen knie en pnf", "calf stretch"]
garmin = ["WARM_UP/STRETCH_CALF"]
area.nl = "kuit: gestrekte knie de buitenste kuitspier, gebogen knie de diepe kuitspier"
area.en = "calf: straight knee the outer calf muscle, bent knee the deep calf muscle"
equipment.nl = "een muur"
equipment.en = "a wall"
summary.nl = "Rek voor beide kuitspieren, voor de enkelruimte die de pas vraagt."
summary.en = "A stretch for both calf muscles, for the ankle range the stride needs."
steps.nl = [
  "Sta voor een muur met je handen ertegen en zet één voet een grote pas naar achteren.",
  "Houd de achterste hiel op de grond en de tenen recht naar voren.",
  "Gestrekte knie: buig de voorste knie en schuif je heup naar de muur. Gebogen knie: buig ook de achterste knie.",
  "Houd vast en adem door; wissel dan van been.",
]
steps.en = [
  "Stand facing a wall with your hands on it and step one foot a long way back.",
  "Keep the back heel down and the toes pointing straight ahead.",
  "Straight knee: bend the front knee and move your hips towards the wall. Bent knee: bend the back knee too.",
  "Hold and keep breathing; then switch legs.",
]
cue.nl = "Hiel blijft neer, tenen recht vooruit."
cue.en = "Heel stays down, toes straight ahead."
mistakes.nl = ["De hiel die loskomt.", "De voet die naar buiten draait."]
mistakes.en = ["The heel lifting.", "The foot turning out."]
lighter.nl = "Een kleinere pas."
lighter.en = "A shorter step."
harder.nl = "Een grotere pas, of met PNF: 5 s de bal van de voet in de grond drukken, ontspannen en iets verder."
harder.en = "A longer step, or with PNF: press the ball of the foot into the floor for 5 s, relax and go slightly further."
careful.nl = "Achillesklachten: rustig en alleen lichte spanning; lange houdingen vlak voor een harde training liever niet."
careful.en = "Achilles complaints: gently and light tension only; avoid long holds right before a hard session."
kb = ["MOB-2", "MOB-5"]

[knee_to_wall]
category = "mobility"
name.nl = "Knie naar de muur"
name.en = "Knee to wall"
aliases = ["enkel met band", "enkelmobilisatie met band", "ankle dorsiflexion with band"]
garmin = ["WARM_UP/ANKLE_DORSIFLEXION_WITH_BAND"]
area.nl = "enkel: de voet naar het scheenbeen buigen"
area.en = "ankle: bending the foot up towards the shin"
equipment.nl = "een muur; eventueel een band"
equipment.en = "a wall; optionally a band"
summary.nl = "Meer ruimte in de enkel, zodat de knie over de tenen kan bij squat en pas."
summary.en = "More ankle range, so the knee can travel over the toes in a squat and the stride."
steps.nl = [
  "Sta in halve uitvalspas met de voorste voet een handbreedte van de muur.",
  "Duw de knie rustig naar voren, over de tweede teen, richting de muur.",
  "Houd de hiel op de grond; tik de muur aan of kom zo ver als het gaat en kom terug.",
  "Met een band: lus om je enkel en trek naar achteren, zodat het gewricht vrij beweegt.",
]
steps.en = [
  "Stand in a half lunge with the front foot a hand's width from the wall.",
  "Drive the knee slowly forward, over the second toe, towards the wall.",
  "Keep the heel down; touch the wall or go as far as you can and return.",
  "With a band: loop it around your ankle and anchor it behind you, so the joint glides freely.",
]
cue.nl = "Knie over de tenen naar voren, hiel blijft neer."
cue.en = "Knee forward over the toes, heel stays down."
mistakes.nl = ["De hiel die loskomt.", "De knie die naar binnen valt."]
mistakes.en = ["The heel lifting.", "The knee caving inwards."]
lighter.nl = "Voet dichter bij de muur."
lighter.en = "Foot closer to the wall."
harder.nl = "Voet verder van de muur, of 2 s voorin vasthouden."
harder.en = "Foot further from the wall, or a 2 s hold forward."
careful.nl = "Een knellend gevoel voor in de enkel: kleiner bereik; komt het terug, laten beoordelen."
careful.en = "A pinching feeling at the front of the ankle: a smaller range; if it keeps coming back, have it checked."
kb = ["MOB-5"]

[foam_roll_calf]
category = "mobility"
name.nl = "Foamroller kuit"
name.en = "Foam roll calf"
aliases = ["kuit rollen", "foam roll calves"]
garmin_near = "WARM_UP/STRETCH_CALF"
area.nl = "kuit"
area.en = "calf"
equipment.nl = "foamroller, matje"
equipment.en = "foam roller, mat"
summary.nl = "Een los gevoel in de kuit, als warming-up of voor het gevoel."
summary.en = "A loose feeling in the calf, as a warm-up or for comfort."
steps.nl = [
  "Zit op de mat met één kuit op de roller, handen achter je.",
  "Til je billen iets op en rol langzaam van enkel tot knie.",
  "Blijf even stil op een gevoelige plek en draai de voet rustig rond.",
  "Wissel van been.",
]
steps.en = [
  "Sit on the mat with one calf on the roller, hands behind you.",
  "Lift your hips a little and roll slowly from ankle to knee.",
  "Pause on a tender spot and circle the foot slowly.",
  "Switch legs.",
]
cue.nl = "Langzaam rollen; gevoelig mag, pijnlijk niet."
cue.en = "Roll slowly; tender is fine, painful is not."
mistakes.nl = ["Snel heen en weer rollen.", "Over de achillespees of de knieholte rollen."]
mistakes.en = ["Rolling fast back and forth.", "Rolling over the Achilles tendon or the back of the knee."]
lighter.nl = "Beide kuiten tegelijk op de roller."
lighter.en = "Both calves on the roller at once."
harder.nl = "Het andere been over de kuit gekruist."
harder.en = "The other leg crossed over the calf."
careful.nl = "Rollen voelt goed maar geeft geen extra enkelruimte. Een rode, warme of gezwollen kuit niet rollen: laten beoordelen."
careful.en = "Rolling feels good but adds no ankle range. Do not roll a red, warm or swollen calf: have it checked."
kb = ["MOB-3"]

[foam_roll_upper_back]
category = "mobility"
name.nl = "Foamroller bovenrug"
name.en = "Foam roll upper back"
aliases = ["foamroller bovenrug in strekking", "bovenrug rollen", "thoracic foam roll"]
garmin = ["WARM_UP/BACK_ROLL_FOAM_ROLLER"]
area.nl = "bovenrug"
area.en = "upper back"
equipment.nl = "foamroller, matje"
equipment.en = "foam roller, mat"
summary.nl = "De bovenrug los en in strekking, voor houding op de fiets en de zwemslag."
summary.en = "Loosen the upper back into extension, for posture on the bike and the swim stroke."
steps.nl = [
  "Lig met je bovenrug dwars op de roller, voeten plat, armen gekruist voor je borst of handen achter je hoofd.",
  "Til je billen iets op en rol rustig van de schouderbladen tot halverwege de rug.",
  "In strekking: blijf op één plek, ondersteun je hoofd en laat je bovenrug over de roller zakken; adem uit.",
]
steps.en = [
  "Lie with your upper back across the roller, feet flat, arms crossed over your chest or hands behind your head.",
  "Lift your hips a little and roll slowly from the shoulder blades to the middle of the back.",
  "Into extension: stay on one spot, support your head and let your upper back drape over the roller; breathe out.",
]
cue.nl = "Alleen de bovenrug, niet de onderrug."
cue.en = "Upper back only, not the lower back."
mistakes.nl = ["Doorrollen tot in de onderrug.", "Het hoofd achterover laten hangen."]
mistakes.en = ["Rolling down into the lower back.", "Letting the head hang back."]
lighter.nl = "Billen op de grond en alleen in strekking op twee of drie plekken."
lighter.en = "Hips on the floor and extension at two or three spots only."
harder.nl = "Armen boven je hoofd gestrekt tijdens de strekking."
harder.en = "Arms straight overhead during the extension."
careful.nl = "Nek- of rugklachten, of botontkalking: liever de kat-koe of het open boek."
careful.en = "Neck or back complaints, or osteoporosis: prefer the cat-cow or the open book."

[cat_cow]
category = "mobility"
name.nl = "Kat-koe"
name.en = "Cat-cow"
aliases = ["kat koe", "cat cow", "vierpotersstand rug bol en hol"]
garmin = ["WARM_UP/STRETCH_CAT_COW"]
area.nl = "hele wervelkolom"
area.en = "whole spine"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "De rug wervel voor wervel bewegen: zacht en voor elke dag."
summary.en = "Move the spine one vertebra at a time: gentle, for any day."
steps.nl = [
  "Sta op handen en knieën: handen onder je schouders, knieën onder je heupen.",
  "Adem uit en maak je rug bol, kin naar je borst, staartbeen naar beneden.",
  "Adem in en maak je rug rustig hol, borst naar voren, blik iets omhoog.",
  "Wissel rustig af, wervel voor wervel.",
]
steps.en = [
  "Kneel on hands and knees: hands under your shoulders, knees under your hips.",
  "Breathe out and round your back, chin to chest, tailbone down.",
  "Breathe in and let your back hollow gently, chest forward, eyes slightly up.",
  "Alternate slowly, one vertebra at a time.",
]
cue.nl = "Wervel voor wervel, mee met de adem."
cue.en = "One vertebra at a time, with the breath."
mistakes.nl = ["Alleen vanuit de nek of de onderrug bewegen.", "Te snel."]
mistakes.en = ["Moving only from the neck or the lower back.", "Going too fast."]
lighter.nl = "Kleiner bereik, of zittend op een stoel."
lighter.en = "A smaller range, or seated on a chair."
harder.nl = "Langzamer, met een pauze aan elk eind."
harder.en = "Slower, with a pause at each end."
careful.nl = "Pols- of knieklachten: op de onderarmen of met een kussen onder de knieën."
careful.en = "Wrist or knee complaints: on your forearms or with a cushion under the knees."

[open_book]
category = "mobility"
name.nl = "Open boek in zijlig"
name.en = "Open book"
aliases = ["open boek", "bovenrug draaien", "bovenrug draaien staand", "thoracic rotation"]
garmin = ["WARM_UP/THORACIC_ROTATION"]
area.nl = "bovenrug draaien, borst"
area.en = "upper back rotation, chest"
equipment.nl = "matje, eventueel een kussen onder je hoofd"
equipment.en = "mat, optionally a cushion under your head"
summary.nl = "Draairuimte in de bovenrug voor de zwemslag en het ademen opzij."
summary.en = "Upper back rotation for the swim stroke and breathing to the side."
steps.nl = [
  "Lig op je zij met heupen en knieën in een hoek van 90 graden, knieën op elkaar, armen gestrekt voor je.",
  "Open de bovenste arm in een boog naar de andere kant en volg je hand met je ogen.",
  "Houd 2 s vast in de open stand en adem uit; de knieën blijven op elkaar.",
  "Kom rustig terug; doe alle herhalingen en wissel dan. Staand: handen op je borst en draai je bovenlijf rustig van links naar rechts.",
]
steps.en = [
  "Lie on your side with hips and knees at 90 degrees, knees together, arms straight in front of you.",
  "Open the top arm in an arc to the other side and follow your hand with your eyes.",
  "Hold 2 s in the open position and breathe out; the knees stay together.",
  "Return slowly; do all reps, then switch. Standing: hands on your chest and turn your upper body slowly left and right.",
]
cue.nl = "Volg je hand met je ogen, knieën blijven op elkaar."
cue.en = "Follow your hand with your eyes, knees stay together."
mistakes.nl = ["De knieën uit elkaar laten gaan, zodat de onderrug draait.", "De arm forceren naar de grond."]
mistakes.en = ["Letting the knees come apart, so the lower back twists.", "Forcing the arm down to the floor."]
lighter.nl = "Een kleinere boog."
lighter.en = "A smaller arc."
harder.nl = "3 s vasthouden met de bovenste knie op de mat geklemd."
harder.en = "A 3 s hold with the top knee pinned to the mat."
careful.nl = "Schouderklachten: buig de elleboog en open met de hand op je borst."
careful.en = "Shoulder complaints: bend the elbow and open with the hand on your chest."

[lat_stretch]
category = "mobility"
name.nl = "Lat"
name.en = "Lat stretch"
aliases = ["latrek", "lat met pnf", "lat stretch op een bank"]
garmin = ["WARM_UP/STRETCH_LAT"]
area.nl = "brede rugspier, zijkant van de romp, schouder boven het hoofd"
area.en = "lats, side of the trunk, shoulder overhead"
equipment.nl = "een bank, stoel of muur"
equipment.en = "a bench, chair or wall"
summary.nl = "Reikruimte boven het hoofd voor een lange zwemslag."
summary.en = "Overhead reach for a long swim stroke."
steps.nl = [
  "Kniel of sta voor een bank en leg je handen of onderarmen erop, armen lang.",
  "Duw je heupen naar achteren en laat je borst rustig naar de vloer zakken.",
  "Voor één kant: leun iets naar de andere kant tot je rek in je zij en oksel voelt.",
  "Houd vast en adem door.",
]
steps.en = [
  "Kneel or stand in front of a bench and rest your hands or forearms on it, arms long.",
  "Push your hips back and let your chest sink gently towards the floor.",
  "For one side: lean slightly to the other side until you feel the stretch in your side and armpit.",
  "Hold and keep breathing.",
]
cue.nl = "Heupen naar achteren, arm lang vooruit."
cue.en = "Hips back, arm long forward."
mistakes.nl = ["Een holle onderrug in plaats van rek in de schouder.", "De schouders opgetrokken naar de oren."]
mistakes.en = ["Arching the lower back instead of stretching the shoulder.", "Shoulders shrugged up to the ears."]
lighter.nl = "Een hogere steun."
lighter.en = "A higher support."
harder.nl = "Een lagere steun, of met PNF: 5 s licht in de bank drukken, ontspannen en de borst iets dieper."
harder.en = "A lower support, or with PNF: press lightly into the bench for 5 s, relax and let the chest sink slightly deeper."
careful.nl = "Schouderklachten: alleen lichte spanning en een hogere steun; een knellend gevoel voor in de schouder is een signaal om minder ver te gaan."
careful.en = "Shoulder complaints: light tension only and a higher support; a pinching feeling at the front of the shoulder is a signal to go less far."
kb = ["MOB-5"]

[doorway_pec_stretch]
category = "mobility"
name.nl = "Borst in een deuropening"
name.en = "Doorway chest stretch"
aliases = ["borstrek", "borst in de deuropening", "pec stretch"]
garmin = ["WARM_UP/STRETCH_PECTORAL"]
area.nl = "borstspieren, voorkant schouder"
area.en = "chest muscles, front of the shoulder"
equipment.nl = "een deuropening of muurhoek"
equipment.en = "a doorway or wall corner"
summary.nl = "Een open borst voor een rechte houding en een vrije armhaal."
summary.en = "An open chest for upright posture and a free arm recovery."
steps.nl = [
  "Zet je onderarm tegen de deurpost met de elleboog op schouderhoogte.",
  "Zet een kleine stap naar voren met het been aan dezelfde kant.",
  "Draai je borst rustig weg van de arm tot je rek voor in borst en schouder voelt.",
  "Houd vast en adem door; wissel dan van kant.",
]
steps.en = [
  "Place your forearm against the door frame with the elbow at shoulder height.",
  "Take a small step forward with the leg on the same side.",
  "Turn your chest gently away from the arm until you feel the stretch in the front of chest and shoulder.",
  "Hold and keep breathing; then switch sides.",
]
cue.nl = "Elleboog op schouderhoogte, schouder laag."
cue.en = "Elbow at shoulder height, shoulder down."
mistakes.nl = ["De schouder naar voren laten schuiven in plaats van de borst te openen.", "Te ver doorstappen."]
mistakes.en = ["Letting the shoulder slide forward instead of opening the chest.", "Stepping too far through."]
lighter.nl = "Elleboog lager."
lighter.en = "Elbow lower."
harder.nl = "Een kleine stap verder door."
harder.en = "A small step further through."
careful.nl = "Tintelingen in de arm of een instabiele schouder: elleboog lager en minder ver; komt het terug, laten beoordelen."
careful.en = "Tingling in the arm or an unstable shoulder: elbow lower and less far; if it keeps coming back, have it checked."
kb = ["MOB-5"]

[triceps_overhead]
category = "mobility"
name.nl = "Triceps boven het hoofd"
name.en = "Overhead triceps stretch"
aliases = ["triceps rek", "tricepsrek", "triceps stretch"]
garmin = ["WARM_UP/STRETCH_TRICEPS"]
area.nl = "achterkant bovenarm, schouder boven het hoofd"
area.en = "back of the upper arm, shoulder overhead"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Ruimte boven het hoofd in schouder en bovenarm."
summary.en = "Overhead range in the shoulder and upper arm."
steps.nl = [
  "Breng één arm omhoog en buig de elleboog, hand naar je schouderblad.",
  "Pak met de andere hand de elleboog vast.",
  "Duw de elleboog rustig naar het plafond en iets achter je hoofd; ribben laag.",
  "Houd vast en adem door; wissel dan van kant.",
]
steps.en = [
  "Raise one arm and bend the elbow, hand towards your shoulder blade.",
  "Hold the elbow with your other hand.",
  "Ease the elbow up towards the ceiling and slightly behind your head; ribs down.",
  "Hold and keep breathing; then switch sides.",
]
cue.nl = "Elleboog naar het plafond, ribben laag."
cue.en = "Elbow to the ceiling, ribs down."
mistakes.nl = ["Een holle rug om de arm verder te krijgen.", "Het hoofd naar voren duwen."]
mistakes.en = ["Arching the back to get the arm further.", "Pushing the head forward."]
lighter.nl = "Hand op dezelfde schouder in plaats van op het schouderblad."
lighter.en = "Hand on the same shoulder instead of the shoulder blade."
harder.nl = "De elleboog iets verder achter het hoofd."
harder.en = "The elbow slightly further behind the head."
careful.nl = "Schouderklachten boven het hoofd: de lichte variant en alleen lichte spanning."
careful.en = "Shoulder pain overhead: the easier version and light tension only."

[childs_pose]
category = "mobility"
name.nl = "Kindhouding"
name.en = "Child's pose"
aliases = ["childs pose", "child pose"]
garmin = ["WARM_UP/STRETCH_CHILDS_POSE"]
area.nl = "onderrug, heupen, brede rugspier"
area.en = "lower back, hips, lats"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een rustige rusthouding voor rug en heupen."
summary.en = "A calm resting position for back and hips."
steps.nl = [
  "Kniel op de mat met je grote tenen tegen elkaar en de knieën iets uit elkaar.",
  "Zak met je billen naar je hielen en leg je romp tussen je dijen.",
  "Strek je armen vooruit en leg je voorhoofd op de mat.",
  "Adem rustig en laat elke uitademing je wat dieper laten zakken.",
]
steps.en = [
  "Kneel on the mat with your big toes together and knees a little apart.",
  "Sink your hips to your heels and rest your trunk between your thighs.",
  "Reach your arms forward and rest your forehead on the mat.",
  "Breathe calmly and let each breath out take you a little deeper.",
]
cue.nl = "Adem naar je onderrug."
cue.en = "Breathe into your lower back."
mistakes.nl = ["Met je billen ver van je hielen blijven hangen door te forceren.", "De adem inhouden."]
mistakes.en = ["Forcing it and hovering far from your heels.", "Holding your breath."]
lighter.nl = "Een kussen tussen billen en hielen, of onder je voorhoofd."
lighter.en = "A cushion between hips and heels, or under your forehead."
harder.nl = "Handen naar één kant voor de zijkant van de romp."
harder.en = "Walk the hands to one side to reach the side of the trunk."
careful.nl = "Knieklachten: een kussen tussen billen en hielen, of de knie-naar-borst op je rug."
careful.en = "Knee complaints: a cushion between hips and heels, or the knee to chest on your back."

[lying_spinal_twist]
category = "mobility"
name.nl = "Liggende draai"
name.en = "Lying spinal twist"
aliases = ["liggende rugdraai", "supine twist"]
garmin = ["WARM_UP/STRETCH_LYING_SPINAL_TWIST"]
area.nl = "rug draaien, bilspier, zijkant romp"
area.en = "spinal rotation, glute, side of the trunk"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een rustige draai voor de rug, liggend."
summary.en = "A gentle twist for the back, lying down."
steps.nl = [
  "Lig op je rug met je armen opzij in een T.",
  "Trek één knie op en laat hem rustig over je lichaam naar de andere kant zakken.",
  "Houd beide schouders op de mat en kijk eventueel de andere kant op.",
  "Houd vast en adem door; wissel dan van kant.",
]
steps.en = [
  "Lie on your back with your arms out to the sides in a T.",
  "Draw one knee up and let it drop slowly across your body to the other side.",
  "Keep both shoulders on the mat and look the other way if it feels good.",
  "Hold and keep breathing; then switch sides.",
]
cue.nl = "Schouders blijven op de mat."
cue.en = "Shoulders stay on the mat."
mistakes.nl = ["De knie naar de grond duwen met je hand.", "De schouder van de mat laten komen."]
mistakes.en = ["Pushing the knee to the floor with your hand.", "Letting the shoulder lift off the mat."]
lighter.nl = "Beide knieën gebogen samen naar één kant, of een kussen onder de knie."
lighter.en = "Both bent knees together to one side, or a cushion under the knee."
harder.nl = "Het bovenste been gestrekt."
harder.en = "The top leg straight."
careful.nl = "Rugklachten met uitstralende pijn: een kleiner bereik, en stoppen als de pijn naar het been trekt."
careful.en = "Back complaints with spreading pain: a smaller range, and stop when pain travels down the leg."

[lunge_spinal_twist]
category = "mobility"
name.nl = "Uitvalspas met draai"
name.en = "Lunge with spinal twist"
aliases = ["world's greatest stretch", "uitvalspas met rotatie"]
garmin = ["WARM_UP/STRETCH_LUNGE_WITH_SPINAL_TWIST"]
area.nl = "heupbuiger, lies, hamstring, bovenrug"
area.en = "hip flexor, groin, hamstring, upper back"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Eén vloeiende beweging voor heup, lies en bovenrug."
summary.en = "One flowing movement for hip, groin and upper back."
steps.nl = [
  "Stap vanuit een hoge plank met één voet naast je hand in een diepe uitvalspas.",
  "Breng de elleboog aan de kant van de voorste voet naar je voet.",
  "Draai dan open en reik met die arm naar het plafond; volg je hand met je ogen.",
  "Zet de hand terug, stap terug en doe de andere kant.",
]
steps.en = [
  "From a high plank, step one foot beside your hand into a deep lunge.",
  "Bring the elbow on the front-foot side down towards your foot.",
  "Then rotate open and reach that arm to the ceiling; follow your hand with your eyes.",
  "Put the hand back, step back and do the other side.",
]
cue.nl = "Elleboog naar de voet, dan open naar het plafond."
cue.en = "Elbow to the foot, then open to the ceiling."
mistakes.nl = ["De achterste knie laten doorzakken en het bekken laten hangen.", "Draaien vanuit de schouder in plaats van de bovenrug."]
mistakes.en = ["Letting the back knee and pelvis sag.", "Turning from the shoulder instead of the upper back."]
lighter.nl = "De achterste knie op de mat."
lighter.en = "The back knee on the mat."
harder.nl = "Na de draai de heupen naar achteren voor een hamstringrek van het voorste been."
harder.en = "After the twist, shift the hips back for a hamstring stretch of the front leg."
careful.nl = "Pols- of knieklachten: de achterste knie op een kussen en een hand op een verhoging."
careful.en = "Wrist or knee complaints: the back knee on a cushion and a hand on a raised surface."

[knee_to_chest]
category = "mobility"
name.nl = "Knie naar de borst op je rug"
name.en = "Knee to chest"
aliases = ["knie naar de borst", "lying knee to chest"]
garmin = ["WARM_UP/STRETCH_LYING_KNEE_TO_CHEST"]
area.nl = "onderrug, bil"
area.en = "lower back, glute"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "Een zachte rek voor onderrug en bil, na een zware dag."
summary.en = "A gentle stretch for lower back and glute, after a hard day."
steps.nl = [
  "Lig op je rug met beide knieën gebogen.",
  "Trek één knie met je handen rustig naar je borst.",
  "Houd vast en adem door; wissel dan van been, of trek beide knieën tegelijk op.",
]
steps.en = [
  "Lie on your back with both knees bent.",
  "Draw one knee gently to your chest with your hands.",
  "Hold and keep breathing; then switch legs, or draw both knees up together.",
]
cue.nl = "Zacht trekken, onderrug lang op de mat."
cue.en = "Pull gently, lower back long on the mat."
mistakes.nl = ["Hard aan de knie trekken.", "Het hoofd van de mat tillen."]
mistakes.en = ["Pulling hard on the knee.", "Lifting the head off the mat."]
lighter.nl = "Handen achter de knie in plaats van op het scheenbeen."
lighter.en = "Hands behind the knee instead of on the shin."
harder.nl = "Het andere been lang op de mat."
harder.en = "The other leg long on the mat."
careful.nl = "Knieklachten: houd de knie achter het dijbeen vast, niet op het scheenbeen."
careful.en = "Knee complaints: hold behind the thigh, not on the shin."

[cobra]
category = "mobility"
name.nl = "Cobra"
name.en = "Cobra"
aliases = ["cobra stretch", "sfinx"]
garmin = ["WARM_UP/STRETCH_COBRA"]
area.nl = "buikspieren, heupbuigers, rug in strekking"
area.en = "abdominals, hip flexors, spine into extension"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "De rug rustig strekken na lang voorover zitten op de fiets."
summary.en = "Ease the spine into extension after long hours bent over on the bike."
steps.nl = [
  "Lig op je buik met je handen naast je borst en je ellebogen langs je lijf.",
  "Duw je borst rustig omhoog terwijl je heupen op de mat blijven.",
  "Ga maar zo ver als prettig is, schouders laag; adem door.",
  "Zak rustig terug.",
]
steps.en = [
  "Lie on your front with your hands beside your chest and elbows along your body.",
  "Press your chest up slowly while your hips stay on the mat.",
  "Only go as far as is comfortable, shoulders down; keep breathing.",
  "Lower slowly.",
]
cue.nl = "Heupen op de mat, schouders weg van de oren."
cue.en = "Hips on the mat, shoulders away from the ears."
mistakes.nl = ["De armen helemaal strekken met een knellende onderrug.", "Het hoofd in de nek."]
mistakes.en = ["Locking the arms straight with a pinching lower back.", "Tipping the head back."]
lighter.nl = "De sfinx: op je onderarmen."
lighter.en = "The sphinx: on your forearms."
harder.nl = "Armen verder gestrekt, als dat prettig blijft."
harder.en = "Arms straighter, as long as it stays comfortable."
careful.nl = "Rugklachten die erger worden bij achteroverbuigen: de sfinx of de kindhouding in plaats daarvan."
careful.en = "Back pain that gets worse when bending back: the sphinx or the child's pose instead."

[neck_stretch]
category = "mobility"
name.nl = "Nek"
name.en = "Neck stretch"
aliases = ["nekrek", "zijkant nek", "neck side stretch"]
garmin = ["WARM_UP/STRETCH_NECK"]
area.nl = "zijkant en achterkant van de nek, bovenkant schouder"
area.en = "side and back of the neck, top of the shoulder"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Ontspanning voor een nek die lang omhoog kijkt op de fiets."
summary.en = "Relief for a neck that looks up for long hours on the bike."
steps.nl = [
  "Zit of sta rechtop met je schouders laag.",
  "Kantel je oor rustig naar je schouder, zonder de schouder op te trekken.",
  "Leg eventueel je hand licht op je hoofd; niet trekken.",
  "Houd vast, adem door en doe dan de andere kant.",
]
steps.en = [
  "Sit or stand tall with your shoulders down.",
  "Tilt your ear gently towards your shoulder without lifting the shoulder.",
  "Rest your hand lightly on your head if you like; do not pull.",
  "Hold, keep breathing, then do the other side.",
]
cue.nl = "Schouder laag, zacht kantelen."
cue.en = "Shoulder down, tilt gently."
mistakes.nl = ["Met de hand aan het hoofd trekken.", "De schouder mee omhoog."]
mistakes.en = ["Pulling on the head with your hand.", "The shoulder rising with it."]
lighter.nl = "Zonder hand, kleiner bereik."
lighter.en = "Without the hand, a smaller range."
harder.nl = "Kin licht naar de oksel voor de achterkant van de nek."
harder.en = "Chin slightly towards the armpit for the back of the neck."
careful.nl = "Duizeligheid, tintelingen in de arm of uitstralende pijn: stoppen en laten beoordelen."
careful.en = "Dizziness, tingling in the arm or spreading pain: stop and have it checked."
kb = ["MOB-5"]
```
