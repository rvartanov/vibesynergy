# Oefeningenbibliotheek: activatie en dynamische warming-up

## Wat dit is
De bewegende oefeningen die een workout vóór een training of in een mobiliteitssessie noemt:
beenzwaaien, cirkels, activatie van bil en schouderblad en de schouderoefeningen met een band.
Elke oefening heeft hoe je haar doet, het aandachtspunt, veelgemaakte fouten, een lichtere en
een zwaardere variant en wanneer je voorzichtig bent. De vorm staat in `exercises-strength`.
Vóór een training is dynamisch werk de beste voorbereiding (MOB-2); de activatiesessies staan
als `mobility_activate_*` in `workout-method`. "Voorzichtig" is een signaal, geen verbod: bij
een klacht past de coach de oefening aan volgens `injury-method`.

```toml
[inchworm]
category = "activation"
name.nl = "Inchworm"
name.en = "Inchworm"
aliases = ["rups", "walkout"]
garmin = ["CORE/INCHWORM"]
area.nl = "hamstrings, schouders, romp"
area.en = "hamstrings, shoulders, trunk"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Een warming-up van het hele lijf: hamstrings los, schouders en romp aan."
summary.en = "A whole-body warm-up: loosens the hamstrings, wakes up shoulders and trunk."
steps.nl = [
  "Sta rechtop en buig vanuit de heupen voorover tot je handen de grond raken; knieën zo nodig licht gebogen.",
  "Loop met je handen naar voren tot je in een hoge plank staat.",
  "Loop met kleine stapjes van je voeten terug naar je handen.",
  "Kom rechtop en herhaal.",
]
steps.en = [
  "Stand tall and hinge forward from the hips until your hands touch the floor; bend the knees a little if needed.",
  "Walk your hands forward until you are in a high plank.",
  "Walk your feet in small steps back towards your hands.",
  "Stand up and repeat.",
]
cue.nl = "Rustig lopen met de handen, romp stevig in de plank."
cue.en = "Walk the hands calmly, trunk firm in the plank."
mistakes.nl = ["Doorzakkende heupen in de plank.", "Snel en slordig."]
mistakes.en = ["Hips sagging in the plank.", "Rushing it."]
lighter.nl = "Knieën gebogen bij het voorover buigen, en minder ver uitlopen."
lighter.en = "Knees bent when hinging, and walk out less far."
harder.nl = "Een push-up in de plank, of de handen verder voor de schouders uit."
harder.en = "A push-up in the plank, or the hands further past the shoulders."
careful.nl = "Pols- of schouderklachten: minder ver uitlopen. Rugklachten: knieën flink gebogen."
careful.en = "Wrist or shoulder complaints: walk out less far. Back complaints: knees well bent."

[leg_swing_front_back]
category = "activation"
name.nl = "Beenzwaai voor-achter"
name.en = "Front-to-back leg swing"
aliases = ["beenzwaai", "leg swings", "beenzwaaien voor en achter"]
garmin = ["WARM_UP/FORWARD_AND_BACKWARD_LEG_SWINGS"]
area.nl = "heupbuigers, hamstrings, bilspieren"
area.en = "hip flexors, hamstrings, glutes"
equipment.nl = "een muur of paal om je vast te houden"
equipment.en = "a wall or post to hold"
summary.nl = "De heup dynamisch openen vóór het lopen of fietsen."
summary.en = "Open the hip dynamically before running or cycling."
steps.nl = [
  "Sta zijwaarts naast een muur en houd hem vast met één hand.",
  "Zwaai het buitenste been ontspannen naar voren en naar achteren.",
  "Begin klein en maak de zwaai rustig groter.",
  "Doe het aantal herhalingen en wissel dan van been.",
]
steps.en = [
  "Stand side-on to a wall and hold it with one hand.",
  "Swing the outside leg loosely forward and back.",
  "Start small and let the swing grow gradually.",
  "Do the reps, then switch legs.",
]
cue.nl = "Romp stil, zwaai vanuit de heup."
cue.en = "Trunk still, swing from the hip."
mistakes.nl = ["Meebewegen met de romp of de onderrug.", "Meteen groot en hard zwaaien."]
mistakes.en = ["Moving the trunk or lower back along.", "Swinging big and hard straight away."]
lighter.nl = "Een kleinere zwaai."
lighter.en = "A smaller swing."
harder.nl = "Een grotere zwaai, of zonder steun."
harder.en = "A bigger swing, or without support."
careful.nl = "Hamstring- of liesklachten: een kleine, rustige zwaai binnen pijnvrij bereik."
careful.en = "Hamstring or groin complaints: a small, calm swing within a pain-free range."
kb = ["MOB-2"]

[leg_swing_side]
category = "activation"
name.nl = "Beenzwaai zijwaarts"
name.en = "Side-to-side leg swing"
aliases = ["beenzwaai opzij", "side leg swings"]
garmin = ["WARM_UP/SIDE_TO_SIDE_LEG_SWINGS"]
area.nl = "liezen, zijkant van de heup"
area.en = "groin, side of the hip"
equipment.nl = "een muur om je vast te houden"
equipment.en = "a wall to hold"
summary.nl = "De heup zijwaarts los vóór het lopen."
summary.en = "Loosen the hip sideways before running."
steps.nl = [
  "Sta met je gezicht naar een muur en houd hem met beide handen vast.",
  "Zwaai één been ontspannen voor het standbeen langs en weer naar buiten.",
  "Maak de zwaai rustig groter; doe de herhalingen en wissel dan.",
]
steps.en = [
  "Stand facing a wall and hold it with both hands.",
  "Swing one leg loosely across in front of the standing leg and back out.",
  "Let the swing grow gradually; do the reps, then switch.",
]
cue.nl = "Heupen recht naar de muur, zwaai vanuit de heup."
cue.en = "Hips square to the wall, swing from the hip."
mistakes.nl = ["De romp meedraaien.", "Op de tenen van het standbeen komen."]
mistakes.en = ["Turning the trunk with it.", "Rising onto the toes of the standing leg."]
lighter.nl = "Een kleinere zwaai."
lighter.en = "A smaller swing."
harder.nl = "Een grotere zwaai."
harder.en = "A bigger swing."
careful.nl = "Liesklachten: alleen een kleine zwaai binnen pijnvrij bereik."
careful.en = "Groin complaints: only a small swing within a pain-free range."

[elbow_to_foot_lunge]
category = "activation"
name.nl = "Uitvalspas, elleboog naar de voet"
name.en = "Lunge with elbow to instep"
aliases = ["elleboog naar de voet", "elbow to foot lunge"]
garmin = ["WARM_UP/ELBOW_TO_FOOT_LUNGE"]
area.nl = "heupbuiger, lies, hamstring"
area.en = "hip flexor, groin, hamstring"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Heup en lies dynamisch open vóór het lopen."
summary.en = "Open hip and groin dynamically before running."
steps.nl = [
  "Stap in een grote uitvalspas naar voren en zet beide handen naast de voorste voet.",
  "Breng de elleboog aan de binnenkant van de voorste voet rustig naar de wreef.",
  "Houd 1 s, kom omhoog en stap door naar de andere kant.",
]
steps.en = [
  "Step into a long lunge and place both hands beside the front foot.",
  "Bring the elbow on the inside of the front foot gently down towards the instep.",
  "Hold 1 s, come up and step through to the other side.",
]
cue.nl = "Achterste been lang, 1 s en door."
cue.en = "Back leg long, 1 s and on."
mistakes.nl = ["De achterste knie laten doorzakken.", "Lang blijven hangen vóór een harde training."]
mistakes.en = ["Letting the back knee sag.", "Holding the position long before a hard session."]
lighter.nl = "De achterste knie op de grond."
lighter.en = "The back knee on the floor."
harder.nl = "Na de elleboog een draai met de arm naar het plafond."
harder.en = "After the elbow, rotate and reach the arm to the ceiling."
careful.nl = "Lies- of knieklachten: een kleinere pas."
careful.en = "Groin or knee complaints: a shorter step."
kb = ["MOB-2"]

[walking_knee_hug]
category = "activation"
name.nl = "Knie naar de borst, op de tenen"
name.en = "Walking knee hug"
aliases = ["knie naar de borst, op de tenen van het standbeen", "knee hug", "walking knee hugs"]
garmin = ["WARM_UP/WALKING_KNEE_HUGS"]
area.nl = "bilspieren, hamstrings, kuit en balans van het standbeen"
area.en = "glutes, hamstrings, calf and balance of the standing leg"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Heup los en het standbeen aan, vóór het fietsen of lopen."
summary.en = "Loosen the hip and wake up the standing leg, before cycling or running."
steps.nl = [
  "Sta rechtop en trek één knie met beide handen naar je borst.",
  "Kom tegelijk op de tenen van het standbeen.",
  "Zet de voet neer, stap door en wissel van been.",
]
steps.en = [
  "Stand tall and pull one knee to your chest with both hands.",
  "Rise onto the toes of the standing leg at the same time.",
  "Put the foot down, step forward and switch legs.",
]
cue.nl = "Lang staan, op de tenen."
cue.en = "Stand tall, up on the toes."
mistakes.nl = ["Voorover buigen naar de knie.", "Wiebelen omdat je te snel gaat."]
mistakes.en = ["Bending forward to the knee.", "Wobbling from going too fast."]
lighter.nl = "Op de plaats, zonder op de tenen te komen."
lighter.en = "On the spot, without rising onto the toes."
harder.nl = "1 s op de tenen vasthouden."
harder.en = "Hold 1 s on the toes."
careful.nl = "Kuit- of enkelklachten: zonder op de tenen te komen."
careful.en = "Calf or ankle complaints: without rising onto the toes."

[hip_circles]
category = "activation"
name.nl = "Heupcirkels"
name.en = "Hip circles"
aliases = ["heupcirkels staand", "heupcirkels op handen en knieen", "hip cars"]
garmin = ["HIP_STABILITY/HIP_CIRCLES"]
area.nl = "heupgewricht in alle richtingen"
area.en = "hip joint in every direction"
equipment.nl = "geen; een muur of matje"
equipment.en = "none; a wall or mat"
summary.nl = "De heup rond bewegen, zodat het gewricht warm en soepel is."
summary.en = "Move the hip round, so the joint is warm and supple."
steps.nl = [
  "Staand: houd een muur vast en til één knie op tot heuphoogte. Op handen en knieën: handen onder de schouders, knieën onder de heupen.",
  "Draai de knie in een zo groot mogelijke, langzame cirkel: naar voren, opzij, naar achteren en terug.",
  "Houd romp en bekken stil.",
  "Doe de cirkels beide richtingen op en wissel dan van been.",
]
steps.en = [
  "Standing: hold a wall and lift one knee to hip height. On hands and knees: hands under the shoulders, knees under the hips.",
  "Draw the knee round in a slow circle as big as you can: forward, out to the side, back and in again.",
  "Keep the trunk and pelvis still.",
  "Circle both ways, then switch legs.",
]
cue.nl = "Langzaam en groot, romp stil."
cue.en = "Slow and big, trunk still."
mistakes.nl = ["Meedraaien met de romp of de onderrug.", "Snel en klein."]
mistakes.en = ["Moving the trunk or lower back along.", "Fast and small."]
lighter.nl = "Een kleinere cirkel."
lighter.en = "A smaller circle."
harder.nl = "Zonder steun staand, of met een pauze in elke richting."
harder.en = "Standing without support, or with a pause in each direction."
careful.nl = "Een knellend gevoel in de lies: kleinere cirkel binnen pijnvrij bereik."
careful.en = "A pinching feeling in the groin: a smaller circle within a pain-free range."

[quadruped_hip_extension]
category = "activation"
name.nl = "Heupstrekken op handen en knieën"
name.en = "Quadruped hip extension"
aliases = ["heupstrekken op handen en knieen", "donkey kick", "ezelschop"]
garmin = ["HIP_STABILITY/QUADRUPED_HIP_EXTENSION"]
area.nl = "grote bilspier"
area.en = "gluteus maximus"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "De bilspier aanzetten voor de heupstrekking."
summary.en = "Switch on the glute for hip extension."
steps.nl = [
  "Sta op handen en knieën met een rechte rug.",
  "Til één been met gebogen knie op, voetzool naar het plafond, tot je dij in lijn met je romp is.",
  "Knijp 1 s je bil aan en zak rustig.",
  "Doe de herhalingen en wissel dan van been.",
]
steps.en = [
  "Kneel on hands and knees with a flat back.",
  "Lift one leg with the knee bent, sole of the foot to the ceiling, until the thigh is in line with your trunk.",
  "Squeeze the glute for 1 s and lower slowly.",
  "Do the reps, then switch legs.",
]
cue.nl = "Til vanuit de bil, rug blijft recht."
cue.en = "Lift from the glute, back stays flat."
mistakes.nl = ["Het been te hoog tillen met een holle rug.", "Het bekken dat opzij kantelt."]
mistakes.en = ["Lifting the leg too high with an arched back.", "The pelvis tilting to the side."]
lighter.nl = "Op de onderarmen, kleiner bereik."
lighter.en = "On the forearms, a smaller range."
harder.nl = "Een miniband om de knieën, of 2 s boven vasthouden."
harder.en = "A mini band around the knees, or a 2 s hold at the top."
careful.nl = "Rugklachten: houd het bereik klein, zodat de rug niet hol wordt."
careful.en = "Back complaints: keep the range small so the back does not arch."

[reverse_lunge_twist_reach]
category = "activation"
name.nl = "Uitvalspas achteruit met draai en reiken"
name.en = "Reverse lunge with twist and overhead reach"
aliases = ["uitvalspas achteruit met draai en reiken boven het hoofd", "reverse lunge with twist"]
garmin = ["LUNGE/REVERSE_LUNGE_WITH_TWIST_AND_OVERHEAD_REACH"]
area.nl = "heupbuiger, bovenrug, schouder"
area.en = "hip flexor, upper back, shoulder"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "Heupstrekking, draaien en reiken in één beweging."
summary.en = "Hip extension, rotation and reach in one movement."
steps.nl = [
  "Stap met één been naar achteren in een uitvalspas.",
  "Reik met de arm aan de kant van het achterste been boven je hoofd en draai je bovenlijf naar de kant van het voorste been.",
  "Kom terug naar staan en wissel van kant.",
]
steps.en = [
  "Step one leg back into a lunge.",
  "Reach the arm on the back-leg side overhead and turn your upper body towards the front leg.",
  "Return to standing and switch sides.",
]
cue.nl = "Lang reiken, draai vanuit de bovenrug."
cue.en = "Reach long, turn from the upper back."
mistakes.nl = ["Een holle onderrug bij het reiken.", "De voorste knie die naar binnen valt."]
mistakes.en = ["Arching the lower back on the reach.", "The front knee caving inwards."]
lighter.nl = "Zonder draai, alleen reiken."
lighter.en = "No twist, reach only."
harder.nl = "1 s vasthouden in de draai, of een licht gewicht."
harder.en = "Hold 1 s in the twist, or a light weight."
careful.nl = "Knieklachten: een kleinere pas. Schouderklachten: minder hoog reiken."
careful.en = "Knee complaints: a shorter step. Shoulder complaints: reach less high."

[arm_circles]
category = "activation"
name.nl = "Armcirkels"
name.en = "Arm circles"
aliases = ["schoudercirkels", "armen draaien"]
garmin = ["WARM_UP/ARM_CIRCLES"]
area.nl = "schoudergewricht, schouderbladen"
area.en = "shoulder joint, shoulder blades"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "De schouders warm vóór het zwemmen."
summary.en = "Warm up the shoulders before swimming."
steps.nl = [
  "Sta rechtop met je armen langs je lichaam.",
  "Maak met gestrekte armen grote, rustige cirkels naar voren.",
  "Daarna even veel naar achteren.",
  "Schoudercirkels: alleen de schouders rond, armen ontspannen.",
]
steps.en = [
  "Stand tall with your arms by your sides.",
  "Make big, slow forward circles with straight arms.",
  "Then the same number backwards.",
  "Shoulder circles: roll only the shoulders, arms relaxed.",
]
cue.nl = "Groot en rustig, ribben laag."
cue.en = "Big and slow, ribs down."
mistakes.nl = ["Snel en klein zwaaien.", "Een holle rug bij het omhoog gaan."]
mistakes.en = ["Swinging fast and small.", "Arching the back as the arms go up."]
lighter.nl = "Kleinere cirkels, of één arm tegelijk."
lighter.en = "Smaller circles, or one arm at a time."
harder.nl = "Een arm voor- en de andere achteruit."
harder.en = "One arm forwards, the other backwards."
careful.nl = "Schouderklachten: kleinere cirkels onder schouderhoogte."
careful.en = "Shoulder complaints: smaller circles below shoulder height."

[ankle_circles]
category = "activation"
name.nl = "Enkelcirkels"
name.en = "Ankle circles"
aliases = ["enkels draaien", "ankle rolls"]
garmin = ["WARM_UP/ANKLE_CIRCLES"]
area.nl = "enkel en voet"
area.en = "ankle and foot"
equipment.nl = "geen"
equipment.en = "none"
summary.nl = "De enkel in alle richtingen bewegen, zacht en voor elke dag."
summary.en = "Move the ankle in every direction, gentle and for any day."
steps.nl = [
  "Zit, of sta op één been met een hand tegen de muur.",
  "Draai de voet langzaam in een zo groot mogelijke cirkel.",
  "Doe de cirkels beide richtingen op en wissel dan van voet.",
]
steps.en = [
  "Sit, or stand on one leg with a hand on the wall.",
  "Turn the foot slowly in a circle as big as you can.",
  "Circle both ways, then switch feet.",
]
cue.nl = "Langzaam en zo groot als gaat."
cue.en = "Slow and as big as you can."
mistakes.nl = ["Alleen de tenen bewegen in plaats van de enkel.", "Snel ronddraaien."]
mistakes.en = ["Moving only the toes instead of the ankle.", "Spinning it fast."]
lighter.nl = "Zittend."
lighter.en = "Seated."
harder.nl = "Staand op het andere been, zonder steun."
harder.en = "Standing on the other leg, without support."
careful.nl = "Kort na een enkelverzwikking: zittend en binnen pijnvrij bereik."
careful.en = "Soon after an ankle sprain: seated and within a pain-free range."

[band_pull_apart]
category = "activation"
name.nl = "Band uit elkaar trekken"
name.en = "Band pull-apart"
aliases = ["pull apart", "band pull apart"]
garmin = ["BANDED_EXERCISES/PULL_APART"]
area.nl = "achterkant schouders, tussen de schouderbladen"
area.en = "back of the shoulders, between the shoulder blades"
equipment.nl = "lichte elastische band"
equipment.en = "light resistance band"
summary.nl = "De spieren tussen de schouderbladen aan, voor houding en zwemslag."
summary.en = "Switch on the muscles between the shoulder blades, for posture and the swim stroke."
steps.nl = [
  "Houd de band op schouderhoogte voor je, armen gestrekt, handen op schouderbreedte.",
  "Trek de band uit elkaar door je schouderbladen samen te knijpen, tot hij je borst raakt.",
  "Laat rustig terugkomen.",
]
steps.en = [
  "Hold the band at shoulder height in front of you, arms straight, hands shoulder width apart.",
  "Pull the band apart by squeezing your shoulder blades together until it touches your chest.",
  "Return slowly.",
]
cue.nl = "Schouderbladen samen, schouders laag."
cue.en = "Shoulder blades together, shoulders down."
mistakes.nl = ["Schouders optrekken naar de oren.", "Een holle rug.", "De band terug laten schieten."]
mistakes.en = ["Shrugging the shoulders to the ears.", "Arching the back.", "Letting the band snap back."]
lighter.nl = "Een lichtere band, of handen verder uit elkaar."
lighter.en = "A lighter band, or hands further apart."
harder.nl = "Een zwaardere band, of 2 s vasthouden."
harder.en = "A heavier band, or a 2 s hold."
careful.nl = "Schouderklachten: een lichte band en een kleiner bereik."
careful.en = "Shoulder complaints: a light band and a smaller range."

[band_external_rotation]
category = "activation"
name.nl = "Buitenwaarts draaien met de band"
name.en = "Band external rotation"
aliases = ["buitenwaartse rotatie met band", "external rotation with band"]
garmin = ["BANDED_EXERCISES/EXTERNAL_ROTATION"]
area.nl = "rotatorcuff (de kleine schouderdraaiers)"
area.en = "rotator cuff (the small shoulder rotators)"
equipment.nl = "lichte elastische band, vast op elleboghoogte"
equipment.en = "light resistance band, anchored at elbow height"
summary.nl = "De schouder stabiel en warm vóór het zwemmen."
summary.en = "A stable, warm shoulder before swimming."
steps.nl = [
  "Sta zijwaarts naast het anker en pak de band met de hand die het verst weg is.",
  "Houd de elleboog in een hoek van 90 graden tegen je zij; een opgerolde handdoek ertussen helpt.",
  "Draai de onderarm rustig naar buiten zonder dat de elleboog loskomt.",
  "Laat langzaam terugkomen; doe de herhalingen en wissel dan.",
]
steps.en = [
  "Stand side-on to the anchor and hold the band in the hand furthest away.",
  "Keep the elbow at 90 degrees against your side; a rolled towel between helps.",
  "Rotate the forearm slowly outwards without the elbow leaving your side.",
  "Return slowly; do the reps, then switch.",
]
cue.nl = "Elleboog tegen de zij, langzaam terug."
cue.en = "Elbow against your side, slow on the way back."
mistakes.nl = ["De elleboog van de zij laten komen.", "Draaien vanuit de romp."]
mistakes.en = ["Letting the elbow leave your side.", "Turning from the trunk."]
lighter.nl = "Een lichtere band, of zonder band."
lighter.en = "A lighter band, or no band."
harder.nl = "Een zwaardere band, of 2 s buiten vasthouden."
harder.en = "A heavier band, or a 2 s hold out."
careful.nl = "Schouderklachten: licht en binnen pijnvrij bereik."
careful.en = "Shoulder complaints: light and within a pain-free range."

[side_lying_external_rotation]
category = "activation"
name.nl = "Buitenwaarts draaien in zijlig"
name.en = "Side-lying external rotation"
aliases = ["buitenwaartse rotatie in zijlig", "side lying external rotation"]
garmin = ["SHOULDER_STABILITY/LYING_EXTERNAL_ROTATION"]
area.nl = "rotatorcuff, achterkant schouder"
area.en = "rotator cuff, back of the shoulder"
equipment.nl = "matje, eventueel een licht gewicht"
equipment.en = "mat, optionally a light weight"
summary.nl = "Kracht in de kleine schouderdraaiers, voor een stabiele schouder in het water."
summary.en = "Strength in the small shoulder rotators, for a stable shoulder in the water."
steps.nl = [
  "Lig op je zij met de bovenste elleboog in een hoek van 90 graden tegen je zij.",
  "Draai je onderarm rustig omhoog tot hij ongeveer verticaal is; de elleboog blijft tegen je zij.",
  "Laat in ongeveer 3 s terugkomen; doe de herhalingen en wissel dan.",
]
steps.en = [
  "Lie on your side with the top elbow at 90 degrees against your side.",
  "Rotate the forearm slowly up until it is about vertical; the elbow stays against your side.",
  "Lower in about 3 s; do the reps, then switch.",
]
cue.nl = "Elleboog tegen de zij, rustig 3 s terug."
cue.en = "Elbow against your side, 3 s back down."
mistakes.nl = ["De romp naar achteren laten rollen.", "Een te zwaar gewicht."]
mistakes.en = ["Rolling the trunk back.", "Too heavy a weight."]
lighter.nl = "Zonder gewicht."
lighter.en = "No weight."
harder.nl = "Een licht gewicht."
harder.en = "A light weight."
careful.nl = "Schouderklachten: zonder gewicht en een kleiner bereik."
careful.en = "Shoulder complaints: no weight and a smaller range."

[y_raise]
category = "activation"
name.nl = "Y-heffen op de buik"
name.en = "Prone Y raise"
aliases = ["y-raise op de buik", "y-raise", "floor y raise"]
garmin = ["SHOULDER_STABILITY/FLOOR_Y_RAISE"]
area.nl = "onderste deel van de monnikskapspier, schouderbladen"
area.en = "lower trapezius, shoulder blades"
equipment.nl = "matje"
equipment.en = "mat"
summary.nl = "De schouderbladen naar achteren en omlaag sturen, voor reiken boven het hoofd."
summary.en = "Set the shoulder blades back and down, for reaching overhead."
steps.nl = [
  "Lig op je buik met je voorhoofd op een handdoek en je armen schuin boven je hoofd in een Y, duimen omhoog.",
  "Trek je schouderbladen naar achteren en omlaag.",
  "Til je armen 2 s een paar centimeter op en zak rustig.",
]
steps.en = [
  "Lie on your front with your forehead on a towel and your arms overhead in a Y, thumbs up.",
  "Draw your shoulder blades back and down.",
  "Lift your arms a few centimetres for 2 s and lower slowly.",
]
cue.nl = "Duimen omhoog, schouderbladen naar achteren en omlaag."
cue.en = "Thumbs up, shoulder blades back and down."
mistakes.nl = ["Schouders optrekken naar de oren.", "Het hoofd en de borst mee optillen."]
mistakes.en = ["Shrugging the shoulders to the ears.", "Lifting head and chest along."]
lighter.nl = "Een kleinere boog, of de armen in een T."
lighter.en = "A smaller arc, or the arms in a T."
harder.nl = "3 s boven vasthouden, of op een schuine bank met een licht gewicht."
harder.en = "A 3 s hold at the top, or on an incline bench with a light weight."
careful.nl = "Schouderklachten: armen in een T en een kleiner bereik."
careful.en = "Shoulder complaints: arms in a T and a smaller range."

[wall_slide_band]
category = "activation"
name.nl = "Langs de muur omhoog met een band"
name.en = "Banded wall slide"
aliases = ["wall slide", "wall crawl", "langs de muur omhoog"]
garmin = ["BANDED_EXERCISES/WALL_CRAWL_WITH_EXTERNAL_ROTATION"]
area.nl = "schouderbladen, rotatorcuff, schouder boven het hoofd"
area.en = "shoulder blades, rotator cuff, shoulder overhead"
equipment.nl = "een muur, een lichte miniband om de polsen"
equipment.en = "a wall, a light mini band around the wrists"
summary.nl = "Reiken boven het hoofd met de schouderbladen in de goede stand."
summary.en = "Reach overhead with the shoulder blades in a good position."
steps.nl = [
  "Sta met je gezicht naar de muur, onderarmen tegen de muur op schouderbreedte, een band om de polsen.",
  "Duw de band iets uit elkaar.",
  "Schuif je onderarmen langs de muur omhoog met kleine stapjes, ribben laag.",
  "Schuif rustig terug naar beneden.",
]
steps.en = [
  "Stand facing the wall, forearms on the wall shoulder width apart, a band around the wrists.",
  "Press the band slightly apart.",
  "Slide or crawl your forearms up the wall in small steps, ribs down.",
  "Slide slowly back down.",
]
cue.nl = "Band licht uit elkaar, ribben laag."
cue.en = "Band slightly apart, ribs down."
mistakes.nl = ["Een holle rug om hoger te komen.", "Schouders die naar de oren kruipen."]
mistakes.en = ["Arching the back to get higher.", "Shoulders creeping up to the ears."]
lighter.nl = "Zonder band."
lighter.en = "No band."
harder.nl = "2 s boven, de handen even van de muur."
harder.en = "2 s at the top, lift the hands off the wall briefly."
careful.nl = "Een knellend gevoel in de schouder boven het hoofd: stop op de hoogte waar het begint."
careful.en = "A pinching feeling in the shoulder overhead: stop at the height where it starts."
```
