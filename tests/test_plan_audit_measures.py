"""#811: the plan audit measures what the method defines (synthetic data only)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from vibesynergy.query import plan_builder
from vibesynergy.query import plan_invariants as inv

HARD = "Main set\n- 20m 95-100% LTHR"
EASY = "Main set\n- 40m Z2 HR"


def _plan(check: dict[str, Any] | None, variety: dict[str, Any] | None = None) -> Any:
    data = {
        "intensity": {"model": "3zone", "count": "time", "tolerance": 0.05},
        "intensity_check": check,
        "variety": variety,
        "season": {},
    }
    split = {"z1": 0.9, "z2": 0.0, "z3": 0.1}
    return SimpleNamespace(
        data={k: v for k, v in data.items() if v is not None},
        maps_to=lambda phase: phase,
        intensity=lambda *_a: {"split": split},
        rhythm_for=lambda chosen: chosen or "3:1",
    )


def _session(description: str, load: str, **extra: Any) -> dict[str, Any]:
    return {"sport": "run", "description": description, "load": load, **extra}


def _season(sessions: list[dict[str, Any]], weeks: int = 1) -> dict[str, Any]:
    return {
        "weeks": [
            {
                "kind": "load",
                "method_phase": "base",
                "phase": "base",
                "start": f"2027-01-{4 + 7 * i:02d}",
                "intensity": {"split": True},
                "sessions": sessions,
            }
            for i in range(weeks)
        ],
        "notes": [],
    }


CHECK = {"top": "z3", "unit": "time", "denominator": "planned", "from": {"pct_lthr": 95}}
CASE = SimpleNamespace(id="m:run-5k:1", rhythm="3:1")


def test_a_step_is_top_by_its_target_and_not_by_the_label_of_its_session() -> None:
    bounds = {"pct_lthr": 95}
    tempo = {"kind": "work", "target": {"type": "pct_lthr", "low": 90, "high": 96}}
    assert inv._in_top(tempo, "easy", bounds)
    below = {"kind": "work", "target": {"type": "pct_lthr", "low": 80, "high": 90}}
    assert not inv._in_top(below, "hard", bounds)
    bare = {"kind": "work"}  # no target the method reads: the session's label
    assert inv._in_top(bare, "hard", bounds) and not inv._in_top(bare, "easy", bounds)


def test_a_missing_method_table_means_no_split_check() -> None:
    season = _season([_session(EASY, "easy")])
    assert inv._intensity_split(None, CASE, season, _plan(None), {}) == []


def test_a_share_off_the_method_is_a_deviation_and_fixed_moments_are_shown_apart() -> None:
    plain = _season([_session(HARD, "hard"), _session(EASY, "easy")])
    found = inv._intensity_split(None, CASE, plain, _plan(CHECK), {})
    assert [f.invariant for f in found] == ["intensity.split"] and "fixed" not in found[0].seen
    # A fixed moment of unknown intensity could make up the difference: the share is a range.
    fixed = _session("", "easy", fixed=True, minutes=120)
    apart = _season([_session(HARD, "hard"), _session(EASY, "easy"), fixed])
    assert inv._intensity_split(None, CASE, apart, _plan(CHECK), {}) == []
    long = _season([_session(HARD, "hard"), _session(EASY, "easy"), {**fixed, "minutes": 20}])
    found = inv._intensity_split(None, CASE, long, _plan(CHECK), {})
    assert found and "20 min fixed, not counted" in found[0].seen


def test_a_split_in_sessions_cannot_be_finer_than_one_session_a_week() -> None:
    check = {**CHECK, "unit": "sessions", "denominator": "sessions"}
    plan = _plan(check)
    sessions = [_session(HARD, "hard"), _session(EASY, "easy")]
    assert inv._intensity_split(None, CASE, _season(sessions), plan, {}) == []  # 1 of 2: 50 %


def test_a_method_that_repeats_its_key_sessions_has_no_variety_warning() -> None:
    key = _session(HARD, "hard", role="key1")
    season = _season([key], weeks=6)
    found = inv._variety(None, CASE, season, _plan(CHECK), {})
    assert [f.invariant for f in found] == ["workout.variety"]
    assert inv._variety(None, CASE, season, _plan(CHECK, {"repeat": True}), {}) == []
    longer = _session("Main set\n- 25m 95-100% LTHR", "hard", role="key1")
    season["weeks"][5]["sessions"] = [longer]  # the work grows: it progresses
    assert inv._variety(None, CASE, season, _plan(CHECK), {}) == []


def test_the_phases_are_kept_to_the_method_band_when_the_season_allows() -> None:
    phases = [
        {"id": "base", "share": 0.6, "weeks": [8, 16]},
        {"id": "build", "share": 0.4, "weeks": [6, 8]},
    ]
    assert plan_builder._fit_band(phases, {"base": 8, "build": 12}) == {"base": 12, "build": 8}
    assert plan_builder._fit_band(phases, {"base": 9, "build": 7}) == {"base": 9, "build": 7}
    # Too short for both bands: the shares stay, and a note says why.
    assert plan_builder._fit_band(phases, {"base": 8, "build": 4}) == {"base": 8, "build": 4}
    frame = [{"method_phase": "base"}] * 8 + [{"method_phase": "build"}] * 4
    plan = SimpleNamespace(phases=phases_with_maps(phases), name=lambda: "Method")
    (note,) = plan_builder._band_notes(frame, plan)
    assert note["kind"] == "method" and note["phases"] == ["build"]


def phases_with_maps(phases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**p, "maps_to": p["id"]} for p in phases]


def test_a_phase_the_plan_explains_is_not_a_phase_weeks_finding() -> None:
    phases = phases_with_maps([{"id": "base", "weeks": [8, 16], "share": 1.0}])
    plan = SimpleNamespace(phases=phases, data={"season": {}})
    weeks = [{"method_phase": "base"}] * 6
    season: dict[str, Any] = {"weeks": weeks, "notes": []}
    assert [f.invariant for f in inv._phase_weeks(None, CASE, season, plan, {})] == [
        "season.phase_weeks"
    ]
    season["notes"] = [{"kind": "method", "phases": ["base"]}]
    assert inv._phase_weeks(None, CASE, season, plan, {}) == []


def _prefs_season(why: str | None) -> dict[str, Any]:
    long = {
        "sport": "run",
        "role": "long",
        "name": "Long run",
        "date": "2027-01-04",  # a Monday
        "load": "easy",
    }
    notes = (
        []
        if why is None
        else [
            {
                "kind": "preference",
                "preference": "long_run_days",
                "why": why,
                "weeks": ["2027-01-04"],
            }
        ]
    )
    return {"weeks": [{"start": "2027-01-04", "sessions": [long], "kind": "load"}], "notes": notes}


def test_a_preference_that_gave_way_to_a_hard_limit_is_fine_and_a_soft_one_is_named(
    monkeypatch,
) -> None:
    from vibesynergy.query import plan_preferences

    case = SimpleNamespace(
        id="m:run-5k:1", settings=lambda: {"sport": "run", "preferences": {"long_run_days": [5]}}
    )
    assert plan_preferences.stored(case.settings())
    assert inv._prefs(None, case, _prefs_season("rest"), None, {}) == []
    (soft,) = inv._prefs(None, case, _prefs_season("hard_days"), None, {})
    assert soft.severity == "warning" and soft.seen.endswith("gave way to hard_days")
    (silent,) = inv._prefs(None, case, _prefs_season(None), None, {})
    assert silent.severity == "error"


def test_a_fixed_moment_is_one_session_in_a_split_by_sessions() -> None:
    plan = _plan({**CHECK, "unit": "sessions", "denominator": "sessions"})
    for minutes in (1, 60):
        fixed = _session("", "easy", fixed=True, minutes=minutes)
        season = _season([*[_session(HARD, "hard")] * 5, fixed])
        # At least 5 of 6 sessions are hard, whatever the fixed one is; the method says 10 %.
        found = inv._intensity_split(None, CASE, season, plan, {})
        assert [f.invariant for f in found] == ["intensity.split"], minutes


def _load_week(start: str, hours: float, most: float) -> dict[str, Any]:
    return {
        "start": start,
        "kind": "load",
        "phase": "build",
        "hours": hours,
        "sessions": [],
        "hours_detail": {"feasible_max": most, "counted_min": hours * 60},
    }


def test_a_later_week_near_its_most_does_not_excuse_a_jump() -> None:
    kb = {"recent": {"max_ramp": 0.1}}
    later = _load_week("2027-01-11", 8.0, 600)
    free, capped = _load_week("2027-01-04", 2.0, 600), _load_week("2027-01-04", 2.0, 120)
    found = inv._ramp(None, CASE, {"weeks": [free, later]}, None, kb)
    assert [f.invariant for f in found] == ["season.ramp"]
    # The first week holds no more than it has: its own hours were lowered, no real jump.
    assert inv._ramp(None, CASE, {"weeks": [capped, later]}, None, kb) == []
    # A week raised to what its sessions take at least (#810) is no jump of the method.
    raised = _load_week("2027-01-11", 4.0, 250)
    raised["hours_detail"]["feasible_min"] = 226
    before = _load_week("2027-01-04", 3.0, 600)
    assert inv._ramp(None, CASE, {"weeks": [before, raised]}, None, kb) == []


def test_an_easy_and_a_hard_session_at_one_single_target_are_found() -> None:
    def found(easy: str, hard: str) -> bool:
        week = {
            "sessions": [
                _session(f"- 30m {easy}", "easy", name="Easy", date="2027-01-04"),
                _session(f"- 30m {hard}", "hard", name="Hard", date="2027-01-06"),
            ]
        }
        return bool(inv._pacing_consistent(None, CASE, {"weeks": [week]}, None, None))

    assert found("Z2 HR", "Z2 HR") and found("90% LTHR", "90% LTHR")
    assert found("Z2 HR", "Z2-Z3 HR") and found("90% LTHR", "85-95% LTHR")
    assert not found("Z2 HR", "Z4 HR") and not found("80-90% LTHR", "90-100% LTHR")
    assert not found("90% LTHR", "90% Pace")
    # Easy work beside the hard work of a session is no contradiction.
    assert not found("Z2 HR", "Z2 HR\n- 20m 95-100% LTHR")
    assert not found("Z2 HR", "Z2 HR\n- 20m free")
