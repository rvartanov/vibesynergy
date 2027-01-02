# Sjablonen: van methode en doel naar een compleet schema

## Wat dit is
Een sjabloon is een compleet seizoen voor één methode, één doel en één maat (uren per week). De app stelt het samen uit deze waarden en rekent het na, voordat iemand het gebruikt (`docs/design/plan-templates.md`). De code kent alleen de opbouw; elke coachingwaarde staat hier.

Sjablonen worden nog niet gebruikt voor schema's in de app.

## Inspanning en maat
Een sjabloon legt de **inspanning** vast: herstel, rustig, tempo, racetempo, drempel of vlot. Pas bij het maken van de workout wordt dat een doel in **tempo, hartslag of vermogen**. Het schema verandert dus niet als iemand van maat wisselt.

- Alle waarden zijn percentages van de eigen drempel in die maat.
- Hartslag loopt achter. Korte snelle stukken gaan daarom op gevoel als hartslag de maat is.
- Racetempo op hartslag bij een doel dat veel langzamer is dan wat nu waarschijnlijk is: nooit lager dan rustig lopen.
- De belasting volgt uit de inspanning, niet uit de maat. Dezelfde workout telt dus altijd even zwaar.
- Loopvermogen is alleen vergelijkbaar met een drempel uit dezelfde meter.
- Met een doeltijd die realistisch is, liggen de blokken op racetempo rond het tempo van die tijd; anders rond wat haalbaar is. De training zegt welk van de twee. Een doeltijd die makkelijk, ambitieus of niet haalbaar is, wordt gezegd. Voor een triatlon wordt een doeltijd nog niet beoordeeld.
- Zonder drempel in een maat gaat de workout op gevoel (RPE).

## Herkomst
- Tempo voor de 10 km (99 tot 102 %): dezelfde berekening, voor lopers van ongeveer 40 tot 75 minuten.
- 15 km en 10 mijl, tempo: dezelfde berekening geeft 97 tot 100 % voor de 15 km (lopers van ongeveer 1:04 tot 1:38 uur) en 96 tot 99 % voor de 10 mijl (ongeveer 1:08 tot 1:46). Hartslag, vermogen en hoe zwaar racetempo telt (97 en 95, met de halve marathon op 92 en de 10 km op 100) liggen tussen die van de 10 km en de halve marathon: eigen oordeel.
- 15 km en 10 mijl, wat genoeg is: we vonden geen onderzoek naar hoeveel training deze afstanden vragen, alleen schema's uit de praktijk. Hal Higdon heeft één schema voor beide (Novice 15K & 10 Mile, 10 weken, drie keer per week): de langste loop is 8 mijl, 80 % van de 10 mijl in zijn eerste schema voor de halve marathon. Dat geeft 80 minuten naast onze 100 voor de halve. De 80 minuten voor de 15 km komen daarvandaan; de 85 voor de 10 mijl zijn eigen oordeel, iets meer voor de langere race. Zijn drukste week is 16 mijl, ongeveer 26 km en 2,5 tot 3 uur. De 150 en 160 minuten per week zijn eigen oordeel en liggen aan de onderkant daarvan. Een schema van 12 weken van een sportarts (Vroemen, Sportzorg.nl) voor wie vier of vijf keer per week loopt, heeft een langste loop van 90 minuten en weken van 175 tot 260 minuten.
- 15 km en 10 mijl, de rest is eigen oordeel, tussen de 10 km en de halve marathon: de maten, de blokken op racetempo in de lange loop (in de middelste maat hoogstens 24 minuten voor de 15 km en 27 voor de 10 mijl, met 30 voor de halve), 15 en 16 weken voor een heel sjabloon, en de aandelen van de taper. De taper duurt twee weken, net als bij de halve, met kortere blokken. De sleutelsessies zijn die van de halve marathon (`keys_of`).
- 15 km en 10 mijl hebben geen eigen minimum aantal weken: net als bij de 10 km en de halve marathon volgt dat uit wat je nu loopt en hoe snel dat mag groeien. Vanaf nul komt dat op 15 en 16 weken, met 9 voor de 10 km en 19 voor de halve marathon; wie 45 minuten achter elkaar loopt en 150 per week, heeft er 8 en 9 nodig, met 12 voor de halve.
- Tempo voor de 5 km (103 tot 106 %): dezelfde berekening, voor lopers van ongeveer 18 tot 35 minuten. De herhalingen zijn te kort voor hartslag en gaan dan op gevoel.
- Tempo voor de marathon (89 tot 94 %): dezelfde berekening geeft 92,5 tot 94 % voor lopers van 3:00 tot 5:30 uur. De ondergrens is lager, omdat zulke formules voor de helft van de recreatieve lopers minstens 10 minuten te snel uitkomen op de marathon (Vickers en Vertosick 2016, doi:10.1186/s13102-016-0052-y).
- 5 km, vanaf nul: dit schema begint verder dan een beginnersschema. De eerste loop is 20 minuten aan één stuk; het schema van de NHS begint met 1 minuut lopen en anderhalve minuut wandelen en komt pas in week 5 bij 20 minuten, en in week 9 bij 30 (`evidence-walk-run`). Wie nog geen 20 minuten achter elkaar loopt, begint dus met het kant-en-klare schema voor wandelen en lopen. De eerste vier weken (`easy_weeks_from_nothing`) zijn alleen rustig lopen, zonder versnellingen: zo lang doet de NHS van 20 naar 30 minuten. De rest van de weken, de langste loop en de verdeling van drempel en racetempo zijn oordeel: goed onderzoek naar hoeveel je voor een 5 km moet lopen, vonden we niet.
- Marathon, omvang: wie in de maand tot twee weken voor de race gemiddeld minder dan 40 km per week liep, of nooit verder dan 25 km, was trager (Fokkema 2020, doi:10.1111/sms.13725). Meer kilometers, vaker lopen en een langere langste loop gaan samen met een snellere tijd (Doherty 2020, doi:10.1016/j.jsams.2019.09.013). Dat zijn verbanden, geen bewijs van oorzaak. Genoeg is daarom ook een gemiddelde, over week 6 tot en met 3 voor de race, met de herstelweek erbij, en niet de volste week.
- Marathon, onderweg: wie een schema begint, moet 135 van de 150 minuten kunnen halen. Wie al bezig is en wat minder doet, leest pas onder 120 minuten dat het doel te ver is. In dat onderzoek ging een korte langste loop samen met een tragere marathon, niet met een marathon die niet lukte. Waar de lat precies ligt, is oordeel.
- Marathon, van kilometers naar minuten (van ons): 40 km bij 6:00 per km is 240 minuten, en 25 km is dan 150 minuten. De lopers in dat onderzoek trainden gemiddeld op 5:41 per km. Wie op 5:15 traint, heeft voor 40 km genoeg aan 210 minuten; wie op 7:30 traint, heeft er 300 nodig en komt in 240 minuten tot 32 km. Voor een langzame loper vragen we die extra tijd niet: de belasting volgt de tijd. Dat is oordeel, en die loper is dus minder ver voorbereid dan de cijfers van het onderzoek.
- Marathon, een langste loop onder de helft van de afstand (`say_under_km`): dan zegt het schema hoeveel kilometer het is en raadt het korte wandelpauzes aan. Lopers die een marathon met wandelpauzes deden, waren ongeveer even snel en hadden achteraf minder spierpijn (Hottenrott 2016, 42 lopers, doi:10.1016/j.jsams.2014.11.010).
- Marathon, laatste test acht weken voor de race: een test van 30 minuten voluit kost herstel dat dichter bij de race naar de lange lopen moet. Oordeel.
- Marathon, langste loop: hooguit 150 minuten, de grens in tijd van Daniels (*Daniels' Running Formula*). We kennen die via samenvattingen, niet uit het boek zelf. De weekberekening houdt dezelfde grens aan (`season-method`). Gepubliceerde schema's komen in kilometers hoger uit: 31 tot 35 km (Knopp 2024, doi:10.1186/s40798-024-00717-5). Een snelle loper haalt dat bijna in 150 minuten; een langzame niet, en die loopt dus bewust minder ver.
- Marathon, zwaar werk: van 92 gepubliceerde schema's zijn de meeste piramidaal, met rond 80 % onder racetempo (Knopp 2024). Of zo'n schema beter werkt, is daar niet onderzocht. Ons schema volgt die verdeling: de basis begint met tempo, net boven het marathontempo, en de drempel komt daarna.
- Marathon, taper van drie weken die steeds verder afloopt: hoorde bij de grootste winst onder recreatieve lopers (Smyth en Lawlor 2021, doi:10.3389/fspor.2021.735220). De precieze aandelen per week zijn oordeel, binnen `evidence-tapering`.
- Marathon, minste weken: 12 voor wie al loopt, het kortste onder die 92 schema's; 30 voor wie bij nul begint, de lengte van een schema voor wie nog weinig of niet loopt (Higdon, Novice Supreme). Praktijk, geen onderzoek.
- Gepolariseerd (Seiler): rustig of echt hard, met één harde sessie per week in de basis en twee in de opbouw. Bij recreatieve lopers was het verschil met drempeltraining op de 10 km klein en niet zeker: 5,0 tegen 3,6 % (Muñoz 2014, doi:10.1123/ijspp.2012-0350). In een andere proef gaf het evenveel winst, voor 17 % meer tijd (Festa 2019, doi:10.3389/fspor.2019.00070). Na 16 weken won bij goed getrainde lopers piramidaal en daarna gepolariseerd het meest op de 5 km (Filipas 2022, doi:10.1111/sms.14101).
- Gepolariseerd voor de marathon: bij 120 recreatieve lopers leverde het 11,3 minuten op tegen 8,7 voor piramidaal; beginners hadden meer aan piramidaal (Qin 2025, doi:10.1038/s41598-025-25369-7). Dat is één studie. Topmarathonlopers trainen vooral piramidaal (Casado 2022, doi:10.1123/ijspp.2021-0435). Racetempo staat daarom alleen in de laatste lange lopen en de taper.
- Gepolariseerd en racetempo: racetempo van de 10 km (99 tot 102 % van de drempel) ligt tussen rustig en hard, en staat daarom alleen in de raceweek. De lange intervallen, net erboven, zijn dan het racespecifieke werk. Racetempo van de 5 km ligt ruim boven de drempel en is dus gewoon hard. Voor de 15 km, de 10 mijl, de halve marathon en de marathon is een klein deel van het harde werk racetempo, alleen in de laatste lange lopen en de taper: dat is de uitzondering op de methode, want wie nooit op racetempo liep, kent het op de racedag niet.
- Lange intervallen (101 tot 104 % van de drempel): 4 keer 8 minuten rond 90 % van de maximale hartslag gaf meer winst dan 4 keer 4 of 4 keer 16 minuten (Seiler 2013, doi:10.1111/j.1600-0838.2011.01351.x). Dat waren 35 fietsers; de omrekening naar looptempo is van ons.
- 80/20 (Fitzgerald, *80/20 Running*, 2014): 80 % van de tijd rustig, de rest op of boven de drempel, zonder tempo ertussen. De regel komt uit het boek en het onderzoek hierboven; de sessies en hun volgorde zijn van ons en komen niet uit een verkocht schema. Racetempo van de 10 km ligt net op de drempel, een gebied dat de methode mijdt, en staat daarom alleen in de raceweek. Racetempo van de 15 km tot de marathon staat in de laatste lange lopen: zonder dat is de voorbereiding niet compleet.
- 80/20 naast piramidaal voor de marathon: herstelweken, taper en racetempo in de laatste lange lopen zijn gelijk, want die vraagt de afstand. Het harde werk verschilt. Piramidaal begint de basis met tempo en blijft in de opbouw op de drempel. 80/20 heeft geen tempo, begint op de drempel en gaat in de opbouw naar korte snelle herhalingen. Zo is hooguit een derde van de belastingsweken hetzelfde. Dat dit verschil je sneller maakt, is niet onderzocht.
- Hooguit 10 % langer per keer: een loop die meer dan 10 % langer was dan de langste van de laatste 30 dagen ging samen met meer blessures (Schuster Brandt Frandsen 2025, doi:10.1136/bjsports-2024-109380).
- Hele triatlon: lange combinaties volgens `evidence-brick-training` (BRICK-2), eten oefenen volgens `evidence-long-course-fuelling-pacing`. Racetempo op de fiets (65 tot 75 % van FTP) komt uit `workout-method`. De uren, de lengtes, het om en om van lange rit en lange loop en wat genoeg is, zijn praktijk en oordeel.
- Fietsen, trainingsverdeling: getrainde fietsers reden 7,5 tot 11,7 uur per week, meestal piramidaal of gepolariseerd (Galán-Rioja 2023, doi:10.1123/ijspp.2022-0302). In een onderzoek naar een dieet reden 26 getrainde mannen ongeveer 8 uur per week (Sitko 2020, doi:10.20960/nh.03103). De maten liggen daaromheen; de kleinste is oordeel.
- Coggan: in de basis tempo en sweetspot, in de opbouw drempel en VO2max, elke 4 tot 6 weken een FTP-test (`method-coggan`). Onze sjablonen testen om de 8 weken, in een herstelweek. Ongeveer driekwart is rustig; vanaf 8 uur per week minstens 80 % (`evidence-intensity-distribution`). Dat sweetspot beter werkt dan andere verdelingen is niet aangetoond.
- Coggan zonder vermogensmeter: dezelfde sessies op hartslag (`[ride_power]` in `workout-method`) of op gevoel. Bij herhalingen van 3 tot 5 minuten loopt de hartslag achter; ga daar op gevoel.
- Drempel en VO2max op de fiets: 8 keer 4 minuten op 85 % van het piekvermogen gaf de grootste winst op een tijdrit van 40 km, 2,8 % (Stepto 1999, doi:10.1097/00005768-199905000-00018). Zes tot twaalf sessies van 6 tot 9 keer 5 minuten maakten getrainde fietsers in 4 tot 7 weken ook sneller (Lindsay 1996, doi:10.1097/00005768-199611000-00013; Westgarth-Taylor 1997, doi:10.1007/s004210050164). Dat waren kleine groepen getrainde fietsers, op 80 % van hun piekvermogen. Bij ons staat er hooguit 5 keer 5 minuten, want onze zone loopt door tot 120 % van FTP. Dat is oordeel. Wie nog geen hard werk deed, krijgt ook in een kort seizoen eerst twee keer tempo of sweetspot.
- Racevermogen op de fiets: tijdrit 95 tot 100, wegwedstrijd 85 tot 95 en gran fondo 72 tot 80 % van FTP. De eerste twee volgen Coggans intensiteit per soort rit, uit de tweede hand; de gran fondo is oordeel, net onder zijn 75 tot 85 % omdat de dag langer duurt. Die 95 tot 100 % past bij een tijdrit van ongeveer een uur. Een kortere gaat harder: FTP is hier 95 % van wat je 20 minuten volhoudt, dus in een tijdrit van 20 minuten is dat ongeveer 105 %. Hoe zwaar het telt (99, 94 en 84) is ons oordeel.
- Piramidaal en Friel voor de gran fondo: minstens 80 % rustig en één sleutelsessie per week. Piramidaal gaat van tempo naar drempel; Friel begint met kracht op de fiets en tempo, dan sweetspot, dan lange blokken rond de drempel. De volgorde per week is van ons.
- Wat genoeg is voor een fietsrace is oordeel: 90 minuten en 4 uur per week voor een tijdrit, 2,5 en 5,5 uur voor een wegwedstrijd, 4 en 7 uur voor een gran fondo. Kracht komt daar nog bij: het kleinste tijdritschema vraagt in zijn zwaarste week 5 tot ruim 6 uur, naar waar je begint. Wie daar geen tijd voor heeft, krijgt geen schema en leest waarom. Schema's voor een rit van 160 km hebben een langste rit van 4 tot 6 uur. Van niets duurt het minstens 12 weken tot een wegwedstrijd en 16 tot een gran fondo.
- Zwemmen met CSS: elke week één sessie op de zwemdrempel, een lange zwem en techniek, om de 8 weken een test (`method-css`, Swim Smooth). Vanaf vier dagen komt er een tweede sleutelsessie bij; die is in de basis rustiger dan de drempel. Dat er twee zijn, is ons oordeel.
- Zes keer 5 minuten op 5 % onder de kritische zwemsnelheid, met 2,5 minuut rust, hielden acht getrainde zwemmers vol; 5 % erboven maar ongeveer 20 minuten (Dekerle 2016). Zulke lange rust is anders dan onze 15 tot 20 seconden, dus het onderzoek onderbouwt onze sets niet. Dat een drempelsessie hooguit 1800 m en hooguit 36 minuten op drempel is, en de tweede korter, is oordeel.
- Hoe ver je zonder stop zwemt, groeit stap voor stap: eerst stukken tot 400 m, daarna hooguit anderhalf keer het langste stuk tot dan toe. De eerste zwem helemaal zonder stop is hooguit 2,5 keer zo lang als dat stuk. Dat is oordeel; een onderzoek vonden we niet.
- Ook bij oudere zwemmers ligt CSS dicht bij de drempel (Rizzato 2018).
- Verdeling: de beste openwaterzwemmers zwemmen ongeveer 77 % rustig, 18 % middel en 5 % hard (Baldassarre 2019). In onze belastingsweken is 65 tot 92 % rustig; Swim Smooth zelf vraagt meer hard werk: van elke drie sessies één op CSS en één net eronder. Bij recreatieve zwemmers is hier weinig onderzoek naar; bij masters hielp meer omvang op 400 en 2000 m en meer intensiteit op de drempel en 100 m (Pugliese 2015).
- Racetempo zwemmen is oordeel: 750 m net sneller dan CSS, 1500 m op CSS, 3800 m en 5 km daaronder (zone 3). Hoe zwaar het telt (103, 100, 90 en 88) ook.
- Wat genoeg is voor een zwemrace is oordeel: 750 en 1500 m één keer zonder rust, voor 3800 m 3000 en voor 5 km 3800 m zonder rust. Per week 3, 4,5, 7 en 8,5 km. Van niets duurt het minstens 20 weken tot 3800 m en 24 tot 5 km. De lange zwem is voor 750 en 1500 m langer dan de 45 minuten van `season-method`: met in- en uitzwemmen past 1500 m zonder rust daar niet in.
- Hartslag stuurt een zwemtraining slecht: hartslag en bedoelde inspanning zijn in het water niet uitwisselbaar (Sixsmith 2023). Zonder CSS gaat het op gevoel.
- Wat je zwom, telt naar de meters: de helft van de meters is de helft van de training, hoe lang je er ook over deed. Alleen bij techniek mag een horloge 15 % missen, omdat het oefeningen niet altijd meet. Dat is oordeel.
- Fietsen op hartslag: de omrekening `[ride_power]` in `workout-method`.
- Tempo voor de halve marathon (95 tot 98 % van het tempo dat je een uur volhoudt): uitgerekend met de formules van Daniels en Gilbert, voor lopers van ongeveer 1:18 tot 2:20 uur.
- Drempel op hartslag: Friel. Vermogen: interpretatie van de vijf zones in `workout-method`. Overige grenzen: interpretatie.
- Verdeling van de intensiteit: `evidence-intensity-distribution`. Taper: `evidence-tapering`. De weekindeling, de minuten en de grens voor een zware dag zijn praktijk en oordeel, geen bewezen getallen.

### Sprint, olympische en halve triatlon
De opbouw is die van de hele triatlon. Wat per afstand anders is, en hoe zeker dat is:

- **Sleutelsessies**: in de opbouw volgt de lengte van de herhalingen Friels intervallen per afstand: 3 minuten voor de sprint, voor de olympische afstand 6 minuten lopend en 8 op de fiets, voor de halve 12 minuten lopend en 20 op de fiets. Het aantal groeit. De methode van een coach, geen onderzoek. Anders dan bij hem: de kleine sprint doet de 3 minuten op de drempel en niet erboven, omdat die maat voor beginners is. Een week met weinig ruimte krijgt minder of kortere herhalingen. De basis, de piekweek en de taper zijn ons oordeel.
- **Snel op de fiets** (106 tot 120 % van FTP, voor de herhalingen van 3 minuten) is het VO2max-niveau van Coggan.
- **Racetempo op de fiets** is half 70 tot 80, olympisch 80 tot 90 en sprint 90 tot 100 % van FTP. Een eigen tabel van Friel vonden we niet, alleen twee bronnen uit de tweede hand, en die spreken elkaar tegen: Tri247 noemt deze drie getallen, een overdruk uit The Power Meter Handbook geeft voor de olympische afstand en de sprint samen 90 tot 104 %. Voor de halve zijn ze het eens (70 tot 80 %). We kiezen het lagere: het is per afstand gegeven, een recreatieve sporter fietst langer over 40 km dan een snelle, en te hard fietsen kost de loop erna meer dan te rustig. De hartslag ernaast is onze omrekening.
- **Hoe zwaar racetempo telt** (85, 93 en 99 voor half, olympisch en sprint, met de drempel op 100) is ons eigen oordeel, gelegd bij die percentages.
- **Racetempo bij het lopen** ligt onder dat van dezelfde afstand zonder fietsen, en verder eronder na een langere rit. Hoeveel is oordeel: over recreatieve triatleten is weinig bekend.
- **Uren, half**: veertien recreatieve triatleten trainden 13 weken lang 12 tot 13 uur per week (Sellés-Pérez 2019). De grote maat komt daar in de buurt. De kleinere maten zijn oordeel, gelegd naast racetijden van iets meer dan vijf uur.
- **Uren, olympisch**: negen recreatieve triatleten trainden in de laatste weken ongeveer 6 uur per week en over het jaar bijna 9 (Falk Neto 2021), met per week 2 keer zwemmen, 3 keer fietsen en 3 keer lopen. De maten liggen daaromheen. Zij deden minder dan de helft rustig; het onderzoek raadt meer rustig werk aan, en dit schema doet dat. Een kleine groep.
- **Uren, sprint**: we vonden geen onderzoek naar wat recreatieve sporters nodig hebben. Oordeel, afgeleid van de olympische afstand: de minst zekere getallen hier.
- **Wat genoeg is**, is oordeel: de rit en de loop dicht bij of boven de tijd die ze in de race duren, de raceafstand gezwommen zonder stop, en twee lange combinaties. Voor de sprint en de olympische afstand zijn de rit en de loop langer dan in de race, omdat het uithoudingsvermogen daar ook uit de hele week komt.
- **Onderweg**: een combinatie of een lange zwemsessie die wat korter uitviel (vanaf 80 %) telt niet als genoeg, maar maakt het doel krap en niet te ver weg. Hetzelfde geldt als één van de twee lange zwemsessies wegvalt. Oordeel.
- **Zwemmen heeft twee lijnen.** *Genoeg* is wat nodig is om de race uit te zwemmen: voor de hele afstand twee keer per week en twee keer 2500 m zonder stop. *Het streven* (`aim`) is SWIM-1: drie keer per week en de raceafstand zonder stop voor de taper (3800 m; half 1900 m). Het schema maakt het streven als de week er ruimte voor heeft, en zegt het als dat niet lukt. De lijnen verschillen omdat wie op de race iets minder ver zwom die nog uitzwemt, in een rustig tempo en vaak met wetsuit, maar ontspannener uit het water komt als de afstand vertrouwd is; dat is oordeel. Andere sporten geven er niets voor op. Voor olympisch (1500 m) en sprint (750 m) is het streven twee keer per week: die afstand is dan al vertrouwd. SWIM-1 gaat over een lange zwemafstand; de waarden voor olympisch en sprint zijn eigen keuze. Verder dan genoeg groeit de zwem zonder stop hooguit 20 % per stap (naar SWIM-2).
- **Een kortere triatlon onderweg** is een lange rit met een loop er direct achter op racetempo, dus hij telt als een van de lange combinaties als hij lang genoeg duurt: vanaf 270 minuten voor de hele, 150 voor de halve, 75 voor de olympische en 60 voor de sprint. Dat is ongeveer de rit met de korte loop die zo'n combinatie minstens vraagt. Eigen keuze.
- **Testen**: zwemmen om de 8 weken (SWIM-4), fietsen en lopen om de 12 (`retest_weeks` van `season-method`). Zijn er te weinig herstelweken, dan staat de zwemtest naast die van een andere sport, met minstens een dag ertussen.
- **Dagen**: de kleinste maten vragen vier dagen, ook de sprint. Op drie dagen passen twee keer zwemmen, fietsen en lopen alleen door de lange loop of de rustige rit weg te laten, en is er geen dag over voor kracht. Wie drie dagen kiest, krijgt daarom te lezen wat er mist. De middelste halve past ook op vijf dagen: de derde zwemles maakt dan plaats voor kracht, meestal één keer per week. Oordeel.
- **Lange dag, half**: vanaf 150 minuten fietsen of 90 minuten lopen; bij de hele is dat 210 en 120. In een weekend is er hooguit één, zodat na een lange rit met racetempo geen lange loop volgt: de loop is dan hooguit 75 minuten, of 72 % van zijn eigen lengte. Eigen keuze.
- **Combinaties**: direct na de rit een loop, met racetempo in allebei. Eigen keuze, uit `evidence-brick-training`; onderzoek naar langere programma's is er weinig en met kleine groepen. Moet een week lichter, dan wordt eerst de sleutelsessie korter en blijft de combinatie met racetempo. Zolang een lange rit of loop korter is dan de afstand vraagt, gaat die ook voor de sleutelsessie: eigen oordeel.
- **Taper**: twee weken voor de halve en de olympische afstand, één voor de sprint. Onderzoek steunt tot drie weken (`evidence-tapering`); de duur per afstand is een keuze.
- Vanaf de olympische afstand omlaag ligt het racetempo rond de drempel. Daarom telt het bij alle drie als hard werk dat maar langzaam mag groeien.
- Voor wie ouder is dan 40 is het schema hetzelfde: 48 uur tussen zware dagen, in de basis twee keer kracht per week en hard werk dat blijft (`evidence-masters-athletes`). Een herstelweek na elke twee weken zit nog niet in deze sjablonen.

Bronnen:
- Sellés-Pérez S et al. J Hum Kinet 2019. doi:10.2478/hukin-2018-0077
- Selles-Perez S et al. J Sports Sci Med 2019;18:708–715.
- Falk Neto JH et al. Sports 2021;9:94. doi:10.3390/sports9070094
- Etxebarria N, Mujika I, Pyne DB. Sports 2019;7:101. doi:10.3390/sports7050101
- Friel J. The Triathlete's Training Bible (2016), en zijn artikel over intervaltraining voor triatlon (2011, bijgewerkt in 2024).
- Coggan AR. Power Training Levels, TrainingPeaks. En: Allen H, Coggan A. Training and Racing with a Power Meter.
- Baldassarre R e.a. 2019. doi:10.1123/ijspp.2017-0845
- Dekerle J 2016. doi:10.1123/ijspp.2015-0429. Rizzato A 2018. doi:10.23736/S0022-4707.17.07570-3
- Pugliese L 2015. doi:10.1123/ijspp.2014-0171. Sixsmith H 2023. doi:10.1123/ijspp.2023-0009
- Newsome P, Young A. Swim Smooth (Wiley, 2012).
- Friel over racevermogen, uit de tweede hand: Tri247; The Power Meter Handbook (2012), overdruk.
- 15 km en 10 mijl: Higdon H. Novice 15K & 10 Mile, Intermediate 15K & 10 Mile en Novice 1 Half Marathon, halhigdon.com. Vroemen G. Trainingsschema 15 km, 4-5x per week, Sportzorg.nl. Praktijk, geen onderzoek.

## Vorm
- `[efforts]`: wat elke inspanning meetelt. `[measures.<sport>.<inspanning>]`: het doel per maat.
- `[steps.<workout>]`: de inspanning per stap. `[workouts]`: extra workouts voor sjablonen.
- `[goal_time]`: hoe een doeltijd beoordeeld wordt. De winst per 12 weken is oordeel.
- `[rules]`: grenzen voor elk sjabloon. `[goals]`: wat een doel vraagt, per maat. `[methods]`: hoe een methode traint.
- Sleutelsessies staan als workout, herhalingen, minuten (zwemmen: meters). Weken tellen terug vanaf de race.
- Wie de sport helemaal niet doet (nul, iets anders dan niet opgegeven) begint bij de eerste stappen uit `[rules]` en nooit bij de eerste week van een sjabloon alsof die al gedaan is. Het schema is compleet en het oordeel zegt erbij dat dit geen schema voor een eerste loop is (`from_nothing`, hooguit krap). Bij hardlopen geldt dat voor het hele schema: het begin telt, niet de eerste gelopen week.
- Een rustige loop met versnellingen is een derde van de week lang, minstens 20 minuten, en in een belastingsweek hooguit 10 minuten langer dan de kortste rustige loop (`[rules] strides`). Praktijk en oordeel.
- Een triatlonweek staat als dag, sport, rol en rang (1 is het belangrijkst).
- `[methods.<methode>.by_goal.<doel>]`: wat de methode voor dat doel anders doet; wat er niet staat, is als bij de methode.
- `[blocks]`: een plan zonder wedstrijd. Twaalf weken in het ritme van de methode (drie weken belasting, één herstelweek), alleen de basis, met een test in de laatste week. Geen opbouwfase, piek, taper of racetempo. `[blocks.goals]`: welke methode welk blok kan dragen; de maten en de sleutelsessies komen van de sjablonen hierboven.

## Voor wie
- De maat 'klein' van de hele triatlon is om hem uit te doen, voor wie al regelmatig zwemt, fietst en loopt. Wie bij nul begint, heeft er minstens acht maanden voor nodig; het oordeel zegt dat. Een klein jaar geeft meer ruimte voor een gemiste week.
- De 5 km is ook voor wie nu niet loopt, als 20 minuten achter elkaar lukt; anders eerst het schema voor wandelen en lopen, en het oordeel zegt dat. Korter dan negen weken is er dan te weinig tijd: zo lang doet de NHS over een eerste 5 km, en die begint met wandelen.
- De marathon vraagt minstens vier loopdagen en dat je al loopt. Drie dagen is alleen genoeg voor wie nu al veel loopt.
- Een loop van 14,5 tot en met 15,5 km krijgt het sjabloon van de 15 km, een loop daarboven tot en met 17 km dat van de 10 mijl. Bij een doeltijd volgt racetempo de eigen kilometers van de race.
- Wie voor de marathon bij nul begint, heeft er ongeveer 36 weken voor nodig, en ook dan is het krap. Met minder zegt de app dat er te weinig tijd is, en wat wel kan: vanaf welke dag, of welke kortere afstand. Er komt geen schema, tenzij je zelf kiest voor een schema dat het doel niet haalt. Eerst een halve marathon is verstandiger. Wie klachten, een hartziekte of een andere aandoening heeft, overlegt eerst met een arts.
- Een geplande vakantie en een nieuw marathonschema: haalt het schema alleen door die vakantie minder dan 90 % van wat de marathon vraagt, dan komt er vanaf 80 % toch een schema (`tight_share_holiday`). Het schema zegt dan dat het krap is, waardoor, en wat het haalt. Er komt geen training bij om het gat te vullen. Onder 80 % komt er geen schema. Die 80 % is ons eigen oordeel en komt niet uit onderzoek. Voor ziekte, een beperking, gemiste weken, te weinig uren en andere afstanden geldt dit niet.
- De langste loop van de marathon stopt op tijd en niet op afstand. Wie over de marathon vijf uur doet, loopt in 150 minuten ongeveer de helft; langer lopen kost dan vooral herstel. Dat laatste is oordeel, geen onderzoek.
- De leeftijd verandert een sjabloon niet. De grenzen volgen op wat iemand nu echt doet, en dat telt op elke leeftijd. Wie meer herstel nodig heeft (`evidence-masters-athletes`), kiest minder dagen.
- Gepolariseerd past het best bij wie minstens vijf dagen loopt. Met drie of vier dagen blijft er één harde sessie per week over. Voor een eerste marathon is piramidaal de veiligste keuze.
- Fit blijven doet alleen de methode Fit blijven: één stevige training per week (FIT-3), elke vier weken een andere vorm (FIT-4), twee keer kracht, en de week blijft even groot zodra hij past. Bij weinig uren gaat eerst de kracht van twee naar één keer (FIT-5: één keer houdt vast wat er is), dan wordt de sport korter, en pas als de eerste stappen niet passen vervalt de kracht. Die volgorde is oordeel. Weinig uren worden nooit geweigerd. Onder 150 minuten per week (FIT-1) komt er ook een blok; het zegt erbij dat het minder is dan het advies.
- Een basis houden of opbouwen doen de methodes die een eigen basisperiode hebben. De andere zijn gemaakt om naar een wedstrijd toe te werken.
- Twaalf weken voor een blok is onze eigen keuze. Regel FIT-7 van `evidence-stay-fit` adviseert een vaste test om de zes tot twaalf weken (bewijskracht C: een advies, geen gemeten grens). Daaruit leiden wij af dat een blok niet langer dan twaalf weken zonder test hoort te zijn; over de lengte van een blok zegt de regel niets. De test mag 30% van de laatste week zijn in plaats van 20%, omdat er daarna niets zwaars meer komt. Anders kreeg wie twee uur per week traint nooit een test. Een kortere vorm van deze testen kent de kennisbank niet. Is de week ook daarvoor te klein, dan is er geen test en zegt het plan dat.
- Wat niet bekend is, begint met de eerste stappen van een beginner, per sport. Wie een sport helemaal niet doet ook, en dat staat per sport in het oordeel (`from_nothing`). Wie minder doet dan die eerste stappen, begint daar ook: een beetje trainen levert niet minder op dan niets. Zou zwaar werk in de eerste weken zo'n kleine week klein houden, dan begint het plan net zo rustig als vanaf niets.
- De kortste techniekzwemles past altijd, ook voor wie weinig en langzaam zwemt: daar begint het zwemmen en groeit het vandaan. Zolang de week geen plek heeft voor twee keer zwemmen, wordt die ene keer langer, voor hard werk uit, tot er twee passen. Eigen keuze.
- Wie ooit lang fietste of liep maar weinig traint, houdt naast de lange sessie plek voor de kortste rustige van die sport: alleen een lange sessie per week is geen opbouw. Eigen keuze.
- Naast een eigen vaste training mag een rustige loop de kortste zijn die er is (20 minuten). Anders komt de week steeds een paar minuten tekort voor nog een loop en groeit de lange loop niet. Bij triatlon gaat een lange rit of loop die nog achterligt op wat de afstand vraagt, dan voor een sleutelsessie. Eigen keuze.
- In een korte week blijft elke sport erin. De lange rit en de lange loop wachten dan met groeien.
- Hard werk groeit per week in kleine stappen. Een gemiste sleutelsessie schuift door.
- Per lengte (de week, de langste sessie, het harde werk; bij triatlon per sport en samen) houdt het schema bij wat je nu aankunt. Trainen houdt dat vast en laat het met de gewone stap groeien. Een gemiste of grotendeels gemiste week laat er een deel van over, minder naarmate het langer geleden is (`after_gap_shares`, na een maand `after_break_share`, en na elke maand daarna nog eens dat deel: na twee maanden een kwart); daarna mag er elke week een stap bij (`after_gap_step`), geteld vanaf wat je echt deed, tot je terug bent bij wat het schema vraagt.
- Een beetje trainen levert voor wat je daarna mag niet minder op dan niets doen, en meer doen niet minder dan minder doen.
- Geen week die nog komt is zwaarder dan dezelfde week in het schema zoals het begon: niet in minuten, niet in de langste sessie (per sport) en niet in hard werk. Dat geldt ook voor het racetempo in de lange rit en de loop erna. Wat je deed, kan een week lichter maken, nooit zwaarder. Eigen keuze.
- De week en de langste sessie volgen op de zwaarste week en de langste sessie die je in de laatste vier weken echt deed (de week per sport en samen): de gewone stap, of de stap van de weg terug, meer. Een herstelweek die je deed, houdt wat je had bereikt, maar maakt weken waarvan je maar een deel deed niet alsnog tot volle weken. Dat geldt ook wanneer het schema je naar zijn eigen week toe tilt (de volgende punten), na weken waarvan je het meeste maar niet bijna alles deed. De grens van de regel zelf is nooit lager dan wat de tijd zonder overlaat (na een maand `after_break_share` van wat hij was): wie 100 minuten liep, begint na een maand zonder niet opnieuw bij de eerste stappen, en een beetje doen in die maand levert niet minder op dan niets.
- Een week zonder één trainingsdag (vakantie) komt in de plaats van de herstelweek vlak ervoor of erna: die wordt een gewone trainingsweek. Komt de volgende te snel, na minder belastingsweken dan de methode heeft, dan schuift hij een week op, maar nooit tot vlak voor de piek, behalve als een methode met drie belastingsweken op rij daar zelf al een herstelweek heeft. Dichter bij de race blijft het ritme zoals het was, zodat de belasting naar de race toe blijft lopen. De test van een verplaatste herstelweek gaat mee. Dat een gemiste week als herstelweek telt, staat in `season-method` (`missed_is_recovery`); hoe de weken eromheen schuiven is onze eigen keuze.
- Wat een gemiste week van de langste sessie overlaat, wordt afgerond op de dichtstbijzijnde vijf minuten, niet naar beneden: een gemiste week kost zo geen ronde stap extra.
- Wie minstens 90% van een sessie deed, deed de sessie: niemand traint op de minuut. Tussen 70% en 90% is er geen sprong. Wat je daarna mag, ligt dan gelijkmatig tussen twee antwoorden: dat van de regel voor wat je deed (bij 70% en lager), en dat voor iemand die in elke grotendeels gedane week alles deed wat gevraagd was (vanaf 90%); die laatste miste dezelfde weken als jij. Dat optillen is hooguit een gewone stap boven wat je schema in de laatste vier weken echt had opgezet; een week die je helemaal miste, telt daarin voor niets, dus na een onderbreking bouwt het schema verder vanaf je eerste weken terug. De 90% en deze vorm zijn onze eigen keuze.
- Een sessie die je helemaal oversloeg, hoort bij wat de week vroeg.
- Een week telt tegen wat hij vroeg. Een herstelweek of taper die je deed, telt als de belastingsweken ervoor. Een week die iets niet vroeg (geen lange loop in het weekend van de lange rit, geen hard werk in een herstelweek) zegt daar niets over: één gemiste sessie telt als één sessie.
- Een herstelweek blijft een herstelweek, ook op de weg terug. Vlak na een pauze is hij ongeveer zo groot als de eerste week terug. Wie op weinig dagen loopt of meer loopt dan de maat vraagt, loopt in een herstelweek per keer langer, zodat ook die week rond het deel van de methode (`week_shares`) uitkomt.
- Wie van één week 70% doet, houdt wat het schema had bereikt. Wie van elke week 70% doet, krijgt niet dezelfde week nog eens: elke week wordt iets kleiner opgezet, omdat hij volgt op wat je echt deed, en het doel raakt buiten bereik. Een schema voor 10 km dat begint met een week van 85 minuten en een lange loop van 35, staat na tien van zulke weken op 60 en 20. Hoe dichter bij 90%, hoe meer van de groei van het schema je meekrijgt. Wie meer doet, krijgt niet vanzelf meer.
- Voor het doel is het krap onder wat genoeg is, en te weinig onder 80% daarvan (eigen keuze). Van de twee lange combinaties voor een hele triatlon mag er één wegvallen: dat is krap, niet te weinig.
- Minder dan 48 uur voor de race staat er geen hard werk, geen lange dag en geen kracht. Dat is dezelfde ruimte als tussen twee zware dagen; het is onze eigen keuze.
- Een eigen vaste training die langer is dan de sessie waar die voor staat, kost in de taper geen training: de kortste rustige blijft, zolang de week hooguit 59 % van de zwaarste is. Dat is 41 % minder, het minste uit `evidence-tapering`; die houdt ook het aantal trainingen vast. Anders heeft de week er één minder.
- Wie niets over kracht zegt, krijgt het één keer per week zolang de week minder dan 120 minuten van de sport heeft (alleen lopen, fietsen of zwemmen). Eén keer is 45 tot 55 minuten: binnen de 30 tot 60 minuten per week met de meeste gezondheidswinst, en één keer per week houdt kracht vast (`evidence-stay-fit`). Twee keer duurt tot bijna twee uur en zou meer zijn dan de sport zelf. De grens van 120 minuten is oordeel. Wie kracht kiest, krijgt die van de methode. Bij een triatlon zit de kleinste week ruim boven die grens.
- Harde minuten die een opname laat zien buiten het werk dat meetelt (in een rustige training, of in een training naast het schema) tellen als drempelwerk mee voor de vraag of die dag zwaar was. Ze geven alleen ruimte rond die dag; als gedaan werk van het schema tellen ze niet.
- Een sleutelsessie telt als gedaan vanaf 70 % van het harde werk. Alleen de tijd rustig volmaken telt niet, en dan komt de sessie terug. Of het hard was, blijkt uit de opgenomen hartslag, of op de fiets uit het vermogen. Hartslag loopt achter; daar houdt de app rekening mee. Bovenin rustig telt nog als rustig. Is dat niet bekend, dan telt de sessie als gedaan: niet weten is iets anders dan niet doen. Die 70 % is onze eigen keuze.
- Een lange combinatie is een rit met direct erna een loop, allebei met racetempo. Eerst lopen telt niet, en een paar snelle minuten in een rustige rit en loop ook niet.
- Vaak lopen gaat voor ver lopen. De lange loop is hooguit de helft van de week, met 5 minuten speling voor het afronden, en nooit langer dan de langste van de maat, ook voor wie ooit verder liep. Met twee loopdagen is hij dus hooguit 10 minuten langer dan de andere loop; voor een halve marathon is dat krap. Eigen keuze.
- Wie bijna niets loopt, bouwt op vanaf twee keer 20 minuten per week. Minder dan twee keer in een belastingsweek komt alleen voor bij wie één loopdag heeft. Eigen keuze.

```toml
# Inspanning is hoe zwaar een stuk is. `above_easy`: telt als werk (alles boven rustig).
# `counts`: telt mee voor een zware dag als drempelwerk of als racetempo.
# `load`: belasting per uur; een uur op de drempel is 100. Zo telt een workout in elke maat even zwaar.
[efforts.recovery]
load = 40
above_easy = false
[efforts.easy]
load = 60
above_easy = false
[efforts.strides]
load = 70
above_easy = false
[efforts.tempo]
load = 88
above_easy = true
counts = "race"
[efforts.race]
load = 92
above_easy = true
counts = "race"
# Een race van 10 km loop je rond je drempel; dan telt racetempo ook zo zwaar.
[efforts.race.at.10k]
load = 100
counts = "threshold"
# 15 km en 10 mijl liggen tussen de 10 km en de halve marathon, net onder de drempel. Oordeel.
[efforts.race.at.15k]
load = 97
counts = "threshold"
[efforts.race.at.10mi]
load = 95
# Een race van 5 km loop je boven je drempel.
[efforts.race.at.5k]
load = 108
counts = "threshold"
# Een marathon loop je tussen rustig en tempo.
[efforts.race.at.marathon]
load = 82
# Een hele triatlon rijd je net boven rustig.
[efforts.race.at.full]
load = 70
# De kortere triatlons, naar het racetempo hieronder: oordeel. Vanaf de olympische afstand omlaag ligt dat
# rond de drempel.
[efforts.race.at.middle]
load = 85
[efforts.race.at.olympic]
load = 93
[efforts.race.at.sprint]
load = 99
counts = "threshold"
# De fietsraces, naar het racevermogen hieronder: oordeel. Een tijdrit rijd je op je drempel.
[efforts.race.at.time_trial]
load = 99
counts = "threshold"
[efforts.race.at.road_race]
load = 94
[efforts.race.at.gran_fondo]
load = 84
# De zwemraces: hoe korter, hoe verder boven de zwemdrempel (CSS). Oordeel.
[efforts.race.at.750m]
load = 103
counts = "threshold"
[efforts.race.at.1500m]
load = 100
counts = "threshold"
[efforts.race.at.3800m]
load = 90
[efforts.race.at.5k_swim]
load = 88
[efforts.sweetspot]
load = 94
above_easy = true
counts = "race"
[efforts.threshold]
load = 98
above_easy = true
counts = "threshold"
# Net boven de drempel: herhalingen van 5 tot 8 minuten.
[efforts.hard]
load = 104
above_easy = true
counts = "threshold"
[efforts.fast]
load = 110
above_easy = true
counts = "threshold"
[efforts.test]
load = 102
above_easy = true
counts = "threshold"

# Elke maat als % van de eigen drempel; een hoger percentage tempo is sneller. Ontbreekt een
# maat, dan gaat dat stuk op gevoel (RPE).
[measures.run.recovery]
pace = [65, 77]
heart_rate = [70, 84]
power = [60, 75]
rpe = [1, 2]
[measures.run.easy]
pace = [75, 87]
heart_rate = [75, 89]
power = [68, 80]
rpe = [2, 3]
[measures.run.strides]
rpe = [8, 9]
[measures.run.tempo]
pace = [93, 97]
heart_rate = [90, 95]
power = [90, 95]
rpe = [5, 6]
[measures.run.threshold]
pace = [97, 101]
heart_rate = [95, 100]
power = [95, 100]
rpe = [6, 7]
# Zo hard als je 4 keer 8 minuten volhoudt, rond 90 % van de maximale hartslag (Seiler 2013).
[measures.run.hard]
pace = [101, 104]
heart_rate = [100, 104]
power = [100, 104]
rpe = [7, 8]
[measures.run.fast]
pace = [104, 108]
power = [103, 110]
rpe = [8, 9]
[measures.run.test]
rpe = [9, 10]
[measures.run.race.half]
pace = [95, 98]
heart_rate = [92, 97]
power = [92, 97]
rpe = [6, 7]
# 15 km en 10 mijl: dezelfde berekening als de andere afstanden; hartslag en vermogen ertussenin.
[measures.run.race.15k]
pace = [97, 100]
heart_rate = [94, 99]
power = [95, 100]
rpe = [6, 7]
[measures.run.race.10mi]
pace = [96, 99]
heart_rate = [93, 98]
power = [94, 99]
rpe = [6, 7]
[measures.run.race.10k]
pace = [99, 102]
heart_rate = [96, 101]
power = [97, 102]
rpe = [7, 8]
# Herhalingen op 5 km-tempo zijn te kort voor hartslag: dan op gevoel.
[measures.run.race.5k]
pace = [103, 106]
power = [102, 108]
rpe = [8, 9]
[measures.run.race.marathon]
pace = [89, 94]
heart_rate = [90, 94]
power = [86, 92]
rpe = [5, 6]

# Na een lange rit: rustig genoeg om een marathon vol te houden. Oordeel.
[measures.run.race.full]
pace = [76, 84]
heart_rate = [80, 87]
power = [70, 78]
rpe = [3, 4]
# Lopen na het fietsen in de kortere triatlons: onder het tempo van dezelfde afstand zonder
# fietsen (`half` en `10k` hierboven), meer naarmate de rit langer was. Oordeel: over het tempo
# van recreatieve triatleten is weinig bekend.
[measures.run.race.middle]
pace = [87, 93]
heart_rate = [87, 93]
power = [84, 91]
rpe = [5, 6]
[measures.run.race.olympic]
pace = [92, 97]
heart_rate = [92, 98]
power = [90, 96]
rpe = [6, 7]
[measures.run.race.sprint]
pace = [96, 101]
heart_rate = [95, 101]
power = [95, 101]
rpe = [7, 8]

# Fietsen: vermogen als % van FTP; hartslag volgens `[ride_power]` in `workout-method`.
[measures.ride.recovery]
heart_rate = [60, 73]
power = [50, 62]
rpe = [1, 2]
[measures.ride.easy]
heart_rate = [73, 81]
power = [62, 72]
rpe = [2, 3]
[measures.ride.tempo]
heart_rate = [84, 92]
power = [76, 87]
rpe = [5, 6]
[measures.ride.sweetspot]
heart_rate = [92, 96]
power = [88, 93]
rpe = [6, 7]
[measures.ride.threshold]
heart_rate = [97, 101]
power = [95, 100]
rpe = [7, 8]
# Herhalingen van een paar minuten (Coggan, niveau 5); de hartslag komt daar te laat voor.
[measures.ride.fast]
power = [106, 120]
rpe = [8, 9]
[measures.ride.test]
rpe = [9, 10]
[measures.ride.race.full]
heart_rate = [76, 83]
power = [65, 75]
rpe = [3, 4]
# Vermogen per afstand voor recreatieve triatleten naar Friel, uit de tweede hand; hartslag met de omrekening
# `[ride_power]`.
[measures.ride.race.middle]
heart_rate = [80, 87]
power = [70, 80]
rpe = [4, 5]
[measures.ride.race.olympic]
heart_rate = [87, 94]
power = [80, 90]
rpe = [6, 7]
[measures.ride.race.sprint]
heart_rate = [94, 101]
power = [90, 100]
rpe = [7, 8]
# Fietsraces, naar Coggans intensiteit per soort rit; hartslag met de omrekening `[ride_power]`.
[measures.ride.race.time_trial]
heart_rate = [97, 101]
power = [95, 100]
rpe = [7, 8]
[measures.ride.race.road_race]
heart_rate = [91, 97]
power = [85, 95]
rpe = [6, 7]
[measures.ride.race.gran_fondo]
heart_rate = [81, 87]
power = [72, 80]
rpe = [4, 5]
# Zwemmen gaat altijd op de zwemdrempel (CSS) en op woorden; een zwemstap houdt zijn eigen doel.
[measures.swim.recovery]
own = true
[measures.swim.easy]
own = true
[measures.swim.threshold]
own = true
rpe = [7, 8]
[measures.swim.tempo]
own = true
rpe = [5, 6]
# Racetempo als zwemzone, waaruit ook de tijd volgt: 5 is tot 3 % sneller dan CSS, 4 is tot 6 %
# langzamer, 3 is 6 tot 14 % langzamer.
[measures.swim.race]
own = true
[measures.swim.race.750m]
pace_zone = [5]
rpe = [7, 8]
cue = { nl = "Zwaar: iets sneller dan CSS", en = "Hard: a little faster than CSS" }
[measures.swim.race.1500m]
pace_zone = [4]
rpe = [7, 8]
cue = { nl = "Zwaar: op of net onder CSS-tempo", en = "Hard: at or just below CSS pace" }
[measures.swim.race.3800m]
pace_zone = [3]
rpe = [5, 6]
cue = { nl = "Middel: het tempo van je race", en = "Moderate: the pace of your race" }
[measures.swim.race.5k_swim]
pace_zone = [3]
rpe = [5, 6]
cue = { nl = "Middel: het tempo van je race", en = "Moderate: the pace of your race" }
[measures.swim.test]
own = true

# De inspanning van elke stap van een workout uit `workout-method`.
[steps.run_easy]
work = "easy"
[steps.run_long]
warmup = "easy"
work = "easy"
[steps.run_strides]
work = "easy"
stride = "strides"
stride_rest = "recovery"
[steps.run_threshold]
warmup = "easy"
work = "threshold"
recovery = "recovery"
cooldown = "easy"
[steps.run_vo2]
warmup = "easy"
work = "fast"
recovery = "recovery"
cooldown = "easy"
[steps.run_long_intervals]
warmup = "easy"
work = "hard"
recovery = "recovery"
cooldown = "easy"
[steps.run_test]
warmup = "easy"
work = "test"
cooldown = "easy"
[steps.run_tempo_blocks]
warmup = "easy"
work = "tempo"
recovery = "recovery"
cooldown = "easy"
[steps.run_race_blocks]
warmup = "easy"
work = "race"
recovery = "recovery"
cooldown = "easy"
[steps.run_long_race]
warmup = "easy"
part_a = "easy"
work = "race"
recovery = "easy"
cooldown = "easy"

[steps.run_brick]
work = "easy"
[steps.run_brick_race]
part_a = "easy"
part_b = "race"
[steps.ride_endurance]
warmup = "recovery"
work = "easy"
cooldown = "recovery"
[steps.ride_long]
warmup = "recovery"
work = "easy"
cooldown = "recovery"
[steps.ride_long_race]
warmup = "recovery"
part_a = "easy"
work = "race"
recovery = "easy"
cooldown = "recovery"
[steps.ride_force]
warmup = "recovery"
work = "tempo"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_to_run]
warmup = "recovery"
work = "easy"
[steps.ride_brick]
warmup = "recovery"
work = "easy"
race = "race"
recovery = "easy"
[steps.ride_tempo]
warmup = "recovery"
work = "tempo"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_sweetspot]
warmup = "recovery"
work = "sweetspot"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_threshold]
warmup = "recovery"
work = "threshold"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_vo2]
warmup = "recovery"
work = "fast"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_race_blocks]
warmup = "recovery"
work = "race"
recovery = "recovery"
cooldown = "recovery"
[steps.ride_ftp_test]
warmup = "recovery"
opener = "test"
recovery = "recovery"
work = "test"
cooldown = "recovery"
[steps.swim_technique]
warmup = "easy"
drill = "easy"
drill_rest = "recovery"
hundred = "easy"
hundred_rest = "recovery"
cooldown = "easy"
[steps.swim_long]
warmup = "easy"
work = "easy"
rest = "recovery"
cooldown = "easy"
[steps.swim_continuous]
warmup = "easy"
work = "easy"
cooldown = "easy"
[steps.swim_steady]
warmup = "easy"
work = "tempo"
rest = "recovery"
cooldown = "easy"
[steps.swim_race]
warmup = "easy"
work = "race"
rest = "recovery"
cooldown = "easy"
[steps.swim_css]
warmup = "easy"
work = "threshold"
rest = "recovery"
cooldown = "easy"
[steps.swim_css_test]
warmup = "easy"
long_effort = "test"
rest = "recovery"
short_effort = "test"
cooldown = "easy"

# Workouts die alleen de sjablonen gebruiken.
[workouts.ride_long]
sport = "ride"
structure = "endurance"
name = { nl = "Lange rit {minutes}'", en = "Long ride {minutes}'" }
purpose = { nl = "Uren in het zadel wennen en leren eten en drinken.", en = "Getting used to hours in the saddle and learning to eat and drink." }
cue = { nl = "Rustig en gelijkmatig. Oefen eten en drinken zoals in de wedstrijd.", en = "Easy and even. Practise eating and drinking as in the race." }
phases = ["base", "build", "peak", "recovery", "taper"]
load = "moderate"
params = { minutes = 180 }
easier = "ride_endurance"
steps = { warmup = { minutes = 15 }, work = { min_minutes = 10 }, cooldown = { minutes = 10 } }
[workouts.swim_race]
sport = "swim"
structure = "swim_sets"
name = { nl = "Zwemmen racetempo {reps}x{metres}", en = "Swim race pace {reps}x{metres}" }
purpose = { nl = "Het tempo van je race leren zwemmen.", en = "Learning to swim the pace of your race." }
cue = { nl = "Racetempo, elke herhaling even snel, met korte rust.", en = "Race pace, every repeat equally fast, with short rest." }
phases = ["build", "peak", "taper"]
load = "hard"
params = { reps = 5, metres = 200 }
easier = "swim_long"
steps = { warmup = { metres = 400, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } }, work = {}, rest = { seconds = 20 }, cooldown = { metres = 200, pace_zone = [1], cue = { nl = "Licht", en = "Easy" } } }
[workouts.ride_long_race]
sport = "ride"
structure = "long_blocks"
name = { nl = "Lange rit {minutes}' met racetempo {reps}x{work_min}'", en = "Long ride {minutes}' with race pace {reps}x{work_min}'" }
purpose = { nl = "Racetempo leren rijden op vermoeide benen.", en = "Learning race pace on tired legs." }
cue = { nl = "Eerst rustig, de blokken op racetempo, rustig ertussen. Eet en drink zoals in de race.", en = "Easy first, the blocks at race pace, easy between. Eat and drink as in the race." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 180, reps = 2, work_min = 20, rest_min = 10 }
easier = "ride_long"
steps = { warmup = { minutes = 15 }, part_a = {}, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.ride_to_run]
sport = "ride"
structure = "long"
name = { nl = "Lange rit {minutes}', daarna lopen", en = "Long ride {minutes}', then run" }
purpose = { nl = "Leren lopen op benen die lang gefietst hebben.", en = "Learning to run on legs that rode for long." }
cue = { nl = "Rustig en gelijkmatig, zonder uitrijden. Oefen eten en drinken en ga daarna meteen lopen.", en = "Easy and even, without a cool-down. Practise eating and drinking, then run straight away." }
phases = ["build", "peak"]
load = "moderate"
params = { minutes = 240 }
easier = "ride_long"
steps = { warmup = { minutes = 15 }, work = { min_minutes = 10 } }
[workouts.ride_brick]
sport = "ride"
name = { nl = "Lange rit {minutes}' met wedstrijdtempo {reps}x{work_min}', daarna lopen", en = "Long ride {minutes}' with race pace {reps}x{work_min}', then run" }
purpose = { nl = "De wedstrijd oefenen: tempo, eten en drinken, en lopen na het fietsen.", en = "Rehearsing the race: pace, eating and drinking, and running off the bike." }
cue = { nl = "Eerst rustig, dan de blokken op wedstrijdtempo, zonder uitrijden. Eet en drink zoals in de wedstrijd en ga daarna meteen lopen.", en = "Easy first, then the blocks at race pace, without a cool-down. Eat and drink as in the race, then run straight away." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 300, reps = 2, work_min = 30 }
easier = "ride_to_run"
steps = { warmup = { minutes = 15 }, work = { min_minutes = 10 }, race = {}, recovery = { minutes = 10 } }
[workouts.ride_race_blocks]
sport = "ride"
structure = "intervals"
name = { nl = "Wedstrijdtempo op de fiets {reps}x{work_min}'", en = "Race pace on the bike {reps}x{work_min}'" }
purpose = { nl = "Het wedstrijdtempo in je benen houden zonder vermoeid te raken.", en = "Keeping race pace in your legs without fatigue." }
cue = { nl = "Precies je wedstrijdtempo, in je wedstrijdhouding. Je moet fris eindigen.", en = "Exactly race pace, in your race position. You should finish fresh." }
phases = ["taper"]
load = "moderate"
params = { reps = 3, work_min = 10, rest_min = 5 }
easier = "ride_endurance"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_tempo_blocks]
sport = "run"
structure = "intervals"
name = { nl = "Tempoblokken {reps}x{work_min}'", en = "Tempo blocks {reps}x{work_min}'" }
purpose = { nl = "Wennen aan sneller lopen, net onder de drempel.", en = "Getting used to faster running, just below threshold." }
cue = { nl = "Vlot maar beheerst; je kunt nog korte zinnen zeggen.", en = "Brisk but controlled; you can still say short sentences." }
phases = ["base"]
load = "moderate"
params = { reps = 2, work_min = 10, rest_min = 2 }
easier = "run_easy"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_long_intervals]
sport = "run"
structure = "intervals"
name = { nl = "Lange intervallen {reps}x{work_min}'", en = "Long intervals {reps}x{work_min}'" }
purpose = { nl = "Hard werken boven de drempel, lang genoeg om er veel van te leren.", en = "Hard work above threshold, long enough to gain much from it." }
cue = { nl = "Het hoogste tempo dat je in elke herhaling volhoudt. De laatste is even snel als de eerste.", en = "The highest pace you can hold in every repeat. The last one is as fast as the first." }
phases = ["build", "peak"]
load = "hard"
params = { reps = 4, work_min = 8, rest_min = 2 }
easier = "run_threshold"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_race_blocks]
sport = "run"
structure = "intervals"
name = { nl = "Wedstrijdtempo {reps}x{work_min}'", en = "Race pace {reps}x{work_min}'" }
purpose = { nl = "Het wedstrijdtempo in je benen houden zonder vermoeid te raken.", en = "Keeping race pace in your legs without fatigue." }
cue = { nl = "Precies je wedstrijdtempo, niet sneller. Je moet fris eindigen.", en = "Exactly race pace, no faster. You should finish fresh." }
phases = ["taper"]
load = "moderate"
params = { reps = 2, work_min = 8, rest_min = 2 }
easier = "run_easy"
steps = { warmup = { minutes = 15 }, work = {}, recovery = {}, cooldown = { minutes = 10 } }
[workouts.run_long_race]
sport = "run"
structure = "long_blocks"
name = { nl = "Lange duurloop {minutes}' met wedstrijdtempo {reps}x{work_min}'", en = "Long run {minutes}' with race pace {reps}x{work_min}'" }
purpose = { nl = "Wedstrijdtempo leren lopen op vermoeide benen.", en = "Learning race pace on tired legs." }
cue = { nl = "Eerst rustig, de blokken op wedstrijdtempo, rustig ertussen. Oefen drinken en eten zoals in de wedstrijd.", en = "Easy first, the blocks at race pace, easy between. Practise drinking and eating as in the race." }
phases = ["build", "peak"]
load = "hard"
params = { minutes = 110, reps = 2, work_min = 10, rest_min = 5 }
easier = "run_long"
steps = { warmup = { minutes = 10 }, part_a = {}, work = {}, recovery = {}, cooldown = { minutes = 10 } }

[workouts.run_brick_race]
sport = "run"
structure = "two_part"
name = { nl = "Koppelloop {minutes}' met wedstrijdtempo {block_minutes}'", en = "Brick run {minutes}' with race pace {block_minutes}'" }
purpose = { nl = "Je wedstrijdtempo leren vinden op benen die net gefietst hebben.", en = "Learning to find race pace on legs that just rode." }
cue = { nl = "Begin rustig en laat je benen wennen. Loop daarna precies het tempo van de wedstrijd, niet sneller.", en = "Start easy and let your legs settle. Then run exactly race pace, no faster." }
phases = ["build", "peak"]
load = "moderate"
params = { minutes = 30, block_minutes = 15 }
easier = "run_brick"
steps = { part_a = {}, part_b = {} }

# Doeltijd. `gain` is wat 12 goede weken kunnen opleveren (voorzichtig, normaal, gunstig):
# een scenario, geen belofte. `band` is de bandbreedte van de voorspelling per zekerheid.
[goal_time]
gain_weeks = 12
gain_weeks_max = 18
gain = { cautious = 0.01, normal = 0.03, favourable = 0.05 }
band = { high = 0.02, medium = 0.04 }
# Zover boven de gewone waarde mag een eigen doeltijd het racetempo zetten.
shift_max = 3
# Wat een training met wedstrijdtempo erover zegt als er een doeltijd is: `step` op de stap zelf, de
# andere in de uitleg, naar waar het tempo vandaan komt. `pace` en `asked` zijn een tempo met de
# eenheid van de atleet erbij, zoals 4:50/km.
[goal_time.words]
step = { nl = "Wedstrijdtempo, rond {pace}", en = "Race pace, around {pace}" }
goal = { nl = "Je wedstrijdtempo is dat van je doeltijd {goal}: rond {pace}.", en = "Your race pace is that of your goal time {goal}: around {pace}." }
feasible = { nl = "Je wedstrijdtempo is rond {pace}: dat is haalbaar voor de wedstrijd. Je doeltijd {goal} vraagt {asked}, sneller dan nu te verwachten is.", en = "Your race pace is around {pace}: that is feasible by the race. Your goal time {goal} asks {asked}, faster than can be expected now." }
method = { nl = "Je wedstrijdtempo komt van je methode, niet van je doeltijd {goal}.", en = "Your race pace comes from your method, not from your goal time {goal}." }
# Op tempo gestuurd is het blok een deel van de drempel en staat het tempo er al bij: een vast tempo in
# de tekst klopt niet meer na een nieuwe drempel.
[goal_time.words_by_pace]
goal = { nl = "Je wedstrijdtempo is gekozen bij je doeltijd {goal}.", en = "Your race pace was set by your goal time {goal}." }
feasible = { nl = "Je wedstrijdtempo is gekozen bij wat haalbaar is voor de wedstrijd. Je doeltijd {goal} vraagt {asked}, sneller dan toen te verwachten was.", en = "Your race pace was set by what is feasible by the race. Your goal time {goal} asks {asked}, faster than could be expected then." }

# Regels voor elk sjabloon.
[rules]
# De tijd voluit in een looptest.
test_minutes = 30
hard_threshold_minutes = 15
hard_race_minutes = 20
long_day_run_minutes = 120
# Tussen twee zware of lange dagen, ook over de weekgrens. Zo lang voor de race ook geen hard
# werk, geen lange dag en geen kracht. Eigen keuze.
hours_between = 48
# De lange loop is hooguit dit deel van de week zoals die uitkomt, met zoveel minuten speling voor
# het afronden, en nooit langer dan de langste van de maat (`long_to`), ook als iemand ooit verder
# liep. Met twee loopdagen is hij dus hooguit 10 minuten langer dan de andere loop. Eigen keuze.
long_week_share = 0.5
long_week_slack_minutes = 5
# Zo vaak lopen is het minste in een belastingsweek. Wie minder dan dat doet, bouwt op vanaf zoveel keer
# `first_long_minutes`; met één loopdag blijft het één keer. Eigen keuze.
least_runs = 2
long_growth = 0.10
# Korte lopen mogen met zoveel minuten groeien, ook als dat meer is dan het percentage.
long_step_minutes = 5
long_window_weeks = 4
week_growth = 0.10
week_step_minutes = 15
# Na een maand zonder: verder op dit deel van wat het was, ook bij de langste sessie. Elke maand
# erna laat daar weer dit deel van over: wat lang geleden is, zegt steeds minder. Oordeel.
after_break_share = 0.5
# Wat een gemiste week overlaat van wat iemand aankon: dit deel van wat het een, twee of drie
# weken geleden was; van langer geleden `after_break_share` per maand. Daarna elke week zoveel
# meer, als deel van het hoogste dat het was. Voor de week (per sport en samen) en de langste
# sessie geeft deze regel hooguit de gewone stap of deze stap boven het meeste dat in de laatste
# `long_window_weeks` weken echt is gedaan, en die grens is nooit lager dan wat de tijd ervoor
# overlaat; het optillen tussen `held_share` en `done_share` blijft daar ook onder. Wat een
# gemiste week van de langste sessie overlaat, wordt afgerond op de dichtstbijzijnde
# `round_minutes`. Oordeel.
after_gap_shares = [0.75, 0.65, 0.55]
after_gap_step = 0.15
# Wie minstens dit deel van een week deed, houdt voor die week wat bereikt was, zonder stap
# erbovenop; wie dat elke week doet, krijgt elke week iets minder. Oordeel.
held_share = 0.7
# Wie minstens dit deel van een sessie deed, deed de sessie: niemand traint op de minuut. Tussen
# `held_share` en dit deel loopt wat mag volgen gelijkmatig van de regel voor wat gedaan is naar
# die voor wie alles deed wat gevraagd was, zodat een minuut meer niet minder oplevert. Het
# optillen is hooguit een gewone stap boven wat het schema in de laatste `long_window_weeks`
# weken echt had opgezet; een helemaal gemiste week telt daarin voor niets. Eigen keuze.
done_share = 0.9
# Een sleutelsessie of een racetempoblok telt als gedaan vanaf dit deel van het harde werk dat
# erin hoort. Alleen de tijd volmaken, rustig, telt niet. Eigen keuze.
stimulus_share = 0.7
# Hartslag loopt achter en laat van korte blokken maar een deel zien, minstens dit. Oordeel.
heart_rate_shows = 0.7
# Hard begint op dit deel van de weg van bovenin rustig naar onderin het harde doel:
# bovenin rustig is nog rustig. Oordeel.
hard_from = 0.5
# Is er niets bekend, of deed iemand niets: de langste sessie en de week om vandaan te groeien.
# Ook na een maand stilstand mag er altijd weer zoveel. Oordeel.
first_long_minutes = 20
first_week_minutes = 60
# Wie bij nul begint, loopt de eerste zoveel weken alleen rustig: geen versnellingen, geen tempo.
# In het beginnersschema van de NHS zitten vier weken tussen 20 en 30 minuten aan één stuk.
easy_weeks_from_nothing = 4
# Hard werk (alles boven rustig) in een week: de eerste keer hooguit zoveel minuten, daarna
# zoveel meer dan het meeste van de laatste weken. Oordeel.
hard_first_minutes = 20
hard_step_minutes = 15
# Krap is onder wat genoeg is voor het doel, te weinig is onder dit deel daarvan. Eigen keuze. Een
# doel kan een eigen lat hebben, en een tweede voor een schema dat onderweg is
# (`tight_share_under_way`).
tight_share = 0.8
# Alleen de laatste zoveel weken voor de race tellen daarvoor.
enough_weeks = 8
# Een week telt als gemist onder dit deel van wat zo'n week zou zijn. Vanaf zoveel gemiste
# weken in de laatste weken is het krap, en vanaf zoveel te weinig. Oordeel.
missed_share = 0.25
missed_tight = 2
missed_most = 3
# Zo ver mag een week van de taper van zijn aandeel (`week_shares`) af liggen.
taper_slack = 0.12
# Een eigen vaste training die langer is dan de sessie waar die voor staat, kost in de taper geen
# training: de kortste rustige blijft, zolang de week hooguit dit deel van de zwaarste is. Dat is
# 41 % minder, het minste uit `evidence-tapering`; die houdt ook het aantal trainingen vast.
taper_most_share = 0.59
# Wie niets over kracht zegt, krijgt pas twee keer kracht in een week met minstens zoveel minuten
# van de sport, en anders één keer. Eén keer is 45 tot 55 minuten: binnen de 30 tot 60 per week
# met de meeste gezondheidswinst (`evidence-stay-fit`), en één keer houdt kracht vast. Twee keer
# duurt tot bijna twee uur. De grens zelf is oordeel. Wie kracht kiest, krijgt die van de methode.
strength_twice_minutes = 120
round_minutes = 5
# Een rustige loop met versnellingen: één van zoveel delen van de week (3 is een derde), minstens
# zoveel minuten, en in een belastingsweek hooguit zoveel minuten boven de kortste rustige loop.
# Praktijk en oordeel.
strides = { week_parts = 3, least_minutes = 20, above_easy_minutes = 10 }
# Zwemmen op drempel telt vanaf zoveel minuten als zware dag; een rit vanaf deze lengte is een lange dag.
hard_swim_minutes = 20
# Zo houdt een gewone drempelzwemles er ruimte onder, ook voor wie langzamer zwemt.
css_most_minutes = 18
long_day_ride_minutes = 210
# Groei per sport. Op de fiets en in het water mag het sneller: er zijn geen klappen.
[rules.by_sport.run]
long_growth = 0.10
long_step_minutes = 5
week_growth = 0.15
week_step_minutes = 20
[rules.by_sport.ride]
long_growth = 0.15
long_step_minutes = 30
week_growth = 0.20
week_step_minutes = 45
first_long_minutes = 45
first_week_minutes = 90
hard_first_minutes = 30
hard_step_minutes = 20
# De lange rit mag een groter deel van de week zijn dan de lange loop: hij geeft geen klappen, en
# schema's voor een rit van een dag hebben hem ook zo. Oordeel.
long_week_share = 0.55
# Een tweede sleutelsessie komt alleen als de week dan nog dit deel van zijn minuten haalt, of
# genoeg blijft voor het doel en niet onder `second_kept_share` zakt van de week zonder; dat laatste
# alleen als er nog een rustige training naast past. Oordeel.
second_week_share = 0.9
second_kept_share = 0.8
# Een herstelweek is een deel van de zwaarste van de laatste drie belastingsweken zoals die uitkwamen:
# een kleine week valt op de fiets vaak groter uit, omdat een sleutelsessie al een uur duurt. Eigen keuze.
recovery_of_weeks = true
# Wie nog geen hard werk deed, begint met zoveel sleutelsessies uit de basis (tempo, sweetspot), ook
# als die in een kort seizoen in de opbouw vallen. Oordeel.
base_first = 2
# De FTP-test: 5 minuten vooraf en 20 minuten voluit.
test_minutes = 25
# De drie sporten samen. Per sport gelden de grenzen hierboven en hieronder ook.
[rules.by_sport.together]
week_step_minutes = 30
first_week_minutes = 150
[rules.by_sport.swim]
long_growth = 0.20
long_step_minutes = 10
week_growth = 0.20
week_step_minutes = 30
first_long_minutes = 25
first_week_minutes = 40
# Voor een schema met alleen zwemmen. Zwemmen op drempel telt vanaf 20 minuten als zware dag.
hard_threshold_minutes = 20
# Hoeveel minuten op drempel er hooguit in één training zitten, hoe langzaam iemand ook zwemt. Oordeel,
# 8 x 200 m op 2:00 per 100 m past er net in.
set_minutes_max = 36
hard_race_minutes = 30
test_minutes = 15
long_week_share = 0.55
recovery_of_weeks = true
second_week_share = 0.9
second_kept_share = 0.8

# Hoe het schema van een zwemmer van meters naar minuten gaat. Een week zwemmen met inzwemmen, rust
# en rustige meters duurt zoveel keer het CSS-tempo; uitgerekend met deze workouts. `least_metres`:
# de kortste zwemtraining. `fits`: de lengtes waarin een training komt; het schema kiest per
# zwemmer de langste die in de minuten past.
# Zonder stop zwemmen groeit stap voor stap: een stuk is eerst hooguit `first_part` meter, en daarna
# hooguit `part_growth` keer het langste tot dan toe. `near_metres`: hoeveel korter een zwem mag worden
# voor langere stukken. Helemaal zonder stop komt pas als dat hooguit `jump` keer zo ver is.
# `unbroken_share`: het deel van de langste zwem dat iemand bij de start al zonder stop zwom. Oordeel.
# `drills_missed`: het deel van de meters dat een horloge bij techniek mag missen; elke andere
# training telt naar zijn meters. Oordeel.
[swim_time]
of_css = 1.28
drills_missed = 0.15
least_metres = 760
unbroken_share = 0.33
[swim_time.fits]
swim_technique = { params = ["drills", "sets"], sizes = [[2, 1], [2, 2], [4, 2], [4, 3], [4, 4], [6, 4], [6, 5], [6, 6], [8, 6], [8, 7], [8, 8], [8, 9], [8, 10], [8, 11], [8, 12], [8, 13], [8, 14], [8, 15], [8, 16], [8, 18], [8, 20]] }
swim_long = { params = ["reps", "metres"], sizes = [[2, 200], [3, 200], [4, 200], [5, 200], [6, 200], [3, 300], [4, 300], [5, 300], [6, 300], [4, 400], [5, 400], [6, 400], [7, 400], [8, 400], [9, 400], [10, 400], [11, 400]], first_part = 400, part_growth = 1.5, most_metres = 5000, near_metres = 200, jump = 2.5 }
swim_continuous = { params = ["hundreds"], sizes = [[4], [5], [6], [7], [8], [9], [10], [11], [12], [13], [14], [15], [16], [17], [18], [19], [20], [21], [22], [23], [24], [25], [26], [27], [28], [29], [30], [31], [32], [33], [34], [35], [36], [37], [38], [39], [40], [41], [42], [43], [44], [45], [46], [47], [48], [49], [50]] }
# Een lange zwem in zone 2 telt als rustig; zo staat hij er voor een zwemrace ook.
[swim_time.words.swim_long]
rpe = [3, 4]
work = { nl = "Rustig", en = "Easy" }
cue = { nl = "Rustig, RPE 3-4: een gelijkmatig tempo dat je alle stukken volhoudt; let op je techniek als je moe wordt.", en = "Easy, RPE 3-4: an even pace you hold in every part; mind your technique when tired." }
[swim_time.words.swim_continuous]
rpe = [3, 4]
work = { nl = "Rustig", en = "Easy" }
cue = { nl = "Rustig, RPE 3-4: gelijkmatig en zonder stop; zwem rechtuit en kijk elke 8 tot 10 slagen vooruit.", en = "Easy, RPE 3-4: even and without a stop; swim straight and sight every 8 to 10 strokes." }

# Wat het doel vraagt. first_choice: de methode die een sporter als eerste krijgt aangeboden.
[goals.half]
sport = "run"
first_choice = "pyramidal"
race = "half"
taper_weeks = 2
# Racetempo in de lange loop, voor de laatste belastings- en piekweken [herhalingen, minuten].
long_race = [[2, 10], [2, 15], [3, 10]]
taper_keys = [["run_race_blocks", 2, 8], ["run_race_blocks", 3, 3]]
[goals.half.long]
peak_share = 0.83
taper_share = 0.52
# Wat genoeg is om de afstand goed uit te lopen: langste loop en zwaarste week. Oordeel.
[goals.half.enough]
long = 100
minutes = 180
[goals.half.sizes.small]
days_min = 3
days = ["tue", "thu", "sat", "sun"]
long_from = 50
long_to = 100
week_minutes = [155, 235]
long_race = [[2, 8], [2, 10], [2, 12]]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 3 }
easy_minutes = { load = [25, 50], recovery = [25, 40], peak = [30, 45], taper = [25, 35], race = [20, 25] }
[goals.half.sizes.middle]
days_min = 5
long_from = 60
long_to = 115
week_minutes = [250, 315]
[goals.half.sizes.large]
days_min = 6
long_from = 80
long_to = 120
week_minutes = [380, 480]
long_race = [[2, 15], [2, 20], [3, 15]]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [50, 75], recovery = [40, 60], peak = [45, 65], taper = [30, 50], race = [20, 30] }

# De 15 km en de 10 mijl (16,1 km): de basis van de halve marathon, met minder duur en een eigen
# racetempo. `keys_of`: de sleutelsessies van dat doel, voor elke methode zonder eigen sessies voor
# dit doel. Wat hier geen bron noemt, is ons eigen oordeel: tussen de 10 km en de halve marathon.
[goals.15k]
sport = "run"
first_choice = "pyramidal"
race = "15k"
keys_of = "half"
weeks = 15
taper_weeks = 2
long_race = [[2, 8], [2, 10], [2, 12]]
taper_keys = [["run_race_blocks", 3, 5], ["run_race_blocks", 3, 3]]
week_shares = { taper = 0.59, race = 0.33 }
[goals.15k.long]
peak_share = 0.82
taper_share = 0.55
# 80 minuten is 13 km bij 6:10 per km: de langste loop in het beginnersschema van Higdon (8 mijl).
[goals.15k.enough]
long = 80
minutes = 150
[goals.15k.sizes.small]
days_min = 3
days = ["tue", "thu", "sat", "sun"]
long_from = 40
long_to = 80
week_minutes = [130, 200]
long_race = [[2, 5], [2, 7], [2, 8]]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 3 }
easy_minutes = { load = [25, 45], recovery = [20, 35], peak = [25, 40], taper = [20, 30], race = [20, 25] }
[goals.15k.sizes.middle]
days_min = 5
long_from = 55
long_to = 95
week_minutes = [230, 310]
[goals.15k.sizes.large]
days_min = 6
long_from = 75
long_to = 105
week_minutes = [350, 450]
long_race = [[2, 10], [2, 14], [3, 12]]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [45, 70], recovery = [35, 55], peak = [40, 60], taper = [30, 45], race = [20, 30] }
[goals.10mi]
sport = "run"
first_choice = "pyramidal"
race = "10mi"
keys_of = "half"
weeks = 16
taper_weeks = 2
long_race = [[2, 8], [2, 12], [3, 9]]
taper_keys = [["run_race_blocks", 2, 7], ["run_race_blocks", 3, 3]]
week_shares = { taper = 0.57, race = 0.3 }
[goals.10mi.long]
peak_share = 0.82
taper_share = 0.54
[goals.10mi.enough]
long = 85
minutes = 160
[goals.10mi.sizes.small]
days_min = 3
days = ["tue", "thu", "sat", "sun"]
long_from = 45
long_to = 85
week_minutes = [140, 210]
long_race = [[2, 6], [2, 8], [2, 10]]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 3 }
easy_minutes = { load = [25, 45], recovery = [20, 35], peak = [25, 40], taper = [20, 35], race = [20, 25] }
[goals.10mi.sizes.middle]
days_min = 5
long_from = 55
long_to = 100
week_minutes = [240, 315]
[goals.10mi.sizes.large]
days_min = 6
long_from = 75
long_to = 110
week_minutes = [360, 460]
long_race = [[2, 12], [2, 16], [3, 13]]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [45, 70], recovery = [40, 55], peak = [40, 60], taper = [30, 50], race = [20, 30] }

# De 10 km. `small` is de maat voor beginners: drie dagen, vanaf een half uur lopen, en eerst
# drie weken zonder hard werk (`quality = 0`). De taper is de raceweek zelf (7 tot 10 dagen).
# `week_minutes` is een streven: door het afronden per sessie kan een week iets hoger uitkomen.
[goals.10k]
sport = "run"
first_choice = "pyramidal"
race = "10k"
weeks = 14
taper_weeks = 1
# Een test voor de opbouw begint; daarna gaat de aandacht naar het racetempo.
tests = [8]
long_race = []
taper_keys = [["run_race_blocks", 3, 4]]
week_shares = { peak = 0.8, race = 0.4 }
[goals.10k.long]
peak_share = 0.8
[goals.10k.enough]
long = 60
minutes = 120
[goals.10k.sizes.small]
days_min = 2
quality = 0
days = ["tue", "thu", "sun"]
long_from = 30
long_to = 70
week_minutes = [80, 170]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_minutes = { load = [20, 45], recovery = [20, 30], peak = [20, 35], taper = [20, 30], race = [20, 25] }
[goals.10k.sizes.middle]
days_min = 4
long_from = 50
long_to = 80
week_minutes = [220, 310]
easy_minutes = { load = [35, 60], recovery = [30, 40], peak = [30, 45], taper = [25, 35], race = [20, 25] }
[goals.10k.sizes.large]
days_min = 6
long_from = 70
long_to = 95
week_minutes = [320, 420]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [40, 70], recovery = [35, 50], peak = [35, 55], taper = [30, 45], race = [20, 30] }

# De 5 km. `small` is voor beginners, zoals bij de 10 km. De taper is de raceweek zelf.
[goals.5k]
sport = "run"
first_choice = "pyramidal"
race = "5k"
weeks = 12
taper_weeks = 1
tests = [20, 8]
# Wie bij nul begint: zo lang duurt het beginnersschema van de NHS.
least_weeks = { nothing = 9 }
# Is het schema onderweg, dan is het krap vanaf 28 van de 40 minuten: dat is al bijna zo lang als
# de race zelf duurt. Eigen keuze.
tight_share_under_way = 0.7
long_race = []
taper_keys = [["run_race_blocks", 4, 2]]
week_shares = { peak = 0.8, race = 0.4 }
[goals.5k.long]
peak_share = 0.8
# Drie keer een half uur per week is waar een beginnersschema voor 5 km eindigt (NHS). Oordeel.
[goals.5k.enough]
long = 40
minutes = 90
[goals.5k.sizes.small]
days_min = 2
quality = 0
days = ["tue", "thu", "sun"]
long_from = 30
long_to = 50
week_minutes = [75, 140]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_minutes = { load = [20, 40], recovery = [20, 30], peak = [20, 35], taper = [20, 30], race = [20, 25] }
[goals.5k.sizes.middle]
days_min = 4
long_from = 45
long_to = 70
week_minutes = [190, 270]
easy_minutes = { load = [30, 55], recovery = [25, 40], peak = [30, 45], taper = [25, 35], race = [20, 25] }
[goals.5k.sizes.large]
days_min = 6
long_from = 60
long_to = 90
week_minutes = [300, 390]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [40, 65], recovery = [30, 50], peak = [35, 55], taper = [30, 45], race = [20, 30] }

# De marathon. De langste loop heeft een grens in tijd, 150 minuten (Daniels), voor elk tempo.
[goals.marathon]
sport = "run"
first_choice = "pyramidal"
race = "marathon"
weeks = 18
taper_weeks = 3
# Zo dicht bij genoeg moet het minstens zijn: 135 van de 150 minuten, zoals `reach` in
# `season-method`. Daaronder is het te weinig, niet krap. Eigen keuze. Dat is de lat voor wie begint.
tight_share = 0.9
# Houdt alleen een vakantie die de sporter zelf plande een nieuw schema onder die lat, dan is het
# krap vanaf dit deel: 120 van de 150 minuten en 192 van de 240 minuten per week. Eigen oordeel,
# geen onderzoek.
tight_share_holiday = 0.8
# Is het schema onderweg, dan is het krap vanaf 120 minuten: een langste loop onder 25 km en minder
# dan 40 km per week maakten de marathon trager (6 tot 13 minuten, Fokkema 2020), niet onhaalbaar.
tight_share_under_way = 0.8
# Met minder weken is er geen schema: wie al loopt (de kortste schema's in Knopp 2024) en wie bij
# nul begint (Higdon, Novice Supreme). Een marathon halen vraagt meer dan de groeiregels alleen.
least_weeks = { running = 12, nothing = 30 }
average_weeks = [3, 6]
# Is de langste loop voor iemand korter dan zoveel km (de helft), dan zegt het schema dat. Eigen keuze.
say_under_km = 21
# Een test tot het uiterste kost herstel: de laatste valt acht weken voor de race. Oordeel.
tests = [16, 8]
long_race = [[2, 8], [2, 12], [2, 15], [2, 20]]
# Twee weken aflopend en de raceweek (Smyth en Lawlor 2021; Bosquet 2007).
taper_keys = [["run_race_blocks", 3, 8], ["run_race_blocks", 2, 10], ["run_race_blocks", 2, 5]]
week_shares = { peak = 0.9, taper_2 = 0.7, taper_1 = 0.5, race = 0.25 }
[goals.marathon.long]
# 90 van de 150 minuten in een herstelweek, zoals `season-method`.
recovery_share = 0.6
peak_share = 0.9
taper_2_share = 0.6
taper_1_share = 0.45
# `average`: de gemiddelde week, met herstelweken, in de weken `average_weeks` voor de race. Onder
# 40 km per week, gemiddeld in de maand tot twee weken voor de race, was de marathon trager
# (Fokkema 2020). 240 minuten is 40 km bij 6:00 per km. De omrekening is van ons.
[goals.marathon.enough]
long = 150
average = 240
[goals.marathon.sizes.small]
days_min = 4
days = ["tue", "thu", "sat", "sun"]
long_from = 80
long_to = 150
week_minutes = [190, 310]
sessions = { load = 4, recovery = 3, peak = 4, taper = 4, race = 3 }
easy_minutes = { load = [25, 65], recovery = [25, 50], peak = [30, 50], taper = [25, 40], race = [20, 25] }
[goals.marathon.sizes.middle]
days_min = 5
long_from = 85
long_to = 150
week_minutes = [280, 390]
long_race = [[2, 10], [2, 17], [2, 22], [3, 18]]
easy_minutes = { load = [40, 75], recovery = [30, 50], peak = [35, 60], taper = [30, 45], race = [20, 25] }
[goals.marathon.sizes.large]
days_min = 6
long_from = 100
long_to = 150
week_minutes = [400, 520]
long_race = [[2, 12], [2, 18], [3, 16], [3, 20]]
sessions = { load = 6, recovery = 5, peak = 6, taper = 5, race = 4 }
easy_minutes = { load = [50, 85], recovery = [40, 65], peak = [45, 75], taper = [30, 55], race = [20, 30] }

# De hele triatlon. Minuten van de langste rit en loop: van het begin tot de top. `small` is
# gericht op uitlopen, niet op een scherpe tijd.
[goals.full]
sport = "triathlon"
first_choice = "friel"
race = "full"
weeks = 28
taper_weeks = 3
# De lange rit in de taper en in een herstelweek, als deel van de langste; hetzelfde voor de loop.
long_shares = { recovery = [0.55, 0.65], taper_2 = [0.5, 0.6], taper_1 = [0.3, 0.4] }
# Is een van de twee een lange dag, dan is de andere dat weekend zoveel korter.
other_share = 0.72
# Wie al verder is, begint op hooguit dit deel van de langste sessie en groeit daar vandaan.
start_share_max = 0.8
# Zwemtechniek voor wie nog kort zwemt [oefeningen, keer 100 m], tot de maat hieronder.
technique_steps = [[2, 1], [2, 2], [4, 3], [6, 4]]
# Lange combinaties (BRICK-2): in de laatste weken zoveel ritten met racetempo en direct erna een
# loop met racetempo. Eerst fietsen, dan lopen: andersom telt niet.
# `before_key`: als een week lichter moet, blijft de combinatie met racetempo en wordt eerst de
# sleutelsessie korter.
[goals.full.brick]
last_weeks = 10
before_key = true
# Een andere triatlon van minstens zoveel minuten telt als zo'n combinatie. Eigen keuze.
race_minutes = 270
count = [2, 3]
ride_minutes = 240
run_minutes = [30, 45]
last_before_weeks = 2
# Met minstens zoveel van die combinaties is het krap en niet te weinig: één die wegvalt maakt
# het doel niet onhaalbaar. Eigen keuze.
tight = 1
# Racetempo in die ritten [herhalingen, minuten], de laatste het dichtst bij de race.
blocks = [[2, 30], [2, 45], [3, 40]]
# Het racetempo in de loop erachter, en de korte rustige loop na de rit in de andere weken (BRICK-1).
run_blocks = [10, 15, 15]
short_run = 15
# Wat genoeg is om de afstand goed uit te lopen. `open_water`: zoveel keer zoveel meter aaneen. Oordeel.
[goals.full.enough]
ride = 270
run = 125
minutes = 540
bricks = 2
continuous = [2, 2500]
sessions = { swim = 2, ride = 2, run = 2 }
# In zoveel van de laatste belastings- en piekweken een sleutelsessie op de fiets of lopend.
keys = 3
# Waar het schema naar streeft als de week er ruimte voor heeft (SWIM-1): zo vaak zwemmen in de opbouw,
# en zo ver zonder stop voor de taper. `extra`: de zwemles die een week daarvoor erbij krijgt.
[goals.full.aim]
swims = 3
continuous = 3800
extra = ["thu", "swim", "technique", 8]
[goals.full.sizes.small]
week_from = 0
days_min = 5
ride = [150, 285]
blocks = [[2, 30], [2, 35], [2, 40]]
run = [75, 135]
easy_minutes = { ride = [45, 75], run = [30, 45] }
brick_run = 30
technique = [8, 5]
[goals.full.sizes.middle]
week_from = 420
days_min = 6
blocks = [[2, 30], [2, 45], [3, 35]]
ride = [165, 315]
run = [80, 145]
easy_minutes = { ride = [50, 90], run = [35, 55] }
brick_run = 35
technique = [8, 6]
[goals.full.sizes.large]
week_from = 540
days_min = 6
ride = [195, 330]
run = [95, 150]
easy_minutes = { ride = [75, 120], run = [35, 60] }
brick_run = 40
technique = [8, 8]

# De halve triatlon (1,9 km, 90 km, 21,1 km), de olympische (1,5 km, 40 km, 10 km) en de sprint
# (750 m, 20 km, 5 km), met dezelfde opbouw als de hele. `hard_race`: het racetempo ligt hier ruim
# boven rustig en telt mee voor hoe snel hard werk mag groeien.
[goals.half_tri]
sport = "triathlon"
first_choice = "friel"
race = "middle"
taper_weeks = 2
hard_race = true
long_shares = { recovery = [0.55, 0.65], taper_1 = [0.45, 0.5] }
other_share = 0.72
# Maar niet korter dan dit: zo groeit de loop door naast een lange rit. Eigen keuze.
other_least = { run = 75 }
start_share_max = 0.8
technique_steps = [[2, 1], [2, 2], [4, 3], [6, 4]]
# Vanaf hier is de rit of de loop een lange dag: korter dan bij de hele, omdat de race dat ook is.
# In een weekend is er hooguit een van. Eigen keuze.
[goals.half_tri.rules]
long_day_ride_minutes = 150
long_day_run_minutes = 90
[goals.half_tri.brick]
last_weeks = 8
before_key = true
race_minutes = 150
count = [2, 2]
ride_minutes = 135
run_minutes = [20, 40]
last_before_weeks = 2
tight = 1
blocks = [[2, 20], [2, 25]]
run_blocks = [10, 15]
short_run = 15
[goals.half_tri.enough]
ride = 165
run = 90
minutes = 360
bricks = 2
continuous = [2, 1500]
sessions = { swim = 2, ride = 2, run = 2 }
keys = 3
[goals.half_tri.aim]
swims = 3
continuous = 1900
extra = ["thu", "swim", "technique", 8]
[goals.half_tri.sizes.small]
week_from = 0
days_min = 4
ride = [90, 180]
run = [45, 95]
easy_minutes = { ride = [40, 60], run = [25, 40] }
brick_run = 20
technique = [8, 4]
[goals.half_tri.sizes.middle]
week_from = 330
days_min = 5
blocks = [[2, 25], [3, 20]]
ride = [120, 210]
run = [60, 100]
easy_minutes = { ride = [45, 75], run = [30, 45] }
brick_run = 25
technique = [8, 5]
[goals.half_tri.sizes.large]
week_from = 450
days_min = 6
blocks = [[2, 30], [3, 25]]
ride = [150, 255]
run = [75, 120]
easy_minutes = { ride = [60, 120], run = [40, 60] }
brick_run = 30
technique = [8, 6]

[goals.olympic_tri]
sport = "triathlon"
first_choice = "friel"
race = "olympic"
taper_weeks = 2
hard_race = true
long_shares = { recovery = [0.6, 0.65], taper_1 = [0.55, 0.6] }
other_share = 0.72
start_share_max = 0.8
technique_steps = [[2, 1], [2, 2], [4, 3], [6, 4]]
[goals.olympic_tri.brick]
last_weeks = 8
before_key = true
race_minutes = 75
count = [2, 2]
ride_minutes = 75
run_minutes = [15, 30]
last_before_weeks = 2
tight = 1
blocks = [[2, 10], [3, 10]]
run_blocks = [8, 10]
short_run = 10
[goals.olympic_tri.enough]
ride = 90
run = 55
minutes = 270
bricks = 2
continuous = [2, 1200]
sessions = { swim = 2, ride = 2, run = 2 }
keys = 3
[goals.olympic_tri.aim]
swims = 2
continuous = 1500
[goals.olympic_tri.sizes.small]
week_from = 0
days_min = 4
ride = [60, 105]
run = [40, 65]
easy_minutes = { ride = [35, 50], run = [20, 35] }
brick_run = 15
technique = [6, 4]
[goals.olympic_tri.sizes.middle]
week_from = 270
days_min = 5
blocks = [[3, 10], [2, 15]]
ride = [75, 135]
run = [45, 75]
easy_minutes = { ride = [45, 65], run = [25, 40] }
brick_run = 20
technique = [8, 4]
[goals.olympic_tri.sizes.large]
week_from = 390
days_min = 6
blocks = [[3, 12], [3, 15]]
ride = [105, 180]
run = [60, 90]
easy_minutes = { ride = [50, 80], run = [30, 50] }
brick_run = 25
technique = [8, 5]

[goals.sprint_tri]
sport = "triathlon"
first_choice = "friel"
race = "sprint"
taper_weeks = 1
hard_race = true
long_shares = { recovery = [0.65, 0.7] }
other_share = 0.72
start_share_max = 0.8
technique_steps = [[2, 1], [2, 2], [4, 3], [6, 4]]
[goals.sprint_tri.brick]
last_weeks = 7
before_key = true
race_minutes = 60
count = [2, 2]
ride_minutes = 45
run_minutes = [10, 25]
last_before_weeks = 1
tight = 1
blocks = [[2, 6], [2, 8]]
run_blocks = [5, 6]
short_run = 10
[goals.sprint_tri.enough]
ride = 60
run = 35
minutes = 180
bricks = 2
continuous = [2, 700]
sessions = { swim = 2, ride = 2, run = 2 }
keys = 3
[goals.sprint_tri.aim]
swims = 2
continuous = 750
[goals.sprint_tri.sizes.small]
week_from = 0
days_min = 4
ride = [45, 75]
run = [35, 50]
easy_minutes = { ride = [30, 40], run = [20, 25] }
brick_run = 10
technique = [6, 3]
[goals.sprint_tri.sizes.middle]
week_from = 200
days_min = 5
blocks = [[2, 8], [3, 8]]
ride = [60, 100]
run = [40, 60]
easy_minutes = { ride = [40, 55], run = [25, 35] }
brick_run = 15
technique = [8, 4]
[goals.sprint_tri.sizes.large]
week_from = 300
days_min = 6
blocks = [[2, 10], [3, 10]]
ride = [75, 130]
run = [50, 75]
easy_minutes = { ride = [45, 70], run = [30, 45] }
brick_run = 20
technique = [8, 5]

# De fietsraces. Wat genoeg is: oordeel, gelegd naast hoe lang de race duurt en wat fietsers trainen.
[goals.time_trial]
sport = "ride"
race = "time_trial"
taper_weeks = 2
long_race = []
taper_keys = [["ride_race_blocks", 3, 8], ["ride_race_blocks", 3, 4]]
[goals.time_trial.long]
peak_share = 0.8
taper_share = 0.6
[goals.time_trial.enough]
long = 90
minutes = 240
[goals.time_trial.sizes.small]
# Een rustige rit tot 60 minuten: met twee keer kracht past de zwaarste week dan in 6 uur.
days_min = 3
long_from = 75
long_to = 120
week_minutes = [180, 300]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_minutes = { load = [30, 60], recovery = [30, 60], peak = [45, 75], taper = [40, 60], race = [30, 45] }
[goals.time_trial.sizes.middle]
days_min = 4
long_from = 90
long_to = 150
week_minutes = [270, 420]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 105], recovery = [30, 75], peak = [45, 90], taper = [40, 60], race = [30, 45] }
[goals.time_trial.sizes.large]
days_min = 5
long_from = 120
long_to = 180
week_minutes = [420, 600]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [60, 120], recovery = [30, 90], peak = [60, 105], taper = [45, 75], race = [30, 60] }

[goals.road_race]
sport = "ride"
race = "road_race"
taper_weeks = 2
# Wie nooit fietst: tijd om twee en een half uur te leren rijden. Oordeel.
least_weeks = { nothing = 12 }
long_race = [[2, 12], [2, 15], [3, 12]]
taper_keys = [["ride_race_blocks", 3, 8], ["ride_race_blocks", 3, 4]]
[goals.road_race.long]
peak_share = 0.85
taper_share = 0.55
[goals.road_race.enough]
long = 150
minutes = 330
[goals.road_race.sizes.small]
days_min = 3
long_from = 90
long_to = 180
week_minutes = [225, 390]
long_race = [[2, 10], [2, 12], [2, 15]]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_minutes = { load = [30, 105], recovery = [30, 75], peak = [45, 90], taper = [40, 60], race = [30, 45] }
[goals.road_race.sizes.middle]
days_min = 4
long_from = 120
long_to = 210
week_minutes = [330, 510]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 120], recovery = [30, 90], peak = [45, 105], taper = [40, 75], race = [30, 45] }
[goals.road_race.sizes.large]
days_min = 5
long_from = 150
long_to = 240
week_minutes = [480, 690]
long_race = [[2, 15], [2, 20], [3, 16]]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [60, 120], recovery = [30, 105], peak = [60, 120], taper = [45, 75], race = [30, 60] }

[goals.gran_fondo]
sport = "ride"
race = "gran_fondo"
taper_weeks = 2
# Wie nooit fietst, heeft minstens een heel sjabloon nodig om een dag in het zadel te halen. Oordeel.
least_weeks = { nothing = 16 }
# Racevermogen in de laatste lange ritten: zo lang mogelijk achter elkaar gelijk rijden.
long_race = [[2, 20], [2, 25], [3, 20], [3, 20]]
taper_keys = [["ride_race_blocks", 3, 10], ["ride_race_blocks", 3, 5]]
[goals.gran_fondo.long]
peak_share = 0.8
taper_share = 0.5
[goals.gran_fondo.enough]
long = 240
minutes = 420
[goals.gran_fondo.sizes.small]
days_min = 3
long_from = 120
long_to = 240
week_minutes = [285, 465]
long_race = [[2, 15], [2, 20], [2, 25], [2, 25]]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_minutes = { load = [30, 120], recovery = [30, 90], peak = [45, 120], taper = [40, 75], race = [30, 45] }
[goals.gran_fondo.sizes.middle]
days_min = 4
long_from = 150
long_to = 270
week_minutes = [390, 585]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 120], recovery = [30, 105], peak = [45, 120], taper = [40, 90], race = [30, 45] }
[goals.gran_fondo.sizes.large]
days_min = 5
long_from = 180
long_to = 300
week_minutes = [540, 735]
long_race = [[2, 25], [3, 20], [3, 25], [3, 25]]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [60, 120], recovery = [30, 120], peak = [60, 120], taper = [45, 90], race = [30, 60] }

# De zwemraces, in meters: zie `[swim_time]`. `continuous`: de langste zwem zonder te stoppen. Oordeel,
# naast de raceafstand en wat zwemmers trainen.
[goals.750m]
sport = "swim"
race = "750m"
in_metres = true
weeks = 12
taper_weeks = 2
long_race = []
taper_keys = [["swim_race", 6, 100], ["swim_race", 4, 100]]
[goals.750m.long]
peak_share = 0.85
taper_share = 0.6
[goals.750m.enough]
continuous = 750
week_metres = 3000
[goals.750m.sizes.small]
days_min = 3
long_from = 1100
long_to = 1500
week_metres = [2700, 4500]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_metres = { load = [700, 1800], recovery = [700, 1800], peak = [700, 1800], taper = [700, 1350], race = [700, 1000] }
[goals.750m.sizes.middle]
days_min = 4
long_from = 1500
long_to = 2200
week_metres = [4500, 7000]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_metres = { load = [800, 2000], recovery = [700, 2000], peak = [800, 2000], taper = [700, 1500], race = [700, 1000] }
[goals.750m.sizes.large]
days_min = 5
long_from = 1900
long_to = 2700
week_metres = [6500, 10000]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_metres = { load = [1100, 2000], recovery = [700, 2200], peak = [900, 2200], taper = [700, 1650], race = [700, 1000] }

[goals.1500m]
sport = "swim"
race = "1500m"
in_metres = true
weeks = 12
taper_weeks = 2
long_race = []
taper_keys = [["swim_race", 6, 100], ["swim_race", 4, 100]]
[goals.1500m.long]
peak_share = 0.85
taper_share = 0.6
[goals.1500m.enough]
continuous = 1500
week_metres = 4500
[goals.1500m.sizes.small]
days_min = 3
long_from = 1300
long_to = 2200
week_metres = [3300, 5700]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_metres = { load = [700, 2000], recovery = [700, 2000], peak = [700, 2000], taper = [700, 1500], race = [700, 1000] }
[goals.1500m.sizes.middle]
days_min = 4
long_from = 1700
long_to = 2700
week_metres = [5200, 8500]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_metres = { load = [900, 2200], recovery = [700, 2200], peak = [900, 2200], taper = [700, 1650], race = [700, 1000] }
[goals.1500m.sizes.large]
days_min = 5
long_from = 2200
long_to = 3300
week_metres = [7500, 12000]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_metres = { load = [1100, 2000], recovery = [700, 2500], peak = [1000, 2500], taper = [700, 1875], race = [700, 1000] }

[goals.3800m]
sport = "swim"
race = "3800m"
in_metres = true
weeks = 16
taper_weeks = 2
long_race = []
taper_keys = [["swim_race", 3, 300], ["swim_race", 3, 200]]
# Wie nooit zwemt. Oordeel.
least_weeks = { nothing = 20 }
[goals.3800m.long]
peak_share = 0.85
taper_share = 0.6
[goals.3800m.enough]
continuous = 3000
week_metres = 7000
[goals.3800m.sizes.small]
days_min = 3
long_from = 1900
long_to = 3700
week_metres = [4500, 8300]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_metres = { load = [800, 2500], recovery = [700, 2500], peak = [800, 2500], taper = [700, 1875], race = [700, 1000] }
[goals.3800m.sizes.middle]
days_min = 4
long_from = 2400
long_to = 4300
week_metres = [6800, 12000]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_metres = { load = [1000, 2800], recovery = [700, 2800], peak = [1000, 2800], taper = [700, 2100], race = [700, 1000] }
[goals.3800m.sizes.large]
days_min = 5
long_from = 3000
long_to = 4700
week_metres = [10000, 16000]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_metres = { load = [1200, 3200], recovery = [700, 3200], peak = [1200, 3200], taper = [700, 2400], race = [700, 1000] }

[goals.5k_swim]
sport = "swim"
race = "5k_swim"
distance = "5k"
in_metres = true
weeks = 16
taper_weeks = 2
long_race = []
taper_keys = [["swim_race", 3, 400], ["swim_race", 3, 200]]
# Wie nooit zwemt. Oordeel.
least_weeks = { nothing = 24 }
[goals.5k_swim.long]
peak_share = 0.85
taper_share = 0.6
[goals.5k_swim.enough]
continuous = 3800
week_metres = 8500
[goals.5k_swim.sizes.small]
days_min = 3
long_from = 2300
long_to = 4500
week_metres = [5300, 10000]
sessions = { load = 3, recovery = 3, peak = 3, taper = 3, race = 2 }
easy_metres = { load = [900, 2800], recovery = [700, 2800], peak = [900, 2800], taper = [700, 2100], race = [700, 1000] }
[goals.5k_swim.sizes.middle]
days_min = 4
long_from = 3000
long_to = 5200
week_metres = [8300, 14500]
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_metres = { load = [1100, 3200], recovery = [700, 3200], peak = [1100, 3200], taper = [700, 2400], race = [700, 1000] }
[goals.5k_swim.sizes.large]
days_min = 5
long_from = 3600
long_to = 5500
week_metres = [12000, 19000]
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_metres = { load = [1300, 3600], recovery = [700, 3600], peak = [1300, 3600], taper = [700, 2700], race = [700, 1000] }

# Blokken zonder wedstrijd (#1226): fit blijven (`level = true`) en een basis houden of opbouwen. Geen
# wedstrijd, dus geen opbouwfase, piek, taper of racetempo: alleen de basis van de methode in haar eigen
# ritme (3:1, met weken 4, 8 en 12 als herstelweek) en een test in de laatste week. Twaalf weken is onze
# eigen keuze: FIT-7 (`evidence-stay-fit`, C) adviseert een test om de zes tot twaalf weken, en wij lezen
# dat als het langste blok. Over de lengte van een blok zegt die regel niets. `of`: het doel waarvan de maten
# komen; `sizes`: welke daarvan; `like` en `keys_of`: van wie een methode de rest en de basis overneemt.
[blocks]
weeks = 12
tests = [0]
# In de laatste week komt er na de test niets zwaars meer. Daarom mag hij een groter deel van die week
# zijn dan in een seizoen (0,2), en mag die week minder rustig zijn. Eigen keuze: anders krijgt wie twee
# uur per week traint nooit een test. Een kortere testvorm kent de kennisbank niet.
test_share_max = 0.3
test_easy_share = 68
[blocks.goals.fit_run]
sport = "run"
of = "10k"
sizes = ["small", "middle"]
first_choice = "stayfit"
level = true
# Het deel van de week dat de lange training hooguit wordt (`method-stayfit`, patroon).
long_share = 0.45
# FIT-1: minstens 150 minuten per week. Daaronder is er wel een blok; het zegt erbij dat het minder is.
enough = { minutes = 150 }
[blocks.goals.fit_run.methods.stayfit]
like = "pyramidal"
week_shares = { recovery = 0.7 }
strength = { load_base = 2, recovery = 2 }
# Eén stevige training per week (FIT-3), elke vier weken een andere vorm (FIT-4): tempo, drempel, kort
# en snel. De stappen zijn die van de andere sjablonen; welke en in welke volgorde is oordeel.
[blocks.goals.fit_run.methods.stayfit.keys.small]
base = [["run_tempo_blocks", 2, 5], ["run_tempo_blocks", 2, 6], ["run_tempo_blocks", 2, 8], ["run_threshold", 3, 5], ["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_vo2", 4, 3], ["run_vo2", 5, 3], ["run_vo2", 6, 3]]
second = []
[blocks.goals.fit_run.methods.stayfit.keys.middle]
base = [["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 10], ["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_vo2", 5, 4]]
second = []
[blocks.goals.fit_ride]
sport = "ride"
of = "time_trial"
sizes = ["small", "middle"]
first_choice = "stayfit"
level = true
long_share = 0.45
enough = { minutes = 150 }
[blocks.goals.fit_ride.methods.stayfit]
like = "pyramidal"
week_shares = { recovery = 0.7 }
strength = { load_base = 2, recovery = 2 }
# Op de fiets: kracht, tempo, sweetspot (`method-stayfit`).
[blocks.goals.fit_ride.methods.stayfit.keys.small]
base = [["ride_force", 4, 5], ["ride_force", 5, 5], ["ride_force", 6, 5], ["ride_tempo", 2, 12], ["ride_tempo", 2, 15], ["ride_tempo", 3, 12], ["ride_sweetspot", 3, 8], ["ride_sweetspot", 3, 10], ["ride_sweetspot", 3, 12]]
second = []
[blocks.goals.fit_ride.methods.stayfit.keys.middle]
base = [["ride_force", 5, 5], ["ride_force", 6, 5], ["ride_force", 7, 5], ["ride_tempo", 2, 15], ["ride_tempo", 3, 12], ["ride_tempo", 3, 15], ["ride_sweetspot", 3, 12], ["ride_sweetspot", 4, 10], ["ride_sweetspot", 4, 12]]
second = []
[blocks.goals.fit_swim]
sport = "swim"
of = "750m"
sizes = ["small", "middle"]
first_choice = "stayfit"
level = true
long_share = 0.45
enough = { minutes = 150 }
[blocks.goals.fit_swim.methods.stayfit]
like = "css"
strength = { load_base = 2, recovery = 2 }
# In het water: gelijkmatig, korte stukken op CSS, langere stukken op CSS.
[blocks.goals.fit_swim.methods.stayfit.keys.small]
base = [["swim_steady", 2, 300], ["swim_steady", 2, 400], ["swim_steady", 3, 300], ["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100], ["swim_css", 3, 200], ["swim_css", 4, 200], ["swim_css", 5, 200]]
second = []
[blocks.goals.fit_swim.methods.stayfit.keys.middle]
base = [["swim_steady", 2, 400], ["swim_steady", 3, 300], ["swim_steady", 3, 400], ["swim_css", 8, 100], ["swim_css", 9, 100], ["swim_css", 10, 100], ["swim_css", 4, 200], ["swim_css", 5, 200], ["swim_css", 6, 200]]
second = []
# Een basis: de maten en de basis van een wedstrijdsjabloon, zonder die wedstrijd. Er is geen afstand om
# aan te kunnen, dus vraagt `enough` niets.
[blocks.goals.base_run]
sport = "run"
of = "half"
first_choice = "pyramidal"
enough = {}
[blocks.goals.base_run.methods.pyramidal]
keys_of = "run"
[blocks.goals.base_run.methods.8020]
keys_of = "half"
[blocks.goals.base_run.methods.polarised]
keys_of = "half"
[blocks.goals.base_ride]
sport = "ride"
of = "gran_fondo"
first_choice = "coggan"
enough = {}
[blocks.goals.base_ride.methods.coggan]
keys_of = "gran_fondo"
[blocks.goals.base_ride.methods.friel]
keys_of = "gran_fondo"
[blocks.goals.base_ride.methods.pyramidal]
keys_of = "gran_fondo"
[blocks.goals.base_swim]
sport = "swim"
of = "1500m"
first_choice = "css"
enough = {}
[blocks.goals.base_swim.methods.css]
keys_of = "1500m"

# Hoe de methode traint.
[methods.pyramidal]
basis = ["heart_rate", "pace", "power"]
weeks = 16
build_weeks = 5
peak_weeks = 1
recovery_every = 4
easy_share_phase = 80
easy_share_week = 78
hard_days_max = 2
recovery_long_share = 0.7
week_shares = { recovery = 0.65, peak = 0.87, taper = 0.55, race = 0.25 }
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [40, 55], recovery = [30, 40], peak = [35, 50], taper = [25, 40], race = [20, 25] }
tests = [12, 4]
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
# Wie de laatste maand niets snellers deed, begint met zoveel weken versnellingen.
intro_weeks = 3
# Hooguit dit deel van een lange loop is racetempo.
long_race_share = 0.5
# Een test telt alleen in een week waarin hij hooguit dit deel van de tijd is.
test_share_max = 0.2
[methods.pyramidal.week]
long = "sun"
key = "tue"
second = "fri"
easy = ["wed", "sat", "fri", "thu", "mon"]
# Wie een vorm nooit wil: wat ervoor in de plaats komt. Wat hier niet staat, kan niet weg.
[methods.pyramidal.instead]
run_vo2 = ["run_threshold", 3, 7]
run_test = ["run_strides"]
run_tempo_blocks = ["run_threshold", 3, 6]
# Vormen met dezelfde prikkel en ongeveer evenveel werk, voor afwisseling en ruilen.
[methods.pyramidal.swaps]
same_work = 0.12
longest_block = 1.6
run_threshold = [[4, 6], [3, 8], [5, 5], [4, 7], [2, 14], [3, 10], [5, 6], [4, 8], [2, 16], [3, 11], [3, 12], [4, 9], [6, 6], [4, 10], [5, 8], [3, 14], [5, 9], [4, 11]]
run_vo2 = [[5, 3], [4, 4], [6, 3], [5, 4], [7, 3], [4, 5]]
# Voor de 10 km: na de drempel komt het racetempo zelf.
[methods.pyramidal.keys.10k.small]
base = [["run_tempo_blocks", 2, 5], ["run_tempo_blocks", 2, 6], ["run_tempo_blocks", 2, 8]]
build = [["run_threshold", 3, 5], ["run_threshold", 3, 6], ["run_race_blocks", 4, 5], ["run_race_blocks", 5, 5]]
second = []
peak = ["run_race_blocks", 4, 5]
[methods.pyramidal.keys.10k.middle]
base = [["run_tempo_blocks", 2, 10], ["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8]]
build = [["run_threshold", 4, 8], ["run_race_blocks", 5, 5], ["run_threshold", 4, 9], ["run_race_blocks", 6, 5]]
second = []
peak = ["run_race_blocks", 5, 5]
[methods.pyramidal.keys.10k.large]
base = [["run_tempo_blocks", 3, 10], ["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 4, 11]]
build = [["run_threshold", 4, 10], ["run_race_blocks", 6, 5], ["run_threshold", 4, 10], ["run_race_blocks", 7, 5]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3]]
peak = ["run_race_blocks", 5, 5]
# Voor de 5 km: na de drempel komen de korte herhalingen op racetempo, de laatste weken voorop.
[methods.pyramidal.keys.5k.small]
base = [["run_tempo_blocks", 2, 5], ["run_tempo_blocks", 2, 6], ["run_tempo_blocks", 2, 7]]
build = [["run_threshold", 3, 5], ["run_race_blocks", 5, 2], ["run_race_blocks", 6, 2], ["run_race_blocks", 5, 3]]
second = []
peak = ["run_race_blocks", 5, 2]
[methods.pyramidal.keys.5k.middle]
base = [["run_tempo_blocks", 2, 10], ["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7]]
build = [["run_threshold", 4, 7], ["run_race_blocks", 5, 3], ["run_race_blocks", 6, 3], ["run_race_blocks", 7, 3]]
second = []
peak = ["run_race_blocks", 5, 3]
[methods.pyramidal.keys.5k.large]
base = [["run_tempo_blocks", 3, 10], ["run_threshold", 4, 8], ["run_threshold", 3, 11], ["run_threshold", 4, 9]]
build = [["run_threshold", 4, 8], ["run_race_blocks", 6, 3], ["run_threshold", 4, 8], ["run_race_blocks", 5, 4]]
second = [["run_vo2", 5, 3], ["run_vo2", 5, 3]]
peak = ["run_race_blocks", 5, 3]
# Voor de marathon: drempelwerk door de week, racetempo in de lange loop.
[methods.pyramidal.keys.marathon.small]
base = [["run_tempo_blocks", 2, 8], ["run_tempo_blocks", 2, 10], ["run_threshold", 3, 7], ["run_threshold", 3, 8]]
build = [["run_threshold", 3, 7], ["run_threshold", 3, 7], ["run_threshold", 3, 6]]
second = []
peak = ["run_threshold", 3, 5]
[methods.pyramidal.keys.marathon.middle]
base = [["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 10], ["run_threshold", 4, 8], ["run_threshold", 3, 11]]
build = [["run_threshold", 3, 9], ["run_threshold", 4, 7], ["run_threshold", 4, 7]]
second = []
peak = ["run_threshold", 3, 7]
[methods.pyramidal.keys.marathon.large]
base = [["run_tempo_blocks", 3, 10], ["run_tempo_blocks", 3, 11], ["run_tempo_blocks", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 3, 14]]
build = [["run_threshold", 4, 8], ["run_threshold", 3, 11], ["run_threshold", 4, 9]]
second = []
peak = ["run_threshold", 3, 8]
[methods.pyramidal.keys.run.small]
base = [["run_tempo_blocks", 2, 8], ["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 4, 6], ["run_threshold", 3, 8], ["run_threshold", 4, 7]]
build = [["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 3, 9], ["run_threshold", 3, 8]]
second = []
peak = ["run_vo2", 5, 3]
[methods.pyramidal.keys.run.large]
base = [["run_tempo_blocks", 3, 10], ["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 3, 14], ["run_threshold", 4, 11]]
build = [["run_threshold", 4, 9], ["run_threshold", 4, 10], ["run_threshold", 4, 10], ["run_threshold", 3, 12]]
second = [["run_vo2", 5, 4], ["run_vo2", 6, 4]]
peak = ["run_vo2", 5, 4]
[methods.pyramidal.keys.run.middle]
base = [["run_tempo_blocks", 2, 10], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8], ["run_threshold", 3, 11], ["run_threshold", 3, 12]]
build = [["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 3, 11], ["run_threshold", 3, 10]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3]]
peak = ["run_vo2", 5, 3]

# Op de fiets: vermogen eerst, de lange rit op zaterdag en geen weken met versnellingen vooraf
# (er zijn geen klappen). Drempelwerk is de sleutelsessie; kort en hard komt pas laat.
[methods.pyramidal.by_sport.ride]
basis = ["power", "heart_rate"]
build_weeks = 6
tests = [32, 24, 16, 8]
intro_weeks = 0
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 120], recovery = [45, 90], peak = [45, 105], taper = [40, 75], race = [30, 45] }
[methods.pyramidal.by_sport.ride.week]
long = "sat"
key = "tue"
second = "thu"
easy = ["thu", "sun", "wed", "fri", "mon"]
[methods.pyramidal.by_sport.ride.instead]
ride_tempo = ["ride_sweetspot", 3, 8]
ride_vo2 = ["ride_threshold", 3, 6]
ride_ftp_test = ["ride_endurance"]
[methods.pyramidal.by_sport.ride.swaps]
same_work = 0.12
longest_block = 1.6
ride_sweetspot = [[3, 8], [2, 12], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15], [4, 12], [3, 18], [5, 10], [3, 20], [4, 15]]
ride_threshold = [[3, 7], [2, 10], [3, 8], [4, 6], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15]]
ride_vo2 = [[4, 3], [3, 4], [5, 3], [4, 4], [6, 3], [5, 4], [4, 5], [6, 4], [5, 5]]
[methods.pyramidal.by_sport.ride.keys.gran_fondo.small]
base = [["ride_tempo", 2, 12], ["ride_tempo", 2, 15], ["ride_threshold", 3, 10], ["ride_threshold", 4, 8], ["ride_threshold", 3, 12], ["ride_threshold", 4, 10]]
build = [["ride_threshold", 3, 12], ["ride_threshold", 3, 10], ["ride_threshold", 3, 10], ["ride_threshold", 3, 10]]
second = []
peak = ["ride_vo2", 4, 3]
[methods.pyramidal.by_sport.ride.keys.gran_fondo.middle]
base = [["ride_tempo", 2, 20], ["ride_tempo", 3, 15], ["ride_threshold", 4, 12], ["ride_threshold", 4, 12], ["ride_threshold", 3, 16], ["ride_threshold", 3, 18]]
build = [["ride_threshold", 3, 15], ["ride_threshold", 4, 10], ["ride_threshold", 4, 10], ["ride_threshold", 4, 10]]
second = [["ride_vo2", 5, 3], ["ride_vo2", 5, 3]]
peak = ["ride_vo2", 5, 3]
[methods.pyramidal.by_sport.ride.keys.gran_fondo.large]
base = [["ride_tempo", 3, 15], ["ride_tempo", 3, 20], ["ride_threshold", 4, 15], ["ride_threshold", 3, 20], ["ride_threshold", 3, 20], ["ride_threshold", 4, 16]]
build = [["ride_threshold", 3, 20], ["ride_threshold", 4, 12], ["ride_threshold", 4, 12], ["ride_threshold", 4, 12]]
second = [["ride_vo2", 5, 4], ["ride_vo2", 6, 4]]
peak = ["ride_vo2", 5, 4]

# Gepolariseerd (Seiler): rustig of echt hard, bijna niets ertussen.
[methods.polarised]
basis = ["heart_rate", "pace", "power"]
weeks = 16
build_weeks = 5
peak_weeks = 1
recovery_every = 4
easy_share_phase = 80
easy_share_week = 78
hard_days_max = 2
recovery_long_share = 0.7
week_shares = { recovery = 0.65, peak = 0.87, taper = 0.55, race = 0.25 }
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [40, 55], recovery = [30, 40], peak = [35, 50], taper = [25, 40], race = [20, 25] }
tests = [12, 4]
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
# Wie de laatste maand niets snellers deed, begint met zoveel weken versnellingen.
intro_weeks = 3
# Hooguit dit deel van een lange loop is racetempo.
long_race_share = 0.5
# Een test telt alleen in een week waarin hij hooguit dit deel van de tijd is.
test_share_max = 0.2
[methods.polarised.week]
long = "sun"
key = "tue"
second = "fri"
easy = ["wed", "sat", "fri", "thu", "mon"]
# Racetempo van een langere race ligt tussen rustig en hard. Alleen de laatste lange lopen
# hebben er iets van.
[methods.polarised.long_race]
half = [[2, 10]]
15k = [[2, 6]]
10mi = [[2, 8]]
marathon = [[2, 10], [2, 18]]
# In een lang seizoen staat er ook een test 20 weken voor de race, 12 weken voor de volgende.
[methods.polarised.goal_tests]
10k = [20, 8]
# Pas als de harde minuten lang genoeg zijn voor een test van een half uur.
marathon = [20, 12]
[methods.polarised.instead]
run_vo2 = ["run_long_intervals", 3, 5]
run_long_intervals = ["run_vo2", 5, 3]
run_test = ["run_strides"]
[methods.polarised.swaps]
same_work = 0.12
longest_block = 1.6
run_long_intervals = [[3, 5], [3, 6], [4, 5], [3, 8], [5, 5], [4, 6], [6, 5], [5, 6], [4, 8], [6, 6], [5, 8]]
run_vo2 = [[5, 3], [4, 4], [6, 3], [5, 4], [7, 3], [4, 5]]
[methods.polarised.keys.5k.small]
base = [["run_vo2", 3, 2], ["run_vo2", 4, 2], ["run_vo2", 3, 3]]
build = [["run_long_intervals", 3, 4], ["run_race_blocks", 5, 2], ["run_race_blocks", 6, 2], ["run_vo2", 4, 3]]
second = []
peak = ["run_race_blocks", 5, 2]
[methods.polarised.keys.5k.middle]
base = [["run_vo2", 4, 3], ["run_vo2", 5, 3], ["run_long_intervals", 4, 5]]
build = [["run_long_intervals", 4, 5], ["run_long_intervals", 4, 6], ["run_race_blocks", 6, 3], ["run_race_blocks", 7, 3]]
second = [["run_vo2", 4, 3], ["run_vo2", 5, 3], ["run_vo2", 5, 3]]
peak = ["run_race_blocks", 5, 3]
[methods.polarised.keys.5k.large]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 6], ["run_long_intervals", 4, 7]]
build = [["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_race_blocks", 6, 4], ["run_race_blocks", 6, 4]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_vo2", 5, 4]]
peak = ["run_race_blocks", 5, 4]
[methods.polarised.keys.10k.small]
base = [["run_vo2", 3, 2], ["run_vo2", 3, 3], ["run_vo2", 4, 3]]
build = [["run_long_intervals", 3, 5], ["run_long_intervals", 4, 5], ["run_long_intervals", 4, 5], ["run_long_intervals", 4, 6]]
second = []
peak = ["run_vo2", 4, 3]
[methods.polarised.keys.10k.middle]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 6], ["run_long_intervals", 4, 7]]
build = [["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_long_intervals", 6, 5], ["run_long_intervals", 4, 8]]
second = [["run_vo2", 5, 3], ["run_vo2", 5, 3], ["run_vo2", 6, 3]]
peak = ["run_vo2", 5, 3]
[methods.polarised.keys.10k.large]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_long_intervals", 5, 8]]
build = [["run_long_intervals", 4, 8], ["run_long_intervals", 5, 8], ["run_long_intervals", 6, 6], ["run_long_intervals", 5, 8]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_vo2", 5, 4]]
peak = ["run_vo2", 5, 4]
[methods.polarised.keys.half.small]
base = [["run_vo2", 3, 3], ["run_vo2", 4, 3], ["run_long_intervals", 3, 5], ["run_long_intervals", 3, 6], ["run_long_intervals", 4, 5]]
build = [["run_long_intervals", 4, 5], ["run_long_intervals", 4, 6], ["run_long_intervals", 4, 6], ["run_long_intervals", 3, 8]]
second = []
peak = ["run_vo2", 4, 3]
[methods.polarised.keys.half.middle]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 6], ["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8]]
build = [["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_long_intervals", 4, 8], ["run_long_intervals", 4, 7]]
second = [["run_vo2", 5, 3], ["run_vo2", 6, 3]]
peak = ["run_vo2", 5, 3]
[methods.polarised.keys.half.large]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_long_intervals", 5, 8]]
build = [["run_long_intervals", 4, 8], ["run_long_intervals", 5, 8], ["run_long_intervals", 5, 8], ["run_long_intervals", 4, 8]]
second = [["run_vo2", 5, 4], ["run_vo2", 6, 4]]
peak = ["run_vo2", 5, 4]
[methods.polarised.keys.marathon.small]
base = [["run_vo2", 3, 3], ["run_vo2", 4, 3], ["run_long_intervals", 3, 6], ["run_long_intervals", 4, 5]]
build = [["run_long_intervals", 4, 6], ["run_long_intervals", 4, 6], ["run_long_intervals", 3, 6]]
second = []
peak = ["run_vo2", 4, 3]
[methods.polarised.keys.marathon.middle]
base = [["run_vo2", 4, 3], ["run_vo2", 5, 3], ["run_long_intervals", 4, 6], ["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8]]
build = [["run_long_intervals", 4, 8], ["run_long_intervals", 4, 8], ["run_long_intervals", 4, 6]]
second = [["run_vo2", 4, 3], ["run_vo2", 4, 3]]
peak = ["run_vo2", 5, 3]
[methods.polarised.keys.marathon.large]
base = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_long_intervals", 4, 7], ["run_long_intervals", 4, 8], ["run_long_intervals", 5, 8]]
build = [["run_long_intervals", 4, 8], ["run_long_intervals", 4, 8], ["run_long_intervals", 4, 8]]
second = [["run_vo2", 5, 3], ["run_vo2", 5, 3]]
peak = ["run_vo2", 5, 3]

# 80/20 (Fitzgerald): 80 % van de tijd rustig, de rest op of boven de drempel; geen tempo ertussen.
[methods.8020]
basis = ["pace", "power", "heart_rate"]
weeks = 16
build_weeks = 5
peak_weeks = 1
recovery_every = 4
easy_share_phase = 80
easy_share_week = 78
hard_days_max = 2
recovery_long_share = 0.7
week_shares = { recovery = 0.7, peak = 0.87, taper = 0.55, race = 0.25 }
sessions = { load = 5, recovery = 4, peak = 5, taper = 4, race = 3 }
easy_minutes = { load = [40, 55], recovery = [30, 40], peak = [35, 50], taper = [25, 40], race = [20, 25] }
tests = [12, 4]
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
# Wie de laatste maand niets snellers deed, begint met zoveel weken versnellingen.
intro_weeks = 3
# Hooguit dit deel van een lange loop is racetempo.
long_race_share = 0.5
# Een test telt alleen in een week waarin hij hooguit dit deel van de tijd is.
test_share_max = 0.2
[methods.8020.week]
long = "sun"
key = "tue"
second = "fri"
easy = ["wed", "sat", "fri", "thu", "mon"]
# In een lang seizoen staat er ook een test 20 weken voor de race, 12 weken voor de volgende.
[methods.8020.goal_tests]
10k = [20, 8]
[methods.8020.instead]
run_vo2 = ["run_threshold", 3, 7]
run_test = ["run_strides"]
[methods.8020.swaps]
same_work = 0.12
longest_block = 1.6
run_threshold = [[4, 6], [3, 8], [5, 5], [4, 7], [2, 14], [3, 10], [5, 6], [4, 8], [2, 16], [3, 11], [3, 12], [4, 9], [6, 6], [4, 10], [5, 8]]
run_vo2 = [[5, 3], [4, 4], [6, 3], [5, 4], [7, 3], [4, 5]]
[methods.8020.keys.5k.small]
base = [["run_threshold", 2, 5], ["run_threshold", 2, 6], ["run_threshold", 3, 5]]
build = [["run_vo2", 4, 2], ["run_race_blocks", 5, 2], ["run_race_blocks", 6, 2], ["run_race_blocks", 5, 3]]
second = []
peak = ["run_race_blocks", 5, 2]
[methods.8020.keys.5k.middle]
base = [["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7]]
build = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_race_blocks", 6, 3], ["run_race_blocks", 7, 3]]
second = [["run_threshold", 3, 6], ["run_threshold", 3, 6], ["run_threshold", 3, 6]]
peak = ["run_race_blocks", 5, 3]
[methods.8020.keys.5k.large]
base = [["run_threshold", 3, 8], ["run_threshold", 4, 8], ["run_threshold", 3, 11], ["run_threshold", 4, 9]]
build = [["run_vo2", 6, 3], ["run_vo2", 5, 4], ["run_race_blocks", 6, 4], ["run_race_blocks", 6, 4]]
second = [["run_threshold", 3, 8], ["run_threshold", 3, 8], ["run_threshold", 3, 8]]
peak = ["run_race_blocks", 5, 4]
[methods.8020.keys.10k.small]
base = [["run_threshold", 2, 5], ["run_threshold", 2, 7], ["run_threshold", 3, 6]]
build = [["run_vo2", 4, 3], ["run_threshold", 3, 7], ["run_vo2", 5, 3], ["run_threshold", 3, 8]]
second = []
peak = ["run_vo2", 4, 3]
[methods.8020.keys.10k.middle]
base = [["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8]]
build = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_vo2", 5, 4], ["run_vo2", 6, 4]]
second = [["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 3, 8]]
peak = ["run_vo2", 5, 3]
[methods.8020.keys.10k.large]
base = [["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 4, 11]]
build = [["run_vo2", 6, 3], ["run_vo2", 5, 4], ["run_vo2", 6, 4], ["run_vo2", 5, 5]]
second = [["run_threshold", 3, 10], ["run_threshold", 3, 10], ["run_threshold", 3, 10]]
peak = ["run_vo2", 5, 4]
[methods.8020.keys.half.small]
base = [["run_threshold", 2, 7], ["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 4, 6], ["run_threshold", 3, 8]]
build = [["run_vo2", 4, 3], ["run_threshold", 3, 7], ["run_threshold", 3, 7], ["run_threshold", 3, 8]]
second = []
peak = ["run_vo2", 5, 3]
[methods.8020.keys.half.middle]
base = [["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8], ["run_threshold", 3, 11]]
build = [["run_vo2", 5, 3], ["run_vo2", 6, 3], ["run_threshold", 4, 8], ["run_threshold", 3, 10]]
second = [["run_threshold", 3, 7], ["run_threshold", 3, 8]]
peak = ["run_vo2", 5, 3]
[methods.8020.keys.half.large]
base = [["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 4, 11]]
build = [["run_vo2", 5, 4], ["run_vo2", 6, 4], ["run_threshold", 4, 10], ["run_threshold", 3, 12]]
second = [["run_threshold", 4, 7], ["run_threshold", 4, 8]]
peak = ["run_vo2", 5, 4]
[methods.8020.keys.marathon.small]
base = [["run_threshold", 2, 8], ["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 3, 8]]
build = [["run_threshold", 3, 6], ["run_vo2", 4, 3], ["run_vo2", 5, 3]]
second = []
peak = ["run_vo2", 4, 3]
[methods.8020.keys.marathon.middle]
base = [["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 4, 7], ["run_threshold", 4, 8], ["run_threshold", 3, 11]]
build = [["run_threshold", 4, 7], ["run_vo2", 5, 3], ["run_vo2", 6, 3]]
second = []
peak = ["run_vo2", 5, 3]
[methods.8020.keys.marathon.large]
base = [["run_threshold", 4, 8], ["run_threshold", 3, 12], ["run_threshold", 4, 10], ["run_threshold", 3, 14]]
build = [["run_threshold", 4, 8], ["run_vo2", 6, 4], ["run_vo2", 5, 4]]
second = []
peak = ["run_vo2", 5, 3]

# Friel, voor een seizoen met drie sporten.
[methods.friel]
basis = { run = ["heart_rate", "pace", "power"], ride = ["power", "heart_rate"], swim = ["pace"] }
weeks = 28
build_weeks = 8
peak_weeks = 1
recovery_every = 4
easy_share_phase = 80
easy_share_week = 75
hard_days_max = 2
intro_weeks = 3
# Een test per herstelweek, in deze volgorde terug vanaf de race.
tests = { swim = ["swim_css_test"], run = ["run_test"], ride = ["ride_ftp_test"] }
test_order = ["swim", "run", "ride"]
# Zo lang wacht een sport hooguit op een test, in weken (SWIM-4; fietsen en lopen `retest_weeks`).
test_weeks = { swim = 8, run = 12, ride = 12 }
week_shares = { recovery = 0.5, peak = 0.9, taper = 0.45, race = 0.2 }
test_share_max = 0.2
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
# Hooguit twee trainingen per dag, kracht telt mee. Is er geen plek, dan gaat een rustige sessie
# met deze rang of hoger eruit.
strength_over = { swim = 8, ride = 8, run = 8 }
strength_days = ["tue", "thu", "fri"]
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
[methods.friel.instead]
run_test = ["run_strides"]
ride_ftp_test = ["ride_endurance"]
swim_css_test = ["swim_technique"]
run_tempo_blocks = ["run_threshold", 3, 6]
ride_tempo = ["ride_sweetspot", 3, 8]
swim_css = ["swim_technique"]
run_vo2 = ["run_threshold", 3, 6]
ride_vo2 = ["ride_threshold", 3, 6]
# De week: dag, sport, rol en rang (1 is het belangrijkst). `ride` en `run` zijn de weken waarin
# de lange rit of de lange loop voorgaat; die wisselen elkaar af.
[methods.friel.week.small]
ride = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["thu", "ride", "easy", 3], ["fri", "swim", "long", 3], ["sat", "ride", "long", 1], ["sat", "run", "brick", 1], ["sun", "run", "long", 1]]
run = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["thu", "run", "easy", 3], ["fri", "swim", "long", 3], ["sat", "ride", "long", 1], ["sat", "run", "brick", 6], ["sun", "run", "long", 1]]
recovery = [["tue", "run", "easy", 3], ["wed", "swim", "technique", 3], ["thu", "ride", "test", 2], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_2 = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["thu", "ride", "easy", 3], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_1 = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["thu", "run", "strides", 3], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
race = [["tue", "ride", "key", 2], ["wed", "swim", "technique", 3], ["thu", "run", "strides", 3]]
[methods.friel.week.middle]
ride = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["wed", "ride", "easy", 3], ["thu", "swim", "technique", 6], ["thu", "run", "easy", 6], ["fri", "swim", "long", 3], ["sat", "ride", "long", 1], ["sat", "run", "brick", 1], ["sun", "run", "long", 1]]
run = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["wed", "run", "easy", 3], ["thu", "ride", "easy", 6], ["thu", "swim", "technique", 6], ["fri", "swim", "long", 3], ["sat", "ride", "long", 1], ["sat", "run", "brick", 6], ["sun", "run", "long", 1]]
recovery = [["tue", "run", "easy", 3], ["wed", "swim", "technique", 3], ["thu", "ride", "test", 2], ["fri", "swim", "technique", 6], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_2 = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["wed", "ride", "easy", 3], ["thu", "run", "easy", 6], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_1 = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["wed", "run", "easy", 6], ["thu", "run", "strides", 3], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
race = [["tue", "ride", "key", 2], ["wed", "swim", "technique", 3], ["thu", "run", "strides", 3], ["fri", "swim", "technique", 6]]
[methods.friel.week.large]
ride = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["wed", "ride", "easy", 3], ["thu", "swim", "technique", 6], ["thu", "run", "easy", 3], ["fri", "swim", "long", 3], ["fri", "run", "easy", 8], ["sat", "ride", "long", 1], ["sat", "run", "brick", 1], ["sun", "run", "long", 1]]
run = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["wed", "run", "easy", 3], ["thu", "ride", "easy", 3], ["thu", "swim", "technique", 6], ["fri", "swim", "long", 3], ["fri", "run", "easy", 8], ["sat", "ride", "long", 1], ["sat", "run", "brick", 6], ["sun", "run", "long", 1]]
recovery = [["tue", "run", "easy", 3], ["wed", "swim", "technique", 3], ["wed", "ride", "easy", 6], ["thu", "ride", "test", 2], ["fri", "swim", "technique", 6], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_2 = [["tue", "run", "key", 2], ["wed", "swim", "css", 3], ["wed", "ride", "easy", 3], ["thu", "swim", "technique", 6], ["thu", "run", "easy", 6], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
taper_1 = [["tue", "ride", "key", 2], ["wed", "swim", "css", 3], ["wed", "run", "easy", 6], ["thu", "run", "strides", 3], ["fri", "swim", "technique", 3], ["sat", "ride", "long", 1], ["sun", "run", "long", 1]]
race = [["tue", "ride", "key", 2], ["wed", "swim", "technique", 3], ["thu", "run", "strides", 3], ["fri", "swim", "technique", 6]]
# De sleutelsessies per sport. In de taper en de raceweek staat vast wat er komt.
[methods.friel.keys.taper]
taper_2 = ["run_threshold", 3, 6]
taper_1 = ["ride_race_blocks", 3, 10]
race = ["ride_race_blocks", 3, 5]
# In de piekweek gaat de lange combinatie voor.
[methods.friel.keys.peak]
run = ["run_threshold", 2, 6]
ride = ["ride_sweetspot", 2, 12]
[methods.friel.keys.small]
run = { base = [["run_tempo_blocks", 2, 8], ["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 3, 8]], build = [["run_threshold", 3, 6], ["run_threshold", 3, 7], ["run_threshold", 3, 6]] }
ride = { base = [["ride_tempo", 2, 12], ["ride_tempo", 3, 10], ["ride_sweetspot", 3, 10]], build = [["ride_sweetspot", 3, 12], ["ride_sweetspot", 3, 15]] }
css = [["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 300], ["swim_long", 5, 300], ["swim_long", 4, 400], ["swim_long", 5, 400], ["swim_continuous", 20], ["swim_long", 6, 400], ["swim_continuous", 25], ["swim_long", 7, 400], ["swim_continuous", 28]]
swim_on = [["swim_long", 8, 400], ["swim_continuous", 32], ["swim_long", 9, 400], ["swim_continuous", 35], ["swim_continuous", 38]]
[methods.friel.keys.middle]
run = { base = [["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 3, 8], ["run_tempo_blocks", 3, 10]], build = [["run_threshold", 3, 7], ["run_threshold", 3, 8], ["run_threshold", 3, 7]] }
ride = { base = [["ride_tempo", 3, 10], ["ride_sweetspot", 3, 10], ["ride_sweetspot", 4, 10]], build = [["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 20]] }
css = [["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 400], ["swim_long", 5, 400], ["swim_long", 6, 400], ["swim_continuous", 22], ["swim_long", 7, 400], ["swim_continuous", 28], ["swim_long", 8, 400], ["swim_continuous", 32]]
swim_on = [["swim_long", 9, 400], ["swim_continuous", 35], ["swim_continuous", 38]]
[methods.friel.keys.large]
run = { base = [["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 10], ["run_threshold", 3, 8]], build = [["run_threshold", 3, 9], ["run_threshold", 4, 8], ["run_threshold", 3, 8]] }
ride = { base = [["ride_tempo", 3, 15], ["ride_sweetspot", 4, 10], ["ride_sweetspot", 4, 12]], build = [["ride_sweetspot", 3, 20], ["ride_sweetspot", 3, 20]] }
css = [["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 5, 400], ["swim_long", 6, 400], ["swim_continuous", 25], ["swim_long", 7, 400], ["swim_long", 8, 400], ["swim_continuous", 32], ["swim_long", 9, 400], ["swim_continuous", 36]]
swim_on = [["swim_continuous", 38]]

# Per afstand: hoe lang het seizoen en de opbouw zijn, en de sleutelsessies. De week is die van de
# hele triatlon. In de opbouw volgt de lengte van de herhalingen Friels intervallen per afstand:
# sprint 3 minuten, olympisch 6 minuten lopend en 8 op de fiets, half 12 minuten lopend en 20 op de
# fiets. De kleine sprint doet ze op de drempel en niet erboven. In de basis en in de taper: oordeel.
[methods.friel.by_goal.half_tri]
weeks = 20
build_weeks = 7
# De middelste maat past ook op vijf dagen: dan maakt de derde zwemles plaats voor kracht. Eigen keuze.
strength_over = { swim = 6, ride = 8, run = 8 }
[methods.friel.by_goal.half_tri.keys.taper]
taper_1 = ["ride_race_blocks", 3, 8]
race = ["ride_race_blocks", 3, 5]
[methods.friel.by_goal.half_tri.keys.peak]
run = ["run_threshold", 2, 6]
ride = ["ride_sweetspot", 2, 10]
[methods.friel.by_goal.half_tri.keys.small]
run = { base = [["run_tempo_blocks", 2, 8], ["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 3, 8]], build = [["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 12]] }
ride = { base = [["ride_tempo", 2, 12], ["ride_tempo", 2, 15], ["ride_sweetspot", 3, 10]], build = [["ride_tempo", 2, 20], ["ride_sweetspot", 2, 20]] }
css = [["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 200], ["swim_long", 5, 200], ["swim_long", 4, 300], ["swim_continuous", 12], ["swim_long", 5, 300], ["swim_continuous", 15], ["swim_long", 4, 400], ["swim_continuous", 17]]
swim_on = [["swim_continuous", 19]]
[methods.friel.by_goal.half_tri.keys.middle]
run = { base = [["run_tempo_blocks", 2, 10], ["run_tempo_blocks", 3, 8], ["run_tempo_blocks", 3, 10]], build = [["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 12]] }
ride = { base = [["ride_tempo", 2, 15], ["ride_sweetspot", 3, 10], ["ride_sweetspot", 3, 12]], build = [["ride_sweetspot", 2, 20], ["ride_tempo", 3, 20]] }
css = [["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 300], ["swim_long", 5, 300], ["swim_long", 4, 400], ["swim_continuous", 15], ["swim_long", 5, 400], ["swim_continuous", 19], ["swim_long", 6, 400], ["swim_continuous", 20]]
[methods.friel.by_goal.half_tri.keys.large]
run = { base = [["run_tempo_blocks", 2, 12], ["run_tempo_blocks", 3, 10], ["run_threshold", 3, 8]], build = [["run_tempo_blocks", 3, 12], ["run_tempo_blocks", 4, 12]] }
ride = { base = [["ride_tempo", 3, 15], ["ride_sweetspot", 4, 10], ["ride_sweetspot", 4, 12]], build = [["ride_tempo", 3, 20], ["ride_sweetspot", 3, 20]] }
css = [["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 400], ["swim_long", 5, 400], ["swim_continuous", 17], ["swim_long", 6, 400], ["swim_continuous", 20], ["swim_long", 7, 400], ["swim_continuous", 22]]

[methods.friel.by_goal.olympic_tri]
weeks = 16
build_weeks = 6
[methods.friel.by_goal.olympic_tri.keys.taper]
taper_1 = ["ride_race_blocks", 3, 6]
race = ["ride_race_blocks", 3, 4]
[methods.friel.by_goal.olympic_tri.keys.peak]
run = ["run_threshold", 2, 6]
ride = ["ride_threshold", 2, 8]
[methods.friel.by_goal.olympic_tri.keys.small]
run = { base = [["run_tempo_blocks", 2, 6], ["run_tempo_blocks", 2, 8], ["run_tempo_blocks", 2, 10]], build = [["run_threshold", 3, 6], ["run_threshold", 4, 6]] }
ride = { base = [["ride_tempo", 2, 10], ["ride_tempo", 2, 12], ["ride_sweetspot", 3, 8]], build = [["ride_sweetspot", 3, 8], ["ride_threshold", 3, 8]] }
css = [["swim_css", 5, 100], ["swim_css", 6, 100], ["swim_css", 7, 100]]
swim = [["swim_long", 3, 200], ["swim_long", 4, 200], ["swim_continuous", 8], ["swim_long", 5, 200], ["swim_continuous", 10], ["swim_long", 4, 300], ["swim_continuous", 12], ["swim_continuous", 14]]
swim_on = [["swim_continuous", 15]]
[methods.friel.by_goal.olympic_tri.keys.middle]
run = { base = [["run_tempo_blocks", 2, 8], ["run_tempo_blocks", 3, 8], ["run_threshold", 3, 6]], build = [["run_threshold", 3, 6], ["run_threshold", 4, 6]] }
ride = { base = [["ride_tempo", 2, 12], ["ride_sweetspot", 3, 8], ["ride_sweetspot", 3, 10]], build = [["ride_threshold", 3, 8], ["ride_threshold", 4, 8]] }
css = [["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 300], ["swim_continuous", 10], ["swim_long", 5, 300], ["swim_continuous", 12], ["swim_long", 4, 400], ["swim_continuous", 15], ["swim_continuous", 16]]
[methods.friel.by_goal.olympic_tri.keys.large]
run = { base = [["run_tempo_blocks", 2, 10], ["run_threshold", 3, 7], ["run_threshold", 4, 6]], build = [["run_threshold", 4, 6], ["run_threshold", 5, 6]] }
ride = { base = [["ride_sweetspot", 3, 10], ["ride_sweetspot", 3, 12], ["ride_threshold", 3, 8]], build = [["ride_threshold", 4, 8], ["ride_threshold", 5, 8]] }
css = [["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 400], ["swim_continuous", 13], ["swim_long", 5, 400], ["swim_continuous", 15], ["swim_long", 6, 400], ["swim_continuous", 18]]

[methods.friel.by_goal.sprint_tri]
weeks = 12
build_weeks = 5
[methods.friel.by_goal.sprint_tri.keys.taper]
race = ["ride_race_blocks", 3, 3]
[methods.friel.by_goal.sprint_tri.keys.peak]
run = ["run_threshold", 2, 5]
ride = ["ride_threshold", 2, 6]
[methods.friel.by_goal.sprint_tri.keys.small]
run = { base = [["run_tempo_blocks", 2, 5], ["run_tempo_blocks", 2, 6]], build = [["run_threshold", 4, 3], ["run_threshold", 5, 3]] }
ride = { base = [["ride_tempo", 2, 8], ["ride_tempo", 2, 10]], build = [["ride_threshold", 5, 3], ["ride_threshold", 6, 3]] }
css = [["swim_css", 4, 100], ["swim_css", 5, 100]]
swim = [["swim_long", 4, 100], ["swim_long", 3, 200], ["swim_continuous", 5], ["swim_long", 4, 200], ["swim_continuous", 7], ["swim_continuous", 8]]
[methods.friel.by_goal.sprint_tri.keys.middle]
run = { base = [["run_tempo_blocks", 2, 8], ["run_threshold", 3, 5]], build = [["run_vo2", 4, 3], ["run_vo2", 5, 3]] }
ride = { base = [["ride_tempo", 2, 10], ["ride_sweetspot", 3, 8]], build = [["ride_vo2", 4, 3], ["ride_vo2", 5, 3]] }
css = [["swim_css", 5, 100], ["swim_css", 6, 100]]
swim = [["swim_long", 4, 200], ["swim_continuous", 7], ["swim_long", 5, 200], ["swim_continuous", 8], ["swim_long", 4, 300], ["swim_continuous", 10]]
[methods.friel.by_goal.sprint_tri.keys.large]
run = { base = [["run_threshold", 3, 6], ["run_threshold", 4, 5]], build = [["run_vo2", 4, 3], ["run_vo2", 5, 3]] }
ride = { base = [["ride_sweetspot", 3, 8], ["ride_threshold", 3, 7]], build = [["ride_vo2", 5, 3], ["ride_vo2", 6, 3]] }
css = [["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100]]
swim = [["swim_long", 4, 300], ["swim_continuous", 10], ["swim_long", 5, 300], ["swim_continuous", 12], ["swim_long", 4, 400], ["swim_continuous", 14]]

# Friel voor een seizoen op de fiets alleen: eerst kracht op de fiets en tempo, dan sweetspot. In
# de opbouw één sleutelsessie per week, met de lange blokken rond de drempel, en racetempo in de
# lange rit.
[methods.friel.by_sport.ride]
weeks = 16
build_weeks = 6
easy_share_week = 78
recovery_long_share = 0.7
long_race_share = 0.5
# Om de 8 weken, in een herstelweek.
tests = [36, 28, 20, 12, 4]
week_shares = { recovery = 0.65, peak = 0.87, taper = 0.55, race = 0.3 }
intro_weeks = 0
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 120], recovery = [45, 90], peak = [45, 105], taper = [40, 75], race = [30, 45] }
[methods.friel.by_sport.ride.week]
long = "sat"
key = "tue"
second = "thu"
easy = ["thu", "sun", "wed", "fri", "mon"]
[methods.friel.by_sport.ride.instead]
ride_force = ["ride_tempo", 2, 12]
ride_tempo = ["ride_sweetspot", 3, 8]
ride_vo2 = ["ride_threshold", 3, 6]
ride_ftp_test = ["ride_endurance"]
[methods.friel.by_sport.ride.swaps]
same_work = 0.12
longest_block = 1.6
ride_sweetspot = [[3, 8], [2, 12], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15], [4, 12], [3, 18], [5, 10], [3, 20], [4, 15]]
ride_threshold = [[3, 7], [2, 10], [3, 8], [4, 6], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15]]
ride_vo2 = [[4, 3], [3, 4], [5, 3], [4, 4], [6, 3], [5, 4], [4, 5], [6, 4], [5, 5]]
[methods.friel.by_sport.ride.keys.gran_fondo.small]
base = [["ride_force", 4, 5], ["ride_force", 5, 5], ["ride_tempo", 2, 15], ["ride_tempo", 3, 12], ["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20]]
build = [["ride_sweetspot", 3, 14], ["ride_threshold", 3, 10], ["ride_threshold", 3, 12], ["ride_threshold", 3, 12]]
second = []
peak = ["ride_sweetspot", 2, 12]
[methods.friel.by_sport.ride.keys.gran_fondo.middle]
base = [["ride_force", 6, 5], ["ride_force", 7, 5], ["ride_tempo", 3, 15], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20]]
build = [["ride_sweetspot", 3, 20], ["ride_threshold", 4, 10], ["ride_threshold", 2, 20], ["ride_threshold", 2, 20]]
second = []
peak = ["ride_sweetspot", 3, 10]
[methods.friel.by_sport.ride.keys.gran_fondo.large]
base = [["ride_force", 8, 5], ["ride_tempo", 3, 20], ["ride_tempo", 3, 20], ["ride_sweetspot", 4, 15], ["ride_sweetspot", 3, 22], ["ride_sweetspot", 4, 18]]
build = [["ride_sweetspot", 4, 18], ["ride_threshold", 3, 14], ["ride_threshold", 3, 16], ["ride_threshold", 3, 16]]
second = []
peak = ["ride_sweetspot", 3, 15]

# Coggan: alles op vermogen. In de basis twee keer per week tussen tempo en drempel, vooral
# sweetspot; in de opbouw drempel en VO2max.
[methods.coggan]
basis = ["power", "heart_rate"]
weeks = 16
build_weeks = 6
peak_weeks = 1
recovery_every = 4
# Ongeveer driekwart rustig (`method-coggan`). Wie meer dan 8 uur per week fietst, minstens 80 %
# (TID-1), op de week zelf met wat ruimte.
easy_share_phase = 75
easy_share_week = 72
easy_share_over = { minutes = 480, share = 78 }
hard_days_max = 2
recovery_long_share = 0.7
long_race_share = 0.5
test_share_max = 0.2
week_shares = { recovery = 0.65, peak = 0.87, taper = 0.6, race = 0.3 }
# In elke tweede herstelweek: `season-method` wil minstens 6 weken tussen twee tests, Coggan test
# elke 4 tot 6 weken, en herstelweken komen om de 4.
tests = [36, 28, 20, 12, 4]
strength = { load_base = 2, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
intro_weeks = 0
sessions = { load = 4, recovery = 3, peak = 4, taper = 3, race = 2 }
easy_minutes = { load = [45, 120], recovery = [45, 90], peak = [45, 105], taper = [40, 75], race = [30, 45] }
[methods.coggan.week]
long = "sat"
key = "tue"
second = "thu"
easy = ["thu", "sun", "wed", "fri", "mon"]
[methods.coggan.instead]
ride_tempo = ["ride_sweetspot", 3, 8]
ride_vo2 = ["ride_threshold", 3, 6]
ride_ftp_test = ["ride_endurance"]
[methods.coggan.swaps]
same_work = 0.12
longest_block = 1.6
ride_sweetspot = [[3, 8], [2, 12], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15], [4, 12], [3, 18], [5, 10], [3, 20], [4, 15]]
ride_threshold = [[3, 7], [2, 10], [3, 8], [4, 6], [3, 10], [2, 15], [3, 12], [4, 9], [2, 20], [4, 10], [3, 15]]
ride_vo2 = [[4, 3], [3, 4], [5, 3], [4, 4], [6, 3], [5, 4], [4, 5], [6, 4], [5, 5]]
# `second_base`: de tweede sleutelsessie in de basis; `second` die van de opbouw.
[methods.coggan.keys.time_trial.small]
base = [["ride_sweetspot", 2, 12], ["ride_sweetspot", 3, 10], ["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20], ["ride_sweetspot", 3, 14], ["ride_sweetspot", 3, 14]]
second_base = [["ride_tempo", 2, 8], ["ride_tempo", 2, 8], ["ride_tempo", 2, 8], ["ride_tempo", 2, 8], ["ride_tempo", 2, 8], ["ride_tempo", 2, 10]]
build = [["ride_threshold", 3, 10], ["ride_threshold", 3, 12], ["ride_race_blocks", 2, 15], ["ride_race_blocks", 2, 20]]
second = [["ride_vo2", 4, 3], ["ride_vo2", 4, 3], ["ride_vo2", 4, 3], ["ride_vo2", 4, 3]]
peak = ["ride_race_blocks", 2, 12]
[methods.coggan.keys.time_trial.middle]
base = [["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20], ["ride_sweetspot", 3, 14], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20]]
second_base = [["ride_tempo", 2, 12], ["ride_tempo", 2, 12], ["ride_tempo", 2, 15], ["ride_tempo", 2, 15], ["ride_tempo", 2, 18], ["ride_tempo", 2, 18]]
build = [["ride_threshold", 3, 12], ["ride_threshold", 4, 10], ["ride_race_blocks", 2, 20], ["ride_race_blocks", 3, 15]]
second = [["ride_vo2", 5, 3], ["ride_vo2", 6, 3], ["ride_vo2", 5, 4], ["ride_vo2", 6, 4]]
peak = ["ride_race_blocks", 2, 15]
[methods.coggan.keys.time_trial.large]
base = [["ride_sweetspot", 3, 15], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 4, 15]]
second_base = [["ride_tempo", 2, 15], ["ride_tempo", 2, 18], ["ride_tempo", 2, 20], ["ride_tempo", 2, 20], ["ride_tempo", 3, 15], ["ride_tempo", 3, 16]]
build = [["ride_threshold", 4, 12], ["ride_threshold", 3, 18], ["ride_race_blocks", 2, 25], ["ride_race_blocks", 3, 20]]
second = [["ride_vo2", 6, 3], ["ride_vo2", 5, 4], ["ride_vo2", 6, 4], ["ride_vo2", 5, 5]]
peak = ["ride_race_blocks", 2, 20]
[methods.coggan.keys.road_race.small]
base = [["ride_sweetspot", 3, 10], ["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20], ["ride_sweetspot", 3, 14], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18]]
second_base = [["ride_tempo", 2, 8], ["ride_tempo", 2, 10], ["ride_tempo", 2, 10], ["ride_tempo", 2, 10], ["ride_tempo", 2, 12], ["ride_tempo", 2, 12]]
build = [["ride_threshold", 3, 10], ["ride_threshold", 3, 12], ["ride_vo2", 5, 4], ["ride_vo2", 6, 4]]
second = [["ride_vo2", 5, 3], ["ride_vo2", 6, 3]]
peak = ["ride_vo2", 4, 4]
[methods.coggan.keys.road_race.middle]
base = [["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20]]
second_base = [["ride_tempo", 2, 15], ["ride_tempo", 2, 15], ["ride_tempo", 2, 18], ["ride_tempo", 2, 18], ["ride_tempo", 2, 20], ["ride_tempo", 2, 20]]
build = [["ride_threshold", 4, 10], ["ride_threshold", 3, 15], ["ride_vo2", 6, 4], ["ride_vo2", 5, 5]]
second = [["ride_vo2", 5, 4], ["ride_vo2", 6, 4]]
peak = ["ride_vo2", 5, 4]
[methods.coggan.keys.road_race.large]
base = [["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 4, 15], ["ride_sweetspot", 4, 18]]
second_base = [["ride_tempo", 2, 20], ["ride_tempo", 2, 20], ["ride_tempo", 3, 15], ["ride_tempo", 3, 16], ["ride_tempo", 3, 18], ["ride_tempo", 3, 18]]
build = [["ride_threshold", 3, 18], ["ride_threshold", 4, 15], ["ride_vo2", 5, 5], ["ride_vo2", 5, 5]]
second = [["ride_vo2", 6, 4], ["ride_vo2", 5, 5]]
peak = ["ride_vo2", 6, 4]
[methods.coggan.keys.gran_fondo.small]
base = [["ride_sweetspot", 3, 12], ["ride_sweetspot", 2, 20], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20]]
second_base = [["ride_tempo", 2, 12], ["ride_tempo", 2, 12], ["ride_tempo", 2, 15], ["ride_tempo", 2, 15], ["ride_tempo", 2, 15], ["ride_tempo", 2, 15]]
build = [["ride_vo2", 5, 4], ["ride_threshold", 3, 12], ["ride_threshold", 4, 10], ["ride_threshold", 3, 12]]
second = []
peak = ["ride_threshold", 3, 8]
[methods.coggan.keys.gran_fondo.middle]
base = [["ride_sweetspot", 4, 10], ["ride_sweetspot", 4, 12], ["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 3, 20]]
second_base = [["ride_tempo", 2, 18], ["ride_tempo", 2, 18], ["ride_tempo", 2, 20], ["ride_tempo", 2, 20], ["ride_tempo", 2, 20], ["ride_tempo", 2, 20]]
build = [["ride_threshold", 3, 15], ["ride_threshold", 4, 12], ["ride_threshold", 3, 15], ["ride_threshold", 3, 15]]
second = [["ride_vo2", 5, 4], ["ride_vo2", 6, 4]]
peak = ["ride_threshold", 3, 10]
[methods.coggan.keys.gran_fondo.large]
base = [["ride_sweetspot", 3, 18], ["ride_sweetspot", 3, 20], ["ride_sweetspot", 4, 16], ["ride_sweetspot", 4, 16], ["ride_sweetspot", 4, 18], ["ride_sweetspot", 4, 18]]
second_base = [["ride_tempo", 2, 20], ["ride_tempo", 3, 15], ["ride_tempo", 3, 18], ["ride_tempo", 3, 20], ["ride_tempo", 3, 20], ["ride_tempo", 3, 20]]
build = [["ride_threshold", 3, 20], ["ride_threshold", 4, 15], ["ride_threshold", 3, 20], ["ride_threshold", 3, 20]]
second = [["ride_vo2", 6, 4], ["ride_vo2", 5, 5]]
peak = ["ride_threshold", 3, 12]

# CSS (Swim Smooth): alles rond de zwemdrempel. Per week een drempelsessie, een lange zwem en
# techniek, en vanaf vier dagen een tweede sleutelsessie: rustiger dan de drempel in de basis, op de
# drempel in de opbouw. Dan komt ook het racetempo.
[methods.css]
basis = ["pace"]
weeks = 12
build_weeks = 5
peak_weeks = 0
recovery_every = 4
easy_share_phase = 70
easy_share_week = 65
hard_days_max = 2
recovery_long_share = 0.7
long_race_share = 0.5
test_share_max = 0.25
week_shares = { recovery = 0.7, taper = 0.6, race = 0.35 }
intro_weeks = 0
# Elke 8 weken een CSS-test (6 tot 8 bij Swim Smooth).
tests = [36, 28, 20, 12, 4]
strength = { load_base = 1, load_build = 1, recovery = 1, peak = 1, taper = 0, race = 0 }
strength_templates = { start = ["strength_aa"], base = ["strength_mt_a", "strength_mt_b"], build = ["strength_sm"], peak = ["strength_sm"] }
strength_start_weeks = 3
[methods.css.week]
long = "sat"
key = "tue"
second = "thu"
easy = ["thu", "sun", "wed", "fri", "mon"]
[methods.css.instead]
swim_css = ["swim_steady", 3, 300]
swim_race = ["swim_css", 6, 100]
swim_css_test = ["swim_technique"]
[methods.css.swaps]
same_work = 0.12
longest_block = 2.1
swim_css = [[6, 100], [8, 100], [4, 200], [10, 100], [5, 200], [12, 100], [6, 200], [4, 300], [14, 100], [7, 200], [8, 200], [16, 100], [4, 400], [9, 200], [6, 300]]
swim_steady = [[3, 300], [2, 400], [4, 300], [3, 400], [5, 300], [4, 400], [5, 400], [6, 400], [4, 600]]
swim_race = [[8, 100], [4, 200], [10, 100], [5, 200], [6, 200], [4, 300], [3, 400], [4, 400], [5, 300], [3, 500], [3, 600], [4, 500], [3, 800], [4, 600]]
[methods.css.keys.750m.small]
base = [["swim_css", 5, 100], ["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100]]
second_base = []
build = [["swim_race", 8, 50], ["swim_race", 6, 100], ["swim_race", 7, 100], ["swim_race", 8, 100]]
second = []
[methods.css.keys.750m.middle]
base = [["swim_css", 6, 100], ["swim_css", 8, 100], ["swim_css", 9, 100], ["swim_css", 10, 100]]
second_base = [["swim_steady", 2, 300], ["swim_steady", 2, 400], ["swim_steady", 3, 300], ["swim_steady", 3, 400]]
build = [["swim_race", 7, 100], ["swim_race", 8, 100], ["swim_race", 9, 100], ["swim_race", 10, 100]]
second = [["swim_css", 6, 100], ["swim_css", 8, 100], ["swim_css", 4, 200], ["swim_css", 4, 200]]
[methods.css.keys.750m.large]
base = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 12, 100]]
second_base = [["swim_steady", 3, 300], ["swim_steady", 3, 400], ["swim_steady", 3, 400], ["swim_steady", 4, 400]]
build = [["swim_race", 8, 100], ["swim_race", 10, 100], ["swim_race", 12, 100], ["swim_race", 12, 100]]
second = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 6, 200]]
[methods.css.keys.1500m.small]
base = [["swim_css", 6, 100], ["swim_css", 7, 100], ["swim_css", 8, 100], ["swim_css", 5, 200]]
second_base = []
build = [["swim_race", 8, 100], ["swim_race", 5, 200], ["swim_race", 4, 300], ["swim_race", 3, 400]]
second = []
[methods.css.keys.1500m.middle]
base = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200]]
second_base = [["swim_steady", 2, 400], ["swim_steady", 3, 300], ["swim_steady", 3, 300], ["swim_steady", 3, 400]]
build = [["swim_race", 5, 200], ["swim_race", 4, 300], ["swim_race", 4, 400], ["swim_race", 4, 400]]
second = [["swim_css", 6, 100], ["swim_css", 8, 100], ["swim_css", 8, 100], ["swim_css", 10, 100]]
[methods.css.keys.1500m.large]
base = [["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200], ["swim_css", 8, 200]]
second_base = [["swim_steady", 3, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400]]
build = [["swim_race", 6, 200], ["swim_race", 5, 300], ["swim_race", 4, 400], ["swim_race", 5, 400]]
second = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 10, 100], ["swim_css", 12, 100]]
[methods.css.keys.3800m.small]
base = [["swim_css", 6, 100], ["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 5, 200], ["swim_css", 6, 200]]
second_base = []
# Met één sleutelsessie per week om en om: racetempo en de drempel.
build = [["swim_race", 3, 400], ["swim_css", 5, 200], ["swim_race", 4, 400], ["swim_css", 6, 200], ["swim_race", 3, 600]]
second = []
[methods.css.keys.3800m.middle]
base = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200], ["swim_css", 8, 200]]
second_base = [["swim_steady", 3, 300], ["swim_steady", 3, 300], ["swim_steady", 3, 400], ["swim_steady", 3, 400], ["swim_steady", 3, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400]]
build = [["swim_race", 3, 500], ["swim_race", 3, 600], ["swim_race", 4, 500], ["swim_race", 3, 800]]
second = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 10, 100], ["swim_css", 6, 200]]
[methods.css.keys.3800m.large]
base = [["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200], ["swim_css", 8, 200], ["swim_css", 9, 200]]
second_base = [["swim_steady", 3, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400], ["swim_steady", 5, 400], ["swim_steady", 5, 400], ["swim_steady", 5, 400]]
build = [["swim_race", 3, 600], ["swim_race", 4, 600], ["swim_race", 3, 800], ["swim_race", 3, 1000]]
second = [["swim_css", 10, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 6, 200]]
[methods.css.keys.5k_swim.small]
base = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 5, 200], ["swim_css", 6, 200], ["swim_css", 7, 200]]
second_base = []
# Met één sleutelsessie per week om en om: racetempo en de drempel.
build = [["swim_race", 4, 400], ["swim_css", 6, 200], ["swim_race", 3, 600], ["swim_css", 7, 200], ["swim_race", 3, 800]]
second = []
[methods.css.keys.5k_swim.middle]
base = [["swim_css", 8, 100], ["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200], ["swim_css", 8, 200]]
second_base = [["swim_steady", 3, 400], ["swim_steady", 3, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400], ["swim_steady", 4, 400], ["swim_steady", 5, 400], ["swim_steady", 5, 400]]
build = [["swim_race", 3, 600], ["swim_race", 4, 600], ["swim_race", 3, 800], ["swim_race", 3, 1000]]
second = [["swim_css", 8, 100], ["swim_css", 8, 100], ["swim_css", 6, 200], ["swim_css", 6, 200]]
[methods.css.keys.5k_swim.large]
base = [["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 7, 200], ["swim_css", 8, 200], ["swim_css", 9, 200]]
second_base = [["swim_steady", 4, 400], ["swim_steady", 5, 400], ["swim_steady", 5, 400], ["swim_steady", 5, 400], ["swim_steady", 6, 400], ["swim_steady", 6, 400], ["swim_steady", 6, 400]]
build = [["swim_race", 4, 600], ["swim_race", 3, 800], ["swim_race", 4, 800], ["swim_race", 3, 1000]]
second = [["swim_css", 10, 100], ["swim_css", 6, 200], ["swim_css", 6, 200], ["swim_css", 7, 200]]
```
