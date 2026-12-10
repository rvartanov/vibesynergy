# Soorten evenementen: wat elk evenement met je schema doet

## Wat dit is
Een evenement dat geen wedstrijd is, heeft een soort. Wat die soort met de belasting van je
week doet, is coachingsinhoud en staat hier, niet in de code. VibeSynergy leest dit artikel
bij elk evenement (`effect` in `vibesynergy_events` en `vibesynergy_races`) en de AI-coach
volgt het als hij een week rond een evenement aanpast. Een evenement bewaren verandert het
schema zelf niet: de atleet vraagt de AI-coach om de weken eromheen aan te passen, via een
schemaconcept met voorbeeld. Wijzigen gaat via `vibesynergy_kb_propose_change`.

De soorten:
- **Workout** (`workout`): een training van jezelf op een vast moment in je agenda. Het item
  zelf telt niet als belasting: de gekoppelde workout bepaalt de belasting en of het een
  harde dag is. Zonder workout (nog toe te voegen) telt het niet mee.
- **Trainingskamp** (`camp`): een paar dagen met veel training. De trainingen van het kamp
  zijn de geplande trainingen van die dagen; het kamp telt niet nog eens apart.
- **Tocht** (`tocht`): geen wedstrijd, wel een flinke inspanning (een lange wandel-, fiets-
  of looptocht). Op de dag zelf staat geen andere training (`[events.tocht]` in
  `season-method`).
- **Groepstraining** (`group_training`): je traint als deelnemer mee in een groep.
- **Training geven** (`coaching_session`): jij bent de trainer; je beweegt rustig mee.
  Belasting: gemiddeld (`moderate`); vooraf: schatting, achteraf: gemeten.
- **Niet beschikbaar** (`unavailable`): je wordt op die dagen niet ingepland.
- **Notitie** (`other`): alleen een notitie in je agenda; telt niet mee voor de belasting
  en verandert niets aan het plan.

Wedstrijden (A, B, C) staan in `season-method` (`[races]`).

## Vorm
Per soort een tabel `[kinds.<soort>]`:
- `load` (`easy`, `moderate` of `hard`): hoe zwaar het evenement zelf telt als belasting,
  voor de weekbelasting en de spreiding. Zonder `load` is het evenement geen belasting van
  zichzelf (draagt het een training, dan telt die).
- `hard_day` (`true` of `false`): of het evenement een van de harde dagen van de week is
  (`hard_days` van de methode).
- `day_after` (`normal`, `easy` of `rest`): de dag erna gewoon, zonder harde training, of
  rust. Bij een evenement van meer dagen is dat de dag na de laatste dag.

Een herhalend evenement leert van zichzelf. De tabel `[learning]` zegt hoe:
- `kinds`: de soorten die leren (een groepstraining en een training geven; een eenmalig
  evenement houdt de schatting van zijn soort).
- `window`: uit hoeveel van de laatst gedane keren (met een gekoppelde activiteit van die
  dag) de volgende keren hun schatting halen: het gemiddelde van de gemeten belasting.
- `easy_below` en `hard_from`: belasting per uur waaronder de schatting licht is en vanaf
  waar hij zwaar is; ertussen gemiddeld.
- `rpe_easy_to` en `rpe_hard_from`: hetzelfde voor de ingevulde RPE (1 tot 10), voor een
  keer zonder meetbare belasting.
De atleet kan de schatting van één reeks zelf op licht, gemiddeld of zwaar zetten (`load` van
het evenement, bijvoorbeeld een pilatesles lichter dan een hardloopgroep); zodra er gedane
keren zijn, stelt het leren die bij.

Of er op de dagen van een soort geplande trainingen staan, zegt `season-method`
(`[events.<soort>] train`). Ontbreekt een regel, dan noemt VibeSynergy hem
(`rule_missing`) en beslist de AI-coach niet op een eigen getal.

## Eerste waarden
Interpretatie, geen eigen bron: een tocht is een lange, zware dag zoals een lange training
of een C-race; training geven is rustig bewegen; een groepstraining is een gewone training
van gemiddelde zwaarte. Bijstellen op ervaring van de atleet.

```toml
[kinds.workout]
# Belasting en harde dag komen van de gekoppelde workout, niet van het item zelf.
hard_day = false
day_after = "normal"

[kinds.camp]
# De trainingen van het kamp zijn de geplande trainingen; daarna een rustige dag.
hard_day = false
day_after = "easy"

[kinds.tocht]
# Een flinke inspanning: een harde dag, de dag erna geen harde training.
load = "hard"
hard_day = true
day_after = "easy"

[kinds.group_training]
# Meetrainen in een groep: een training van gemiddelde zwaarte.
load = "moderate"
hard_day = false
day_after = "normal"

[kinds.coaching_session]
# Training geven: vooraf een schatting (gemiddeld), achteraf de gemeten belasting.
load = "moderate"
hard_day = false
day_after = "normal"

[learning]
# Eerste waarden, bijstellen op de ervaring van de atleet.
kinds = ["group_training", "coaching_session"]
window = 4
easy_below = 45
hard_from = 75
rpe_easy_to = 4
rpe_hard_from = 7

[kinds.unavailable]
hard_day = false
day_after = "normal"

[kinds.other]
hard_day = false
day_after = "normal"
```
