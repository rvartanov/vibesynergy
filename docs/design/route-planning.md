# Route planning with GPX export (#315)

Status: proposal; the screen is not approved. Built: the first build step at the end of this
page, a client that asks a self-hosted [BRouter](../../INSTALL.md#route-router-optional) for a
loop (`query/brouter.py`, off by default). Not built: the router service in `deploy/`, the
measurement on one region, the route store, the MCP tools and the screen.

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

## Research

### Engines

| Engine | Licence | Loop of a given length | Surface and hills | Self-hosting |
|---|---|---|---|---|
| [BRouter](https://github.com/abrensch/brouter) | [MIT](https://github.com/abrensch/brouter/blob/master/LICENSE) | Yes (`engineMode=4`), length set indirectly | Profile scripts; elevation in the data files; way and node tags per stretch in GeoJSON | One small Java service; ready-made data files |
| [openrouteservice](https://github.com/GIScience/openrouteservice) | GPL-3.0 | [`round_trip`](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/routing-options) with target length, points, seed | `surface` extra info; few avoid options (steps, fords, ferries) | Builds its own graph: [about 2-4 GB RAM for a 450 MB extract](https://giscience.github.io/openrouteservice/run-instance/system-requirements) |
| [GraphHopper](https://github.com/graphhopper/graphhopper) | Apache-2.0 | [`round_trip`](https://docs.graphhopper.com/openapi/routing/postroute) with distance and seed, in flexible mode | `surface` path detail, ascent and descent | Java service, builds its own graph |
| [Valhalla](https://github.com/valhalla/valhalla) | MIT | No ([open proposal](https://github.com/valhalla/valhalla/issues/6625)) | Run-time costing, elevation service | Builds its own tiles |
| [OSRM](https://github.com/Project-OSRM/osrm-backend) | BSD-2-Clause | No (its trip service orders given points) | No elevation | Builds its own graph |

Hosted services need the start point to leave the install, which this design rules out. For
reference: openrouteservice has [quotas and a 100 km limit on round
trips](https://giscience.github.io/openrouteservice/hosted-api-restrictions), and the
[GraphHopper free plan](https://www.graphhopper.com/pricing/) is non-commercial, limited in
credits and without flexible mode, so without round trips.

### BRouter in detail

Read from the source
([request handling](https://github.com/abrensch/brouter/blob/master/brouter-core/src/main/java/btools/router/RoutingParamCollector.java),
[routing engine](https://github.com/abrensch/brouter/blob/master/brouter-core/src/main/java/btools/router/RoutingEngine.java),
[HTTP API](https://github.com/abrensch/brouter/blob/master/brouter-server/src/main/java/btools/server/request/ServerHandler.java)):

- A round trip is one start point with `engineMode=4`, `roundTripDistance`,
  `roundTripPoints` (3 to 20) and a direction; release 1.7.9 reads these parameters.
- `roundTripDistance` is **not the loop length**: it is the radius at which the via points
  are placed, in a fan ahead of the start. The loop is several times longer and depends on
  the roads. The client has to adjust the radius and ask again until the length fits.
- Output is GPX (default), GeoJSON, KML or CSV; no separate GPX writer is needed.
- The GeoJSON `messages` table carries way tags (surface, highway) and node tags per stretch,
  so surface split and traffic signals can be counted without a second map query.
- Profiles penalise traffic signals a little
  ([trekking](https://github.com/abrensch/brouter/blob/master/misc/profiles2/trekking.brf));
  an own profile can weigh them more. A profile holds for the whole route, so "no stops in
  the hard blocks" is a check on the result (which candidate, direction and start of the loop
  put the blocks on uninterrupted stretches), not a routing option. No engine above offers
  that per stretch.
- Data comes as [5 by 5 degree files](https://brouter.de/brouter/segments4/), generated
  weekly, roughly 80 to 200 MB each in western Europe. The
  [start script](https://github.com/abrensch/brouter/blob/master/misc/scripts/standalone/server.sh)
  uses a 128 MB heap by default; a [Docker setup](https://github.com/abrensch/brouter#brouter-with-docker)
  exists.

### Data and attribution

Map data is OpenStreetMap under [ODbL](https://www.openstreetmap.org/copyright): the map and
the exported GPX name "OpenStreetMap contributors". The portal's tile cache follows the
[tile usage policy](https://operations.osmfoundation.org/policies/tiles/); route maps fetch
tiles on view only, never in bulk.

### Recommendation

BRouter, self-hosted. It is the lightest, needs no graph build, returns GPX and tags, and can
be tuned by profile files. openrouteservice is the fallback when round-trip quality
disappoints, at a much higher memory and update cost.

Not yet measured: response times, how often loops retrace a road, how close length
calibration gets, and how complete surface and signal tags are in a given region.

**First build step (the client is built).** A client in `query/` without UI, storage or schema
change: given a start point, a target length and a profile, call a configured BRouter
address, calibrate the radius to within 10 % of the target in a bounded number of calls, and
return the GPX with distance, climb, surface split and signal count. Tests use a stubbed
router with synthetic coordinates. With it, the optional router service in `deploy/`
(off by default), and a manual run on one region to measure the points above before the route
store and UI.
