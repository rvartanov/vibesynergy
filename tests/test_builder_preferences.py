"""#270, #335: day preferences in the plan builder.

Since #335 only the swim days, the long run and long ride days and at most sessions a day
are used; the other choices of before are kept in the stored settings but ignored, named
until the next save leaves them out. Every preference is soft: the season follows it when
the method's spacing and hard-day rules, the rest days and the fixed moments allow;
otherwise the nearest day that fits, named in the notes (the preview and the revision
entry). A fixed moment wins. Every day preference is several weekdays or none ("Geen
voorkeur"). The KB is the seed method articles with a synthetic [limits] table
(``test_plan_complete``); the settings are made up."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from test_coach_runner import KEY
from test_plan_complete import _draft, _season_kb, _settings
from test_plan_methods import _method_kb, _workout_kb
from test_plan_preview import _mcp, _season

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_preferences
from vibesynergy.runtime import Runtime


@pytest.fixture
def friel(runtime):
    """The seed Friel method with synthetic session limits (as ``test_plan_complete``)."""
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _season_kb(runtime)
    return runtime


@pytest.fixture
def rt(runtime):
    """The runner on, with the replan task (as ``test_plan_preview``)."""
    opened = Runtime.open(replace(runtime.settings, coach_runner={"replan": True}))
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _weekday(s: dict[str, Any]) -> int:
    return date.fromisoformat(s["date"]).weekday()


def _role(week: dict[str, Any], sport: str, role: str) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == sport and s.get("role") == role]


def _texts(season: dict[str, Any], kind: str) -> list[str]:
    return [n["text"] for n in season["notes"] if n.get("kind") == kind]


def _load(season: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    return [w for w in season["weeks"] if w["phase"] == phase and w["kind"] == "load"]


def test_preferences_are_checked_and_no_preference_is_not_stored() -> None:
    out = plan_builder.validate(
        {
            "preferences": {
                "long_run_days": [6, 5, 5],
                "swim_days": [],
                "long_ride_days": None,
                "max_per_day": 2,
            }
        }
    )
    assert out["preferences"] == {"long_run_days": [5, 6], "max_per_day": 2}
    for bad in (
        {"long_run_days": [7]},
        {"long_run_days": "sat"},
        {"max_per_day": 0},
        {"longest": "sunday"},
        {"favourite_day": [1]},
        {"key_time": ["noon"]},  # an unused choice still reads only in its old shape
    ):
        with pytest.raises(ValueError, match="preferences"):
            plan_builder.validate({"preferences": bad})


def test_choices_no_longer_used_stay_stored_but_the_builder_ignores_them() -> None:
    """#335: a stored key day, easy day or time of day still reads (nothing is lost on its
    own), but ``stored`` (what the builder uses) leaves it out and ``unused`` names it."""
    old = {
        "long_run_days": [6],
        "run_days": [1, 3],
        "key_run_days": [1],
        "easy_days": [4],
        "brick_days": [5],
        "key_time": "morning",
        "hard_days": [2],
    }
    checked = plan_builder.validate({"preferences": old})["preferences"]
    assert checked["key_time"] == ["morning"] and checked["easy_days"] == [4]
    assert plan_preferences.stored({"sport": "run", "preferences": checked}) == {
        "long_run_days": [6]
    }
    assert plan_preferences.unused(checked) == [
        "run_days",
        "brick_days",
        "key_run_days",
        "easy_days",
        "hard_days",
        "key_time",
    ]
    assert plan_preferences.unused({"long_run_days": [6], "easy_days": []}) == []


def test_a_long_run_on_saturday_where_the_rules_allow_else_the_nearest_day(friel) -> None:
    """Base weeks: Saturday is free for running, so the long run goes there. Build weeks:
    the brick run is on Saturday and two runs a day are off, so the long run stays on the
    nearest day that fits (Sunday) and the notes say why."""
    _settings(friel, fixed=[], preferences={"long_run_days": [5]})
    season = _draft(friel)
    base, build = _load(season, "base"), _load(season, "build")
    assert base and build
    for w in base:
        (long,) = _role(w, "run", "long")
        assert _weekday(long) == 5, (w["start"], long["date"])
    for w in build:
        (long,) = _role(w, "run", "long")
        assert _weekday(long) == 6, (w["start"], long["date"])
        (brick,) = _role(w, "run", "brick")
        assert _weekday(brick) == 5
    (summary,) = _texts(season, "preferences")
    assert "lange duurloop op za" in summary
    missed = _texts(season, "preference")
    assert any(
        "Voorkeur niet gehaald: lange duurloop op za" in t
        and "een andere sessie van die sport op die dag" in t
        and "die weken op zo" in t
        for t in missed
    ), missed
    starts = next(n["weeks"] for n in season["notes"] if n.get("preference") == "long_run_days")
    assert {w["start"] for w in build} <= set(starts)
    assert not {w["start"] for w in base} & set(starts)


def test_swim_days_restrict_the_swims(friel) -> None:
    # The olympic distance: two swims a week (the long course has three since #285).
    _settings(friel, fixed=[], distance="olympic", preferences={"swim_days": [0, 4]})
    season = _draft(friel)
    swims = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "swim"]
    assert swims
    assert {_weekday(s) for s in swims} <= {0, 4}, sorted({_weekday(s) for s in swims})
    (summary,) = _texts(season, "preferences")
    assert "zwemmen op ma of vr: alle" in summary, summary


def test_several_days_or_no_preference(friel) -> None:
    """Saturday or Sunday: every long run on one of them. No preference: the method's day."""
    _settings(friel, fixed=[], preferences={"long_run_days": [5, 6]})
    season = _draft(friel)
    longs = [s for w in season["weeks"] for s in _role(w, "run", "long")]
    assert longs and {_weekday(s) for s in longs} <= {5, 6}
    assert not _texts(season, "preference")
    _settings(friel, fixed=[], preferences={"long_run_days": []})
    plain = _draft(friel)
    assert not _texts(plain, "preferences")
    assert {_weekday(s) for w in plain["weeks"] for s in _role(w, "run", "long")} == {6}


def test_unused_choices_change_nothing_in_the_plan(friel) -> None:
    """Key days, easy days, a brick day and times of day stored from before #335: the season
    is the same as without them, and no note names them as preferences."""
    _settings(friel, fixed=[], doubles=True, preferences={"long_run_days": [5, 6]})
    plain = _draft(friel)
    old = {
        "long_run_days": [5, 6],
        "key_run_days": [2],
        "key_ride_days": [4],
        "easy_days": [1],
        "brick_days": [0],
        "run_days": [0, 2, 4],
        "key_time": ["morning"],
        "easy_time": ["evening"],
    }
    _settings(friel, fixed=[], doubles=True, preferences=old)
    season = _draft(friel)

    def days(found: dict[str, Any]) -> list[list[tuple[str, str, str | None]]]:
        return [
            sorted((s["date"], s["sport"], s.get("role")) for s in w["sessions"])
            for w in found["weeks"]
        ]

    assert days(season) == days(plain)
    assert not any(s.get("pref_time") for w in season["weeks"] for s in w["sessions"])
    (summary,) = _texts(season, "preferences")
    assert "sleutelsessie" not in summary and "rustig" not in summary, summary


def test_the_brick_follows_the_long_ride(friel) -> None:
    """No brick day of its own (#335): the long ride on Sunday takes its brick run along."""
    _settings(friel, fixed=[], preferences={"long_ride_days": [6]})
    season = _draft(friel)
    bricks = 0
    for w in _load(season, "build"):
        for brick in _role(w, "run", "brick"):
            bricks += 1
            rides = [
                s for s in w["sessions"] if s["sport"] == "ride" and s["date"] == brick["date"]
            ]
            assert rides, (w["start"], brick["date"])
            assert any(s.get("role") == "long" for s in rides), (w["start"], rides)
    assert bricks


def test_a_fixed_moment_wins_over_a_preference(friel) -> None:
    group_run = {
        "day": 5,
        "kind": "run",
        "name": "Run group",
        "minutes": 60,
        "time": "morning",
        "load": "easy",
        "frequency": "weekly",
    }
    _settings(friel, fixed=[group_run], preferences={"long_run_days": [5]})
    season = _draft(friel)
    for w in _load(season, "base"):
        assert [s for s in w["sessions"] if s.get("fixed") and _weekday(s) == 5]
        for long in _role(w, "run", "long"):
            assert _weekday(long) != 5
    assert any("een vast moment" in t for t in _texts(season, "preference"))


def test_the_ai_coach_sets_preferences_through_the_settings_tool(rt) -> None:
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_proposals

    _season(rt)
    roles.set_role(rt.engine, "oa-advisor", roles.ADVISORY)
    out = _mcp(
        rt,
        "oa-advisor",
        "vibesynergy_plan_settings_set",
        reason="Lange duurloop op zaterdag",
        preferences={"long_run_days": [5], "swim_days": []},
        requested_by_athlete=True,
        request_ref="Liever de lange duurloop op zaterdag",
    )
    assert out["data"]["written"] is False
    found = plan_proposals.pending(rt.engine)
    plan_proposals.approve(rt, found[-1]["id"])
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"]
    assert stored == {"long_run_days": [5]}


def test_wanted_days_are_the_long_session_and_swim_days_only() -> None:
    p = {"swim_days": [1, 3], "long_run_days": [6], "long_ride_days": [5]}
    long = {"sport": "run", "role": "long", "load": "moderate"}
    easy = {"sport": "run", "role": "easy", "load": "easy"}
    key = {"sport": "run", "role": "key1", "load": "hard"}
    swim = {"sport": "swim", "role": "key1", "load": "hard"}
    brick = {"sport": "run", "role": "brick", "load": "moderate"}
    assert plan_preferences.wanted(long, p) == ([6], "long_run_days")
    assert plan_preferences.wanted({**long, "sport": "ride"}, p) == ([5], "long_ride_days")
    assert plan_preferences.wanted(swim, p) == ([1, 3], "swim_days")
    # The method places the rest; the brick goes with its ride.
    assert plan_preferences.wanted(easy, p) is None
    assert plan_preferences.wanted(key, p) is None
    assert plan_preferences.wanted(brick, p) is None
    assert plan_preferences.wanted({"sport": "strength", "role": "strength"}, p) is None


def _call(rt, client_id: str, tool: str, **arguments: Any) -> tuple[bool, str]:
    """A tool call's error flag and text (``_mcp`` reads only a result)."""
    import anyio
    from mcp import Client

    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    scopes = frozenset({"read", "coach.write", "plan.propose", "plan.write"})

    async def go():
        tokens = set_connection(client_id, scopes=scopes, label="App")
        try:
            async with Client(build_server(rt)) as session:
                result = await session.call_tool(tool, arguments)
                return bool(result.is_error), result.content[0].text
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def test_the_settings_tool_refuses_choices_no_longer_used_and_removes_them(rt) -> None:
    """#335: an AI client cannot set a dropped choice; [] removes a stored one."""
    from vibesynergy.mcp import roles

    _season(rt, preferences={"long_run_days": [6], "easy_days": [4], "key_time": ["evening"]})
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    failed, text = _call(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Sleutelsessie op dinsdag",
        preferences={"key_run_days": [1]},
    )
    assert failed and "key_run_days" in text and "no longer used" in text
    out = _mcp(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Oude keuzes weg",
        preferences={"easy_days": [], "key_time": None},
        requested_by_athlete=True,
        request_ref="Haal de oude keuzes weg",
    )
    assert out["data"]["written"] is True
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"]
    assert stored == {"long_run_days": [6]}


def test_the_preview_names_choices_no_longer_used_and_whether_this_save_removes_them(
    rt,
) -> None:
    from test_plan_preview import _today

    from vibesynergy.query import plan_changes

    _season(rt, preferences={"long_run_days": [6], "easy_days": [4], "run_time": ["morning"]})
    today = _today(rt)

    def warning(edits: list[dict[str, Any]]) -> dict[str, Any]:
        found = plan_changes.preview(rt.engine, rt.settings.data_dir, today, edits)
        (one,) = [w for w in found["warnings"] if w["kind"] == "preferences_unused"]
        return one

    kept = warning([{"subject": "settings", "settings": {"rest_days": [0]}}])
    assert kept["keys"] == ["easy_days", "run_time"] and kept["removed"] is False
    # The builder form's save sends the preferences without them.
    form = {"subject": "settings", "settings": {"preferences": {"long_run_days": [6]}}}
    gone = warning([form])
    assert gone["removed"] is True and "haalt ze weg" in gone["text"]
    assert "dagen die rustig blijven, dagdeel" in gone["text"], gone["text"]
    assert "easy_days" not in gone["text"]
    assert "easy_days" in prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"]


def test_the_builder_page_lists_the_unused_choices(rt) -> None:
    from test_plan_preview import _today

    _season(rt, preferences={"swim_days": [1], "test_days": [2], "hard_days": [3]})
    found = plan_builder.settings(rt.engine, rt.settings.data_dir, _today(rt))
    assert found["choices"]["preferences"]["unused"] == ["test_days", "hard_days"]
    assert found["choices"]["preferences"]["days"] == [
        "swim_days",
        "long_run_days",
        "long_ride_days",
    ]


def test_a_coach_that_echoes_the_stored_preferences_back_is_not_refused(rt) -> None:
    """#335 review: the stored preferences still hold choices no longer used; a coach
    reads the settings and sends the whole object back with the long run changed. The
    echoed old choices stay as they were (ignored), the change goes through, and the reply
    shows only the kept choices plus ``preferences_unused``. A new value for an old choice
    is still refused."""
    from vibesynergy.mcp import roles

    _season(rt, preferences={"long_run_days": [6], "key_run_days": [1], "run_time": ["morning"]})
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    read = _mcp(rt, "oa-coach", "vibesynergy_plan_preview", settings={"rest_days": [0]})["data"]
    assert read["settings"]["preferences"] == {"long_run_days": [6]}
    assert read["preferences_unused"] == ["key_run_days", "run_time"]
    stored = prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"]
    echoed = {**stored, "long_run_days": [5], "run_time": "morning"}  # also in its old shape
    out = _mcp(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Lange duurloop op zaterdag",
        preferences=echoed,
        requested_by_athlete=True,
        request_ref="Liever de lange duurloop op zaterdag",
    )["data"]
    assert out["written"] is True
    assert out["settings"]["preferences"] == {"long_run_days": [5]}
    assert out["preferences_unused"] == ["key_run_days", "run_time"]
    assert prefs.load(rt.settings.data_dir)["plan_builder"]["preferences"] == {
        "long_run_days": [5],
        "key_run_days": [1],
        "run_time": ["morning"],
    }
    failed, text = _call(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="Sleutelsessie op woensdag",
        preferences={**echoed, "key_run_days": [2]},
    )
    assert failed and "key_run_days" in text and "run_time" not in text


def test_every_shipped_method_puts_its_brick_on_the_long_ride_day() -> None:
    """#335: the brick has no day of its own and goes with the long ride, so in every
    method with bricks ([addons.bricks] day) the ride pattern's long ride is on that day."""
    from pathlib import Path

    from vibesynergy.query import plan_methods

    docs = Path(__file__).resolve().parents[1] / "docs" / "plan-methods"
    checked = 0
    for path in sorted(docs.glob("method-*.md")):
        found = plan_methods.definition(
            {"slug": path.stem, "body_md": path.read_text(encoding="utf-8"), "version": 1}
        )
        bricks = (found.data.get("addons") or {}).get("bricks") or {}
        if bricks.get("mode") in (None, "excludes"):
            continue
        day = bricks.get("day", 5)
        ride = (found.data.get("pattern") or {}).get("ride") or {}
        longs = {
            row[0]
            for rows in ride.values()
            if isinstance(rows, list)
            for row in rows
            if isinstance(row, list) and len(row) >= 2 and row[1] == "long"
        }
        assert longs == {day}, (found.id, day, sorted(longs))
        checked += 1
    assert checked >= 5


def test_another_setting_does_not_carry_the_agreements(rt, monkeypatch) -> None:
    """A change that waits would else claim agreements made since, and its undo drop them."""
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_changes

    _season(rt)
    plan_changes.save_settings(
        rt.settings.data_dir, {"agreements": {"vary": {"core": "2031-01-01"}}}
    )
    roles.set_role(rt.engine, "oa-coach", roles.PRIMARY)
    given: list[dict[str, Any]] = []
    follow = plan_changes.follow
    monkeypatch.setattr(
        plan_changes, "follow", lambda *a, **kw: given.append(kw) or follow(*a, **kw)
    )
    out = _mcp(
        rt,
        "oa-coach",
        "vibesynergy_plan_settings_set",
        reason="made-up",
        preferences={"long_run_days": [5]},
        requested_by_athlete=True,
        request_ref="made-up",
    )
    assert out["data"]["written"] is True and len(given) == 1
    assert given[0]["agreements_before"] is None and given[0]["agreements_after"] is None
