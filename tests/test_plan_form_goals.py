"""Every goal of the plan templates from a race as the athlete stored it, through the plan
form, to the plan in the calendar (#1189). All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_plan_form import _commit, _goals, _look, _race, _said, _stored
from test_template_events import _club
from test_template_season import HALF, MONDAY, TODAY, _rows, _settings, _trained
from tests_helpers import add_race

from vibesynergy.coach_runner import functions
from vibesynergy.portal import prefs
from vibesynergy.query import (
    chat_results,
    kb_seeds,
    limits,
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
    "15k": {"sport": "run", "distance_m": 15 * 1000},
    "10mi": {"sport": "run", "distance_m": 16093.44},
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
        ("Austria Gran Fondo", "ride", "gran_fondo"),
        ("Districts Ride", "ride", "gran_fondo"),
        ("Full Moon Ride", "ride", "gran_fondo"),
    ],
)
def test_a_long_ride_is_no_triathlon_unless_its_name_says_so(runtime, name, sport, distance):
    _race(runtime, name, 30, priority="A", sport="ride", distance_m=140 * 1000)
    found = plan_builder.defaults(runtime.engine, TODAY)
    assert (found["sport"], found["distance"]) == (sport, distance)


@pytest.mark.parametrize("name", ["Austria Marathon", "Districts Run"])
def test_three_letters_make_no_triathlon(name, monkeypatch):
    assert plan_builder._guess_sport(name)["sport"] == "run"
    assert plan_builder._guess_sport("Made-up Tri")["sport"] == "triathlon"
    # Without the switch a race that says no sport is read as it always was.
    monkeypatch.setenv(template_season.ENV, "0")
    assert plan_builder._guess_sport(name)["sport"] == "triathlon"


OLYMPIC_RACE = STORED["olympic_tri"]


@pytest.mark.parametrize("switch", ["off", "on"])
@pytest.mark.parametrize(
    ("name", "race", "expected"),
    [
        ("TriStar Made-up", OLYMPIC_RACE, ("triathlon", "olympic", "road")),
        ("Zwintri", OLYMPIC_RACE, ("triathlon", "olympic", "road")),
        ("Trisport Cross", OLYMPIC_RACE, ("triathlon", "olympic", "cross")),
        ("Made-up Race", OLYMPIC_RACE, ("triathlon", "olympic", "road")),
        ("Full Moon Run", STORED["10k"], ("run", "10k", "road")),
        ("Austria Marathon", STORED["marathon"], ("run", "marathon", "road")),
        ("Austria Ride", STORED["gran_fondo"], ("ride", "gran_fondo", "road")),
        ("TriStar Made-up", {"sport": "other"}, None),
    ],
)
def test_the_sport_stored_with_a_race_wins(runtime, monkeypatch, switch, name, race, expected):
    if switch == "off":
        monkeypatch.setenv(template_season.ENV, "0")
    _race(runtime, name, 20, priority="A", **race)
    found = plan_builder.defaults(runtime.engine, TODAY)
    if expected:
        assert (found["sport"], found["distance"], found["type"]) == expected
    else:  # it says none: the name, as before without the switch
        assert found["sport"] == ("triathlon" if switch == "off" else "run")


def _sent(rt, name: str, distance: str) -> dict[str, Any]:
    row = _goals(rt)[name]
    settings = {"builder": "template", "distance": distance}
    return {"goal": row["id"], "method": "friel", "details": {"settings": settings}}


@pytest.mark.parametrize(
    ("name", "distance"),
    [("Made-up Run", "gran_fondo"), ("Made-up Ride", "marathon"), ("Made-up Ride", "custom")],
)
def test_only_a_ride_takes_a_kind_and_only_one_of_a_ride(runtime, name, distance):
    _race(runtime, "Made-up Run", 20, sport="run", distance_m=10 * 1000)
    _race(runtime, "Made-up Ride", 21, sport="ride", distance_m=100 * 1000)
    built = functions.PLAN.form(runtime, TODAY)
    good = _sent(runtime, "Made-up Ride", "road_race")
    assert functions.clean_answers(functions.PLAN, good, built, TODAY)["details"]
    bad = _sent(runtime, name, distance)
    with pytest.raises(functions.FormError, match="kind of race"):
        functions.clean_answers(functions.PLAN, bad, built, TODAY)
    # Kept in a concept from before the race changed: the race itself then says it.
    races = chat_results.own_races(runtime.engine, TODAY)
    change = chat_results.settings_change(bad, {}, races)
    own = plan_builder.race_settings(races[bad["goal"]])
    assert change.get("distance") == own.get("distance")
    assert change.get("custom") == own.get("custom")


def test_a_kind_kept_while_the_switch_was_on_is_left_out_when_it_is_off(runtime, monkeypatch):
    _race(runtime, "Made-up Ride", 21, sport="ride", distance_m=100 * 1000)
    answers = _sent(runtime, "Made-up Ride", "gran_fondo")
    races = chat_results.own_races(runtime.engine, TODAY)
    monkeypatch.setenv(template_season.ENV, "0")
    stored = {"sport": "ride", "distance": "custom", "custom": {"bike_km": 80.0}}
    prefs.save(runtime.settings.data_dir, {"plan_builder": stored})
    change = chat_results.settings_change(answers, stored, races)
    assert "distance" not in change and "custom" not in change  # as the form without it saves
    saved = chat_results.save_change(runtime, change, today=TODAY)
    assert {"goal", "method"} <= set(saved)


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


def _hours(season: dict[str, Any]) -> list[float]:
    return [w["hours"] for w in season["weeks"] if w["kind"] == "load"]


@pytest.mark.parametrize("switch", ["off", "on"])
def test_the_week_calculation_goes_on_from_the_hours_of_the_plan(runtime, monkeypatch, switch):
    """After a plan from a template, without hours the athlete gave: no week far above those of
    that plan, with the switch off and on the former way with the switch on."""
    _without_hours(runtime)
    made = template_season.answer(runtime.engine, runtime.settings.data_dir, TODAY).season
    top = max(_hours(made))
    assert (
        plan_builder.defaults(runtime.engine, LATER)["hours_max"] <= top + 0.125
    )  # read in quarters
    if switch == "off":
        monkeypatch.setenv(template_season.ENV, "0")
    else:
        found = {**_stored(runtime), "builder": None}
        kept = {k: v for k, v in found.items() if v is not None}
        prefs.save(runtime.settings.data_dir, {"plan_builder": kept})
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, LATER)
    assert season and max(_hours(season)) <= top + 1


def test_the_former_way_keeps_a_plan_it_cannot_better(runtime):
    """With fewer hours than that plan has, so the plan there is stays."""
    _without_hours(runtime)
    before = [(r["id"], r["date"]) for r in _rows(runtime)]
    seen = _look(runtime, LATER, builder=None, hours_max=3.5)
    assert seen["blocked"]["hours"]["high"] <= 5 and not seen["weeks"]
    assert [(r["id"], r["date"]) for r in _rows(runtime)] == before


def test_the_least_hours_the_athlete_gave_are_kept_without_a_most(runtime, monkeypatch):
    seen = []
    read = template_season._read
    monkeypatch.setattr(template_season, "_read", lambda *a: seen.append(read(*a)) or seen[-1])
    _settings(runtime, **{**HALF, "hours_max": "", "hours_min": 3})
    template_season.answer(runtime.engine, runtime.settings.data_dir, TODAY)
    assert seen[-1].current["hours_min"] == 3 and "hours_max" not in seen[-1].current


@pytest.mark.parametrize("least", ["", 3, 9])
def test_a_block_for_another_race_has_no_limit_nobody_gave(runtime, least):
    """Its share is one of the plan's own weeks, not of six to ten hours."""
    _trained(runtime)
    race = _settings(runtime, **{**HALF, "hours_max": "", "hours_min": least})
    tour = {"sport": "ride", "distance_m": 100 * 1000}
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **tour)
    data_dir = runtime.settings.data_dir
    season = template_season.answer(runtime.engine, data_dir, TODAY).season
    assert season is not None
    block = season["blocks"][0]
    assert block["borrowed_hours"] > 0
    if least != 9:
        assert block["borrowed_hours"] <= 0.3 * max(_hours(season)) + 0.25
    choices = [c["choice"] for n in season["notes"] for c in n.get("choices") or ()]
    assert choices and "hours" not in choices  # there is no most to raise
    text = next(n["text"] for n in season["notes"] if n["kind"] == "block")
    assert "uren" not in text and "Made-up Tour" in text
    who = {"reason": "built", "author": "athlete"}
    plan_builder.apply(runtime.engine, data_dir, TODAY, **who)
    assert (
        plan_builder.apply(runtime.engine, data_dir, TODAY, **who, whole=True)["revision"] is None
    )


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
    assert found["short"] == "mix"  # more days, and a later race too
    day = date.fromisoformat(found["more"]["from"])
    assert "4 trainingsdagen per week" in stays["text"]
    later = {"new": {"name": "Made-up Race", "date": day.isoformat()}}
    _settings(runtime, plan=False, training_days=[1, 3, 4, 6], **{**chosen, "goal": later})
    assert not _look(runtime, TODAY, tests=True).get("stays")


def test_the_heading_names_what_is_too_little(runtime):
    """Seven months are enough for this marathon: the training days are not."""
    start = _said(TODAY, longest=90, week=200, quality=15)
    chosen = {"distance": "marathon", "hours_max": "", "hours_min": "", "starting_point": start}
    _settings(runtime, weeks=30, plan=False, training_days=[1, 3, 6], **chosen)
    stays = _look(runtime, TODAY, tests=True)["stays"]
    assert stays["no_time"]["short"] == "days", stays["no_time"]
    assert "te weinig trainingsdagen voor dit doel" in stays["text"]
    assert "te weinig tijd" not in stays["text"]


@pytest.mark.parametrize(
    ("helps", "short"),
    [
        ({"from": "2027-08-01"}, "time"),
        ({"more": {"days": 4}}, "days"),
        ({"more": {"hours": 7.5}}, "hours"),
        ({"more": {"days": 4, "hours": 7.5}}, "mix"),
        ({"from": "2027-08-01", "more": {"days": 4}}, "mix"),
        ({"more": {"days": 4, "from": "2027-08-01"}}, "mix"),
        ({"too_far": True}, "mix"),
    ],
)
def test_what_is_too_little_follows_from_what_works(helps, short):
    from vibesynergy.query import plan_texts

    flag = {"kind": "template_no_time", "lacks": [], "helps": helps, "short_of_goal": "run:x"}
    heads = {
        "time": ("not enough time", "te weinig tijd"),
        "days": ("too few training days", "te weinig trainingsdagen"),
        "hours": ("too few hours", "te weinig uren"),
        "mix": ("does not reach your goal yet", "haalt je doel nog niet"),
    }
    assert plan_texts.short_of(helps) == short
    for language, head in zip(("en", "nl"), heads[short], strict=True):
        assert head in str(plan_texts.build(flag, language))


def test_too_little_time_for_a_race_in_the_calendar_names_a_later_day(runtime):
    """The athlete's own race moves with the question: it is no main race before itself."""
    start = _said(TODAY, longest=90, week=200, quality=15)
    chosen = {"distance": "marathon", "hours_max": "", "hours_min": "", "starting_point": start}
    day = MONDAY + timedelta(weeks=10, days=6)
    race = add_race(runtime.engine, "Made-up Marathon", day, "A", sport="run", distance_m=42195)
    _settings(runtime, plan=False, **{**chosen, "goal": {"race": race}})
    stays = _look(runtime, TODAY, tests=True)["stays"]
    assert stays["no_time"]["from"] == (day + timedelta(weeks=1)).isoformat()
    assert stays["no_time"]["short"] == "time"
    assert "te weinig tijd voor dit doel" in stays["text"]


def _too_far(rt, **more: Any) -> dict[str, Any]:
    start = _said(TODAY, longest=0, week=0, quality=0)
    chosen = {"distance": "marathon", "hours_max": "", "hours_min": "", "starting_point": start}
    _settings(rt, weeks=8, plan=False, **{**chosen, **more})
    return _look(rt, TODAY, tests=True)["stays"]["no_time"]


def test_too_far_a_year_later_is_said_only_when_the_start_is_why(runtime, monkeypatch):
    """Not when something else stands in the way then too."""
    monkeypatch.setattr(template_season._Maker, "_from", lambda self, more: None)
    monkeypatch.setattr(template_season._Maker, "more", lambda self, **_: None)
    assert "too_far" not in _too_far(runtime)  # a year later it does work
    monkeypatch.setattr(template_season, "LATER_WEEKS", 1)
    assert _too_far(runtime)["too_far"] is True
    limits.add(runtime.engine, "No running until my knee is better", author="portal", today=TODAY)
    assert "too_far" not in _too_far(runtime)


def test_another_kind_of_ride_that_does_work_can_be_chosen(runtime):
    ride = {"longest": 30, "week": 60, "quality": 0}
    said = {"day": TODAY.isoformat(), "ride": ride}
    goal = {"sport": "ride", "distance": "gran_fondo", "method": "coggan", "starting_point": said}
    _settings(runtime, weeks=8, plan=False, hours_max="", hours_min="", **goal)
    shorter = _look(runtime, TODAY, tests=True)["stays"]["no_time"]["shorter"]
    assert shorter["kind"] in ("time_trial", "road_race") and shorter["race"] is None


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


@pytest.mark.parametrize("covers", ["all", "endurance"])
def test_the_preview_counts_its_hours_as_its_chart_does(runtime, covers):
    """The chart has all that counts; the preview says the club training apart, on top."""
    _trained(runtime)
    race = _settings(runtime, **HALF, strength=False, builder="", hours_min=1, hours_covers=covers)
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
    assert glance["first_hours"] + 1.25 == pytest.approx(ahead[0], abs=0.02)
    assert glance["peak_hours"] + 1.25 == pytest.approx(max(ahead), abs=0.02)
