"""Loop routes from a self-hosted BRouter (#315, docs/design/route-planning.md).

Off unless ``[routing] url`` names a router. The start point is personal data: it goes only to
that address (no proxy, no redirect) and never into a log or an error message.

BRouter's ``roundTripDistance`` is not the length of the loop but the radius at which it places
its via points, so ``suggest_loop`` adjusts the radius and asks again until the length fits.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from vibesynergy.core.config import Settings

TOLERANCE = 0.10  # the loop may differ this much from the wanted length
MAX_ATTEMPTS = 8  # length requests per suggestion (the GPX takes one more)
ROUND_TRIP_POINTS = 5
_FIRST_RADIUS_SHARE = 0.2  # a loop of five points runs about five times its radius
_MIN_RADIUS_M = 100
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


@dataclass(frozen=True)
class LoopRoute:
    gpx: str
    distance_m: int
    ascent_m: int
    surface_m: dict[str, int]  # OSM surface value ("unknown" without one) to metres
    traffic_signals: int
    radius_m: int
    attempts: int
    within_tolerance: bool  # False: the closest loop found is further off than TOLERANCE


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
                if _NO_MAP_DATA.search(exc.read(1000)):
                    raise RoutingError("the router has no map file for this area") from None
                raise NoRouteFound("the router found no route here") from None
            raise RoutingError(f"the router answered HTTP {exc.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise RoutingError(f"the router cannot be reached ({type(exc).__name__})") from None


@dataclass(frozen=True)
class _Stats:
    distance_m: int
    ascent_m: int
    surface_m: dict[str, int]
    traffic_signals: int


def _tags(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split() if "=" in part)


def _stats(text: str) -> _Stats:
    """Length, climb, surface split and signals from a BRouter GeoJSON answer."""
    try:
        properties: dict[str, Any] = json.loads(text)["features"][0]["properties"]
        header, *rows = properties["messages"]
        distance, ways, nodes = (header.index(k) for k in ("Distance", "WayTags", "NodeTags"))
        surface: dict[str, int] = {}
        signals = 0
        for row in rows:
            name = _tags(row[ways]).get("surface", "unknown")
            surface[name] = surface.get(name, 0) + int(row[distance])
            node = _tags(row[nodes])
            signals += "traffic_signals" in (node.get("highway"), node.get("crossing"))
        return _Stats(
            int(properties["track-length"]),
            int(properties["filtered ascend"]),
            surface,
            signals,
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


def suggest_loop(
    settings: Settings,
    latitude: float,
    longitude: float,
    target_m: float,
    *,
    profile: str = "trekking",
    direction: int = 0,
) -> LoopRoute:
    """A loop of about ``target_m`` metres from the start point, heading ``direction`` degrees.

    Returns the closest loop found within ``MAX_ATTEMPTS``; ``within_tolerance`` says whether
    it is close enough. Raises ``RoutingError`` without a loop.
    """
    base = str(settings.routing.get("url") or "").rstrip("/")
    if not base:
        raise RoutingError("routing is off: no [routing] url is configured")
    if not (abs(latitude) <= 90 and abs(longitude) <= 180):
        raise ValueError("the start point is not a coordinate")
    if not (math.isfinite(target_m) and target_m > 0):
        raise ValueError("the loop length must be above 0 metres")
    if not _PROFILE.fullmatch(profile):
        raise ValueError("unknown routing profile")

    def url(radius: int, fmt: str) -> str:
        query = urllib.parse.urlencode(
            {
                "lonlats": f"{longitude:.6f},{latitude:.6f}",
                "profile": profile,
                "engineMode": 4,
                "roundTripDistance": radius,
                "roundTripPoints": ROUND_TRIP_POINTS,
                # Always given: without it BRouter picks one at random per request.
                "direction": direction % 360,
                "alternativeidx": 0,
                "format": fmt,
            }
        )
        return f"{base}/brouter?{query}"

    radius = max(_MIN_RADIUS_M, round(target_m * _FIRST_RADIUS_SHARE))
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
    best_radius, stats = best
    return LoopRoute(
        gpx=_with_attribution(_get(url(best_radius, "gpx"))),
        distance_m=stats.distance_m,
        ascent_m=stats.ascent_m,
        surface_m=stats.surface_m,
        traffic_signals=stats.traffic_signals,
        radius_m=best_radius,
        attempts=attempts,
        within_tolerance=abs(stats.distance_m - target_m) <= TOLERANCE * target_m,
    )
