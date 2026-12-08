# Op schema deze week: wanneer telt achterstand

## Wat dit is
De weekweergave (de tegel "Deze week" op Vandaag en Kalender · Week) zet per sport het
gedane tegenover wat het plan tot nu toe verwachtte. Dit artikel zegt wanneer een sport nog
"op schema" is en wanneer hij "achter" loopt. De drempel staat hier, niet in de code, zodat
hij per sport of per methode kan verschillen. Wijzigen gaat via
`vibesynergy_kb_propose_change`.

Een sport is op schema zolang hij hoogstens `behind_min` minuten of `behind_share` van de
verwachte tijd achterloopt, wat het ruimst is. Daarboven krijgt de rij het streeppatroon,
het driehoekje en een vet cijfer. Vóór op schema geeft geen waarschuwing.

## Vorm
- `[default]`: `behind_min` (minuten) en `behind_share` (0 tot 1) voor elke sport.
- `[sports.<sport>]`: dezelfde sleutels voor één sport (`run`, `ride`, `swim`, `strength`,
  `mobility`, `core`, `walk`); wat ontbreekt komt uit `[default]`.
- `[methods.<methode>]` en `[methods.<methode>.sports.<sport>]`: een methode die strenger of
  ruimer is; gaat vóór de algemene waarden.

## Waarden
Keuze van de eigenaar: tot ongeveer 15 minuten of 10% achter telt als op schema. Geen
onderzoeksdrempel; een leesbaarheidskeuze voor de weekweergave.

```toml
[default]
behind_min = 15
behind_share = 0.10
```
