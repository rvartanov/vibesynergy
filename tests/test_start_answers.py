"""The answers the plan wizard starts with (``query.start_answers``).

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests_helpers import free_start

from vibesynergy.api.app import create_app
from vibesynergy.core.timeutil import utc_now
from vibesynergy.model import Stream
from vibesynergy.portal import prefs, share, start_answers_api
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    athlete_threshold,
    limits,
    plan_builder,
    plan_templates,
    race_predictions,
    start_answers,
    template_season,
    threshold_tests,
    thresholds,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified, activity_zone_own

TODAY = date(2027, 1, 6)  # a Wednesday
MONDAY = date(2027, 1, 4)
NOTHING = {"value": None, "from": "unknown"}
SPORTS = {"run": "running", "ride": "cycling", "swim": "swimming"}
HOST = "server.example.ts.net"
PATH = "/api/plan/start-answers"
_IDS = itertools.count(1)


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")


def _did(rt, day: date, sport: str, minutes: float, **more: Any) -> str:
    """A training without anything of a brand; ``streams``: per column a value a second."""
    ident, key = f"act-{next(_IDS)}", None
    begun = free_start(rt.engine, day, sport)
    if streams := more.pop("streams", None):
        key = f"file-{ident}"
        seconds = len(next(iter(streams.values())))
        times = [begun + timedelta(seconds=n) for n in range(seconds)]
        rt.parquet.write_stream(Stream(key, {"t": times, **streams}))
    values = {
        "group_id": ident,
        "subject_id": 1,
        "start_utc": begun,
        "stream_key": key,
        "local_date": day,
        "sport": sport,
        "name": "Training",
        "elapsed_s": minutes * 60,
        "moving_s": minutes * 60,
        "primary_source": "file",
        "sources": [f"file:{ident}"],
        "updated_at": utc_now(),
        **more,
    }
    with rt.engine.begin() as conn:
        conn.execute(activity_unified.insert(), values)
    return ident


def _trained(rt, sport: str = "running") -> None:
    """Four whole weeks of 40 and 80 minutes."""
    for week in range(1, 5):
        for day, minutes in ((1, 40), (5, 80)):
            _did(rt, MONDAY - timedelta(weeks=week, days=-day), sport, minutes)


def _choose(rt, **chosen: Any) -> None:
    prefs.save(rt.settings.data_dir, {"plan_builder": chosen})


def _answers(rt, sport: str | None = "run") -> dict[str, Any]:
    return start_answers.answers(rt.engine, rt.settings.data_dir, TODAY, sport)


def _of(rt, sport: str = "run") -> dict[str, Any]:
    return _answers(rt, sport)["sports"][sport]


def _said(rt, days: int = 0, sport: str = "run", **said: Any) -> None:
    day = (TODAY - timedelta(days=days)).isoformat()
    _choose(rt, starting_point={"day": day, sport: said})


# --- nothing, and only recordings -------------------------------------------------------------


def test_without_any_data_nothing_is_known_and_no_number_is_made_up(runtime):
    found = _answers(runtime, "triathlon")
    assert list(found["sports"]) == ["run", "ride", "swim"]
    for sport in found["sports"].values():
        assert [sport[k] for k in ("longest", "week", "quality")] == [NOTHING] * 3
        assert {t["from"] for t in sport["thresholds"].values()} == {"unknown"}
        assert all(t["value"] is None for t in sport["thresholds"].values())
        assert sport.get("long_days", NOTHING) == NOTHING
    for key in ("training_days", "hours_max", "strength", "limits"):
        assert found[key] == NOTHING


@pytest.mark.parametrize("sport", SPORTS)
def test_recordings_give_what_the_plan_calculation_uses(runtime, sport):
    _trained(runtime, SPORTS[sport])
    found, used = _of(runtime, sport), plan_templates.start_of(runtime.engine, TODAY, sport)
    assert (found["longest"]["value"], found["week"]["value"]) == (used.longest, used.week)
    assert found["longest"] == {
        "value": 80,
        "from": "known",
        "basis": "recorded",
        "start": "2026-12-07",
        "end": "2027-01-06",
        "sessions": 8,
        "on": "2026-12-12",
    }
    assert found["week"] == {
        "value": 120,
        "from": "known",
        "basis": "recorded",
        "start": "2026-12-07",
        "end": "2027-01-03",
        "sessions": 8,
        "weeks": 4,
        "weeks_active": 4,
    }
    assert (found["sessions"]["value"], found["sessions"]["from"]) == (2, "known")
    # Nothing recorded how hard it was.
    assert found["quality"] == NOTHING


def test_a_sport_not_done_next_to_another_is_a_known_zero(runtime):
    _trained(runtime)
    swim = _of(runtime, "swim")
    for key in ("longest", "week", "quality"):
        assert (swim[key]["value"], swim[key]["from"], swim[key]["sessions"]) == (0, "known", 0)


# --- the athlete's own answers ----------------------------------------------------------------


@pytest.mark.parametrize(("days", "counts"), [(0, True), (30, True), (31, False)])
@pytest.mark.parametrize("sport", SPORTS)
def test_an_own_answer_counts_for_as_long_as_the_plan_uses_it(runtime, sport, days, counts):
    _trained(runtime, SPORTS[sport])
    _said(runtime, days, sport, longest=82)
    found = _of(runtime, sport)
    day = (TODAY - timedelta(days=days)).isoformat()
    own = {"value": 82, "from": "answered", "day": day}  # close to what was recorded
    assert found["longest"] == own if counts else found["longest"]["value"] == 80
    assert found["week"]["from"] == "known"


def test_an_answer_gets_old_by_its_own_day(runtime):
    _trained(runtime)
    early, late = ((TODAY - timedelta(days=n)).isoformat() for n in (30, 31))
    for day, counts in ((early, True), (late, False)):
        said = {"longest": 82, "week": 240, "sessions": 5}
        own = {"days": {"longest": day, "sessions": day}}
        _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": {**said, **own}})
        found = _of(runtime)
        assert (found["longest"]["from"] == "answered") is counts
        assert (found["sessions"]["value"] == 5) is counts
        assert found["longest"].get("day") == (day if counts else None)
        assert found["week"]["day"] == TODAY.isoformat()
        chosen = plan_builder.chosen_settings(runtime.settings.data_dir)
        assert ("longest" in template_season.said(chosen, "run", TODAY)) is counts


def test_an_estimate_that_was_kept_is_no_answer_of_the_athlete(runtime):
    _said(runtime, week=240, quality=25, estimated=["quality"])
    chosen = plan_builder.chosen_settings(runtime.settings.data_dir)
    # The season starts from it; nobody is told that the athlete said so.
    assert template_season.said(chosen, "run", TODAY) == {"week": 240, "quality": 25}
    assert set(template_season.answered(chosen, "run", TODAY)) == {"week"}
    assert _of(runtime)["quality"] == NOTHING and _of(runtime)["week"]["from"] == "answered"


@pytest.mark.parametrize(
    "said",
    [
        {"week": 60, "days": {"longest": "2027-01-01"}},
        {"week": 60, "days": {"week": "soon"}},
        {"week": 60, "estimated": ["longest"]},
        {"week": None, "estimated": ["week"]},
        {"week": 60, "estimated": "week"},
        {"sessions": 22},
    ],
)
def test_what_an_answer_says_about_itself_is_checked(said):
    with pytest.raises(ValueError):
        template_season.starting_point({"day": TODAY.isoformat(), "run": said})


@pytest.mark.parametrize("longest", [40, 150])
def test_an_answer_that_differs_a_lot_has_the_recorded_next_to_it(runtime, longest):
    _trained(runtime)
    recorded = _of(runtime)["longest"]
    _said(runtime, longest=longest)
    found = _of(runtime)["longest"]
    assert (found["value"], found["from"], found["recorded"]) == (longest, "answered", recorded)


def test_not_known_is_an_answer_too(runtime):
    _said(runtime, longest=None)
    own = {"value": None, "from": "answered", "day": TODAY.isoformat()}
    assert _of(runtime)["longest"] == own
    _trained(runtime)
    assert _of(runtime)["longest"]["recorded"]["value"] == 80


# --- hard work --------------------------------------------------------------------------------


def _set(rt, sport: str, metric: str, value: float) -> None:
    day = TODAY - timedelta(days=60)
    thresholds.set_value(rt.engine, sport=sport, metric=metric, value=value, today=day)


HARD = {
    "hr": ("running", "run", "lthr", 160, [130.0] * 2400 + [158.0] * 1200),
    "speed": ("running", "run", "threshold_pace", 250, [2.8] * 2400 + [4.0] * 1200),
    "power": ("cycling", "bike", "ftp", 240, [150.0] * 2400 + [240.0] * 1200),
}


@pytest.mark.parametrize("column", HARD)
def test_hard_work_is_estimated_from_a_recording(runtime, column):
    name, of, metric, value, stream = HARD[column]
    _set(runtime, of, metric, value)
    day = TODAY - timedelta(days=3)
    _did(runtime, day, name, 60, streams={column: stream})
    _did(runtime, TODAY - timedelta(days=2), name, 30)
    found = _of(runtime, "ride" if of == "bike" else of)["quality"]
    assert found["value"] == pytest.approx(20, abs=1.1)  # power is smoothed
    assert (found["from"], found["basis"], found["on"]) == (
        "estimated",
        "recordings",
        day.isoformat(),
    )
    assert (found["read"], found["sessions"]) == (1, 2)


def test_every_week_is_only_said_when_each_week_had_hard_work(runtime):
    _set(runtime, "run", "lthr", 160)
    for week in range(3):
        day = TODAY - timedelta(weeks=week, days=1)
        _did(runtime, day, "running", 60, streams={"hr": [130.0] * 2400 + [158.0] * 1200})
        assert _of(runtime)["quality"]["often"] == "sometimes"
    _did(runtime, TODAY - timedelta(days=22), "running", 60, streams={"hr": [158.0] * 3600})
    assert _of(runtime)["quality"]["often"] == "weekly"


def test_how_often_means_the_minutes_of_the_knowledge_base(runtime, monkeypatch):
    rules = plan_templates.load(None)["rules"]
    levels = {s: found["faster"] for s, found in _answers(runtime, "triathlon")["sports"].items()}
    sometimes, weekly = rules["hard_threshold_minutes"], rules["hard_first_minutes"]
    assert levels["run"] == {"never": 0, "sometimes": sometimes, "weekly": weekly}
    assert levels["ride"]["weekly"] == rules["by_sport"]["ride"]["hard_first_minutes"] > weekly
    changed = plan_templates.load(None)
    changed["rules"] = {**rules, "hard_first_minutes": 26}
    monkeypatch.setattr(plan_templates, "load", lambda engine: changed)
    assert _of(runtime)["faster"]["weekly"] == 26
    # And back: the minutes that were stored are the same answer again.
    for often, minutes in _of(runtime)["faster"].items():
        _said(runtime, quality=minutes)
        assert _of(runtime)["quality"]["often"] == often


def test_no_hard_work_is_only_said_when_the_recordings_show_it(runtime):
    _set(runtime, "run", "lthr", 160)
    day = TODAY - timedelta(days=3)
    # A minute up a hill is no hard session.
    _did(runtime, day, "running", 60, streams={"hr": [130.0] * 3540 + [165.0] * 60})
    found = _of(runtime)["quality"]
    assert (found["value"], found["from"], found["read"]) == (0, "estimated", 1)
    assert found["seen"] == pytest.approx(1, abs=0.1)
    _did(runtime, day, "running", 60)  # and one of which nothing is known
    assert _of(runtime)["quality"] == NOTHING


def test_speed_alone_does_not_say_that_it_was_easy(runtime):
    _set(runtime, "run", "threshold_pace", 250)
    _did(runtime, TODAY, "running", 60, streams={"speed": [2.8] * 3600})
    assert _of(runtime)["quality"] == NOTHING


def test_nothing_is_written(runtime):
    _set(runtime, "run", "lthr", 160)
    _did(runtime, TODAY, "running", 60, streams={"hr": [158.0] * 3600})
    assert _of(runtime)["quality"]["value"] > 0
    with runtime.engine.connect() as conn:
        assert conn.execute(activity_zone_own.select()).all() == []


# --- thresholds -------------------------------------------------------------------------------


def test_a_stored_threshold_is_known_with_its_date(runtime):
    _set(runtime, "swim", "css", 110)
    css = _of(runtime, "swim")["thresholds"]["css"]
    assert (css["value"], css["unit"], css["from"]) == (110, "s/100m", "known")
    assert (css["basis"], css["on"]) == ("threshold", "2026-11-07")


@pytest.mark.parametrize("method", ["estimate", "device_auto"])
def test_a_threshold_nobody_measured_is_an_estimate(runtime, method):
    row = athlete_threshold.propose_threshold(
        runtime.engine, sport="bike", metric="ftp", value=230, unit="W", method=method
    )
    athlete_threshold.confirm_threshold(runtime.engine, row["id"])
    ftp = _of(runtime, "ride")["thresholds"]["ftp"]
    assert (ftp["value"], ftp["from"], ftp["method"]) == (230, "estimated", method)


@pytest.mark.parametrize(("metres", "seconds"), [(10000, 2700), (21097.5, 6300), (42195, 14400)])
def test_a_threshold_pace_is_estimated_from_a_recent_race(runtime, metres, seconds):
    day = TODAY - timedelta(days=20)
    race = {"distance_m": metres, "purpose": "race"}
    ident = _did(runtime, day, "running", seconds / 60, **race)
    found = _of(runtime)["thresholds"]
    pace = found["threshold_pace"]
    assert (pace["from"], pace["basis"], pace["activity"]) == ("estimated", "race", ident)
    assert (pace["on"], pace["distance_m"], pace["seconds"]) == (day.isoformat(), metres, seconds)
    # At that pace for an hour, the race predictions give the time of the race again.
    hour = 3600 / pace["value"] * 1000
    assert race_predictions.riegel_split(3600, hour, metres) == pytest.approx(seconds, rel=0.002)
    # A race says nothing certain about heart rate or power.
    assert found["lthr"]["from"] == found["threshold_power"]["from"] == "unknown"
    _set(runtime, "run", "threshold_pace", 280)  # what was set goes first
    pace = _of(runtime)["thresholds"]["threshold_pace"]
    assert (pace["value"], pace["from"]) == (280, "known")


def test_an_old_race_and_a_plain_run_give_no_threshold(runtime):
    old = TODAY - timedelta(days=race_predictions.WINDOW_DAYS)
    _did(runtime, old, "running", 45, distance_m=10000, purpose="race")
    _did(runtime, TODAY, "running", 60, distance_m=10000)
    assert _of(runtime)["thresholds"]["threshold_pace"]["from"] == "unknown"


# --- the week, and what to take into account --------------------------------------------------


def test_settings_and_limits_are_known_when_the_athlete_gave_them(runtime):
    _choose(
        runtime,
        sport="triathlon",
        training_days=[1, 3, 5, 6],
        hours_max=8,
        strength=False,
        preferences={"long_run_days": [6], "long_ride_days": [5]},
    )
    limits.add(runtime.engine, "No running for now", author="athlete", today=TODAY)
    found = _answers(runtime, None)
    assert found["sport"] == "triathlon"

    def setting(value: Any) -> dict[str, Any]:
        return {"value": value, "from": "known", "basis": "setting"}

    assert found["training_days"] == setting([1, 3, 5, 6])
    assert found["hours_max"] == setting(8)
    assert found["strength"] == setting(False)
    assert found["sports"]["run"]["long_days"] == setting([6])
    assert found["sports"]["ride"]["long_days"] == setting([5])
    assert "long_days" not in found["sports"]["swim"]
    (limit,) = found["limits"]["value"]
    assert (limit["text"], limit["in_force"]) == ("No running for now", True)
    assert found["limits"]["from"] == "known"


# --- the address ------------------------------------------------------------------------------


@pytest.fixture
def client(runtime, monkeypatch):
    monkeypatch.setattr(start_answers_api, "today_in", lambda zone=None: TODAY)
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


def test_the_owner_reads_the_answers(runtime, client):
    _trained(runtime)
    reply = client.get(PATH, params={"sport": "run"})
    assert reply.status_code == 200 and reply.json()["data"] == _answers(runtime)
    assert client.get(PATH, params={"sport": "chess"}).status_code == 400


RESULT = "/api/plan/threshold-from-result"


def test_a_result_gives_an_estimate_of_the_threshold_pace(runtime, client):
    def pace(metres: float, seconds: float) -> Any:
        reply = client.get(RESULT, params={"metres": metres, "seconds": seconds})
        return reply.json()["data"]["pace_s_per_km"] if reply.status_code == 200 else None

    _did(runtime, TODAY, "running", 45, distance_m=10000.0, purpose="race")
    race = race_predictions.threshold_from_race(runtime.engine, TODAY)
    assert race is not None and pace(10000, 2700) == round(race["pace_s_per_km"], 1)
    assert pace(400, 90) is None  # far too short to say anything about an hour
    assert pace(10000, 0) is None


TEST = "/api/plan/threshold-from-test"


def test_a_test_ride_and_two_swims_give_what_a_recorded_test_gives(runtime, client):
    def found(**asked: Any) -> Any:
        reply = client.get(TEST, params=asked)
        assert reply.status_code == 200
        return reply.json()["data"]["value"]

    proto = threshold_tests.protocol(runtime.engine)
    sports = _answers(runtime, "triathlon")["sports"]
    assert sports["ride"]["result"] == {"minutes": proto["ftp_minutes"]}
    swims = {"long_m": proto["css_long_m"], "short_m": proto["css_short_m"]}
    assert sports["swim"]["result"] == swims and sports["run"]["result"] == {}
    assert found(sport="ride", watts=250) == round(250 * proto["ftp_factor"])
    laps = [
        {"index": 1, "distance_m": swims["long_m"], "seconds": 450},
        {"index": 2, "distance_m": swims["short_m"], "seconds": 210},
    ]
    assert found(sport="swim", long_s=450, short_s=210) == threshold_tests.css(laps, proto)["value"]
    assert found(sport="swim", long_s=200, short_s=210) is None
    assert found(sport="swim", long_s=450) is None and found(sport="ride", watts=1) is None


@pytest.mark.parametrize(
    "path",
    [PATH, f"{RESULT}?metres=10000&seconds=2700", f"{TEST}?sport=ride&watts=250"],
)
def test_switched_off_the_address_does_not_exist(client, monkeypatch, path):
    assert client.get(path).status_code == 200
    monkeypatch.setenv(template_season.ENV, "0")
    reply, never = client.get(path), client.get("/api/plan/never-made")
    assert (reply.status_code, reply.json()) == (never.status_code, never.json())
    assert reply.status_code == 404


def test_a_share_link_never_gets_them(runtime, client):
    assert client.get(PATH).status_code == 200
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{HOST}"}))
    try:
        shared = TestClient(create_app(rt, with_mcp=False), base_url=f"https://{HOST}")
        code, _ = share.create(rt.engine, "person-a", [share.ALL], can_write=True)
        assert shared.get(f"/vibesynergy/share/{code}/api/meta").status_code == 200
        assert shared.get(f"/vibesynergy/share/{code}{PATH}").status_code == 403
    finally:
        rt.close()
