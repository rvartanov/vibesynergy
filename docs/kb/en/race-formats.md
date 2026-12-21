# Race formats: distances per sport and the legs of a multisport race

## What this is
In a race, the sport decides which distances you can choose. The standard distances, the formats of a multisport race and their legs are kept here, not in the code, so they can change without a new version of VibeSynergy. The calendar item (the sheet of a race) reads this article: the distance chips per sport, the formats (Triathlon, Duathlon, Aquathlon, Swimrun, Other) and, per format, the standard distances with their legs. Changes go through `vibesynergy_kb_propose_change`.

A multisport race is made of legs: swimming, cycling, running, rowing, a transition or something else. A transition has no distance. A standard distance fills in the legs; the athlete can adjust them afterwards ("Own distance"). A format without standard distances (Swimrun, Other) starts with the legs below and the athlete fills in the distances.

## Shape
- `[sports.<sport>]`: a race in one sport. `presets_m` are the distance chips in metres, in the order of the sheet; "Other" is always next to them. `elevation = true`: there is a field for the metres climbed (`elevation_optional = true`: that field is optional). `water = true`: the choice between pool and open water.
- `[formats.<format>]`: `legs` are the legs in their order (`swim`, `ride`, `run`, `rowing`, `transition`, `other`).
- `[formats.<format>.standards.<name>]`: a standard distance. `distances_m` gives the distance per leg in metres, in the order of `legs` (a transition: 0).
- `[legs] add`: the legs that "Add leg" offers.
- `[plan_bands.<sport>]`: the distance bands of the plan builder form (`run`, `ride`, `swim`, `triathlon`), short to long. A custom distance gets the build-up of the band its entered kilometres are nearest to. `by` is the leg that decides the band (a triathlon: `ride`, the bike distance). Per band: `distance` (the builder's name of the distance), `upto_km` (up to and including how many kilometres of that leg the band runs) and `ref_km` (the standard kilometres per leg: `run`, `ride`, `swim`). The long sessions of a leg scale with the entered kilometres against `ref_km` (between `scale_min` and `scale_max`, default 0.5 and 1.5), never above the method's maximum. Beyond the last `upto_km` the builder does not support the goal and says so.

- `[profile.<format>.<standard>]`: the race profile (#786). `terrain` gives per leg the terrain (`road`, `mtb`, `gravel`, `trail`, `open_water`, `pool`); `sim` gives per leg the band of a race simulation (`unit = "ftp"`, `low` and `high` as a share of FTP). A simulation takes sport, terrain and intensity from this profile; when a band differs, the session text says why. `[terrain_words.<leg>]` are the words a session text uses to name a terrain, `[reason_words]` `any` the words that introduce a reason. The plan builder does not make a simulation; the plan check `race_sim.matches_race` compares a planned simulation with this profile.

## Values
Distances from World Triathlon (triathlon, duathlon, aquathlon) and the usual road distances; not coaching values.
