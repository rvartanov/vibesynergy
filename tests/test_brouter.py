"""Loop routes from a fake BRouter on localhost (#315); synthetic coordinates only."""

from __future__ import annotations

import itertools
import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

from vibesynergy.core.config import ConfigError, Settings, load_settings
from vibesynergy.query import brouter

HEADER = ["Longitude", "Latitude", "Distance", "WayTags", "NodeTags"]
GPX = '<?xml version="1.0"?>\n<gpx \n creator="BRouter" version="1.1">\n <trk/>\n</gpx>\n'


def geojson(length: int, direction: int = 0) -> str:
    part = length // 4
    rows = [
        ["1", "1", str(part), "highway=residential surface=asphalt", "highway=traffic_signals"],
        [
            "1",
            "1",
            str(part),
            "highway=path surface=gravel estimated_river_class=4",
            "estimated_crossing_class=5",
        ],
        ["1", "1", str(part), "highway=cycleway surface=asphalt", "crossing=traffic_signals"],
        ["1", "1", str(length - 3 * part), "highway=path", "highway=crossing"],
    ]
    properties = {"track-length": str(length), "filtered ascend": "42", "messages": [HEADER, *rows]}
    # North-south there and back over the first stretch, except when heading east: a square.
    points = [[1.0, 1.0], [1.0, 1.1], [1.1, 1.1], [1.0, 1.1], [1.0, 1.0]]
    if direction == 90:
        points = [[1.0, 1.0], [1.0, 1.1], [1.1, 1.1], [1.1, 1.0], [1.0, 1.0]]
    feature = {"properties": properties, "geometry": {"coordinates": points}}
    return json.dumps({"features": [feature]})


@dataclass
class Router:
    url: str = ""
    # radius -> loop length, or an HTTP status
    loop: Callable[[int], int] = lambda radius: radius * 4
    status: Callable[[int], int] = lambda radius: 200
    error_body: bytes = b""
    closed: tuple[int, ...] = ()  # directions without a route
    requests: list[dict[str, str]] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)


@pytest.fixture
def router() -> Iterator[Router]:
    fake = Router()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            fake.requests.append(query)
            fake.paths.append(self.path)
            radius = int(query["roundTripDistance"])
            direction = int(query["direction"])
            status = 400 if direction in fake.closed else fake.status(radius)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "https://elsewhere.example.test/")
            self.end_headers()
            if status == 400:
                self.wfile.write(fake.error_body)
            if status == 200:
                body = (
                    GPX.replace("BRouter", f"BRouter-{direction}")
                    if query["format"] == "gpx"
                    else geojson(fake.loop(radius), direction)
                )
                self.wfile.write(body.encode())

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fake.url = f"http://127.0.0.1:{server.server_address[1]}/"
    yield fake
    server.shutdown()
    server.server_close()


def settings(tmp_path: Path, url: str | None) -> Settings:
    routing = {"url": url} if url else {}
    return Settings(config_path=tmp_path / "config.toml", data_dir=tmp_path, routing=routing)


def suggest(tmp_path: Path, router: Router, target: float = 10_000) -> brouter.LoopRoute:
    return brouter.suggest_loop(settings(tmp_path, router.url), 1.5, 2.5, target)


def test_off_without_a_router(tmp_path: Path) -> None:
    with pytest.raises(brouter.RoutingError, match="off"):
        brouter.suggest_loop(settings(tmp_path, None), 1.5, 2.5, 10_000)


def test_loop_is_calibrated_and_measured(tmp_path: Path, router: Router) -> None:
    route = suggest(tmp_path, router)
    assert route.within_tolerance and route.distance_m == 10_000
    assert route.radius_m == 2500 and route.attempts == 2
    assert route.ascent_m == 42 and route.signals_at_m == (2500, 7500)
    assert route.repeated_share == 1 and not route.out_and_back
    assert route.surface_m == {"asphalt": 5000, "gravel": 2500, "unknown": 2500}
    assert 'author="OpenStreetMap contributors"' in route.gpx
    assert route.gpx.index("<metadata>") < route.gpx.index("<trk/>")
    first, last = router.requests[0], router.requests[-1]
    assert first["lonlats"] == "2.500000,1.500000"
    assert first["engineMode"] == "4" and first["direction"] == "0"
    assert last == {**first, "format": "gpx", "roundTripDistance": "2500"}


def test_routes_are_compared_over_the_directions(tmp_path: Path, router: Router) -> None:
    router.closed = (180,)
    routes = brouter.suggest_routes(settings(tmp_path, router.url), 1.5, 2.5, 10_000)
    assert [route.direction for route in routes] == [90, 0, 270]
    assert routes[0].repeated_share == 0

    router.closed = brouter.DIRECTIONS
    with pytest.raises(brouter.NoRouteFound):
        brouter.suggest_routes(settings(tmp_path, router.url), 1.5, 2.5, 10_000)


def test_out_and_back(tmp_path: Path, router: Router) -> None:
    router.loop = lambda radius: radius * 2
    route = brouter.suggest_loop(
        settings(tmp_path, router.url), 1.5, 2.5, 10_000, out_and_back=True
    )
    assert route.out_and_back and route.within_tolerance and route.radius_m == 5000
    assert {request["allowSamewayback"] for request in router.requests} == {"1"}


def test_calibration_between_a_short_and_a_long_loop(tmp_path: Path, router: Router) -> None:
    router.loop = lambda radius: 3000 if radius < 2400 else radius * 6
    route = suggest(tmp_path, router, 15_000)
    assert route.attempts <= brouter.MAX_ATTEMPTS
    assert route.distance_m == route.radius_m * 6 and route.within_tolerance


def test_no_fit_gives_the_closest_loop(tmp_path: Path, router: Router) -> None:
    router.loop = lambda radius: 4000 if radius < 2400 else 20_000
    route = suggest(tmp_path, router)
    assert not route.within_tolerance and route.distance_m == 4000
    assert route.attempts <= brouter.MAX_ATTEMPTS
    assert len(router.requests) == route.attempts + 1


def test_a_failed_radius_after_a_loop_is_stepped_back(tmp_path: Path, router: Router) -> None:
    router.loop = lambda radius: radius * 3
    router.status = lambda radius: 400 if radius > 3000 else 200
    route = suggest(tmp_path, router)
    assert route.within_tolerance and route.radius_m <= 3000


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, brouter.NoRouteFound), (500, brouter.RoutingError), (302, brouter.RoutingError)],
)
def test_errors_keep_the_start_point_out(
    tmp_path: Path, router: Router, status: int, error: type[Exception]
) -> None:
    router.status = lambda radius: status
    with pytest.raises(error) as caught:
        suggest(tmp_path, router)
    assert "1.5" not in str(caught.value) and caught.value.__suppress_context__
    assert len(router.requests) == 1


def test_missing_map_file_is_named(tmp_path: Path, router: Router) -> None:
    router.status = lambda radius: 400
    router.error_body = b"datafile E0_N0.rd5 not found\n"
    with pytest.raises(brouter.NoMapData, match="no map file"):
        suggest(tmp_path, router)
    with pytest.raises(brouter.NoMapData):
        brouter.suggest_routes(settings(tmp_path, router.url), 1.5, 2.5, 10_000)

    # Only the larger loops cross into the missing file: the smaller loop found stays.
    router.loop = lambda radius: radius * 3
    router.status = lambda radius: 400 if radius > 2500 else 200
    assert suggest(tmp_path, router).distance_m <= 7500


def test_router_service_stays_private() -> None:
    """BRouter has no login and prints every start point: local port only, no log."""
    text = (Path(__file__).parents[1] / "deploy" / "brouter.yaml").read_text()
    services = yaml.safe_load(text)["services"]
    router = services["brouter"]
    assert router["logging"]["driver"] == "none"
    assert router["ports"] and all(p.startswith("127.0.0.1:") for p in router["ports"])
    assert router["volumes"] == ["brouter-maps:/segments4:ro"]
    assert all("@sha256:" in service["image"] for service in services.values())


def test_unreachable_router(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    server.server_close()
    with pytest.raises(brouter.RoutingError, match="cannot be reached"):
        brouter.suggest_loop(settings(tmp_path, url), 1.5, 2.5, 10_000)


def test_unreadable_answer() -> None:
    with pytest.raises(brouter.RoutingError, match="cannot be read"):
        brouter._stats("<html>")


@pytest.mark.parametrize("bad", [{"latitude": 100}, {"target_m": 0}, {"profile": "../secret"}])
def test_bad_arguments(tmp_path: Path, bad: dict[str, object]) -> None:
    arguments: dict[str, object] = {"latitude": 1.5, "longitude": 2.5, "target_m": 5000, **bad}
    with pytest.raises(ValueError):
        brouter.suggest_loop(settings(tmp_path, "https://brouter.example.test"), **arguments)  # pyright: ignore[reportArgumentType]


def test_routing_url_setting(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[routing]\nurl = "https://brouter.example.test"\n')
    assert load_settings(path).routing == {"url": "https://brouter.example.test"}
    path.write_text('[routing]\nurl = "brouter.example.test"\n')
    with pytest.raises(ConfigError, match="routing"):
        load_settings(path)


def test_flat_and_along_the_water_are_asked_of_the_router(tmp_path: Path, router: Router) -> None:
    route = brouter.suggest_loop(
        settings(tmp_path, router.url),
        1.5,
        2.5,
        10_000,
        profile="hiking-mountain",
        hills="flat",
        near_water=True,
    )
    asked = router.requests[-1]
    assert asked["profile:consider_elevation"] == "1" and asked["profile:consider_river"] == "1"
    assert "&profile:consider_river=1" in router.paths[-1]  # BRouter reads no escaped colon
    assert route.water_share == pytest.approx(0.25, abs=0.01)

    brouter.suggest_loop(
        settings(tmp_path, router.url), 1.5, 2.5, 10_000, profile="gravel", near_water=True
    )
    assert router.requests[-1]["profile:prefer_rivers"] == "1"

    plain = suggest(tmp_path, router)
    assert plain.water_share is None
    assert not any(key.startswith("profile:") for key in router.requests[-1])


def test_busy_crossings_and_stops_close_together() -> None:
    def row(metres: int, way: str, node: str) -> list[str]:
        return ["1", "1", str(metres), f"highway={way}", node]

    rows = [
        row(1000, "path", "estimated_crossing_class=5"),
        row(20, "path", "estimated_crossing_class=4"),  # the other lane: one stop
        row(980, "path", "estimated_crossing_class=3"),  # quiet
        row(1000, "secondary", "estimated_crossing_class=6"),  # along the road
        row(500, "path", "highway=traffic_signals"),
        row(30, "path", "highway=crossing crossing=traffic_signals"),
        row(5, "path", "estimated_crossing_class=5"),  # the junction behind the lights
    ]
    feature = json.loads(geojson(3535))["features"][0]
    feature["properties"]["messages"] = [HEADER, *rows]
    stats = brouter._stats(json.dumps({"features": [feature]}))
    assert stats.crossings_at_m == (1000,) and stats.signals_at_m == (3500,)


def test_a_hilly_route_does_not_avoid_climbs(tmp_path: Path, router: Router) -> None:
    brouter.suggest_loop(settings(tmp_path, router.url), 1.5, 2.5, 10_000, hills="hilly")
    assert router.requests[-1]["profile:consider_elevation"] == "0"


def _roads(monkeypatch, seen: list[dict[str, str]], detour: float = 1.3) -> None:
    """A router whose roads run straight between the given points, ``detour`` times as long."""

    def answer(url: str) -> str:
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        seen.append(query)
        points = [[float(x) for x in p.split(",")] for p in query["lonlats"].split("|")]
        if query["format"] == "gpx":
            return GPX.replace("BRouter", query["lonlats"])
        legs = itertools.pairwise(points)
        metres = detour * sum(brouter._apart_m((a[1], a[0]), (b[1], b[0])) for a, b in legs)
        reply = json.loads(geojson(round(metres)))
        reply["features"][0]["geometry"]["coordinates"] = points
        return json.dumps(reply)

    monkeypatch.setattr(brouter, "_get", answer)


@pytest.mark.parametrize("back", [False, True])
def test_routes_past_a_place_have_the_length(tmp_path: Path, monkeypatch, back) -> None:
    seen: list[dict[str, str]] = []
    _roads(monkeypatch, seen)
    start, place = (1.5, 2.5), (1.52, 2.51)  # about 2.5 km apart
    routes = brouter.suggest_past(
        settings(tmp_path, "http://router.test"), start, place, 10_000, out_and_back=back
    )
    assert len(routes) == (3 if back else 4)
    assert all(r.within_tolerance and r.out_and_back is back for r in routes)
    assert all("2.510000,1.520000" in r.gpx for r in routes)
    assert all(q["lonlats"].startswith("2.500000,1.500000|") for q in seen)
    assert all(q["lonlats"].endswith("|2.500000,1.500000") for q in seen)


def test_a_place_too_far_away_or_at_the_start(tmp_path: Path, monkeypatch) -> None:
    seen: list[dict[str, str]] = []
    _roads(monkeypatch, seen)
    config = settings(tmp_path, "http://router.test")
    with pytest.raises(brouter.NoRouteFound, match="too far away"):
        brouter.suggest_past(config, (1.5, 2.5), (1.6, 2.5), 10_000)
    assert len(seen) == 1
    # There and back is just the length asked: that is a route too.
    near = brouter.suggest_past(config, (1.5, 2.5), (1.5345, 2.5), 10_000)
    assert any(r.out_and_back and r.attempts == 1 for r in near)
    seen.clear()
    monkeypatch.setattr(brouter, "suggest_routes", lambda *a, **k: ["round trip"])
    assert brouter.suggest_past(config, (1.5, 2.5), (1.5005, 2.5), 10_000) == ["round trip"]
    assert not seen
    with pytest.raises(ValueError, match="not a coordinate"):
        brouter.suggest_past(config, (1.5, 2.5), (float("nan"), 2.5), 10_000)


def test_a_route_that_misses_the_place_is_left_out(tmp_path: Path, monkeypatch) -> None:
    _roads(monkeypatch, [])
    stats = brouter._stats

    def misses(body: str) -> object:
        found = stats(body)
        if len(found.track) == 5 and found.track[1] != found.track[3]:  # not out and back
            return replace(found, track=[found.track[0]] * 2)
        return found

    monkeypatch.setattr(brouter, "_stats", misses)
    routes = brouter.suggest_past(
        settings(tmp_path, "http://router.test"), (1.5, 2.5), (1.52, 2.51), 10_000
    )
    assert routes and all(r.out_and_back for r in routes)


def test_a_place_across_the_date_line(tmp_path: Path, monkeypatch) -> None:
    _roads(monkeypatch, [])
    config = settings(tmp_path, "http://router.test")
    routes = brouter.suggest_past(config, (1.5, 179.99), (1.5, -179.99), 10_000)
    assert len(routes) == 4 and all(r.within_tolerance for r in routes)
