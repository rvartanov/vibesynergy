"""The day the switch of the plan templates goes on, and off again (#1182): a plan that is under
way does and says what it did, and a plan from a template lives on. ``VIBESYNERGY_SEASONS_FULL=1``
(the plan audit workflow, ``what: seasons``) lives through a season for every goal, method and
way of training; without it a few do. All names, dates and data are synthetic."""

from __future__ import annotations

import json
import os
import pickle
import re
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from season_life import IDS, Life
from sqlalchemy import func, select, text
from test_template_season import MONDAY, TODAY

from vibesynergy.core.config import load_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    best_source,
    garmin_strength,
    ical_feed,
    kb_seeds,
    plan_checks,
    plan_methods,
    plan_model,
    plan_proposals,
    plan_replan,
    plan_texts,
    template_season,
    workout_method,
    workout_model,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified

FULL = os.environ.get("VIBESYNERGY_SEASONS_FULL") == "1"
OUT = os.environ.get("VIBESYNERGY_SEASONS_OUT")
WEEKS = 14
RACE = MONDAY + timedelta(weeks=WEEKS - 1, days=6)
RUNNER = {"running": ((1, 40), (3, 45), (6, 75))}
THREE = {
    "swimming": ((0, 50), (3, 50)),
    "cycling": ((1, 80), (5, 150)),
    "running": ((2, 50), (6, 75)),
}


@pytest.fixture
def life(tmp_path, monkeypatch, env):
    """Makes athletes, each with an install of their own."""
    made: list[Runtime] = []

    def make(name: str) -> Life:
        monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / name))
        rt = Runtime.open(load_settings())
        rt.migrate()
        made.append(rt)
        return Life(rt, monkeypatch)

    yield make
    for rt in made:
        rt.close()


def _switch(monkeypatch: Any, on: bool) -> None:
    if on:
        monkeypatch.setenv(template_season.ENV, "1")
    else:
        monkeypatch.setenv(template_season.ENV, "0")


def _monday(week: int) -> date:
    return MONDAY + timedelta(weeks=week)


def _keep(name: str, found: Any) -> None:
    if OUT:
        Path(OUT).mkdir(parents=True, exist_ok=True)
        text = json.dumps(found, default=str, ensure_ascii=False, indent=1)
        (Path(OUT) / f"{name}.json").write_text(text)


def _begin(who: Life, sport: str) -> None:
    """The plan of before: made by the week calculation from the builder's settings."""
    who.trained(**(RUNNER if sport == "run" else THREE))
    who.thresholds("pace", "heart_rate")
    three = sport == "triathlon"
    ident = who.race(RACE, sport, 51.5 if three else 10)
    done = who.settings(
        goal={"race": ident},
        sport=sport,
        distance="olympic" if three else "10k",
        type="road",
        method="friel" if three else "pyramidal",
        hours_min=5 if three else 3,
        hours_max=9 if three else 5,
        strength=True,
    )
    assert done["revision"], done


def _first(who: Life, *sports: str) -> dict[str, Any]:
    """The first session still to come of a sport."""
    rows = who.sessions(who.day + timedelta(days=1), RACE + timedelta(weeks=1))
    return next(r for r in rows if r["sport"] in sports)


def _busy_week(who: Life, week: int) -> None:
    """On the Monday of ``week`` the athlete, or an AI coach, does one thing."""
    engine, data_dir = who.rt.engine, who.rt.settings.data_dir
    if week == 1:
        row = _first(who, "Run")
        there = {str(r["date"]) for r in who.sessions(who.day, who.day + timedelta(days=6))}
        days = [str(who.day + timedelta(days=n)) for n in range(1, 7)]
        free = next((d for d in days if d not in there), days[-1])
        who.ask("plan/session/move", {"session_id": row["id"], "date": free})
    elif week == 2:
        who.ask("plan/session/skip", {"session_id": _first(who, "Run")["id"]})
    elif week == 3:
        who.settings(hours_max=7)
    elif week == 4:
        who.limit("no running for 1 week")
    elif week == 5:
        who.ask("plan/agreements", {"change": {"vary": {"strength": False}}})
    elif week == 6:
        plan_proposals.propose(
            engine,
            tool="vibesynergy_plan_session_skip",
            arguments={"session_id": _first(who, "Run")["id"], "reason": "a calmer week"},
            reason="a calmer week",
            author="client:agent-a",
            author_name="agent-a",
            role="primary",
        )
    elif week == 8:
        (waits,) = who.get("inbox")["decisions"]
        who.ask(f"plan_proposals/{waits['id']}/approve", {})
    elif week == 9:
        try:
            done = plan_replan.apply(engine, data_dir, who.day, reason="a look", author="athlete")
            who.said.append((str(who.day), "replan", 200, done))
        except ValueError as exc:
            who.said.append((str(who.day), "replan", 400, str(exc)))
    elif week == 10:
        (race,) = who.races()
        day = str(RACE + timedelta(weeks=1))
        sport = who.get("plan/builder")["settings"]["sport"]
        km = 51.5 if sport == "triathlon" else 10
        body = {"name": "Made-up Race", "date": day, "priority": "A", "sport": sport}
        who.ask(f"races/{race['id']}", body | {"distance_km": km})
        who.settings(tests=False)
    elif week == 11:
        last = who.get("plan/revisions")["revisions"][0]["id"]
        who.ask(f"plan/revisions/{last}/revert", {})
    elif week == 12:
        who.settings(strength=False)
    elif week == 14:
        who.ask("plan/session/skip", {"session_id": _first(who, "Run")["id"]})
    elif week == 16:  # the race is over
        ident = who.race(who.day + timedelta(weeks=12, days=6), "run", 10)
        who.settings(goal={"race": ident}, sport="run", distance="10k", method="pyramidal")


def _share(week: int) -> float:
    return {7: 0.0, 5: 0.6}.get(week, 1.0)


# At the start, half way, with a proposal that waits, in the taper, in the race week, after it.
MOMENTS = {"begun": 1, "half": 7, "taper": 13, "race week": 14, "after": 15}
SOME = [("run", "begun"), ("run", "half")]


def test_made_up_training_outlives_the_night(life, monkeypatch):
    """Else every way of training below is the same: that of somebody who does nothing."""
    who = life("me")
    who.trained(**RUNNER)
    before = _trained_minutes(who)
    assert before > 0
    who.night()
    assert _trained_minutes(who) == before


def _trained_minutes(who: Life) -> float:
    with who.rt.engine.connect() as conn:
        total = conn.scalar(select(func.sum(activity_unified.c.moving_s)))
    return float(total or 0) / 60


@pytest.fixture(autouse=True)
def _quick_copies(monkeypatch):
    """Every read of a method copies its parsed articles, a third of the time of a season: the
    same plain tables, copied faster."""
    quick = SimpleNamespace(deepcopy=lambda found: pickle.loads(pickle.dumps(found, -1)))
    for module in (plan_methods, workout_method):
        monkeypatch.setattr(module, "copy", quick)


def _season(
    who: Life, monkeypatch: Any, sport: str, on_from: int | None
) -> Iterator[tuple[int, str]]:
    """Lives through the season, the switch on from a week on or never: per week its state."""
    _switch(monkeypatch, False)
    who.at(TODAY)
    _begin(who, sport)
    for week in range(18):
        _switch(monkeypatch, on_from is not None and week >= on_from)
        who.at(_monday(week))
        plan = who.plan()
        who.night()
        if week == on_from:
            assert who.plan() == plan  # the switch itself changes nothing
        _busy_week(who, week)
        who.night()
        who.live(_monday(week + 1), lambda row, n=week: _share(n))
        who.night()
        state = who.state()
        who.pages()
        yield week, state


BEFORE: dict[str, tuple[list[str], str]] = {}  # per sport the season without the switch, once


def _before(life: Any, monkeypatch: Any, sport: str) -> tuple[list[str], str]:
    if sport not in BEFORE:
        who = life("before")
        states = [state for _, state in _season(who, monkeypatch, sport, None)]
        BEFORE[sport] = states, _said(who)
    return BEFORE[sport]


def _said(who: Life) -> str:
    return IDS.sub("", json.dumps(who.said, sort_keys=True))


@pytest.mark.parametrize("moment", MOMENTS)
@pytest.mark.parametrize("sport", ["run", "triathlon"])
def test_a_plan_under_way_does_what_it_did(life, monkeypatch, sport, moment):
    """The same season twice, once with the switch on from a moment on: what is stored, what
    the app answers and what the athlete reads stay the same, and the night changes nothing."""
    if not FULL and (sport, moment) not in SOME:
        pytest.skip("every moment runs with VIBESYNERGY_SEASONS_FULL=1")
    states, was = _before(life, monkeypatch, sport)
    who = life("after")
    for week, state in _season(who, monkeypatch, sport, MOMENTS[moment]):
        assert states[week] == state, (week, _differ(states[week], state))
    _keep(f"switch-{sport}-{moment}", who.said)
    now = _said(who)
    assert was == now, _differ(was, now)


def _stored(who: Life) -> dict[str, list[tuple[Any, ...]]]:
    """Every row about the plan and the calendar, with its ids, versions and times."""
    from vibesynergy.store.schema import metadata

    names = [n for n in metadata.tables if n.startswith(("plan", "calendar_", "athlete_limit"))]
    with who.rt.engine.connect() as conn:
        return {
            n: [tuple(r) for r in conn.execute(text(f"select * from {n} order by rowid"))]
            for n in sorted(names)
        }


SEEN = ("today", "season", "planning", "chart", "revisions", "csv", "feed")


@pytest.mark.parametrize("plan", ["run", "triathlon", "ready-made"])
def test_the_update_that_switches_templates_on_leaves_a_plan_as_it_is(life, monkeypatch, plan):
    """A plan and settings from before the update, and the app that starts again with templates
    on by default: not a row of the plan, a setting or a page is another after the start, a
    sync and the nights. A rebuild and an undo then do what they do with the switch off."""
    after: dict[str, list[str]] = {}
    body = {"plan": "run-10k", "days": [1, 3, 5, 6], "long_day": 6}
    for switch in ("off", "on"):
        who = life(switch)
        _switch(monkeypatch, False)
        who.at(TODAY)
        if plan == "ready-made":
            assert who.ask("plan/ready/apply", body | {"lang": "en"})["revision"]
        else:
            _begin(who, plan)
        who.at(_monday(1))
        who.night()
        rows, pages = _stored(who), who.pages()
        chosen = prefs.load(who.rt.settings.data_dir)
        assert rows["plan_session"] and rows["plan_week"]
        if switch == "on":
            monkeypatch.delenv(template_season.ENV)
            assert template_season.enabled()
        kb_seeds.sync(who.rt.engine, create_only=False)
        who.client = TestClient(create_portal_app(who.rt), base_url="http://localhost")
        for _ in range(2):
            best_source.rebuild(who.rt.engine, who.rt.settings)
            who.night()
        now = _stored(who)
        assert {n for n in rows if rows[n] != now[n]} == set()
        assert prefs.load(who.rt.settings.data_dir) == chosen
        again = who.pages()
        assert {n for n in SEEN if again[n] != pages[n]} == set()
        after[switch] = []
        who.said.clear()
        where = (who.rt.engine, who.rt.settings.data_dir, who.day)
        try:
            done = plan_replan.apply(*where, reason="a look", author="athlete")
            assert done["written"]
        except ValueError as exc:
            who.said.append((str(who.day), "replan", 400, str(exc)))
        after[switch].append(who.state())
        last = who.get("plan/revisions")["revisions"][0]["id"]
        who.ask(f"plan/revisions/{last}/revert", {})
        assert who.said[-1][2] == 200
        after[switch] += [who.state(), _said(who)]
        if plan == "ready-made":
            assert not who.sessions(who.day, RACE)
            who.ask("plan/ready/preview", body)
            assert who.said.pop()[2] == (400 if switch == "on" else 200)
    for was, is_now in zip(after["off"], after["on"], strict=True):
        assert was == is_now, _differ(was, is_now)


def _differ(one: str, two: str) -> str:
    at = next((n for n, (a, b) in enumerate(zip(one, two, strict=False)) if a != b), 0)
    return f"{one[max(0, at - 200) : at + 200]}\n---\n{two[max(0, at - 200) : at + 200]}"


# --- a plan from a template -------------------------------------------------------------------

GOALS: dict[str, dict[str, Any]] = {
    "5k": {"sport": "run", "km": 5, "weeks": 12, "hours": 6},
    "10k": {"sport": "run", "km": 10, "weeks": 12, "hours": 6},
    "half": {"sport": "run", "km": 21.1, "weeks": 18, "hours": 8},
    "marathon": {"sport": "run", "km": 42.2, "weeks": 24, "hours": 10},
    "sprint": {"sport": "triathlon", "km": 25.75, "weeks": 14, "hours": 8},
    "olympic": {"sport": "triathlon", "km": 51.5, "weeks": 16, "hours": 10},
    "middle": {"sport": "triathlon", "km": 113, "weeks": 22, "hours": 13},
    "full": {"sport": "triathlon", "km": 226, "weeks": 30, "hours": 17},
}
METHODS = {"run": ("pyramidal", "polarised", "8020"), "triathlon": ("friel",)}
# Without a race: blocks of twelve weeks with a test at the end (#1226).
BLOCKS = {
    ("fit", "run"): ("stayfit",),
    ("fit", "ride"): ("stayfit",),
    ("fit", "swim"): ("stayfit",),
    ("base", "run"): ("pyramidal", "polarised", "8020"),
    ("base", "ride"): ("coggan", "friel", "pyramidal"),
    ("base", "swim"): ("css",),
}
GOALS |= {
    f"{kind} {sport}": {"sport": sport, "block": kind, "weeks": 12, "hours": 9}
    for kind, sport in BLOCKS
}
# After the others, so their cases keep the measure they are steered by.
GOALS |= {
    "15k": {"sport": "run", "km": 15, "weeks": 15, "hours": 7},
    "10mi": {"sport": "run", "km": 16.1, "weeks": 16, "hours": 7},
}
METHODS |= {f"{kind} {sport}": methods for (kind, sport), methods in BLOCKS.items()}


def _methods(goal: str) -> tuple[str, ...]:
    return METHODS[goal if "block" in GOALS[goal] else GOALS[goal]["sport"]]


WAYS = ("planned", "less", "more", "irregular", "ill", "limit")
MEASURES = (("pace",), ("heart_rate",), ("power", "pace"), ())


def _form(
    who: Life, goal: str, method: str, *, days: str = "012356", **more: Any
) -> dict[str, Any]:
    """The plan form, made directly: its answers as the page sends them."""
    g = GOALS[goal]
    race = MONDAY + timedelta(weeks=g["weeks"] - 1, days=6)
    three = g["sport"] == "triathlon"
    if block := g.get("block"):
        form = who.get("plan/form")
        (goals,) = [x for x in form["blocks"] if x["block"] == block]
        (mine,) = [x for x in goals["kinds"] if x["sport"] == g["sport"]]
        assert mine["date"] == str(race)
        ident = f"block:{block}:{g['sport']}"
    else:
        ident = who.race(race, g["sport"], g["km"])
        form = who.get("plan/form")
        (mine,) = [x for x in form["goals"] if x["id"] == ident]
    assert mine["reason"] is None, mine
    assert [m["reason"] for m in mine["methods"] if m["id"] == method] == [None], mine
    start = who.get("plan/start-answers", sport=g["sport"])
    assert start["sports"], start
    said = {
        "run": {"longest": 75, "week": 180, "quality": 15},
        "ride": {"longest": 150, "week": 240, "quality": 20},
        "swim": {"longest": 50, "week": 100, "quality": 0},
    }
    sports = ("run", "ride", "swim") if three else (g["sport"],)
    point = {"day": str(who.day), "again": form["start"], **{s: said[s] for s in sports}}
    settings = {"builder": "template", "starting_point": point, "hours_max": g["hours"]}
    answers = {
        "goal": ident,
        "method": method,
        **({} if block else {"period": "race"}),
        "days": list(days),
        "details": {"settings": {**settings, "strength": True, **more}},
    }
    found = who.ask("chat/functions/plan/settings", {"answers": answers})
    edits = [{"subject": "settings", "settings": found["settings"]}]
    seen = who.ask("plan/preview", {"edits": edits})
    assert seen["error"] is None and seen["template"]["kind"] == "template", seen
    done = who.ask("plan/changes", {"edits": edits, "token": seen["token"]})
    assert done["revision"], done
    return seen


def _doing(way: str, week: int, weeks: int, row: dict[str, Any], n: int) -> float:
    if way == "less":
        return 0.75
    if way == "more":
        return 1.25
    if way == "irregular":
        return 1.0 if (7 * week + 3 * row["date"].weekday() + n) % 5 > 1 else 0.0
    if way == "ill":
        return 0.0 if week in (weeks // 2, weeks // 2 + 1) else 1.0
    return 1.0


ODD = re.compile(r"\{\w*\}|\bNone\b|\bnan\b|undefined|<id>|Traceback")
DUTCH = re.compile(r"\b(het|een|van|niet|voor|jouw|rustig|duurloop|weken)\b", re.I)
ENGLISH = re.compile(r"\b(the|with|your|weeks|easy|without|follow)\b", re.I)


def _look(who: Life, faults: list[str], measures: tuple[str, ...]) -> None:
    """What the athlete sees this week, in both languages, and what the watch would get."""
    first, last = who.day, who.day + timedelta(days=13)
    rows = who.sessions(first, last)
    wire = who.watch(13)
    feed = who.feed("nl")
    for row in rows:
        where, kind = f"{row['date']} {row['name']}", row["sport"]
        text = plan_model.session_text(row)
        if said := ODD.search(f"{row['name']} {text}"):
            faults.append(f"text: {where}: {said}")
        if not row["name"] or not row["duration_s"]:
            faults.append(f"no name or length: {where}")
        if ical_feed.uid("session", row["id"]) not in feed:
            faults.append(f"not in the feed: {where}")
        if kind in ("Run", "Ride", "VirtualRide", "Swim"):
            parsed = workout_model.parse_intervals(text)
            if parsed.unparsed or not parsed.steps:
                faults.append(f"steps: {where}")
                continue
            if row["id"] not in wire and not any(row["id"] in str(k) for k in wire):
                sent = any(w["date"] == row["date"] for w in wire.values())
                faults.append(f"not for the watch{' (a brick?)' if sent else ''}: {where}")
            # A swim is in metres: its minutes follow from the pace, not from the steps.
            total = 0 if kind == "Swim" else workout_model.total_seconds(parsed.steps)
            if total and abs(total - row["duration_s"]) > 0.1 * row["duration_s"] + 60:
                faults.append(f"length {total} is not {row['duration_s']}: {where}")
            body = json.dumps(wire.get(row["id"]), default=str)
            aimed = re.search(r"(power|heart\.rate|pace|speed)\.zone", body)
            if row["id"] in wire and kind == "Run" and measures and not aimed:
                faults.append(f"no target on the watch: {where}")
        elif garmin_strength.parse_block(text) is None:
            faults.append(f"no exercises: {where}")
    for lang, wrong in (("en", DUTCH), ("nl", ENGLISH)):
        for item in who.get("inbox", lang=lang)["notices"]:
            if lang == "nl" and wrong.search(str(item.get("text") or "")):
                faults.append(f"{lang}: {item}")
    who.pages()


def _lives(who: Life, goal: str, method: str, way: str, measures: tuple[str, ...]) -> dict:
    weeks = GOALS[goal]["weeks"]
    faults: list[str] = []
    who.trained(**(RUNNER if GOALS[goal]["sport"] == "run" else THREE))
    who.thresholds(*measures)
    seen = _form(who, goal, method)
    log: list[dict[str, Any]] = [{"week": -1, "outlook": seen["template"]["outlook"]}]
    for week in range(weeks + 1):
        who.at(_monday(week))
        plan = who.plan()
        who.night()
        if who.plan() != plan:
            faults.append(f"{who.day}: the night changed the plan")
        line: dict[str, Any] = {"week": week}
        if way == "limit" and week == weeks // 2:
            who.limit("no running for 2 weeks")
            line["limit"] = who.said[-1][3].get("data", {}).get("plan")
        if week < weeks - 1 and week % 2:  # as an athlete who asks for a new look
            line["replan"] = _replan(who)
            if line["replan"].get("no") and not line["replan"]["nl"]:
                faults.append(f"refused without what does work: {line['replan']['no']}")
        box = who.get("inbox")
        line["notices"] = [x["kind"] for x in box["notices"]]
        line["decisions"] = [x.get("why") or x["kind"] for x in box["decisions"]]
        rows = who.sessions(who.day, who.day + timedelta(days=6))
        line["hours"] = round(sum(r["duration_s"] or 0 for r in rows) / 3600, 1)
        log.append(line)
        _look(who, faults, measures)
        line["done_h"] = round(_trained_minutes(who) / 60, 1)
        n = iter(range(1000))
        who.live(_monday(week + 1), lambda r, w=week, n=n: _doing(way, w, weeks, r, next(n)))
    return {"faults": faults, "log": log}


def _replan(who: Life) -> Any:
    try:
        done = plan_replan.apply(
            who.rt.engine, who.rt.settings.data_dir, who.day, reason="a look", author="athlete"
        )
    except ValueError as exc:
        said = getattr(exc, "said", None)
        return {"no": str(exc), "nl": said("nl") if said else None}
    return {"counts": done["counts"], "warnings": done["warnings"]}


def _cases() -> list[tuple[str, str, str, tuple[str, ...]]]:
    out = []
    for g, goal in enumerate(GOALS):
        for m, method in enumerate(_methods(goal)):
            for w, way in enumerate(WAYS):
                out.append((goal, method, way, MEASURES[(g + m + w) % len(MEASURES)]))
    if FULL:
        return out
    some = [c for c in out if c[0] == "10k" and c[1] == "pyramidal"][-2:]
    return some + [c for c in out if c[:3] == ("fit ride", "stayfit", "ill")]


@pytest.mark.parametrize(
    ("goal", "method", "way", "measures"),
    [pytest.param(*c, id=f"{c[0]}-{c[1]}-{c[2]}-{'+'.join(c[3]) or 'feel'}") for c in _cases()],
)
def test_a_whole_season_from_the_form(life, monkeypatch, goal, method, way, measures):
    _switch(monkeypatch, True)
    found = _lives(life("me"), goal, method, way, measures)
    _keep(f"{goal}-{method}-{way}-{'+'.join(measures) or 'feel'}", found)
    kinds = sorted({re.sub(r"\d{4}-\d\d-\d\d", "", f) for f in found["faults"]})
    assert not kinds, "\n".join(kinds[:25])


@pytest.mark.parametrize("way", WAYS if FULL else ["planned"])
@pytest.mark.parametrize("method", METHODS["run"] if FULL else ["pyramidal"])
def test_a_marathon_that_a_holiday_makes_tight_lives_through_its_season(
    life, monkeypatch, method, way
):
    """Made under the usual line and called tight (#1237): the nights leave it, a new look is
    never refused because it is under that line, and nothing says that it reaches the goal."""
    _switch(monkeypatch, True)
    who = life("me")
    who.at(TODAY)
    race = MONDAY + timedelta(weeks=GOALS["marathon"]["weeks"] - 1, days=6)
    first = race - timedelta(weeks=13, days=6)
    away = {"kind": "unavailable", "date": str(first), "end_date": str(first + timedelta(days=13))}
    who.ask("races", {"name": "Made-up holiday", **away})
    assert who.said[-1][2] == 200, who.said[-1]
    found = _lives(who, "marathon", method, way, ("pace",))
    _keep(f"marathon-holiday-{method}-{way}", found)
    outlook = found["log"][0]["outlook"]
    assert outlook["state"] == "tight" and "door je vakantie" in outlook["text"], outlook
    assert not found["faults"], "\n".join(found["faults"][:25])
    if way == "planned":
        looks = [line["replan"] for line in found["log"] if line.get("replan")]
        assert looks and not [look["no"] for look in looks if look.get("no")]


# --- off again -------------------------------------------------------------------------------


def test_a_plan_from_a_template_lives_on_when_the_switch_goes_off(life, monkeypatch):
    _switch(monkeypatch, True)
    who = life("me")
    who.trained(**RUNNER)
    who.thresholds("pace", "heart_rate")
    _form(who, "10k", "pyramidal")
    for week in range(4):
        who.at(_monday(week))
        who.live(_monday(week + 1), lambda row: 1.0)
    plan = who.plan()
    _switch(monkeypatch, False)
    who.night()
    who.pages()
    assert who.plan() == plan  # it stays, session for session
    assert all(r["workout"].get("steps") for r in who.sessions(who.day, _monday(12)))
    watch = who.watch()
    run = _first(who, "Run")
    assert run["id"] in watch
    there = {r["date"] for r in who.sessions(who.day, who.day + timedelta(days=6))}
    free = next(d for n in range(1, 7) if (d := who.day + timedelta(days=n)) not in there)
    who.ask("plan/session/move", {"session_id": run["id"], "date": str(free)})
    who.ask("plan/session/skip", {"session_id": _first(who, "Run")["id"]})
    assert [s for *_x, s, _a in who.said if s >= 400] == []
    who.night()
    _switch(monkeypatch, True)
    now = who.plan()
    who.night()
    assert who.plan() == now
    assert template_season.in_use(who.rt.engine)


def test_with_the_switch_off_a_plan_says_that_the_weeks_are_calculated_from_now_on(
    life, monkeypatch
):
    """A changed setting makes the plan again without a template, which nobody asked for: the
    revision says so, once, and undoing it gives the plan back."""
    _switch(monkeypatch, True)
    who = life("me")
    who.trained(**RUNNER)
    who.thresholds("pace", "heart_rate")
    _form(who, "10k", "pyramidal")
    who.live(_monday(2), lambda row: 1.0)
    plan = who.plan()
    _switch(monkeypatch, False)
    done = who.settings(hours_max=5)
    assert [f["kind"] for f in done["flags"]].count("template_off") == 1, done["flags"]
    assert who.plan() != plan
    (newest, *_older) = who.get("plan/revisions")["revisions"]
    (said,) = [f for f in newest["flags"] if f["kind"] == "template_off"]
    assert "week calculation" in (plan_texts.text(said, "en") or "")
    assert "weekberekening" in (plan_texts.text(said, "nl") or "")
    again = who.settings(strength=False)
    assert "template_off" not in [f["kind"] for f in again["flags"]]
    for revision in (again["revision"], done["revision"]):
        who.ask(f"plan/revisions/{revision}/revert", {})
    now = {r["id"]: r for r in who.plan() if r["status"] == "planned"}
    assert now == {r["id"]: r for r in plan if r["status"] == "planned"}


@pytest.mark.parametrize("asks", ["a replan", "a setting"])
def test_a_template_plan_that_has_not_begun_is_not_made_again_by_the_weeks(life, monkeypatch, asks):
    """Made on a Wednesday for next Monday: what a template cannot hold is refused with its
    reason, as in a plan that has begun, instead of another plan without a word."""
    _switch(monkeypatch, True)
    who = life("me")
    who.trained(**RUNNER)
    who.thresholds("pace", "heart_rate")
    _form(who, "10k", "pyramidal")
    plan = who.plan()
    # Whatever a template cannot hold, so the test does not lean on today's list of it.
    monkeypatch.setattr(template_season, "_unfit", lambda *_a: [template_season.EVENTS])
    if asks == "a setting":
        done = who.settings(hours_max=7)
        assert done["code"] == "template_stays" and "event" in done["error"], done
    else:
        assert "event" in _replan(who)["no"]
    assert who.plan() == plan
    assert template_season.in_use(who.rt.engine)


DAYS = {"six": "012356", "four": "1356", "seven": "0123456"}
EVERY = [(g, m) for g in GOALS for m in _methods(g)]


@pytest.mark.parametrize("days", DAYS if FULL else ["six"])
@pytest.mark.parametrize(("goal", "method"), EVERY)
def test_the_plan_check_does_not_call_a_sound_template_plan_a_problem(
    life, monkeypatch, goal, method, days
):
    """What an AI coach reads about a new plan from a template: no weeks to repair because the
    season method would have laid them out otherwise, and which rules were not read."""
    _switch(monkeypatch, True)
    who = life("me")
    who.trained(**(RUNNER if GOALS[goal]["sport"] == "run" else THREE))
    who.thresholds("pace", "heart_rate")
    _form(who, goal, method, days=DAYS[days])
    race = MONDAY + timedelta(weeks=12, days=-1)
    if "block" in GOALS[goal]:
        last = who.sessions(race - timedelta(days=6), race + timedelta(weeks=4))
        assert [s for s in last if "test" in s["name"].lower()], [s["name"] for s in last]
        assert max(s["date"] for s in last) <= race  # nothing follows by itself
    found = plan_checks.check(who.rt.engine, who.rt.settings.data_dir)
    assert [(x["id"], x["where"].get("date"), x["seen"]) for x in found["findings"]] == []
    (named,) = [x for x in found["not_checked"] if "season.taper" in x["ids"]]
    assert "plan template" in named["why"]["en"] and "schemasjabloon" in named["why"]["nl"]
    assert set(plan_checks.ANY_BUILDER) <= set(found["checked"])
    assert "season.taper" not in found["checked"]
    assert found["coverage"]["not_checked"] >= len(named["ids"])


def _hard_ones(who: Life) -> list[dict[str, Any]]:
    """The key sessions of a template's plan that are still to come."""
    rows = who.sessions(who.day + timedelta(days=1), who.day + timedelta(weeks=60))
    made = [(r, r["workout"]["template"].get(template_season.MEASURED) or {}) for r in rows]
    return [r for r, how in made if how.get("role") == "key"]


@pytest.mark.parametrize(("goal", "method"), [("10k", "pyramidal"), ("olympic", "friel")])
def test_the_plan_check_sees_what_a_move_breaks_in_a_template_plan(life, monkeypatch, goal, method):
    """Whatever made the plan: two hard sessions on a day, on two days in a row, or one the day
    before the race or next to another race. The move itself is the athlete's, and stands."""
    _switch(monkeypatch, True)
    who = life("me")
    who.trained(**(RUNNER if GOALS[goal]["sport"] == "run" else THREE))
    who.thresholds("pace", "heart_rate")
    _form(who, goal, method)
    one, other = _hard_ones(who)[:2]

    def seen(day: date) -> dict[str, dict[str, Any]]:
        who.ask("plan/session/move", {"session_id": other["id"], "date": str(day)})
        assert who.said[-1][2] == 200, who.said[-1]
        found = plan_checks.check(who.rt.engine, who.rt.settings.data_dir)["findings"]
        return {x["id"]: x for x in found}

    found = seen(one["date"])
    assert found["day.one_hard"]["where"]["date"] == str(one["date"])
    assert "2 hard sessions" in found["day.one_hard"]["found"]["en"]
    found = seen(one["date"] + timedelta(days=1))
    assert "day.one_hard" not in found
    assert found["hard.spacing"]["rests_on"]["value"] == 48
    (race,) = who.races()
    found = seen(date.fromisoformat(race["date"]) - timedelta(days=1))
    assert found["hard.before_race"]["where"]["session_id"] == other["id"]
    assert seen(other["date"]) == {}
    body = {"name": "Small Made-up Race", "sport": "run", "priority": "C", "distance_km": 5}
    who.ask("races", body | {"date": str(one["date"] + timedelta(days=1))})
    found = plan_checks.check(who.rt.engine, who.rt.settings.data_dir)["findings"]
    near = [x["where"].get("session_id") for x in found if x["id"] == "race.easy_days"]
    assert one["id"] in near
