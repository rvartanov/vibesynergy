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
- `[plan_bands.<sport>]`: de afstandsklassen van het schemabouwer-formulier (`run`, `ride`,
  `swim`, `triathlon`), van kort naar lang. Een eigen afstand ("custom") krijgt de opbouw van
  de klasse waar de ingevulde kilometers het dichtst bij liggen. `by` is het onderdeel dat de
  klasse bepaalt (een triathlon: `ride`, de fietsafstand). Per klasse: `distance` (de naam van
  de afstand in de bouwer), `upto_km` (tot en met hoeveel kilometer van dat onderdeel de klasse
  loopt) en `ref_km` (de standaardkilometers per onderdeel: `run`, `ride`, `swim`). De lange
  sessies van het onderdeel schalen mee met de ingevulde kilometers ten opzichte van `ref_km`
  (tussen `scale_min` en `scale_max`, standaard 0,5 en 1,5), nooit boven het maximum van de
  methode. Boven de laatste `upto_km` ondersteunt de bouwer het doel niet en zegt dat.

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
presets_m = [5000, 10000, 15000, 16093.44, 21097.5, 42195]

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

[plan_bands.run]
by = "run"
scale_min = 0.5
scale_max = 1.5
bands = [
  { distance = "5k", upto_km = 7.5, ref_km = { run = 5 } },
  { distance = "10k", upto_km = 15.5, ref_km = { run = 10 } },
  { distance = "half", upto_km = 31.5, ref_km = { run = 21.1 } },
  { distance = "marathon", upto_km = 46.4, ref_km = { run = 42.2 } },
  { distance = "ultra", upto_km = 330, ref_km = { run = 100 } },
]

[plan_bands.ride]
by = "ride"
bands = [
  { distance = "time_trial", upto_km = 70, ref_km = { ride = 40 } },
  { distance = "road_race", upto_km = 130, ref_km = { ride = 100 } },
  { distance = "gran_fondo", upto_km = 400, ref_km = { ride = 160 } },
]

[plan_bands.swim]
by = "swim"
bands = [
  { distance = "750m", upto_km = 1.1, ref_km = { swim = 0.75 } },
  { distance = "1500m", upto_km = 2.65, ref_km = { swim = 1.5 } },
  { distance = "3800m", upto_km = 4.4, ref_km = { swim = 3.8 } },
  { distance = "5k", upto_km = 7.5, ref_km = { swim = 5 } },
]

[plan_bands.triathlon]
by = "ride"
bands = [
  { distance = "super_sprint", upto_km = 15, ref_km = { swim = 0.4, ride = 10, run = 2.5 } },
  { distance = "sprint", upto_km = 30, ref_km = { swim = 0.75, ride = 20, run = 5 } },
  { distance = "olympic", upto_km = 65, ref_km = { swim = 1.5, ride = 40, run = 10 } },
  { distance = "middle", upto_km = 135, ref_km = { swim = 1.9, ride = 90, run = 21.1 } },
  { distance = "full", upto_km = 250, ref_km = { swim = 3.8, ride = 180, run = 42.2 } },
]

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
