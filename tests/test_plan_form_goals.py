"""Every goal of the plan templates from a race as the athlete stored it, through the plan
form, to the plan in the calendar (#1189). All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_plan_form import _commit, _goals, _look, _race, _said, _stored
from test_template_events import _club
from test_template_season import HALF, MONDAY, TODAY, _rows, _settings, _trained

from vibesynergy.portal import prefs
from vibesynergy.query import (
    chat_results,
    kb_seeds,
    plan_builder,
    plan_changes,
    plan_model,
    plan_templates,
    season_chart,
    strength_load,
    template_season,
)

LATER = MONDAY + timedelta(weeks=3, days=2)
NEXT = MONDAY + timedelta(weeks=4)


@pytest.fixture(autouse=True)
def on(monkeypatch, runtime):
    monkeypatch.setenv(template_season.ENV, "1")
    kb_seeds.sync(runtime.engine, create_only=True)


def _triathlon(swim: float, ride: float, run: float) -> dict[str, Any]:
    metres = {"swim": swim * 1000, "ride": ride * 1000, "run": run * 1000}
    legs = [{"sport": s, "distance_m": m, "goal_time": None} for s, m in metres.items()]
    total = sum(metres.values())
    return {"sport": "multisport", "format": "triathlon", "distance_m": total, "legs": legs}


# Each goal of the knowledge base as the race sheet stores a race for it.
STORED: dict[str, dict[str, Any]] = {
    "5k": {"sport": "run", "distance_m": 5 * 1000},
    "10k": {"sport": "run", "distance_m": 10 * 1000},
    "half": {"sport": "run", "distance_m": 21097.5},
    "marathon": {"sport": "run", "distance_m": 42195},
    "sprint_tri": _triathlon(0.75, 20, 5),
    "olympic_tri": _triathlon(1.5, 40, 10),
    "half_tri": _triathlon(1.9, 90, 21.1),
    "full": _triathlon(3.8, 180, 42.2),
    "time_trial": {"sport": "ride", "distance_m": 40 * 1000},
    "road_race": {"sport": "ride", "distance_m": 100 * 1000},
    "gran_fondo": {"sport": "ride", "distance_m": 160 * 1000},
    "750m": {"sport": "swim", "distance_m": 750},
    "1500m": {"sport": "swim", "distance_m": 1500},
    "3800m": {"sport": "swim", "distance_m": 3800},
    "5k_swim": {"sport": "swim", "distance_m": 5 * 1000},
}
FIT = {"longest": 120, "week": 360, "quality": 20}


def _answers(rt, row: dict[str, Any], kind: str | None = None, **settings: Any) -> dict[str, Any]:
    """What the page sends for this goal, as the settings the server makes of it."""
    chosen = next(k for k in row["kinds"] if k["id"] == kind) if kind else row
    sports = ("swim", "ride", "run") if row["sport"] == "triathlon" else (row["sport"],)
    said = {"day": TODAY.isoformat(), **dict.fromkeys(sports, FIT)}
    more = {"distance": kind} if kind else {}
    answers = {
        "goal": row["id"],
        "method": chosen["method"],
        "details": {
            "settings": {"builder": "template", "starting_point": said, **more, **settings}
        },
    }
    races = chat_results.own_races(rt.engine, TODAY)
    return chat_results.settings_change(answers, _stored(rt), races)


def _made(rt) -> dict[str, Any]:
    """What made the plan there is."""
    record = template_season.stored(rt.engine, plan_model.current_plan_id(rt.engine))
    assert record is not None
    return record


def test_every_goal_of_the_catalogue_is_walked():
    assert set(STORED) == set(plan_templates.load(None)["goals"])


TRAILS = [
    (goal, {**race, "sport": "trail"}) for goal, race in STORED.items() if race["sport"] == "run"
]


@pytest.mark.parametrize(("goal", "race"), [*STORED.items(), *TRAILS])
def test_a_stored_race_gets_the_plan_of_its_goal(runtime, goal, race):
    _race(runtime, "Made-up Race", 30, **race)
    row = _goals(runtime)["Made-up Race"]
    assert row["reason"] is None and row["lacks"] is None
    kind = row["kind"]
    assert (kind is not None) is (race["sport"] == "ride")
    edit = _answers(runtime, row, kind)
    seen = _look(runtime, TODAY, **edit)
    assert not seen.get("stays"), seen["stays"]
    assert seen["template"]["kind"] == "template"
    done = _commit(runtime, TODAY, **edit)
    assert done["revision"], done
    assert _made(runtime)["goal"] == goal
    assert _rows(runtime)


@pytest.mark.parametrize(
    ("name", "km", "first"),
    [
        ("Made-up Ride", 20, "time_trial"),
        ("Made-up Ride", 100, "road_race"),
        ("Made-up Ride", 180, "gran_fondo"),
        ("Made-up Ride", 450, "gran_fondo"),  # beyond the longest: nothing else is nearer
        ("Made-up Ride", None, "gran_fondo"),
        ("Granfondo Made-up Hills", 100, "gran_fondo"),
        ("Tijdrit Made-up", 90, "time_trial"),
        ("Made-up Criterium", 40, "road_race"),
    ],
)
def test_the_kind_of_a_ride_is_the_athletes_with_a_first_choice(runtime, name, km, first):
    _race(runtime, name, 30, sport="ride", distance_m=km and km * 1000)
    row = _goals(runtime)[name]
    assert row["kind"] == first and row["reason"] is None
    assert [k["id"] for k in row["kinds"]] == ["time_trial", "road_race", "gran_fondo"]
    # Each has the methods that have a template for it.
    fits = {k["id"]: {m["id"] for m in k["methods"] if not m["reason"]} for k in row["kinds"]}
    assert "coggan" in fits["time_trial"] and "friel" not in fits["time_trial"]
    assert {"coggan", "friel", "pyramidal"} <= fits["gran_fondo"]


def test_another_kind_than_the_first_is_kept(runtime):
    _race(runtime, "Made-up Ride", 30, sport="ride", distance_m=100 * 1000)
    # Kilometres of its own that an older form left there do not stand in the way.
    edit = _answers(runtime, _goals(runtime)["Made-up Ride"], "road_race")
    old = {**edit, "distance": "custom", "custom": {"bike_km": 100.0}}
    prefs.save(runtime.settings.data_dir, {"plan_builder": {**old, "builder": "template"}})
    edit = _answers(runtime, _goals(runtime)["Made-up Ride"], "gran_fondo")
    assert _commit(runtime, TODAY, **edit)["revision"]
    assert _made(runtime)["goal"] == "gran_fondo"
    assert _stored(runtime)["distance"] == "gran_fondo" and "custom" not in _stored(runtime)
    assert _goals(runtime)["Made-up Ride"]["kind"] == "gran_fondo"


@pytest.mark.parametrize(
    ("name", "sport", "distance"),
    [
        ("Made-up Hills", "ride", "gran_fondo"),
        ("Made-up Hills Triathlon", "triathlon", "middle"),  # its name says more than its sport
    ],
)
def test_a_long_ride_is_no_triathlon_unless_its_name_says_so(runtime, name, sport, distance):
    _race(runtime, name, 30, priority="A", sport="ride", distance_m=140 * 1000)
    found = plan_builder.defaults(runtime.engine, TODAY)
    assert (found["sport"], found["distance"]) == (sport, distance)


# --- an answer the athlete never gave ----------------------------------------------------------


def _without_hours(rt, **more: Any) -> dict[str, Any]:
    """A plan under way for who never said how many hours there are."""
    plan = {"distance": "half", "weeks": 20, "hours_max": "", "hours_min": "", **more}
    start = {"longest": 45, "week": 100, "quality": 0}
    _settings(rt, **plan, starting_point=_said(TODAY, **start))
    plan_builder.apply(rt.engine, rt.settings.data_dir, TODAY, reason="built", author="athlete")
    return start


@pytest.mark.parametrize("day", [TODAY, LATER])
def test_hours_never_given_are_no_limit_when_the_plan_is_made_again(runtime, day):
    start = _without_hours(runtime)
    monday: date = template_season.next_start(day)
    bigger = {**start, "longest": 90, "week": 240}
    seen = _look(runtime, day, starting_point=_said(day, monday, **bigger))
    assert not seen.get("stays"), seen["stays"]
    assert seen["template"]["fresh"]


def test_hours_never_given_are_no_limit_when_the_plan_goes_on(runtime):
    _without_hours(runtime)
    seen = _look(runtime, LATER, training_days=[1, 3, 5, 6])
    assert not seen.get("stays")
    assert not [w for w in seen["warnings"] if w["kind"] in ("template_hours", "hours_cap")]
    assert "hours_max" not in _stored(runtime)


def test_the_hours_of_a_plan_of_before_are_no_limit_for_one_from_a_template(runtime):
    _settings(runtime, weeks=20, distance="10k", hours_min=2, hours_max=3.5, builder="")
    plan_builder.apply(
        runtime.engine, runtime.settings.data_dir, TODAY, reason="built", author="athlete"
    )
    _settings(runtime, weeks=20, plan=False, distance="10k", hours_min="", hours_max="", builder="")
    assert plan_builder.defaults(runtime.engine, LATER)["hours_max"] <= 3.5
    said = _said(LATER, NEXT, longest=90, week=240, quality=10)
    seen = _look(runtime, LATER, builder="template", starting_point=said)
    assert not seen.get("stays"), seen["stays"]
    assert seen["template"]["kind"] == "template" and seen["glance"]["peak_hours"] > 3.5


def test_the_plan_is_not_read_back_as_the_hours_the_athlete_has(runtime):
    _without_hours(runtime)
    assert plan_builder.defaults(runtime.engine, LATER)["hours_max"] == 10.0


# --- too few hours or days a week --------------------------------------------------------------


def _gran_fondo(rt, **chosen: Any) -> dict[str, Any]:
    ride = {"longest": 120, "week": 180, "quality": 15}
    said = {"day": TODAY.isoformat(), "ride": ride}
    goal = {"sport": "ride", "distance": "gran_fondo", "method": "coggan", "weeks": 20}
    more = {"plan": False, "hours_min": 1, "training_days": [2, 5, 6], "starting_point": said}
    _settings(rt, **{**goal, **more, **chosen})
    return _look(rt, TODAY, tests=True)


def test_too_few_hours_says_how_many_the_goal_needs(runtime):
    stays = _gran_fondo(runtime, hours_max=6)["stays"]
    blocked = stays["blocked"]
    assert blocked["max"] == 6 and set(blocked["more"]) == {"hours"}
    need = blocked["more"]["hours"]
    assert need * 2 == int(need * 2)
    assert f"hoogstens {need:g}".replace(".", ",") in stays["text"]
    enough = _gran_fondo(runtime, hours_max=need)
    assert not enough.get("stays") and enough["glance"]["peak_hours"] <= need
    assert _gran_fondo(runtime, hours_max=need - 1)["stays"]["blocked"]["more"] == {"hours": need}


def test_when_no_later_race_helps_the_page_says_what_does(runtime):
    """Three days a week are never enough for a marathon, however late it is."""
    start = _said(TODAY, longest=40, week=70, quality=8)
    chosen = {"distance": "marathon", "hours_max": "", "hours_min": "", "starting_point": start}
    _settings(runtime, weeks=8, plan=False, training_days=[1, 3, 6], **chosen)
    stays = _look(runtime, TODAY, tests=True)["stays"]
    found = stays["no_time"]
    assert "from" not in found and found["more"]["days"] == 4
    day = date.fromisoformat(found["more"]["from"])
    assert "4 trainingsdagen per week" in stays["text"]
    later = {"new": {"name": "Made-up Race", "date": day.isoformat()}}
    _settings(runtime, plan=False, training_days=[1, 3, 4, 6], **{**chosen, "goal": later})
    assert not _look(runtime, TODAY, tests=True).get("stays")


def test_a_whole_plan_reads_the_knowledge_base_for_its_strength_once(runtime, monkeypatch):
    """Not once per strength session: that made storing a triathlon plan take eleven seconds."""
    read = []
    load = strength_load.load
    monkeypatch.setattr(strength_load, "load", lambda engine: read.append(1) or load(engine))
    _race(runtime, "Made-up Race", 22, **STORED["olympic_tri"])
    edit = _answers(runtime, _goals(runtime)["Made-up Race"], strength=True)
    assert _commit(runtime, TODAY, **edit)["revision"]
    strength = [r for r in _rows(runtime) if (r["workout"] or {}).get("garmin_block")]
    assert len(strength) > 20
    assert len(read) < 10, len(read)


def test_the_preview_counts_its_hours_as_its_chart_does(runtime):
    """A club training is no workout of the plan: both count without it."""
    _trained(runtime)
    race = _settings(runtime, **HALF, strength=False, builder="", hours_min=1)
    _club(runtime, MONDAY + timedelta(days=3), "run", 75)
    drawn: dict[str, Any] = {}
    edit = {"builder": "template", "starting_point": _said(TODAY, longest=90, week=240, quality=15)}
    edits = [{"subject": "settings", "settings": edit}]
    data_dir = runtime.settings.data_dir
    seen = plan_changes.preview(runtime.engine, data_dir, TODAY, edits, drawn=drawn)
    weeks = (season_chart.of_preview(runtime, TODAY, drawn) or {})["weeks"]
    planned = [sum(x["s"] or 0 for x in w["planned"].values()) / 3600 for w in weeks]
    ahead = [h for w, h in zip(weeks, planned, strict=True) if w["start"] >= MONDAY.isoformat()]
    glance = seen["glance"]
    assert glance["race_date"] == race.isoformat()
    assert glance["fixed_min"] == 75
    assert glance["first_hours"] == pytest.approx(ahead[0], abs=0.02)
    assert glance["peak_hours"] == pytest.approx(max(ahead), abs=0.02)
