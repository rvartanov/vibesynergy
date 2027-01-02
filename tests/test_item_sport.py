"""The sport of a calendar item and multisport races (#424 sport addendum): the KB article
race-formats and its reader, migration 0102, the item/workout sport rule and the legs.
Synthetic data only."""

from __future__ import annotations

import json
from datetime import date
from importlib import import_module

import pytest
from sqlalchemy import create_engine, text

from vibesynergy.query import item_sports, kb_seeds, race_events, race_formats, races
from vibesynergy.store import db

DAY = "2027-06-12"
NOW = "2026-12-08T08:00:00.000000+00:00"


def _seed() -> dict:
    body = next(s for s in kb_seeds.load() if s.slug == race_formats.SLUG).body_md
    return race_formats.parse(body)


def test_the_kb_article_gives_formats_standards_and_presets() -> None:
    kb = _seed()
    assert list(kb["formats"]) == list(item_sports.FORMATS)
    assert list(kb["formats"]["triathlon"]["standards"]) == ["sprint", "olympic", "middle", "full"]
    assert kb["sports"]["run"]["presets_m"] == [5000, 10000, 15000, 16093.44, 21097.5, 42195]
    assert kb["sports"]["trail"]["elevation"] and not kb["sports"]["trail"]["elevation_optional"]
    assert kb["sports"]["ride"]["elevation_optional"]
    assert kb["sports"]["swim"]["water"] and kb["sports"]["swim"]["presets_m"] == [1500, 3800]
    assert kb["leg_sports"] == list(item_sports.LEG_SPORTS)
    olympic = race_formats.standard_legs(kb, "triathlon", "olympic")
    assert olympic == [
        {"sport": "swim", "distance_m": 1500.0},
        {"sport": "transition", "distance_m": None},
        {"sport": "ride", "distance_m": 40000.0},
        {"sport": "transition", "distance_m": None},
        {"sport": "run", "distance_m": 10000.0},
    ]
    assert race_formats.standard_of(kb, "triathlon", olympic) == "olympic"
    assert race_formats.standard_of(kb, "triathlon", olympic[::-1]) is None
    assert race_formats.standard_legs(kb, "swimrun", "sprint") is None


def test_the_reader_leaves_out_what_it_does_not_know() -> None:
    body = """```toml
[sports.run]
presets_m = [5000, "ten", -1]
[sports.strength]
presets_m = [1]
[formats.triathlon]
legs = ["swim", "fly", "run"]
[formats.triathlon.standards.short]
distances_m = [100, 200]
[formats.triathlon.standards.odd]
distances_m = [100]
[formats.unknown]
legs = ["run", "run"]
```"""
    kb = race_formats.parse(body)
    assert kb["sports"] == {
        "run": {
            "presets_m": [5000],
            "elevation": False,
            "elevation_optional": False,
            "water": False,
        }
    }
    assert kb["formats"] == {
        "triathlon": {"legs": ["swim", "run"], "standards": {"short": [100, 200]}}
    }
    assert race_formats.load(None)["_version"] == "seed"  # no install article: the seed


def test_the_migration_holds_the_seed_standards() -> None:
    migration = import_module("vibesynergy.store.migrations.versions.0102_item_sport")
    kb = _seed()
    for fmt, (legs, standards) in migration.STANDARDS.items():
        assert list(legs) == kb["formats"][fmt]["legs"]
        assert {k: list(map(float, v)) for k, v in standards.items()} == kb["formats"][fmt][
            "standards"
        ]


def test_the_migration_gives_every_item_its_sport(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    db.upgrade(engine, "0101")
    rows = [
        ("tri", "race", "triathlon", 51500.0, None),
        ("tri-odd", "race", "triathlon", 30000.0, None),
        ("du", "race", "duathlon", 55000.0, None),
        ("run", "race", "run", 10000.0, None),
        ("group", "group_training", None, None, {"sport": "ride", "duration_min": 60}),
        ("coach", "coaching_session", None, None, None),
        ("odd", "workout", "run", None, {"sport": "strength", "duration_min": 30}),
        ("brick", "workout", None, None, {"sport": "triathlon", "duration_min": 90}),
        ("note", "other", None, None, None),
    ]
    with engine.begin() as conn:
        for ident, kind, sport, distance, session in rows:
            conn.execute(
                text(
                    "INSERT INTO race (id, subject_id, name, date, kind, sport, distance_m, "
                    "session, links, origin, created_at, updated_at) VALUES (:id, 1, :id, :day, "
                    ":kind, :sport, :dist, :session, '{}', 'vibesynergy', :now, :now)"
                ),
                {
                    "id": ident,
                    "day": DAY,
                    "kind": kind,
                    "sport": sport,
                    "dist": distance,
                    "session": json.dumps(session) if session else None,
                    "now": NOW,
                },
            )
    db.upgrade(engine, "0102")
    with engine.connect() as conn:
        got = {
            r.id: r for r in conn.execute(text("SELECT id, sport, format, legs, session FROM race"))
        }
    assert (got["tri"].sport, got["tri"].format) == ("multisport", "triathlon")
    assert json.loads(got["tri"].legs)[0]["sport"] == "swim"
    assert json.loads(got["tri"].legs)[2]["distance_m"] == 40000.0
    assert (got["tri-odd"].format, got["tri-odd"].legs) == ("triathlon", None)
    assert json.loads(got["du"].legs)[0] == {"sport": "run", "distance_m": 10000.0}
    assert (got["run"].sport, got["run"].format) == ("run", None)
    assert got["group"].sport == "ride"
    assert got["coach"].sport == "run"
    assert got["odd"].sport == "strength"  # the workout's sport wins
    assert got["brick"].sport == "multisport"
    assert json.loads(got["brick"].session)["sport"] == "multisport"
    assert got["note"].sport is None


def _event(**values) -> dict:
    return {"kind": "workout", "name": "Example", "date": DAY, **values}


def test_an_item_and_its_workout_have_one_sport() -> None:
    row = race_events.validate(_event(session={"sport": "ride", "duration_min": 60}))
    assert row["sport"] == "ride"
    with pytest.raises(race_events.RaceError) as found:
        race_events.validate(_event(sport="run", session={"sport": "ride", "duration_min": 60}))
    assert found.value.code == "sport_mismatch"
    current = {**row, "id": "x"}
    with pytest.raises(race_events.RaceError, match="same sport"):
        race_events.validate({"sport": "run"}, current)
    # A new sport with its new workout, or without the workout, is fine.
    moved = race_events.validate(
        {"sport": "run", "session": {"sport": "run", "duration_min": 60}}, current
    )
    assert (moved["sport"], moved["session"]["sport"]) == ("run", "run")
    assert race_events.validate({"sport": "run", "session": {}}, current)["session"] is None


def test_only_kinds_with_a_sport_keep_one() -> None:
    for kind in ("camp", "unavailable", "other", "tocht"):
        row = race_events.validate({**_event(sport="run"), "kind": kind})
        assert row["sport"] is None and row["session"] is None
    for kind in ("workout", "group_training", "coaching_session"):
        assert race_events.validate({**_event(sport="swim"), "kind": kind})["sport"] == "swim"


def _race(**values) -> dict:
    return {"kind": "race", "name": "Example race", "date": DAY, **values}


LEGS = [
    {"sport": "swim", "distance_m": 1500},
    {"sport": "transition", "distance_m": 99},
    {"sport": "ride", "distance_m": "40000"},
    {"sport": "run", "distance_m": 10000, "goal_time": "0:45:00"},
]


def test_a_multisport_race_has_a_format_and_legs() -> None:
    row = race_events.validate(_race(sport="multisport", format="triathlon", legs=LEGS))
    assert row["format"] == "triathlon"
    assert row["legs"][1] == {"sport": "transition", "distance_m": None, "goal_time": None}
    assert row["legs"][3]["goal_time"] == "0:45:00"
    assert row["distance_m"] == 51500.0
    # An old sport is a multisport format; a race without a format is "other".
    old = race_events.validate(_race(sport="triathlon"))
    assert (old["sport"], old["format"]) == ("multisport", "triathlon")
    assert race_events.validate(_race(sport="multisport"))["format"] == "other"
    # Another sport drops the legs and the format.
    current = {**row, "id": "x"}
    single = race_events.validate({"sport": "run", "distance_m": 10000}, current)
    assert (single["format"], single["legs"], single["distance_m"]) == (None, None, 10000.0)


@pytest.mark.parametrize(
    ("legs", "message"),
    [
        ([{"sport": "swim", "distance_m": 1500}], "2 to 20 legs"),
        ([{"sport": "fly"}, {"sport": "run"}], "leg 1: sport"),
        ([{"sport": "run", "distance_m": -1}, {"sport": "run"}], "leg 1: the distance"),
        ([{"sport": "run"}, {"sport": "run", "goal_time": "45"}], "leg 2: the goal time"),
        ("swim, run", "legs is a list"),
    ],
)
def test_legs_are_checked(legs, message) -> None:
    with pytest.raises(race_events.RaceError, match=message):
        race_events.validate(_race(sport="multisport", legs=legs))


def test_race_sports_elevation_and_water() -> None:
    with pytest.raises(race_events.RaceError, match="a race is one of"):
        race_events.validate(_race(sport="strength"))
    with pytest.raises(race_events.RaceError, match="format must be"):
        race_events.validate(_race(sport="multisport", format="pentathlon"))
    trail = race_events.validate(_race(sport="trail", distance_m=32000, elevation_m="1450"))
    assert trail["elevation_m"] == 1450
    swim = race_events.validate(_race(sport="swim", water="open_water"))
    assert swim["water"] == "open_water"
    assert item_sports.plan_type("swim", swim["water"]) == "OpenWaterSwim"
    assert race_events.validate(_race(sport="run", water="pool"))["water"] is None
    with pytest.raises(race_events.RaceError, match="water must be"):
        race_events.validate(_race(sport="swim", water="lake"))
    # An event has no climb.
    assert race_events.validate(_event(sport="run", elevation_m=100))["elevation_m"] is None


def test_the_plan_reads_the_race_family() -> None:
    assert item_sports.plan_family({"sport": "multisport", "format": "triathlon"}) == "triathlon"
    assert item_sports.plan_family({"sport": "multisport", "format": "swimrun"}) == "other"
    assert item_sports.plan_family({"sport": "gravel"}) == "ride"
    assert item_sports.plan_family({"sport": None}) is None
    row = races._row(
        {
            "id": "r",
            "name": "Example",
            "date": date(2027, 6, 12),
            "sport": "multisport",
            "format": "duathlon",
        },
        None,
    )
    assert row["sport"] == "duathlon"


def test_the_listing_names_the_standard_distance(runtime) -> None:
    legs = [
        {"sport": "swim", "distance_m": 1500},
        {"sport": "transition"},
        {"sport": "ride", "distance_m": 40000},
        {"sport": "transition"},
        {"sport": "run", "distance_m": 10000},
    ]
    values = _race(sport="multisport", format="triathlon", legs=legs, date="2099-06-12")
    race_events.add(runtime.engine, values, reason="test", author="test")
    custom = {**values, "name": "Example custom", "legs": [*legs[:4], {"sport": "run"}]}
    race_events.add(runtime.engine, custom, reason="test", author="test")
    found = {r["name"]: r for r in race_events.listing(runtime.engine, since=date(2099, 1, 1))}
    assert found["Example race"]["standard"] == "olympic"
    assert found["Example custom"]["standard"] is None
