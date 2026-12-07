# AI-inzicht bij publicaties

Elke gepubliceerde activiteit (Garmin → Strava, Garmin-kopie) krijgt één kort inzicht van de AI-coach. Het staat naast het statistiekblok (trainingseffect, load, weer, quote) en herhaalt die cijfers niet: het vertelt wat de training betekende. De AI-coach publiceert met toestemming van de atleet.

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
- **Stats-blok direct:** ±10 min na de training (zodra de Garmin-kopie er is; myWhoosh/Strava-only na 30 min) staat het blok op Strava, de Garmin-kopie en intervals.icu, ook terwijl de activiteit nog privé is.
- **Inzicht bij openbaar:** zet de atleet de Strava-activiteit op openbaar, dan staan titel, eigen tekst en uitrusting vast en zijn dubbele workouts weg. VibeSynergy stuurt dan `activity.published` naar de routine "Coach na training"; die schrijft het inzicht. Neem de eigen titel/tekst van de atleet mee als context (niet herhalen). De inzichtregel komt binnen ~5 min bij in het blok op Strava, Garmin en intervals.icu (de eigen tekst van de atleet daar blijft staan).
- **Vangnet:** niet openbaar gezet → de avondroutine schrijft het inzicht (`missing` in `vibesynergy_activity_insights`, met `strava_public: false`).
- **Zonder RPE/feel** (Zwift, myWhoosh) is prima: ga uit van duur, intensiteit, hartslag/vermogen en plaats in de week; vul niets in wat er niet is.
