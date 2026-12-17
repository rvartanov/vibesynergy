# AI-inzicht bij publicaties

Elke activiteit die VibeSynergy publiceert (naar Strava, Garmin of beide, openbaar of privé daar) krijgt één kort inzicht van de AI-coach. Het staat naast het statistiekblok (trainingseffect, load, weer, quote) en herhaalt die cijfers niet: het vertelt wat de training betekende. De AI-coach publiceert met toestemming van de atleet.

## Wat het vertelt (kies wat het meest zegt)
- **Doel en uitvoering (micro):** wat was de sessie in het schema (Z2-duur, kracht op de fiets, drempel, brick, herstel, training geven) en hoe was de uitvoering: op doel, korter, zwaarder, rustiger; compliance met de geplande workout.
- **Fase en schema (meso):** waar in de opbouw (instap, Base 1–3, Build, Peak, Taper; laad-, herstel- of raceweek) en hoe de sessie in de week past.
- **Voortgang (macro):** een zinvolle trend of vergelijking (zelfde vermogen bij lagere hartslag, langste brick tot nu toe, zwemtempo vs vorige maand) en de richting naar de doelen (de wedstrijden uit de wedstrijdregistratie).
- Een oordeel mag: persoonlijk, eerlijk, kort ("Mooi gecontroleerd", "Te snel begonnen, de tweede helft zakte in").

## Wat er nooit in staat
- HRV, slaap, readiness/herstelscores, rusthartslag, gewicht, bloeddruk.
- Pijn, blessures, ziekte, dagboek- of check-in-inhoud, privé-afspraken.
- Medische uitspraken.
- Herhaling van het statistiekblok; emoji's.
Alles wat al openbaar is (activiteitsgegevens op Strava/Garmin: hartslag, vermogen, tempo, afstand, route, wedstrijden) mag genoemd worden, maar het inzicht is geen voorlezing van wat er al staat: het duidt en beoordeelt. Maximaal 1–2 getallen, alleen als ze het oordeel dragen.

## Vorm
- Taal: de publicatietaal (nu nl). Persoonlijke, directe coachtoon; spreek de atleet aan of schrijf in de derde persoon, geen marketingtaal.
- 1–2 zinnen, ± 250 tekens.
- Bij twijfel (bijv. meetartefact dat de betekenis verandert, onduidelijke workout) liever geen inzicht dan een gok.

## Techniek
- Lees `vibesynergy_activity_insights(days=2)`: de lijst `missing` zijn activiteiten zonder inzicht.
- Schrijf per activiteit `vibesynergy_coach_write(entry_type="activity_assessment", activity_id="<group id>", public_insight="<1–2 zinnen, max 300 tekens, één alinea, geen [ ] /* */>", summary=..., for_date=..., idempotency_key="insight-<id>")`. Interne onderbouwing in `details`.
- Per activiteit telt het nieuwste entry; `public_insight=""` haalt de regel weg.
- VibeSynergy zet het inzicht in het VibeSynergy-blok op Strava en de Garmin-kopie; al gepubliceerde activiteiten (auto-publish) worden binnen ~5 minuten bijgewerkt. De eigen tekst van de atleet blijft staan; handmatig aangepaste blokken worden niet overschreven (needs_review).

## Wanneer
- **Zichtbaarheid doet er niet toe:** een workout hoeft op Strava of Garmin níet openbaar te staan voor het blok of het inzicht. Ook een workout op "alleen ik" krijgt het blok en het inzicht; wie de beschrijving kan zien, bepaalt de atleet op Strava of Garmin zelf. Vraag de atleet dus nooit een workout openbaar te zetten.
- **Publiceren gaat via VibeSynergy:** het vinkje Publiceren op de workoutpagina, of Instellingen → Publiceren en synchroniseren → Nieuwe workouts: *openbaar* (vanzelf gepubliceerd). Het blok komt dan in de beschrijving op de plekken onder *Publiceren naar* (Strava, Garmin of beide); zonder Garmin-cijfers (MyWhoosh, Zwift, een andere bron) met de cijfers die er wel zijn.
- **Inzicht:** publiceren vanuit VibeSynergy laat het eerste inzicht schrijven als er nog geen is; daarna komt de inzichtregel binnen ~5 min in het blok (de eigen tekst van de atleet blijft staan). Neem de eigen titel/tekst van de atleet mee als context (niet herhalen).
- **Vangnet:** wat nog geen inzicht heeft, schrijft de avondroutine (`missing` in `vibesynergy_activity_insights`), gepubliceerd of niet.
- **Strava op openbaar zetten** (`activity.published`) is alleen nog een extra startmoment voor het inzicht, geen voorwaarde.
- **Zonder RPE/feel** (Zwift, myWhoosh) is prima: ga uit van duur, intensiteit, hartslag/vermogen en plaats in de week; vul niets in wat er niet is.
