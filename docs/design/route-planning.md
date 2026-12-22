# Route planning with GPX export (#315)

Status: proposal, not approved. Phase 1 is research without UI.

## Purpose

From a planned run or ride, propose a route that fits its length and structure, with few
stops in the hard blocks, and export it as GPX.

## Shows by default

On a planned run or ride: a "Route" line. Without a route: "Suggest a route". With one: a
map, distance, climb, surface split, one line about stops, and a GPX download. Without a
start point the line says so and links to the setting.

## Behind a tap

- Alternatives: loop, out-and-back, through waypoints.
- Surface and hills as presets plus free text ("flat, no gravel").
- Where the hard blocks fall on the map, and a wind note.

A chosen route applies at once, with undo. The map uses the portal's own tile cache.

## Where it lives

The session detail in Plan. Start points and the surface preference sit in the profile
settings. Start points and routes are personal: kept in the data
folder, never in public text, publications or logs.

## Data shape

- `route_start` (id, name, lat, lon, default).
- `route` (id, session id, engine, gpx, distance_m, ascent_m, surface summary, params,
  created_at).
- MCP: `vibesynergy_route_suggest` (session, preferences) and `vibesynergy_route_gpx`.

The AI coach picks distance and shape from the workout structure; code routes, measures and
checks.

## Build steps

1. Research report under `docs/`: BRouter, GraphHopper and Valhalla on round trips,
   surface control, elevation, avoiding stops on a stretch, disk and memory for one region,
   map updates, licences and OSM attribution. BRouter is the expected choice (small,
   scripted profiles, GPX output); round trips may need generated waypoints.
2. Optional router service in `deploy/`, off by default, and a client in `query/`.
3. Route store and GPX export.
4. MCP tools, then the session detail UI.
5. Delivery to Garmin as a course, only on a later decision.

## Open questions

| Question | Recommended default |
|---|---|
| Self-hosted router or a public service? | Self-hosted only; no coordinates leave the install |
| Garmin course delivery in the first release? | No; GPX download only |
| Several start points? | Yes, a short named list with one default |
