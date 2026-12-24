# Route planning with GPX export (#315)

Status: approved and built, with the Routes page (#1000): the optional router service
([install steps](../../INSTALL.md#route-router-optional)), the client (`query/brouter.py`),
the store, the suggestion (`query/route_suggest.py`), the MCP tools and the screen, with routes
past a saved place or a spot tapped on the map.

## Purpose

From a planned run or ride, propose a route that fits its length and structure, with few
stops in the hard blocks, and export it as GPX.

## Shows by default

On a planned run or ride: a "Route" line. Without a route: "Suggest a route". With one: a
map, distance, climb, surface split, one line about stops, and a GPX download. Without a
saved place the line says so and links to the setting.

## Behind a tap

- Alternatives: loop, out-and-back.
- Surface, flat or hilly and along the water as presets, plus free text ("flat, and along the water").
- A place to pass: a saved one, or a spot tapped on a map for this route only. That map opens
  only when it is asked for.
- Where the hard blocks fall on the map; for steps by time the text says "probably".

Free text goes to the AI coach's chat. A chosen route applies at once, with undo. The map uses
the portal's own tile cache.

## Where it lives

The session detail in Plan, and the page Training → Routes (#1000): all routes, those of workouts
and those made without one, each a closed row that opens to the same view as at a workout; New
route asks sport and length first and starts from what was chosen last. A route can be taken for a
workout from both sides (Use for a workout, Choose one of my routes); each keeps its own copy, with
the hard blocks measured again. Places stand below the list. Only the owner sees the page.
Places and routes are personal: kept in the data folder, never in public text,
publications or logs.

## Data shape

- `own_route` (name, sport): a route without a session; its id stands in the place of a session's
  in the other tables. A deleted one goes after 30 days.
- `garmin_course`: Garmin's id of each course we made, its session and route, no places.
- `route_start` (name, place, default), `route` (GPX, measures, start name, what was asked) and
  `session_route` (the route a session has, and the one before the last change, for undo). Not
  readable over SQL.
- Places do not linger: only the current route and the one undo needs are kept, a deleted
  place goes after 30 days, and a route whose session left the plan after 90 days, at the next
  change.
- MCP: `vibesynergy_routes`, `vibesynergy_session_route`, `vibesynergy_session_route_suggest`,
  `vibesynergy_route_make` and `vibesynergy_route_change` (#1015). None gives coordinates or the GPX: the athlete downloads that in the portal.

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
5. Delivery to Garmin as a course (#988).

## Decisions

- Self-hosted router only. A route leaves the install in two ways: the athlete downloads the GPX,
  or it goes to their own Garmin account.
- The route of a workout goes to Garmin by itself, like the workout (`garmin_routes`, on by
  default; the switch is at the route). It becomes a private course and is queued for the device
  that synced last. A job does this, so a route made by the AI coach goes too. A
  route without a workout goes only on the athlete's tap. `garmin_course` remembers which courses are
  ours; only those are replaced or deleted. Replacing sends the new one first. A course goes when its
  session leaves the plan and stays after the day of the workout. Garmin refuses to
  delete a course for a while after it is made, so a delete is tried again, and what stays is
  shown with Take off Garmin. Garmin has no way to tie a course to a workout.
- One short named list of places, to start from (one is the default) or to pass. The AI coach
  sees the names, not where they are, and can ask for a route past one of them. The profile
  offers a place where many workouts start as a new one.
- A tapped spot is not kept: the route's own record says only that there was one.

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
  `roundTripPoints` (3 to 20) and `direction`; release 1.7.9 reads these parameters.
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

### Measured on one region

BRouter 1.7.9 and 1.7.11 with the client in `query/brouter.py`, on one map file (5 by 5 degrees,
183 MB) with flat, hilly, rural and city areas: 20 start points (14 random, 6 in city centres),
four directions each.

| Loop | Within 10 % of the length | Median time per loop | Share ridden or run twice (median) | Same, best of four directions |
|---|---|---|---|---|
| 5 km on foot, rural | 80 % | under 1 s | 47 % | 18 % |
| 10 km on foot, rural | 93-95 % | under 1 s | 28 % | 10 % |
| 20 km on foot, rural | 98 % | under 1 s | 11 % | 4 % |
| 5 to 20 km on foot, city | 100 % | 1-2 s | 8-12 % | 2-5 % |
| 40 km ride (`trekking`), rural | 100 % | about 1 s | 13 % | 6 % |
| 40 km ride (`trekking`), city | 100 % | 2.5 s | 6 % | 3 % |

- **Memory**: under 400 MB in use with the 128 MB heap of the start script.
- **Direction matters most.** The best of four directions has far less retracing, and in a city
  a third to half fewer signals than the worst (17 against 31 on 10 km). So a suggestion asks
  several directions and compares them; one request is not enough.
- **Short rural loops are often not loops**: there is no second road. There an out-and-back is
  the honest shape (`allowSamewayback=1`).
- **Surface tags** cover 96 % or more of the way in a city, but only about 60 % on foot in the
  countryside. The screen says "unknown" instead of guessing.
- **City centres** stay full of signals: the best of four 10 km loops still passed 17 (median).
  Hard blocks there need another start point. In about one in ten requests on foot there the
  router found no loop at all, so a suggestion skips such a direction.
- `trekking` and `fastbike` need the file `dummy.brf` on 1.7.9, which its release zip lacks. The
  1.7.11 zip and container image work as they are.
- The direction parameter is `direction`. BRouter 1.7.9 ignores `roundTripStartDirection`
  (1.7.11 reads both) and picks a random direction without one.
- **Flat and along the water** are preferences the profiles have (`consider_elevation`,
  `consider_river`); the map files carry how much water lies along a way. On 7 to 10 start
  points, the best of four directions (mean):

  | Asked | On foot, about 12 km | Ride (`trekking`), about 30 km |
  |---|---|---|
  | Climb per 10 km, no wish | 155 m | 104 m |
  | Climb per 10 km, flat | 135 m | 95 m |
  | Along water, no wish | 13 % | 18 % |
  | Along water, asked | 16 % | 24 % |

  The gain is real but small, because the loop shape is fixed by its via points. So the screen
  shows the climb and the share along water that came out, instead of promising either.
- **Hilly**: no profile looks for climbs, so the suggestion takes the hilliest of the four
  directions, and the profile's own dislike of climbs is off. Mean climb per 10 km against the
  middle one of eight directions: 200 against 175 m on foot, 175 against 129 m by bike.
- **Busy crossings**: the map files mark where a small way crosses a primary or secondary road
  without lights, a zebra or a roundabout, with a risk from 1 to 6 that follows mostly from the
  traffic. Class 4 and up counts as a busy crossing: about 1 per 10 km on foot and 5 by bike,
  before leaving out the points where the route follows the main road itself. Stops within 40 m of
  each other count as one.

- **Past a place**: BRouter's round trip takes no place to pass, so the client sets the points
  itself: out on one side and back on the other, or straight to the place and back on one side,
  both ways round, with the distance to the side adjusted until the length fits; out and back
  turns beyond the place. The place may lie off the road: a route counts when it comes within
  100 m of the closest the direct way comes. On 10 start points with a made-up place each:

  | Asked | A route of the right length | Median time (slowest) | Passed twice, best (median) |
  |---|---|---|---|
  | 10 km on foot, place 1 km away | 10 of 10 | 1.1 s (4.1 s) | 10 % |
  | 10 km on foot, place 3 km away | 10 of 10 | 0.6 s (5.1 s) | 5 % |
  | 15 km out and back on foot, 3 km away | 10 of 10 | 0.8 s (5.7 s) | all |
  | 50 km ride (`trekking`), 12 km away | 10 of 10 | 3.8 s (6.2 s) | 6 % |

## Wind

One line, for the day of the session, from the forecast that the calendar already fetches. No place
of a route or start point goes to the weather service; when the route starts more than 50 km from
the place the forecast is for, there is no line. It compares the direction of travel with the wind
in the hard blocks, or on the first and second half without hard blocks, and says headwind, tailwind
or changing. Below 5 m/s nothing shows. The wind does not steer the choice of a route: the forecast
changes until the day itself.
