# Vorm: de vijf zones van vorm

## Wat dit is
Vorm is fitheid min vermoeidheid (TSB). VibeSynergy noemt vorm overal met een van vijf
zones, op vorm als percentage van fitheid (Joe Friel). Het portaal (Vandaag, Training →
Vorm, de wedstrijden) en de AI-coach lezen de grenzen hieronder; de code kent alleen de
namen.

| Zone | Vorm als % van fitheid | Betekenis |
|---|---|---|
| Overgang | boven +20 % | erg uitgerust; de fitheid zakt weg |
| Fris | +5 tot +20 % | klaar om te racen |
| Grijze zone | -10 tot +5 % | fitheid houden, niet opbouwen |
| Optimaal | -30 tot -10 % | fitheid opbouwen; wat moeheid hoort erbij |
| Hoog risico | onder -30 % | erg moe; plan snel rust |

## Wijzigen
Een AI-coach stelt een wijziging voor met `vibesynergy_kb_propose_change` (kind `article`,
target `form-zones`, de hele nieuwe tekst in `body_md`). Een nieuwe versie geldt meteen,
zonder code of update. Ontbreekt een grens, of lopen ze niet af van Overgang naar Optimaal,
dan noemt VibeSynergy geen zone.

## Waarden
De tabel `[zones]`: elke waarde is de ondergrens van die zone in % van fitheid. Hoog risico
heeft geen ondergrens: alles onder Optimaal.

De tabel `[absolute]`: vier banden op vorm in punten (TSB, niet in procenten): Fris,
Neutraal, Optimale training en Risico op overbelasting. Elke waarde is de ondergrens van die
band; onder Optimale training begint Risico op overbelasting. Het label op de belasting, de
signalen voor de AI-coach (diepe vermoeidheid), de melding en de lijn in de vormgrafiek
lezen deze ene tabel, dus ze tonen altijd dezelfde grenzen.

```toml
[zones]
transition = 20
fresh = 5
grey = -10
optimal = -30

[absolute]
fresh = 5
neutral = -10
optimal_training = -30
```
