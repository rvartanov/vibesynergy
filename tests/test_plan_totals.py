"""Every total of a week of a plan the week calculation made (not from a template): the month
heading, the week bar, the chart and the list of a preview count strength once, whether it is
within the running goal or named apart (#1239). All names, dates and data are synthetic."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from season_life import Life
from sqlalchemy import select
from test_template_season import MONDAY

from vibesynergy.query import plan_model, plan_revision, template_season
from vibesynergy.store.schema import plan_target, plan_week

ROOT = Path(__file__).resolve().parents[1]
WEEKS = 15
COACH_S = 5400


@pytest.fixture(params=["0", "1"], ids=["switch-off", "switch-on"])
def who(request, runtime, monkeypatch):
    monkeypatch.setenv(template_season.ENV, request.param)
    life = Life(runtime, monkeypatch)
    life.trained(running=((1, 40), (3, 45), (6, 75)))
    race = life.race(MONDAY + timedelta(weeks=WEEKS - 1, days=6), "run", 10)
    _set(
        life,
        goal={"race": race},
        sport="run",
        distance="10k",
        type="road",
        method="pyramidal",
        training_days=[1, 3, 5, 6],
        hours_min=3,
        hours_max=6,
        strength=True,
    )
    made = template_season.stored(runtime.engine, life.plan_id())
    assert (made or {}).get("kind") != template_season.TEMPLATE
    return life


def _set(who: Life, **settings: Any) -> dict[str, Any]:
    """Change settings as the page does; what its preview showed."""
    edits = [{"subject": "settings", "settings": settings}]
    seen = who.ask("plan/preview", {"edits": edits})
    done = who.ask("plan/changes", {"edits": edits, "token": seen["token"]})
    assert done["revision"], done
    return seen


def _stored(who: Life) -> dict[str, dict[str, dict[str, float]]]:
    """Per Monday the stored hours and goals (minutes) and the planned sessions (minutes)."""
    out: dict[str, Any] = defaultdict(lambda: {"hours": {}, "goals": {}, "took": {}, "n": 0})
    with who.rt.engine.connect() as conn:
        monday = {}
        for r in conn.execute(select(plan_week).where(plan_week.c.plan_id == who.plan_id())):
            monday[r.n] = str(r.monday)
            out[str(r.monday)].update(n=r.n, hours={k: 60 * v for k, v in (r.hours or {}).items()})
        for r in conn.execute(select(plan_target).where(plan_target.c.plan_id == who.plan_id())):
            out[monday[r.week]]["goals"][r.sport] = (r.time_s or 0) / 60
    for s in who.sessions(MONDAY, MONDAY + timedelta(weeks=WEEKS)):
        start = str(s["date"] - timedelta(days=s["date"].weekday()))
        sport = "strength" if s["sport"] == "WeightTraining" else s["sport"].lower()
        took = out[start]["took"]
        took[sport] = took.get(sport, 0) + (s["duration_s"] or 0) / 60
    return dict(out)


def _shown(who: Life, seen: dict[str, Any] | None = None) -> dict[str, dict[str, float]]:
    """Per total the minutes of each week, as the athlete reads them."""
    last = MONDAY + timedelta(weeks=WEEKS) - timedelta(days=1)
    bar: dict[str, float] = {}
    day = MONDAY
    while day < last:  # the calendar answers a limited number of days
        end = min(day + timedelta(days=55), last)
        found = who.get("schedule", start=str(day), end=str(end))
        bar |= {k: v / 60 for k, v in found["week_goal_s"].items() if k >= str(MONDAY)}
        day = end + timedelta(days=1)
    out = {
        "calendar": bar,
        "chart": {
            w["start"]: sum(x["s"] or 0 for x in w["planned"].values()) / 60
            for w in who.get("season-chart")["weeks"]
            if w["planned"]
        },
        "progress": {
            start: who.get("schedule/progress", week=start)["totals"]["goal_s"] / 60
            for start in bar
        },
    }
    if seen is not None:
        out["preview chart"] = {
            w["start"]: sum(x["s"] or 0 for x in w["planned"].values()) / 60
            for w in seen["chart"]["weeks"]
            if w["planned"]
        }
        out["preview list"] = {
            w["monday"]: 60 * w["after"]["hours"] for w in seen["weeks"] if w["after"]
        }
    return out


def _agree(shown: dict[str, dict[str, float]], meant: dict[str, float]) -> None:
    for name, weeks in shown.items():
        # The list names only the weeks whose own hours or phase change.
        assert len(weeks) > 5 or name == "preview list", name
        wrong = {k: (v, meant[k]) for k, v in weeks.items() if k in meant and abs(v - meant[k]) > 1}
        assert not wrong, (name, wrong)


def _raw(who: Life) -> dict[str, float]:
    """The week's hours as the plan stores them: they have the strength in them."""
    return {k: sum(w["hours"].values()) for k, w in _stored(who).items()}


def test_strength_within_the_running_goal_counts_once(who):
    weeks = _stored(who)
    assert all("strength" not in w["hours"] for w in weeks.values())
    assert sum("strength" in w["took"] for w in weeks.values()) > 8
    _agree(_shown(who), _raw(who))
    seen = _set(who, hours_max=5)
    assert any(w["after"] for w in seen["weeks"])
    _agree(_shown(who, seen), _raw(who))
    # Per sport too: running has its own time, strength its own.
    chart = who.get("season-chart")["weeks"]
    first = next(w for w in chart if w["start"] == str(MONDAY))
    week = _stored(who)[first["start"]]
    assert first["planned"]["strength"]["s"] / 60 == pytest.approx(week["took"]["strength"], abs=1)
    assert first["planned"]["run"]["s"] / 60 == pytest.approx(
        week["hours"]["run"] - week["took"]["strength"], abs=1
    )


def test_strength_comes_on_top_of_hours_for_the_endurance_sports_only(who):
    """The athlete chose what the hours cover: then the running goal is running alone."""
    seen = _set(who, hours_covers="endurance")
    weeks = _stored(who)
    meant = {k: sum(w["hours"].values()) + w["took"].get("strength", 0) for k, w in weeks.items()}
    assert meant != _raw(who)
    _agree(_shown(who, seen), meant)


def test_core_and_mobility_come_on_top_of_the_hours(who):
    seen = _set(who, core={"on": True}, mobility={"on": True})
    light: dict[str, float] = defaultdict(float)
    for s in who.sessions(MONDAY, MONDAY + timedelta(weeks=WEEKS)):
        if s["slot"] == "core" or s["sport"] == "Yoga":
            light[str(s["date"] - timedelta(days=s["date"].weekday()))] += s["duration_s"] / 60
    assert sum(light.values()) > 0
    _agree(_shown(who, seen), {k: v + light[k] for k, v in _raw(who).items()})


def test_a_strength_workout_added_by_hand_comes_on_top(who):
    start = MONDAY + timedelta(weeks=2)
    before = _shown(who)["calendar"][str(start)]
    text = '[garmin]\nDEAD_BUG sets=2 reps=10 rest=45s "Dead bug"\n\n- 30m free'
    plan_model.set_session(
        who.rt.engine,
        session_id="made-up-extra",
        day=start + timedelta(days=4),
        name="Made-up strength",
        sport="WeightTraining",
        description=text,
        reason="an extra one",
        author="portal",
    )
    (extra,) = [
        s["duration_s"] / 60
        for s in who.sessions(start, start + timedelta(days=6))
        if s["id"] == "made-up-extra"
    ]
    assert extra > 0
    for name, weeks in _shown(who).items():
        assert weeks[str(start)] == pytest.approx(before + extra, abs=1), name


def test_without_strength_every_total_is_the_running_goal(who):
    seen = _set(who, strength=False)
    weeks = _stored(who)
    assert not any("strength" in {**w["took"], **w["goals"]} for w in weeks.values())
    _agree(_shown(who, seen), _raw(who))


def _coach_sets(who: Life, n: int) -> None:
    plan_model.set_week(
        who.rt.engine,
        week=n,
        reason="more strength this week",
        author="client:agent-a",
        hours={"run": 2, "strength": 1.5},
        targets={"run": {"time_s": 7200}, "strength": {"time_s": COACH_S}},
    )


def test_a_goal_the_ai_coach_set_stays_and_counts_once(who):
    start = str(MONDAY + timedelta(weeks=3))
    _coach_sets(who, int(_stored(who)[start]["n"]))
    meant = {**_raw(who), start: 210.0}
    _agree(_shown(who), meant)
    seen = _set(who, hours_max=5.5)
    week = _stored(who)[start]
    assert week["goals"]["strength"] == COACH_S / 60
    own = week["hours"]["run"] - week["took"].get("strength", 0)
    _agree(_shown(who, seen), {**_raw(who), start: own + COACH_S / 60})
    seen = _set(who, strength=False)  # switched off: now it goes
    assert "strength" not in _stored(who)[start]["goals"]
    _agree(_shown(who, seen), _raw(who))


def test_a_goal_set_for_a_sport_without_a_workout_counts(who):
    start = str(MONDAY + timedelta(weeks=3))
    plan_model.set_target(
        who.rt.engine,
        week=int(_stored(who)[start]["n"]),
        sport="swim",
        time_s=3600,
        reason="a swim beside it",
        author="client:agent-a",
    )
    meant = _raw(who)
    _agree(_shown(who), {**meant, start: meant[start] + 60})
    seen = _set(who, hours_max=5.5)
    meant = _raw(who)
    _agree(_shown(who, seen), {**meant, start: meant[start] + 60})


def test_goals_an_earlier_version_left_behind_count_nowhere(who):
    """It kept the strength goals when strength was switched off."""
    _set(who, strength=False)
    weeks = _stored(who)
    with who.rt.engine.begin() as conn:
        version = conn.execute(select(plan_target.c.version)).scalars().first()
        for w in weeks.values():
            conn.execute(
                plan_target.insert().values(
                    plan_id=who.plan_id(),
                    week=w["n"],
                    sport="strength",
                    time_s=5400,
                    version=version,
                )
            )
    _agree(_shown(who), _raw(who))
    seen = _set(who, training_days=[1, 3, 6])
    _agree(_shown(who, seen), _raw(who))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_month_heading_says_the_weeks_planned_time(who):
    start = str(MONDAY)
    found = who.get("schedule", start=start, end=str(MONDAY + timedelta(days=6)))
    page = ROOT / "src/vibesynergy/portal/static/js/pages/schedule.js"
    script = (
        f"const {{ weekSummaryHtml }} = await import({json.dumps(page.as_uri())});"
        f"console.log(weekSummaryHtml({json.dumps(start)}, {json.dumps(found)}));"
    )
    said = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    minutes = round(_raw(who)[start])
    assert f"{minutes // 60}:{minutes % 60:02d}" in said or f"{minutes // 60} h" in said, said


def _own(who: Life, start: str) -> tuple[float, float]:
    """The run minutes of a week in the chart, and the week's own total there."""
    week = next(w for w in who.get("season-chart")["weeks"] if w["start"] == start)
    return week["planned"]["run"]["s"] / 60, sum(x["s"] or 0 for x in week["planned"].values()) / 60


def _strength(who: Life, start: date) -> list[dict[str, Any]]:
    rows = who.sessions(start, start + timedelta(days=6))
    return [s for s in rows if s["sport"] == "WeightTraining" and s["slot"] != "core"]


def _shorten(who: Life, one: dict[str, Any], sets: int, stamp: Any = None) -> float:
    """Set a strength workout to a few sets by hand; its minutes then."""
    plan_model.set_session(
        who.rt.engine,
        session_id=one["id"],
        day=one["date"],
        name=one["name"],
        sport=one["sport"],
        description=f'[garmin]\nDEAD_BUG sets={sets} reps=10 rest=45s "Dead bug"',
        template=stamp,
        reason="a short one",
        author="portal",
    )
    start = one["date"] - timedelta(days=one["date"].weekday())
    return next(s["duration_s"] for s in _strength(who, start) if s["id"] == one["id"]) / 60


@pytest.mark.parametrize("change", ["move", "skip", "shorten"])
def test_a_strength_workout_changed_by_hand_leaves_the_run_as_it_was(who, change):
    """The strength within the running goal is that of the plan, not of the workouts there are
    now: only the strength of the week changes."""
    days = [MONDAY + timedelta(weeks=n) for n in range(1, 6)]
    here = next(d for d in days if _strength(who, d) and _strength(who, d + timedelta(weeks=1)))
    there = here + timedelta(weeks=1)
    before = {d: _own(who, str(d)) for d in (here, there)}
    (one, *_) = _strength(who, here)
    minutes, added = one["duration_s"] / 60, 0.0
    if change == "move":
        to = str(one["date"] + timedelta(weeks=1))
        who.ask("plan/session/move", {"session_id": one["id"], "date": to})
        added = minutes
    elif change == "skip":
        who.ask("plan/session/skip", {"session_id": one["id"]})
    else:
        _shorten(who, one, 2)
        now = sum(s["duration_s"] for s in _strength(who, here) if s["id"] == one["id"]) / 60
        assert now < minutes
        minutes -= now
    after = {d: _own(who, str(d)) for d in (here, there)}
    assert after[here] == pytest.approx((before[here][0], before[here][1] - minutes), abs=1)
    assert after[there] == pytest.approx((before[there][0], before[there][1] + added), abs=1)
    meant = {str(d): total for d, (_, total) in after.items()}
    for name, weeks in _shown(who).items():
        for start, total in meant.items():
            assert weeks[start] == pytest.approx(total, abs=1), name


def test_a_moved_strength_workout_skipped_after_a_rebuild_leaves_the_runs_as_they_were(who):
    """The goals written after the move have the workout in its new week, so that is the week
    whose strength a skip changes; the week it came from stays too."""
    hours = _raw(who)
    days = [MONDAY + timedelta(weeks=n) for n in range(1, WEEKS - 2)]
    here = next(
        d
        for d in days
        if all(hours[str(x)] > 200 and _strength(who, x) for x in (d, d + timedelta(weeks=1)))
    )
    there = here + timedelta(weeks=1)
    (one, *_) = _strength(who, here)
    to = str(one["date"] + timedelta(weeks=1))
    who.ask("plan/session/move", {"session_id": one["id"], "date": to})
    was = _stored(who)
    _set(who, hours_min=2, hours_max=3)
    weeks = _stored(who)
    assert all(weeks[str(d)]["goals"] != was[str(d)]["goals"] for d in (here, there))
    assert one["id"] in {s["id"] for s in _strength(who, there)}
    before = {d: _own(who, str(d)) for d in (here, there)}
    who.ask("plan/session/skip", {"session_id": one["id"]})
    after = {d: _own(who, str(d)) for d in (here, there)}
    assert after[here] == pytest.approx(before[here], abs=1)
    less = before[there][1] - one["duration_s"] / 60
    assert after[there] == pytest.approx((before[there][0], less), abs=1)


@pytest.mark.parametrize("stamped", [True, False])
def test_a_strength_workout_shortened_before_and_after_a_rebuild_leaves_the_run(who, stamped):
    """The goals are written with the workout at its first new length, as the builder's or as the
    athlete's own; the second change takes only strength away."""
    hours = _raw(who)
    days = [MONDAY + timedelta(weeks=n) for n in range(1, WEEKS - 2)]
    here = next(d for d in days if hours[str(d)] > 200 and _strength(who, d))
    (one, *_) = _strength(who, here)
    stamp = one["workout"]["template"] if stamped else None
    first = _shorten(who, one, 9, stamp)
    was = _stored(who)[str(here)]["goals"]
    _set(who, hours_min=2, hours_max=3)
    assert _stored(who)[str(here)]["goals"] != was
    run, total = _own(who, str(here))
    second = _shorten(who, one, 2, stamp)
    assert second < first < one["duration_s"] / 60
    assert _own(who, str(here)) == pytest.approx((run, total - first + second), abs=1)


def test_a_strength_workout_the_coach_tuned_after_a_change_by_hand_leaves_the_run(who):
    """Shortened by hand, then set again by the AI coach's fine-tuning with new goals: a skip
    takes away the strength the coach left, not that of the older change."""
    hours = _raw(who)
    days = [MONDAY + timedelta(weeks=n) for n in range(1, WEEKS - 2)]
    here = next(d for d in days if hours[str(d)] > 200 and _strength(who, d))
    (one, *_) = _strength(who, here)
    first = _shorten(who, one, 9, one["workout"]["template"])
    item = {k: one[k] for k in ("id", "date", "name", "sport", "slot")}
    item |= {"description": '[garmin]\nDEAD_BUG sets=2 reps=10 rest=45s "Dead bug"'}
    goal = {"monday": here, "sport": "run", "time_s": 3 * 3600}
    plan_revision.amend(
        who.rt.engine,
        who.get("plan/revisions")["revisions"][0]["id"],
        today=who.day,
        horizon_end=who.day + timedelta(days=14),
        sessions=[item | {"template": one["workout"]["template"]}],
        targets=[goal],
        reason="an easier week",
        author="client:agent-a",
    )
    (mine,) = [s for s in _strength(who, here) if s["id"] == one["id"]]
    second = mine["duration_s"] / 60
    assert second < first
    run, total = _own(who, str(here))
    who.ask("plan/session/skip", {"session_id": one["id"]})
    assert _own(who, str(here)) == pytest.approx((run, total - second), abs=1)
