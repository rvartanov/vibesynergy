"""#969: how a season is laid out. The rhythm across phases, the week's minutes, strength
around races, the turns of the light sessions and what the entry says about it.

Synthetic data only: made-up races, settings and sessions."""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_long_sessions import TODAY
from test_race_week_load import _case, _race

from vibesynergy.query import (
    plan_builder,
    plan_changes,
    plan_checks,
    plan_invariants,
    plan_methods,
    plan_revision,
    plan_texts,
    recent_start,
    workout_library,
    workout_method,
)

MONDAY = date(2027, 3, 1)
DOCS = Path(__file__).parent.parent / "docs"
METHOD = workout_method.load(None)


def _s(day: int, sport: str, role: str | None = None, **more: Any) -> dict[str, Any]:
    return {
        "date": (MONDAY + timedelta(days=day)).isoformat(),
        "sport": sport,
        "role": role,
        "minutes": 40,
        "name": f"{sport} {role}",
        **more,
    }


def _days(sessions: list[dict[str, Any]], sport: str) -> list[int]:
    return [(date.fromisoformat(s["date"]) - MONDAY).days for s in sessions if s["sport"] == sport]


# --- the rhythm ---------------------------------------------------------------------------------


def _hansons() -> Any:
    phases = [
        {"id": "easy_start", "maps_to": "base", "share": 0.2},
        {"id": "speed", "maps_to": "build", "share": 0.35},
        {"id": "strength", "maps_to": "peak", "share": 0.45},
        {"id": "taper", "maps_to": "taper"},
        {"id": "race", "maps_to": "race"},
    ]
    return SimpleNamespace(
        phases=phases, rhythm={"recovery_in": ["speed", "strength"]}, week_kinds={}
    )


def test_a_phase_without_the_rhythm_does_not_count_toward_the_next() -> None:
    laid = plan_builder._layout_phases(18, 1, "2:1", _hansons())
    assert [k for p, k, _ in laid if p == "speed"][:3] == ["load", "load", "recovery"]


def test_the_rhythm_goes_on_when_the_plan_restarts_in_the_next_phase() -> None:
    begin = {"base_done": 9, "build_done": 0, "phase": "base", "position": 2}
    laid = plan_builder._phases(6, 1, "3:1", peak_weeks=0, begin=begin)
    assert laid[0] == ("build", "load") and laid[1] == ("build", "recovery")


def _phase_layout(method: str) -> Any:
    """A seed method's phases and rhythm, as the builder reads them."""
    text = (DOCS / "plan-methods" / f"method-{method}.md").read_text(encoding="utf-8")
    data = next(d for d in map(tomllib.loads, re.findall(r"```toml\n(.*?)```", text, re.S)) if d)
    season = data["season"]
    return SimpleNamespace(phases=season["phases"], rhythm=season["rhythm"], week_kinds={})


def _begin_at(laid: list[tuple[str, str, Any]], plan: Any, week: int) -> dict[str, Any]:
    """Where ``recent_start`` says the athlete is, before ``week`` of this layout."""
    std = {p["id"]: p["maps_to"] for p in plan.phases}
    follows = {std[p] for p in plan.rhythm["recovery_in"]}
    before = [(std[p], kind) for p, kind, _ in laid[:week]]
    position = 0
    for phase, kind in reversed(before):
        if kind != "load" or phase not in follows:
            break
        position += 1
    done = Counter(phase for phase, _ in before)
    return {
        "base_done": done["base"],
        "build_done": done["build"],
        "phase": before[-1][0],
        "position": position,
    }


@pytest.mark.parametrize("rhythm", ["3:1", "2:1"])
@pytest.mark.parametrize("weeks", [12, 16, 20])
def test_a_reverse_plan_goes_on_where_it_was_at_every_week(rhythm: str, weeks: int) -> None:
    """The method lays its base phase after the intensity phase (#1020)."""
    plan = _phase_layout("reverse")
    whole = plan_builder._layout_phases(weeks, 2, rhythm, plan)
    for week in range(1, weeks - 3):
        begin = _begin_at(whole, plan, week)
        left = plan_builder._layout_phases(weeks - week, 2, rhythm, plan, begin)
        assert left == whole[week:], (week, begin)


def test_base_weeks_of_another_method_do_not_skip_the_intensity_phase() -> None:
    begin = {"base_done": 6, "build_done": 0, "phase": "base", "position": 0}
    laid = plan_builder._layout_phases(12, 2, "3:1", _phase_layout("reverse"), begin)
    assert Counter(p for p, _, _ in laid)["intensity"] >= 5


@pytest.mark.parametrize("weeks", [12, 14, 16, 17, 20, 24])
@pytest.mark.parametrize("base_done", [1, 3, 6, 9])
def test_a_rebuild_keeps_the_layout_that_counted_earlier_base_weeks(weeks: int, base_done: int):
    """Base weeks of another method, then a reverse season: rebuilt from any of its intensity
    weeks, the rest stays as it was laid out."""
    plan = _phase_layout("reverse")
    begin = {"base_done": base_done, "build_done": 0, "phase": "base", "position": 0}
    whole = [p for p, _, _ in plan_builder._layout_phases(weeks, 2, "3:1", plan, begin)]
    for week in range(1, whole.count("intensity") + 1):
        now = {"base_done": base_done, "build_done": week, "phase": "build", "position": 0}
        left = plan_builder._layout_phases(weeks - week, 2, "3:1", plan, now)
        assert [p for p, _, _ in left] == whole[week:], week


def test_a_missed_first_intensity_week_does_not_drop_the_volume_phase() -> None:
    # A missed week gives the phase, but no week done.
    begin = {"base_done": 0, "build_done": 0, "phase": "build", "position": 0}
    laid = plan_builder._layout_phases(15, 2, "3:1", _phase_layout("reverse"), begin)
    assert Counter(p for p, _, _ in laid)["volume"] == 6


def _history(monkeypatch, rows: list[tuple[str, str]]) -> None:
    """The plan's weeks before the first new one, the last one just before it."""
    weeks = {
        MONDAY - timedelta(days=7 * (len(rows) - i)): {
            "n": i + 1,
            "phase": phase,
            "kind": kind,
            "planned": 8.0,
        }
        for i, (phase, kind) in enumerate(rows)
    }
    done = {m: {"run": 8.0} for m in weeks}
    monkeypatch.setattr(recent_start, "_plan_weeks", lambda engine: (weeks, min(weeks)))
    monkeypatch.setattr(recent_start, "_done", lambda *a: done)
    monkeypatch.setattr(recent_start, "_longest", lambda *a: {})
    monkeypatch.setattr(recent_start, "_last_races", lambda *a: [])


RECENT_KB = {
    "recent": {
        "lookback_weeks": 4,
        "max_ramp": 0.1,
        "missed_share": 0.5,
        "missed_in_average": False,
        "missed_is_recovery": True,
        "injury_max_ramp": 0.0,
        "hold_below_form_pct": -30,
        "test_fresh_weeks": 4,
    }
}


def _position(runtime, **more: Any) -> int:
    begin, _info, _notes = recent_start.start_point(
        runtime.engine,
        {"hours_min": 6, "hours_max": 10},
        RECENT_KB,
        MONDAY - timedelta(days=3),
        MONDAY,
        ["run"],
        **more,
    )
    assert begin is not None
    return begin["position"]


def test_the_load_weeks_of_the_phase_before_count_in_the_rhythm(runtime, monkeypatch) -> None:
    rows = [("base", "recovery"), ("base", "load"), ("base", "load"), ("build", "load")]
    _history(monkeypatch, rows)
    assert _position(runtime) == 3
    # A phase the method keeps out of its rhythm is not part of the cycle.
    assert _position(runtime, rhythm_in={"build", "peak"}) == 1


def test_a_race_in_a_block_cycle_leaves_the_weeks_after_it_as_the_method_has_them() -> None:
    weeks = [
        {"kind": "recovery", "phase": "build", "method_phase": "blocks", "hours": 5.0},
        {
            "kind": "recovery",
            "phase": "build",
            "method_phase": "blocks",
            "week_kind": "after_hit",
            "hours": 5.0,
        },
    ]
    plan = SimpleNamespace(rhythm={"recovery_in": ["base"]})
    plan_builder._restart_rhythm(weeks, 1, 9.0, {"recovery_share": 0.65}, plan, "block")
    assert (weeks[1]["kind"], weeks[1]["hours"]) == ("recovery", 5.0)


# --- the week's minutes -------------------------------------------------------------------------


def _specs(*sports: str) -> list[Any]:
    return [(i, sport, f"{sport}_easy", 40.0, "easy") for i, sport in enumerate(sports)]


def test_spare_minutes_go_to_every_session_that_still_has_room() -> None:
    rows = [_s(0, "run"), _s(1, "ride")]
    caps = [(20, 80), (20, 200)]
    over = {"run": 120.0, "ride": 120.0}
    extra = plan_builder._top_up(_specs("run", "ride"), rows, caps, set(), over, 160.0)
    assert dict(extra) == {0: 40, 1: 120}


def test_spare_minutes_are_shared_again_when_one_session_reaches_its_maximum() -> None:
    rows = [_s(0, "run"), _s(2, "run")]
    extra = plan_builder._top_up(
        _specs("run", "run"), rows, [(20, 50), None], set(), {"run": 160.0}, 80.0
    )
    assert dict(extra) == {0: 10, 1: 70}


def test_strength_outside_the_hours_stays_when_endurance_does_not_fit() -> None:
    specs = [
        (0, "run", "run_intervals", None, "key1"),
        (2, "run", "run_easy", 0.6, "easy"),
        (3, "run", "run_easy", 0.4, "easy"),
        (4, "strength", "strength_sm", None, "strength"),
    ]

    def week(covers: str) -> list[str]:
        found = plan_builder._sessions(
            MONDAY, "build", "load", {"run": 60.0}, {"hours_covers": covers}, METHOD, specs=specs
        )
        return [s["sport"] for s in found]

    assert "strength" in week("endurance")
    assert "strength" not in week("all")


# --- the turns of core and mobility -------------------------------------------------------------


@pytest.mark.parametrize(("per_week", "n"), [(2, 4), (3, 6), (2, 6), (4, 4), (1, 3), (2, 3)])
def test_every_template_has_its_turn_when_one_session_a_week_fits(per_week: int, n: int) -> None:
    weeks = [MONDAY + timedelta(days=7 * i) for i in range(4 * n)]
    light = {"per_week": per_week, "templates": [f"t{i}" for i in range(n)]}
    for k in range(per_week):
        assert {plan_builder._template_turn(m, light, k) % n for m in weeks} == set(range(n))
    full = [[plan_builder._template_turn(m, light, k) % n for k in range(per_week)] for m in weeks]
    assert all(len(set(turns)) == min(per_week, n) for turns in full)


# --- strength -----------------------------------------------------------------------------------


def _realign(sessions, blocked=frozenset()):
    return plan_builder._strength_on_key_days(
        MONDAY, sessions, {"rest_days": []}, ["hard_day"], blocked
    )


def test_strength_does_not_join_a_fixed_strength_class() -> None:
    week = [
        _s(0, "strength", "strength"),
        _s(3, "swim", "key1"),
        _s(3, "strength", None, fixed=True, load="moderate"),
    ]
    assert _days(_realign(week), "strength") == [0, 3]


@pytest.mark.parametrize("method", ["css", "norwegian", "8020"])
def test_a_method_without_strength_templates_takes_the_season_method_s(method: str) -> None:
    rule = {
        "phases": {"base": ["strength_mt_a", "strength_mt_b"], "build": ["strength_sm"]},
        "per_week": {"base": 2, "build": 1},
    }
    text = (DOCS / "plan-methods" / f"method-{method}.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```toml\n(.*?)```", text, re.DOTALL)
    addons = next(
        found["addons"]["strength"] for b in blocks if "addons" in (found := tomllib.loads(b))
    )
    assert "phases" not in addons
    plan = _season_plan({"addons": {"strength": addons}})
    assert set(plan.strength("base", "base", rule)[0]) == {"strength_mt_a", "strength_mt_b"}
    assert plan.strength("build", "build", rule)[0] == ["strength_sm"]
    assert plan.strength("x", "peak", rule)[0] == []


def _season_plan(data: dict[str, Any]) -> Any:
    plan = object.__new__(plan_methods.SeasonPlan)
    object.__setattr__(plan, "data", data)
    object.__setattr__(plan, "defn", SimpleNamespace(data=data, id="made-up"))
    return plan


def test_a_method_that_leaves_strength_out_of_a_phase_keeps_it_out() -> None:
    rule = {"phases": {"build": ["strength_sm"]}, "per_week": {"build": 1}}
    own = {"phases": {"base": ["strength_aa"]}, "per_week": {"base": 1}}
    plan = _season_plan({"addons": {"strength": own}})
    assert plan.strength("hills", "build", rule)[0] == []
    none = _season_plan({"addons": {"strength": {"per_week": {"hit_week": 0}}}})
    assert none.strength("hit_week", "build", rule)[0] == []


def test_the_builder_without_a_method_keeps_strength_out_of_the_last_days() -> None:
    pattern = {
        **plan_builder.PATTERN,
        "_strength": {
            "phases": {"build": ["strength_sm", "strength_sm"]},
            "per_week": {"build": 2},
            "place": [],
            "days": [0, 3],
        },
    }
    current = {"strength": True, "sport": "run", "distance": "10k"}

    def days(stop: frozenset[int]) -> list[int]:
        found = plan_builder._legacy_specs(
            "build", "build", "load", {"run": 240.0}, current, METHOD, pattern, set(), stop
        )
        return [day for day, sport, *_ in found if sport == "strength"]

    assert days(frozenset()) == [0, 3]
    assert days(frozenset({3, 4, 5, 6})) == [0]


def test_strength_moved_off_a_recovery_day_does_not_come_back_lighter() -> None:
    hard = _s(1, "strength", "strength", load="hard", template="strength_mt_a")
    eased = {**hard, "template": "strength_sm", "load": "easy", "name": "lighter"}
    waiting = plan_builder._displaced(hard, eased, "recovery")
    days = {MONDAY + timedelta(days=1)}
    kept, _gone = plan_builder._recovery_strength([waiting], days)
    left, problems = plan_builder._relocate(
        MONDAY,
        kept,
        {"phase": "build", "kind": "load"},
        None,
        {"rest_days": [0, 2, 3, 4, 5, 6]},
        set(),
        True,
        set(),
    )
    assert left == []
    assert [(p["kind"], p["why"]) for p in problems] == [("dropped", "recovery")]


def test_no_hard_strength_in_the_days_before_a_b_race_in_the_next_week() -> None:
    kb_rules = {"races": {"B": {"sharpen_per_sport": 1, "heavy_strength_days": 6}}}
    race = {"date": MONDAY + timedelta(days=7), "priority": "B"}
    week = [
        _s(0, "strength", "strength", load="hard", template="strength_mt_a"),
        _s(3, "strength", "strength", load="hard", template="strength_mt_b"),
        _s(1, "run", "key1", load="hard", template="run_intervals"),
        _s(4, "run", "key2", load="hard", template="run_intervals"),
    ]
    found = plan_builder._b_race_week(week, [], kb_rules, METHOD, set(), [race["date"]])
    hard = [s for s in found if s["sport"] == "strength" and s.get("load") == "hard"]
    assert _days(hard, "strength") == [0]
    # Only the strength: that week is no race week.
    assert len([s for s in found if s["sport"] == "run" and not s.get("eased_for")]) == 2


def test_the_race_shape_check_reads_the_week_before_the_race() -> None:
    monday = TODAY + timedelta(days=7)
    after = monday + timedelta(days=7)
    race_day = after + timedelta(days=6)
    thursday = monday + timedelta(days=3)

    def week(start: date, races: list[Any], sessions: list[Any]) -> dict[str, Any]:
        return {
            "start": start.isoformat(),
            "phase": "build",
            "kind": "load",
            "races": races,
            "sessions": sessions,
        }

    gym = {
        "date": thursday.isoformat(),
        "sport": "strength",
        "role": "strength",
        "load": "hard",
        "name": "Heavy",
        "minutes": 40,
    }
    entry = {"title": "Made-up race", "date": race_day.isoformat(), "priority": "B"}
    season = {"weeks": [week(monday, [], [gym]), week(after, [entry], [])]}
    rules = {"races": {"B": {"sharpen_per_sport": 1, "heavy_strength_days": 10}}}
    case = _case(_race(race_day, "run", 21.1, "B"))
    found = plan_invariants._b_race_shape(None, case, season, None, rules)
    assert [f.where for f in found] == [thursday.isoformat()]


# --- one hard day, a race block and the race week -----------------------------------------------


def test_a_block_session_whose_risk_was_accepted_keeps_its_day() -> None:
    key = _s(1, "ride", "key1", load="hard", template="ride_sweetspot")
    block = _s(1, "run", None, load="hard", template="run_intervals", block="r")
    accepted = {**block, "block_accept": True}
    found = plan_builder._one_hard_a_day([key, accepted], METHOD)
    assert found == [key, accepted]
    eased = plan_builder._one_hard_a_day([key, block], METHOD)
    assert all(s.get("load") != "hard" for s in eased if s["sport"] == "run")


def _race_week(
    kb_rules: dict[str, Any], sessions: list[dict[str, Any]] | None = None, hours: float = 1.5
) -> dict[str, Any]:
    load = {
        "start": "2027-01-04",
        "phase": "build",
        "kind": "load",
        "races": [],
        "sessions": [_s(1, "run", "easy")],
    }
    race = {
        "start": MONDAY.isoformat(),
        "phase": "build",
        "kind": "load",
        "hours": hours,
        "races": [{"date": (MONDAY + timedelta(days=6)).isoformat(), "priority": "B"}],
        "checks": [],
        "sessions": sessions
        or [_s(1, "swim", "key1"), _s(2, "swim", "easy"), _s(3, "swim", "steady")],
    }
    plan_builder._fit_b_race_weeks([load, race], {}, [], {}, METHOD, kb_rules)
    return race


def test_the_knowledge_base_says_what_a_full_race_week_gives_up_first() -> None:
    race = _race_week({"races": {"B": {"give_up": ["easy", "steady", "key"]}}})
    assert [s["role"] for s in race["sessions"]] == ["key1", "steady"]
    other = _race_week({"races": {"B": {"give_up": ["steady", "easy"]}}})
    assert [s["role"] for s in other["sessions"]] == ["key1", "easy"]


def test_without_that_rule_a_single_session_that_is_too_long_is_said_too() -> None:
    long = {**_s(1, "run", "long"), "minutes": 150}
    race = _race_week({"races": {"B": {}}}, [long], hours=8)
    assert race["sessions"] == [long]
    assert [c["kind"] for c in race["checks"]] == ["race_crowded"]


def test_without_that_rule_the_race_week_keeps_its_sessions_and_says_so() -> None:
    race = _race_week({"races": {"B": {}}})
    assert len(race["sessions"]) == 3
    assert [(c["kind"], c["why"]) for c in race["checks"]] == [("race_crowded", "race")]
    flag = {"kind": "incomplete", "problem": "race_crowded", "weeks": [MONDAY.isoformat()]}
    assert "stay" in (plan_texts.build({**flag, "why": "race", "count": 1}, "en") or "")


# --- long sessions ------------------------------------------------------------------------------


def test_the_first_week_after_a_long_race_is_capped_from_what_he_did_before() -> None:
    rules = {"races": {"B": {"recovery_week_long_share": 0.5}}}
    week = [_s(6, "run", "long", template="run_long", minutes=100)]
    found = plan_builder._after_race_longs(week, [], rules, METHOD, set(), "B", {"run": 120.0})
    assert found[0]["minutes"] == pytest.approx(60, abs=5)


def test_the_continuous_swim_is_the_long_session() -> None:
    method = workout_method.load(None)
    if not method.has("swim_continuous"):
        method = SimpleNamespace(
            values=lambda t: {"structure": "swim_continuous", "load": "moderate"}
        )
    rows = plan_builder.OPEN_WATER_PATTERN["swim"]["build"]
    assert plan_builder._legacy_role("swim_continuous", 0.45, rows, method) == "long"


def test_a_stored_continuous_swim_has_the_long_role() -> None:
    week = {
        "phase": "build",
        "kind": "load",
        "method_phase": "build",
        "sessions": [
            _s(0, "swim", None, template="swim_technique"),
            _s(1, "swim", None, template="swim_continuous", minutes=80),
        ],
    }
    templates = {"easy": "swim_technique", "long": "swim_long"}
    plan = SimpleNamespace(
        week_kinds={},
        template=lambda sport, keys, std, role: templates.get(role),
        tests=lambda sport: None,
        data={"pattern": {"swim": {"build": [[0, "easy", 0.4], [1, "long", 0.6]]}}},
        pattern=lambda sport, keys: [(0, "easy", 0.4), (1, "long", 0.6)],
        bricks=lambda sport: None,
    )
    method = SimpleNamespace(
        values=lambda t: {"structure": "swim_continuous"} if t == "swim_continuous" else {}
    )
    plan_checks._week_roles(plan, week, "triathlon", method)
    assert [s["role"] for s in week["sessions"]] == ["easy", "long"]


# --- the templates ------------------------------------------------------------------------------


def test_a_progression_never_asks_more_than_the_template() -> None:
    rule = {"reps": [2, 3, 4]}
    assert workout_library.progressed("run_intervals", {"reps": 2}, rule, 1)["reps"] == 2
    assert workout_library.progressed("run_intervals", {"reps": 4}, rule, 1)["reps"] == 4


# --- what the entry says ------------------------------------------------------------------------


def test_the_phases_outside_their_band_are_named_in_both_languages() -> None:
    plan = SimpleNamespace(
        name=lambda: "Made-up",
        phases=[{"id": "base", "maps_to": "base", "share": 1.0, "weeks": [6, 10]}],
    )
    note = plan_builder._band_notes([{"method_phase": "base"}] * 3, plan)[0]
    assert "het seizoen" in plan_texts.text(note, "nl")
    english = plan_texts.text(note, "en")
    assert "season" in english and "base 3 (6-10)" in english


VISIBLE = {
    "minima": {"weeks": ["2027-01-04"], "added": 1.5},
    "recent_floor": {"sports": ["run"]},
    "race_rhythm": {"weeks": ["2027-01-04"]},
    "template_outlook": {"state": "tight", "reasons": [{"code": "missed", "weeks": 2}]},
    "template_unfit": {"reasons": ["events"]},
    "template_off": {},
    "template_threshold": {"sports": ["run"]},
    "template_hours": {"weeks": ["2027-01-04"], "max": 3.5, "covers": "all"},
    "goal_build": {
        "sport": "run",
        "distance": "10k",
        "type": "road",
        "method_name": "Made-up",
        "custom_km": {"run": 12.0},
    },
}


@pytest.mark.parametrize("kind", sorted(VISIBLE))
def test_a_note_about_the_season_reaches_the_preview_and_the_entry(kind: str) -> None:
    note = plan_texts.with_text({"kind": kind, **VISIBLE[kind]})
    assert note["text"]
    english = plan_texts.text(note, "en")
    assert english and english != note["text"]
    assert [w["text"] for w in plan_changes._warnings([note], "en")] == [english]
    assert english in plan_revision._entry_text("Reason", [note], "en")


def test_a_standard_distance_needs_no_line_about_its_band() -> None:
    note = plan_builder.goal_note({"sport": "run", "distance": "10k"}, None, None)
    assert plan_changes._warnings([note], "en") == []


# --- a custom distance --------------------------------------------------------------------------


def test_the_kilometres_of_the_race_fill_a_custom_distance() -> None:
    race = {"sport": "run", "distance_km": 12.0, "title": "Made-up 12"}
    found = plan_builder.race_settings(race)
    assert found["distance"] == "custom"
    assert found["custom"] == {"run_km": 12.0}
    assert "custom" not in plan_builder.race_settings({**race, "distance_km": 10.0})


def test_a_guessed_goal_brings_its_kilometres() -> None:
    found = plan_builder._guess_sport(
        "Made-up run", {"value": 12, "unit": "kilometer", "unitType": "distance"}
    )
    assert (found["distance"], found["custom"]) == ("custom", {"run_km": 12.0})
