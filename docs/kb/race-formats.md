# Wedstrijdformaten: afstanden per sport en onderdelen van een multisportwedstrijd

## Wat dit is
Bij een wedstrijd bepaalt de sport welke afstanden je kiest. De standaardafstanden, de
formaten van een multisportwedstrijd en hun onderdelen staan hier, niet in de code, zodat ze
kunnen veranderen zonder nieuwe versie van VibeSynergy. Het agenda-item (het blad van een
wedstrijd) leest dit artikel: de afstandschips per sport, de formaten (Triathlon, Duathlon,
Aquathlon, Swimrun, Anders) en per formaat de standaardafstanden met hun onderdelen. Wijzigen
gaat via `vibesynergy_kb_propose_change`.

Een multisportwedstrijd bestaat uit onderdelen: zwemmen, fietsen, lopen, roeien, een wissel
of iets anders. Een wissel heeft geen afstand. Een standaardafstand vult de onderdelen in; de
atleet kan ze daarna aanpassen ("Eigen afstand"). Een formaat zonder standaardafstanden
(Swimrun, Anders) begint met de onderdelen hieronder en de atleet vult de afstanden zelf in.

## Vorm
- `[sports.<sport>]`: een wedstrijd met één sport. `presets_m` zijn de afstandschips in
  meters, in de volgorde van het blad; "Anders" staat er altijd naast. `elevation = true`:
  er is een veld voor de hoogtemeters omhoog (`elevation_optional = true`: dat veld heet
  optioneel). `water = true`: de keuze zwembad of open water.
- `[formats.<formaat>]`: `legs` zijn de onderdelen in hun volgorde (`swim`, `ride`, `run`,
  `rowing`, `transition`, `other`).
- `[formats.<formaat>.standards.<naam>]`: een standaardafstand. `distances_m` geeft per
  onderdeel de afstand in meters, in de volgorde van `legs` (een wissel: 0).
- `[legs] add`: de onderdelen die "Onderdeel toevoegen" aanbiedt.
- `[profile.<formaat>.<standaardafstand>]`: het wedstrijdprofiel (#786). `terrain` geeft per
  onderdeel het terrein (`road`, `mtb`, `gravel`, `trail`, `open_water`, `pool`); `sim` geeft per
  onderdeel de band van een wedstrijdsimulatie (`unit = "ftp"`, `low` en `high` als aandeel van
  de FTP). Een simulatie neemt sport, terrein en intensiteit uit dit profiel; wijkt een band
  af, dan zegt de tekst van de sessie waarom. `[terrain_words.<onderdeel>]` zijn de woorden
  waarmee een sessietekst een terrein noemt, `[reason_words]` `any` de woorden die een reden
  aankondigen. De planbouwer maakt geen simulatie; de plancontrole `race_sim.matches_race`
  vergelijkt een geplande simulatie met dit profiel.

## Waarden
Afstanden van World Triathlon (triathlon, duathlon, aquathlon) en de gangbare
wegafstanden; geen coachingswaarden.

```toml
[sports.run]
presets_m = [5000, 10000, 21097.5, 42195]

[sports.trail]
presets_m = [10000, 25000, 50000, 100000]
elevation = true

[sports.swim]
presets_m = [1500, 3800]
water = true

[sports.ride]
presets_m = [40000, 100000, 160000]
elevation = true
elevation_optional = true

[formats.triathlon]
legs = ["swim", "transition", "ride", "transition", "run"]

[formats.triathlon.standards.sprint]
distances_m = [750, 0, 20000, 0, 5000]

[formats.triathlon.standards.olympic]
distances_m = [1500, 0, 40000, 0, 10000]

[formats.triathlon.standards.middle]
distances_m = [1900, 0, 90000, 0, 21097.5]

[formats.triathlon.standards.full]
distances_m = [3800, 0, 180000, 0, 42195]

[formats.duathlon]
legs = ["run", "transition", "ride", "transition", "run"]

[formats.duathlon.standards.sprint]
distances_m = [5000, 0, 20000, 0, 2500]

[formats.duathlon.standards.standard]
distances_m = [10000, 0, 40000, 0, 5000]

[formats.aquathlon]
legs = ["swim", "transition", "run"]

[formats.aquathlon.standards.standard]
distances_m = [1000, 0, 5000]

[formats.swimrun]
legs = ["run", "swim", "run", "swim", "run"]

[formats.other]
legs = ["run", "ride"]

# Wedstrijdprofiel (#786). Interpretatie van VS, te controleren: de band voor de fiets van
# een hele triatlon is het vermogen voor amateurs, IF ongeveer 0,65-0,75 van FTP, zie
# evidence-long-course-fuelling-pacing.
[profile.triathlon.full]
terrain = { swim = "open_water", ride = "road", run = "road" }
sim = { ride = { unit = "ftp", low = 0.65, high = 0.75 } }

[profile.triathlon.middle]
terrain = { swim = "open_water", ride = "road", run = "road" }

[terrain_words.ride]
road = ["wegrit", "op de weg", "road", "racefiets", "tt-fiets"]
mtb = ["mtb", "mountainbike", "off-road", "offroad"]
gravel = ["gravel"]

[terrain_words.run]
road = ["wegloop", "road run", "asfalt"]
trail = ["trail", "onverhard"]

[terrain_words.swim]
open_water = ["open water", "openwater"]
pool = ["zwembad", "pool"]

[reason_words]
any = ["omdat", "want", "vanwege", "reden", "zodat", "because", "due to", "since", "so that"]

[legs]
add = ["swim", "ride", "run", "rowing", "transition", "other"]
```
