"""#810: a week built from its hours budget.

Strength is reserved before the sports are divided, up to the athlete's maximum; a week whose
required sessions (each at the knowledge base's minimum, the long session at its step) are
longer than its hours gets the hours its sessions need, named; a week whose sessions cannot
take its hours follows them down, named; strength the week cannot hold even at the maximum
is named with that reason. The method's own hours stay apart (``planned_hours``,
``line_hours``). The seasons come from the synthetic base cases of the plan audit on the
seed knowledge base; nothing here is a real athlete."""

from __future__ import annotations

import pytest
from test_plan_audit import DEFS, SYNTHETIC

from vibesynergy.query import plan_audit, plan_builder, plan_invariants, plan_texts

BUDGET = ("week.hours", "week.hours_fields", "strength.dose")


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("budget"), missing=SYNTHETIC) as rt:
        yield rt


def _case(method: str, sport: str, distance: str):
    return next(
        c
        for c in plan_audit.base_cases(DEFS)
        if c.method == method and c.sport == sport and c.distance == distance
    )


def _errors(audit, case) -> tuple[dict, list]:
    season, refused, error = plan_audit.build(audit, case)
    assert season is not None, refused or error
    ctx = plan_invariants.Context.load(audit.engine)
    found = [
        f
        for f in plan_invariants.check(ctx, case, season, season)
        if f.severity == "error" and f.invariant in BUDGET
    ]
    return season, found


@pytest.mark.parametrize(
    ("method", "sport", "distance"),
    [
        ("block", "triathlon", "sprint"),  # load weeks whose roles' minimum is above the target
        ("coggan", "triathlon", "olympic"),  # no strength in base, weeks above the target
        ("stayfit", "triathlon", "sprint"),  # the same in a plan without a race build-up
        ("css", "swim", "5k"),  # weeks below the target that their sessions cannot take
    ],
)
def test_the_week_holds_its_budget_or_names_why(audit, method, sport, distance) -> None:
    season, found = _errors(audit, _case(method, sport, distance))
    assert found == []
    for w in season["weeks"]:
        if w["races"] or w["kind"] == "race":
            continue
        # The sports add up to the week's hours, also after they followed the sessions.
        assert sum(w["sports"].values()) == pytest.approx(w["hours"], abs=0.05)
        # The method's hours stay apart; the week's hours differ from them only up, named.
        if w["hours"] > w["planned_hours"] + 0.01:
            note = next(n for n in season["notes"] if n["kind"] == "minima")
            assert w["start"] in note["weeks"]


def test_strength_is_reserved_and_the_raised_weeks_are_named(audit) -> None:
    season, _ = _errors(audit, _case("stayfit", "triathlon", "sprint"))
    base = [w for w in season["weeks"] if w["phase"] == "base" and w["kind"] == "load"]
    assert base
    for w in base:
        assert sum(s["sport"] == "strength" for s in w["sessions"]) == 2, w["start"]
    raised = [w for w in season["weeks"] if w["hours"] > w["planned_hours"] + 0.01]
    assert raised
    note = next(n for n in season["notes"] if n["kind"] == "minima")
    assert {w["start"] for w in raised} <= set(note["weeks"])
    assert note["added"] > 0 and "urendoel" in note["text"]
    english = plan_texts.text(note, "en")
    assert english is not None and english.startswith("Your method needs more time")


def test_strength_the_maximum_cannot_hold_is_named(audit) -> None:
    """A maximum below the method's sessions at their minimum (a synthetic edge case): the
    strength goes and the plan says why, so ``strength.dose`` is named, not silent."""
    case = next(
        c
        for c in plan_audit.fast(DEFS)
        if c.method == "stayfit" and c.sport == "run" and c.settings()["hours_max"] < 2
    )
    season, found = _errors(audit, case)
    assert not [f for f in found if f.invariant == "strength.dose"]
    note = next(
        n
        for n in season["notes"]
        if n["kind"] == "incomplete" and n.get("role") == "strength" and n.get("why") == "hours"
    )
    assert note["problem"] == "dropped"
    assert "maximum" in (plan_texts.text(note, "en") or "")


def test_the_hours_follow_the_sessions_up_within_the_rounding_of_the_maximum() -> None:
    sessions = [{"sport": "run", "minutes": 60}] * 3
    week = {
        "hours": 2.0,
        "sports": {"run": 1.5, "ride": 0.5},
        "sessions": sessions,
        "hours_detail": {"target_min": 120.0, "counted_min": 180.0},
    }
    assert plan_builder._above_target(week["hours_detail"], sessions)
    assert plan_builder._raise_to_minima(week, high=10.0) == 1.0
    assert week["hours"] == 3.0 and week["sports"] == {"run": 2.25, "ride": 0.75}
    # Above the maximum by less than the sessions' rounding: the maximum is the target.
    week.update(hours=2.0, sports={"run": 2.0})
    plan_builder._raise_to_minima(week, high=2.9)
    assert week["hours"] == 2.9


def test_a_week_below_its_hours_follows_only_what_its_sessions_cannot_take() -> None:
    sessions = [{"sport": "swim", "minutes": 40}] * 3
    detail = {"target_min": 165.0, "counted_min": 120.0}
    assert plan_builder._short_of_target(detail, sessions, unspent=45.0)
    # Minutes a session could still take (``unspent`` 0): not a week to lower.
    assert not plan_builder._short_of_target(detail, sessions, unspent=0.0)
    # Within the rounding of its sessions: nothing to do.
    assert not plan_builder._short_of_target(
        {"target_min": 130.0, "counted_min": 120.0}, sessions, unspent=10.0
    )


def test_the_shares_left_over_fill_the_easy_sessions_up_to_their_maximum() -> None:
    specs = [
        (1, "run", "easy", 0.3, "easy"),
        (3, "run", "tempo", 0.2, "key1"),
        (5, "run", "long", 0.3, "long"),
        (2, "ride", "easy", 0.2, "easy"),
    ]
    rows = [{"minutes": m} for m in (40, 45, 90, 60)]
    caps = [(20, 60), None, None, (30, 75)]
    got = dict(plan_builder._top_up(specs, rows, caps, {1}, {"run": 200, "ride": 60}, 60.0))
    # The easy run takes its sport's spare up to its maximum; what is left goes to the ride.
    assert got == {0: 20, 3: 15}


def test_a_week_scaled_down_by_its_set_sessions_still_fills_what_a_capped_one_left(audit) -> None:
    """Strength and key sessions take part of the budget, so the shares are scaled down; a
    long session at its step then leaves minutes over, and the easy sessions take them."""
    case = next(
        c
        for c in plan_audit.full(DEFS)
        if (c.method, c.sport, c.distance) == ("friel", "triathlon", "super_sprint")
        and c.hours == (9.0, 16.0)
        and not c.fixed
        and not c.races
    )
    season, refused, error = plan_audit.build(audit, case)
    assert season is not None, refused or error
    ctx = plan_invariants.Context.load(audit.engine)
    found = [
        f
        for f in plan_invariants.check(ctx, case, season, season)
        if f.invariant in ("week.hours", "week.hours_fields", "session.limits")
    ]
    assert found == []


def test_a_b_race_week_gets_lighter_and_names_what_went() -> None:
    def session(day: str, sport: str, minutes: int, role: str | None = None) -> dict:
        return {"date": day, "sport": sport, "minutes": minutes, "role": role, "name": sport}

    load = {
        "start": "2027-01-04",
        "phase": "build",
        "kind": "load",
        "races": [],
        "sessions": [session("2027-01-05", "swim", 45, "key1")],
    }
    race = {
        "start": "2027-01-11",
        "phase": "build",
        "kind": "load",
        "hours": 1.5,
        "races": [{"date": "2027-01-17", "priority": "B"}],
        "checks": [],
        "sessions": [
            session("2027-01-12", "swim", 45, "key1"),
            session("2027-01-12", "run", 25),
            session("2027-01-13", "swim", 40, "easy"),
            session("2027-01-14", "swim", 40, "steady"),
        ],
    }
    rules = {"races": {"B": {"give_up": ["easy", "steady", "key"]}}}
    plan_builder._fit_b_race_weeks([load, race], {}, [], {}, None, rules)
    # The easy ones go first, until the days before the race hold the week's 90 minutes.
    assert [(s["date"], s["minutes"]) for s in race["sessions"]] == [
        ("2027-01-12", 45),
        ("2027-01-14", 40),
    ]
    assert [(c["kind"], c["why"]) for c in race["checks"]] == [("race_dropped", "race")] * 2


def test_a_b_race_week_keeps_only_the_left_out_swims_it_has_room_for() -> None:
    def swim(day: str, role: str) -> dict:
        return {"date": day, "sport": "swim", "minutes": 45, "role": role, "name": "swim"}

    race = {
        "start": "2027-01-11",
        "phase": "build",
        "kind": "load",
        "hours": 0.0,
        "races": [{"date": "2027-01-17", "priority": "B"}],
        "checks": [],
        "sessions": [{**swim("2027-01-12", "steady"), "sport": "run", "minutes": 60}],
        "left_out": [swim("2027-01-13", "easy"), swim("2027-01-14", "key1")],
    }
    rules = {"races": {"B": {"give_up": ["easy", "steady", "key"]}}}
    plan_builder._fit_left_out([race], {}, [], {}, None, rules)
    # A build with a pool has the easy swim go first; the week itself is not touched here.
    assert [s["date"] for s in race["left_out"]] == ["2027-01-14"]
    assert len(race["sessions"]) == 1 and race["checks"] == []


def test_every_warning_of_a_built_season_has_its_sentence(audit) -> None:
    """The builder writes the Dutch from the shared catalogue (#972): none is left empty."""
    seen = set()
    for case in plan_audit.fast(DEFS)[::9]:
        season, _, _ = plan_audit.build(audit, case)
        for note in season["notes"] if season else ():
            if "text" not in note:
                continue
            assert note["text"] and "{" not in note["text"], note
            english = plan_texts.text(note, "en")
            assert english and "{" not in english, note
            seen.add(note["kind"])
    assert len(seen) >= 4, seen
