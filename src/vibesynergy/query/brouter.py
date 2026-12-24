"""Loop routes from a self-hosted BRouter (#315, docs/design/route-planning.md).

Off unless ``[routing] url`` names a router. The start point and a place to pass are personal
data: they go only to that address (no proxy, no redirect) and never into a log or an error message.

BRouter's ``roundTripDistance`` is not the length of the loop but the radius at which it places
its via points, so ``suggest_loop`` adjusts the radius and asks again until the length fits.
"""

from __future__ import annotations

import http.client
import itertools
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vibesynergy.core.config import Settings

TOLERANCE = 0.10  # the loop may differ this much from the wanted length
MAX_ATTEMPTS = 8  # length requests per suggestion (the GPX takes one more)
ROUND_TRIP_POINTS = 5
_FIRST_RADIUS_SHARE = 0.2  # a loop of five points runs about five times its radius
_FIRST_TURN_SHARE = 0.4  # out and back: the turning point, with some detour on the way
DIRECTIONS = (0, 90, 180, 270)  # suggest_routes compares these
_MIN_RADIUS_M = 100
_FIRST_SIDE_SHARE = 0.4  # past a place: how far to the side, of the length still to fill
_PASSES_M = 100  # and how much less close than possible it may come to the place
_AT_START_M = 200
_DEGREE_M = 111_195  # metres in a degree of latitude
_TIMEOUT_S = 60
_PROFILE = re.compile(r"[A-Za-z0-9_-]+")
_NO_MAP_DATA = re.compile(rb"datafile \S+ not found")
_ATTRIBUTION = (
    ' <metadata>\n  <copyright author="OpenStreetMap contributors">\n'
    "   <license>https://www.openstreetmap.org/copyright</license>\n"
    "  </copyright>\n </metadata>\n"
)


class RoutingError(Exception):
    """No route: routing is off, the router cannot be reached or it found none."""


class NoRouteFound(RoutingError):
    """The router answered, but could not make a route for this request."""


class NoMapData(NoRouteFound):
    """The route needs a map file that the router does not have."""


@dataclass(frozen=True)
class LoopRoute:
    gpx: str
    distance_m: int
    ascent_m: int
    surface_m: dict[str, int]  # OSM surface value ("unknown" without one) to metres
    signals_at_m: tuple[int, ...]  # distance from the start to each traffic signal
    repeated_share: float  # part of the route on a stretch it passes more than once
    direction: int
    out_and_back: bool
    radius_m: int
    attempts: int
    within_tolerance: bool  # False: the closest loop found is further off than TOLERANCE
    water_share: float | None = None  # part along water; only measured when it was asked for
    crossings_at_m: tuple[int, ...] = ()  # busy roads crossed without lights or a crossing


# A way with a river, canal or lake along at least 30 % of the strip around it.
_WATER_TAG = "estimated_river_class"
_WATER_CLASS = 3
# Where a small way crosses a primary or secondary road without lights, a zebra or a roundabout
# the map files give the risk from 1 to 6, mostly from the traffic; 0 is a secured crossing.
_CROSSING_TAG = "estimated_crossing_class"
_CROSSING_CLASS = 4
_MAIN_ROADS = ("trunk", "primary", "secondary")  # along such a road it is no crossing
_ONE_STOP_M = 40  # lights or lanes this close together are one stop


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(url: str) -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    # "from None" throughout: the original errors carry the URL, and so the start point.
    try:
        with opener.open(url, timeout=_TIMEOUT_S) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code == 400:
                try:
                    reason = exc.read(1000)
                except (OSError, http.client.HTTPException):
                    reason = b""
                if _NO_MAP_DATA.search(reason):
                    raise NoMapData("the router has no map file for this area") from None
                raise NoRouteFound("the router found no route here") from None
            raise RoutingError(f"the router answered HTTP {exc.code}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise RoutingError("the router cannot be reached") from None


@dataclass(frozen=True)
class _Stats:
    distance_m: int
    ascent_m: int
    surface_m: dict[str, int]
    signals_at_m: tuple[int, ...]
    repeated_share: float
    water_m: int
    crossings_at_m: tuple[int, ...]
    track: list[list[float]]  # longitude, latitude (and height)


def _repeated_share(points: list[list[float]]) -> float:
    """The part of the length on stretches (either way) that the route passes more than once."""
    times: Counter[tuple[tuple[float, float], ...]] = Counter()
    length: dict[tuple[tuple[float, float], ...], float] = {}
    for a, b in itertools.pairwise(points):
        stretch = tuple(sorted(((a[0], a[1]), (b[0], b[1]))))
        east = (a[0] - b[0]) * math.cos(math.radians(a[1]))
        times[stretch] += 1
        length[stretch] = math.hypot(east, a[1] - b[1])
    total = sum(length[s] * n for s, n in times.items())
    repeated = sum(length[s] * n for s, n in times.items() if n > 1)
    return repeated / total if total else 0.0


def _tags(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split() if "=" in part)


def _add_stop(stops: list[int], at: int) -> None:
    if not stops or at - stops[-1] > _ONE_STOP_M:
        stops.append(at)


def _stats(text: str) -> _Stats:
    """Length, climb, surface split, signals and retracing from a BRouter GeoJSON answer."""
    try:
        feature: dict[str, Any] = json.loads(text)["features"][0]
        properties: dict[str, Any] = feature["properties"]
        header, *rows = properties["messages"]
        distance, ways, nodes = (header.index(k) for k in ("Distance", "WayTags", "NodeTags"))
        surface: dict[str, int] = {}
        signals: list[int] = []
        crossings: list[int] = []
        travelled = water = 0
        for row in rows:
            way = _tags(row[ways])
            name = way.get("surface", "unknown")
            if int(way.get(_WATER_TAG, 0)) >= _WATER_CLASS:
                water += int(row[distance])
            surface[name] = surface.get(name, 0) + int(row[distance])
            node = _tags(row[nodes])
            travelled += int(row[distance])  # a row's node tags belong to the end of its stretch
            if "traffic_signals" in (node.get("highway"), node.get("crossing")):
                _add_stop(signals, travelled)
            elif int(node.get(_CROSSING_TAG, 0)) >= _CROSSING_CLASS and not way.get(
                "highway", ""
            ).startswith(_MAIN_ROADS):
                _add_stop(crossings, travelled)
        return _Stats(
            int(properties["track-length"]),
            int(properties["filtered ascend"]),
            surface,
            tuple(signals),
            _repeated_share(feature["geometry"]["coordinates"]),
            water,
            # Lights just before the junction and the junction itself are one stop.
            tuple(c for c in crossings if all(abs(c - s) > _ONE_STOP_M for s in signals)),
            feature["geometry"]["coordinates"],
        )
    except (ValueError, KeyError, IndexError, TypeError):
        raise RoutingError("the router's answer cannot be read") from None


def _with_attribution(gpx: str) -> str:
    start = gpx.find("<gpx")
    end = gpx.find(">", start)
    if start < 0 or end < 0:
        raise RoutingError("the router's answer is not GPX")
    if "<metadata" in gpx:
        return gpx
    return f"{gpx[: end + 1]}\n{_ATTRIBUTION}{gpx[end + 1 :].lstrip(chr(10))}"


def _next_radius(
    target: float,
    last: tuple[int, int],
    short: tuple[int, int] | None,
    long: tuple[int, int] | None,
) -> int:
    """The radius to try next. ``last``, ``short`` and ``long`` are (radius, loop length)."""
    if short and long and short[0] < long[0]:
        # Between a too short and a too long loop; stay clear of both ends.
        share = (target - short[1]) / (long[1] - short[1])
        radius = short[0] + min(0.9, max(0.1, share)) * (long[0] - short[0])
    else:
        radius = last[0] * min(3.0, max(1 / 3, target / max(last[1], 1)))
    return max(_MIN_RADIUS_M, round(radius))


def _wishes(profile: str, hills: str, near_water: bool) -> dict[str, Any]:
    """The profile parameters for a flat or hilly route and one along water, with what they add
    measured (docs/design/route-planning.md); ``gravel`` names some of them differently."""
    wishes: dict[str, Any] = {}
    if hills == "hilly":
        wishes["profile:consider_elevation"] = 0  # the climb is compared afterwards
    if hills == "flat":
        wishes["profile:consider_elevation"] = 1
        if profile == "hiking-mountain":
            wishes |= {"profile:uphillcostvalue": 60, "profile:uphillcutoffvalue": 1.5}
        elif profile != "gravel":
            wishes["profile:uphillcost"] = 60
    if near_water:
        wishes["profile:prefer_rivers" if profile == "gravel" else "profile:consider_river"] = 1
    return wishes


def _base(
    settings: Settings, points: list[tuple[float, float]], target_m: float, profile: str
) -> str:
    """The router's address, after checking what is asked of it. ``points``: latitude, longitude."""
    base = str(settings.routing.get("url") or "").rstrip("/")
    if not base:
        raise RoutingError("routing is off: no [routing] url is configured")
    if not all(abs(latitude) <= 90 and abs(longitude) <= 180 for latitude, longitude in points):
        raise ValueError("the place is not a coordinate")
    if not (math.isfinite(target_m) and target_m > 0):
        raise ValueError("the loop length must be above 0 metres")
    if not _PROFILE.fullmatch(profile):
        raise ValueError("unknown routing profile")
    return base


def _url(
    base: str, points: list[tuple[float, float]], fmt: str, profile: str, params: dict[str, Any]
) -> str:
    query = urllib.parse.urlencode(
        {
            "lonlats": "|".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points),
            "profile": profile,
            "alternativeidx": 0,
            "format": fmt,
            **params,
        },
        safe=":",  # BRouter does not read an escaped "profile:" parameter
    )
    return f"{base}/brouter?{query}"


def _closest(
    url: Callable[[int, str], str], first: int, target_m: float
) -> tuple[int, _Stats, int]:
    """Try sizes from ``first`` (metres) until the length fits: the best size, what it gave and
    the number of requests."""
    radius = max(_MIN_RADIUS_M, first)
    best: tuple[int, _Stats] | None = None
    short: tuple[int, int] | None = None
    long: tuple[int, int] | None = None
    tried: set[int] = set()
    failed: list[int] = []
    attempts = 0
    while attempts < MAX_ATTEMPTS and radius not in tried:
        tried.add(radius)
        attempts += 1
        try:
            stats = _stats(_get(url(radius, "geojson")))
        except NoRouteFound:
            if best is None:
                raise
            failed.append(radius)
            radius = round((radius + best[0]) / 2)  # back towards one that worked
            continue
        off = abs(stats.distance_m - target_m)
        if best is None or off < abs(best[1].distance_m - target_m):
            best = (radius, stats)
        if off <= TOLERANCE * target_m:
            break
        tried_loop = (radius, stats.distance_m)
        if stats.distance_m < target_m:
            short = tried_loop
        else:
            long = tried_loop
        radius = _next_radius(target_m, tried_loop, short, long)
        for bad in failed:  # never at or past a radius without a route
            if (bad - best[0]) * (radius - bad) >= 0:
                radius = round((best[0] + bad) / 2)
    assert best is not None
    return best[0], best[1], attempts


def _route(
    url: Callable[[int, str], str], size: int, stats: _Stats, target_m: float, **facts: Any
) -> LoopRoute:
    return LoopRoute(
        gpx=_with_attribution(_get(url(size, "gpx"))),
        distance_m=stats.distance_m,
        ascent_m=stats.ascent_m,
        surface_m=stats.surface_m,
        signals_at_m=stats.signals_at_m,
        repeated_share=stats.repeated_share,
        radius_m=size,
        within_tolerance=abs(stats.distance_m - target_m) <= TOLERANCE * target_m,
        crossings_at_m=stats.crossings_at_m,
        **facts,
    )


def _water_share(stats: _Stats, near_water: bool) -> float | None:
    return stats.water_m / max(stats.distance_m, 1) if near_water else None


def suggest_loop(
    settings: Settings,
    latitude: float,
    longitude: float,
    target_m: float,
    *,
    profile: str = "trekking",
    direction: int = 0,
    out_and_back: bool = False,
    hills: str = "any",
    near_water: bool = False,
) -> LoopRoute:
    """A loop of about ``target_m`` metres from the start point, heading ``direction`` degrees.

    ``out_and_back`` gives one way out and the same way home instead of a loop. ``hills``
    (``any``, ``flat``, ``hilly``) and ``near_water`` make the router prefer such ways; they
    promise nothing.

    ``signals_at_m`` needs a profile that gives signals a cost: BRouter reports only those.
    Returns the closest loop found within ``MAX_ATTEMPTS``; ``within_tolerance`` says whether
    it is close enough. Raises ``RoutingError`` without a loop.
    """
    start = [(latitude, longitude)]
    base = _base(settings, start, target_m, profile)

    def url(radius: int, fmt: str) -> str:
        params = {
            "engineMode": 4,
            "roundTripDistance": radius,
            "roundTripPoints": ROUND_TRIP_POINTS,
            # Always given: without it BRouter picks one at random per request.
            "direction": direction % 360,
            "allowSamewayback": int(out_and_back),
            **_wishes(profile, hills, near_water),
        }
        return _url(base, start, fmt, profile, params)

    first_share = _FIRST_TURN_SHARE if out_and_back else _FIRST_RADIUS_SHARE
    radius, stats, attempts = _closest(url, round(target_m * first_share), target_m)
    return _route(
        url,
        radius,
        stats,
        target_m,
        direction=direction % 360,
        out_and_back=out_and_back,
        attempts=attempts,
        water_share=_water_share(stats, near_water),
    )


def suggest_routes(
    settings: Settings,
    latitude: float,
    longitude: float,
    target_m: float,
    *,
    profile: str = "trekking",
    out_and_back: bool = False,
    hills: str = "any",
    near_water: bool = False,
) -> list[LoopRoute]:
    """One route per direction in ``DIRECTIONS``; a direction without a route is left out.

    The order is a plain measure, not advice: routes of the wanted length first, then the least
    repeated way, then the fewest signals. Raises the last ``NoRouteFound`` when no direction
    has one.
    """
    routes: list[LoopRoute] = []
    failure = NoRouteFound("the router found no route here")
    for direction in DIRECTIONS:
        try:
            route = suggest_loop(
                settings,
                latitude,
                longitude,
                target_m,
                profile=profile,
                direction=direction,
                out_and_back=out_and_back,
                hills=hills,
                near_water=near_water,
            )
        except NoRouteFound as exc:
            failure = exc
            continue
        if all(route.gpx != other.gpx for other in routes):
            routes.append(route)
    if not routes:
        raise failure
    return sorted(
        routes,
        key=lambda r: (not r.within_tolerance, round(r.repeated_share, 2), len(r.signals_at_m)),
    )


def _turn(degrees: float) -> float:
    """A longitude or a difference of two, between -180 and 180."""
    return (degrees + 180) % 360 - 180


def _apart_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Metres between two near points (latitude, longitude)."""
    east = _turn(b[1] - a[1]) * math.cos(math.radians(a[0]))
    return _DEGREE_M * math.hypot(b[0] - a[0], east)


def _nearest_m(track: list[list[float]], place: tuple[float, float]) -> float:
    return min(_apart_m((lat, lon), place) for lon, lat, *_ in track)


def _shapes(
    start: tuple[float, float], place: tuple[float, float], out_and_back: bool
) -> list[Callable[[int], list[tuple[float, float]]]]:
    """Ways to go from ``start`` past ``place`` and back; each gives the points for a size in
    metres, and a larger size gives a longer route."""
    cos = math.cos(math.radians(start[0]))
    north, east = (place[0] - start[0]) * _DEGREE_M, _turn(place[1] - start[1]) * _DEGREE_M * cos
    apart = math.hypot(north, east)
    ahead = (north / apart, east / apart) if apart else (1.0, 0.0)
    right = (-ahead[1], ahead[0])

    def move(point: tuple[float, float], way: tuple[float, float], metres: float):
        return (
            point[0] + way[0] * metres / _DEGREE_M,
            _turn(point[1] + way[1] * metres / (_DEGREE_M * cos)),
        )

    middle = move(start, ahead, apart / 2)

    def around(side: int):  # out on one side, back on the other
        return lambda size: [
            start,
            move(middle, right, side * size),
            place,
            move(middle, right, -side * size),
            start,
        ]

    def beside(side: int):  # straight to the place, back on one side
        return lambda size: [
            start,
            place,
            move(place, right, side * size),
            move(start, right, side * size),
            start,
        ]

    def beyond(turn: int):  # past the place to a turning point, and the same way home
        way = (
            ahead[0] * math.cos(math.radians(turn)) + right[0] * math.sin(math.radians(turn)),
            ahead[1] * math.cos(math.radians(turn)) + right[1] * math.sin(math.radians(turn)),
        )
        return lambda size: [start, place, move(place, way, size), place, start]

    if out_and_back:
        return [beyond(turn) for turn in (0, 60, -60)]
    return [around(1), around(-1), beside(1), beside(-1)]


def suggest_past(
    settings: Settings,
    start: tuple[float, float],
    place: tuple[float, float],
    target_m: float,
    *,
    profile: str = "trekking",
    out_and_back: bool = False,
    hills: str = "any",
    near_water: bool = False,
) -> list[LoopRoute]:
    """Routes of about ``target_m`` metres from ``start`` past ``place`` (latitude, longitude)
    and back, one per shape that works. Raises ``NoRouteFound`` when the place is too far away
    for the length or no route passes it."""
    base = _base(settings, [start, place], target_m, profile)
    if _apart_m(start, place) <= _AT_START_M:  # every route passes it
        return suggest_routes(
            settings,
            *start,
            target_m,
            profile=profile,
            out_and_back=out_and_back,
            hills=hills,
            near_water=near_water,
        )
    wishes = _wishes(profile, hills, near_water)

    def direct(size: int, fmt: str) -> str:
        return _url(base, [start, place, start], fmt, profile, wishes)

    stats = _stats(_get(direct(0, "geojson")))
    if stats.distance_m > target_m * (1 + TOLERANCE):
        raise NoRouteFound("the place is too far away for this length")
    # The place can lie off the road: as close as the way straight to it comes, or nearly.
    close = _nearest_m(stats.track, place) + _PASSES_M
    routes: list[LoopRoute] = []
    if stats.distance_m >= target_m * (1 - TOLERANCE):
        water = _water_share(stats, near_water)
        facts = {"direction": 0, "out_and_back": True, "attempts": 1, "water_share": water}
        routes.append(_route(direct, 0, stats, target_m, **facts))
    left = target_m - stats.distance_m
    # A loop's helper points may lie off the road: no detour into a dead end for them.
    loose = wishes if out_and_back else wishes | {"profile:correctMisplacedViaPoints": 1}
    for shape in _shapes(start, place, out_and_back):

        def url(size: int, fmt: str, shape: Any = shape) -> str:
            return _url(base, shape(size), fmt, profile, loose)

        try:
            size, stats, attempts = _closest(url, round(left * _FIRST_SIDE_SHARE), target_m)
            if _nearest_m(stats.track, place) > close:
                continue
            route = _route(
                url,
                size,
                stats,
                target_m,
                direction=0,
                out_and_back=out_and_back,
                attempts=attempts,
                water_share=_water_share(stats, near_water),
            )
        except NoRouteFound:
            continue
        if all(route.gpx != other.gpx for other in routes):
            routes.append(route)
    if not routes and not out_and_back:  # no second way there: the same way home
        return suggest_past(
            settings,
            start,
            place,
            target_m,
            profile=profile,
            out_and_back=True,
            hills=hills,
            near_water=near_water,
        )
    if not routes:
        raise NoRouteFound("the router found no route past this place")
    return routes
