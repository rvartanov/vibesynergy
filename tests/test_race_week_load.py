"""#290 phase B (F30, F31, F32): a race's week and the days after it.

A B race's week loses volume: what cannot be on its day because of the easy days before the
race stays there as its easier template or goes; nothing moves onto the week's other days,
which stay as full as a normal load day of the phase. The long sessions of the week keep
the KB's ``[races.<P>] long_share`` of their minutes (F30). A B or C race of a sport that
takes at least as long as the week's long session of that sport is that week's long
session: the long session is not planned (F31). The days after a B or C race hold no test
and no key or hard session, as many as the KB's ``[races.<P>] recovery_days`` give for the
race's length (its goal time, else its distance at ``[race_length] minutes_per_km``; F32).
Without a rule the builder does what it did before and names the rule.

Synthetic data only: made-up races and settings; the synthetic season method of the tests
(``test_race_blocks.SEASON``) holds the rules."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from test_long_sessions import RACE as MAIN_RACE
from test_long_sessions import (
    TODAY,
    _draft,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_tests_and_race_weeks import B_RACE, SEASON_KB, _b_half, _day
from tests_helpers import add_race

from vibesynergy.query import plan_audit, plan_builder, plan_invariants, season_method

KEYS = ("key1", "key2", "key3")


def _case(*races: plan_audit.Race, **extra: Any) -> Any:
    """A made-up audit case with the races the test added, for the invariants."""

    class Case:
        id = "made-up"
        fixed = ()
        start = TODAY + timedelta(days=7)

        def settings(self) -> dict[str, Any]:
            return extra

    case = Case()
    case.races = races  # type: ignore[attr-defined]
    return case


def _week_of(season: dict[str, Any], day: date) -> dict[str, Any]:
    monday = day - timedelta(days=day.weekday())
    return next(w for w in season["weeks"] if w["start"] == monday.isoformat())


def _race(day: date, sport: str, km: float, priority: str) -> plan_audit.Race:
    """The audit's race for a race the test added (its week counted from the season's start)."""
    start = TODAY + timedelta(days=7)
    return plan_audit.Race("Made-up race", sport, km, priority, (day - start).days // 7)


def _kb(rt) -> dict[str, Any]:
    return season_method.load(rt.engine)


# --- F30: a B race's week loses volume ------------------------------------------------------


def test_a_b_race_week_loses_volume_instead_of_crowding_its_days(kb) -> None:  # noqa: F811
    """A half marathon as a B race on a Sunday in the build, two sessions a day at most: the
    long ride of the race weekend and the key sessions of its easy days do not move to Monday
    to Thursday. The week's hours before the race stay within the KB's share, no day is
    fuller than a normal load day, and the plan says what went."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1", preferences={"max_per_day": 2})
    _b_half(kb)
    season = _draft(kb)
    week = _week_of(season, B_RACE)
    # Nothing moves within the week: not for the race, not for the week's hard days.
    assert not [s for s in week["sessions"] if s.get("moved_for")], week["sessions"]
    case = _case(_race(B_RACE, "run", 21.1, "B"), preferences={"max_per_day": 2})
    rules = _kb(kb)
    for check in (
        plan_invariants._race_week_load,
        plan_invariants._race_easy_days,
        plan_invariants._race_recovery,
    ):
        assert not check(None, case, season, None, rules), check.__name__
    planned = sum(s["minutes"] for s in week["sessions"] if _day(s) < B_RACE)
    assert planned <= week["hours"] * 60 + 5 * len(week["sessions"])
    kinds = {c["kind"] for c in week["checks"]}
    assert kinds & {"race_dropped", "race_eased", "race_shortened"}, week["checks"]
    texts = [n["text"] for n in season["notes"] if n.get("kind") == "incomplete"]
    assert any("in een wedstrijdweek" in t for t in texts), texts


def test_the_long_sessions_of_a_b_race_week_keep_the_kb_share(kb) -> None:  # noqa: F811
    """A B race in another sport on a Wednesday: the long sessions at the weekend keep half
    their minutes (``long_share`` 0.5); without the rule they stay and the rule is named."""
    wednesday = B_RACE - timedelta(days=4)
    add_race(kb.engine, "Lakeside swim", wednesday, "B", sport="swim", distance_m=1500)
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    season = _draft(kb)
    _season_kb(kb, SEASON_KB.replace("long_share = 0.5\n", ""))
    plain = _draft(kb)
    week, before = _week_of(season, wednesday), _week_of(plain, wednesday)
    for sport in ("ride", "run"):
        (long,) = [s for s in week["sessions"] if s["sport"] == sport and s["role"] == "long"]
        (full,) = [s for s in before["sessions"] if s["sport"] == sport and s["role"] == "long"]
        assert long["minutes"] <= full["minutes"] * 0.5 + 5, (sport, long, full)
        assert long["eased_for"] == "race"
    rules = {n.get("rule") for n in plain["notes"]}
    assert "races.B.long_share" in rules
    assert "races.B.long_share" not in {n.get("rule") for n in season["notes"]}


# --- F31: a long race is the week's long session ------------------------------------------------


def test_a_long_c_race_is_that_weeks_long_run(kb) -> None:  # noqa: F811
    """A 25 km trail run as a C race on a Saturday takes longer than the week's long run
    (6 min a km in the synthetic season method): no long run that week, not even moved to
    the days before. A 5 km race the same day is shorter: the long run stays."""
    saturday = B_RACE - timedelta(days=1)
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    add_race(kb.engine, "Forest trail", saturday, "C", sport="run", distance_m=25000)
    season = _draft(kb)
    week = _week_of(season, saturday)
    assert not [s for s in week["sessions"] if s["sport"] == "run" and s["role"] == "long"]
    assert any(c["kind"] == "race_long" for c in week["checks"]), week["checks"]
    case = _case(_race(saturday, "run", 25.0, "C"))
    assert not plan_invariants._race_long_session(None, case, season, None, _kb(kb))
    # The race is short: the long run of the week stays.
    case = _case(_race(saturday, "run", 5.0, "C"))
    from vibesynergy.store.schema import calendar_item

    with kb.engine.begin() as conn:
        conn.execute(calendar_item.update().values(distance_m=5000))
    short = _draft(kb)
    longs = [
        s
        for s in _week_of(short, saturday)["sessions"]
        if s["sport"] == "run" and s["role"] == "long"
    ]
    assert longs
    assert not plan_invariants._race_long_session(None, case, short, None, _kb(kb))


def test_a_goal_time_sets_the_race_length() -> None:
    rules = {"race_length": {"minutes_per_km": {"run": 6.0}}}
    race = {"sport": "run", "distance_m": 10000, "extra": {"goal_time": "1:05:30"}}
    assert plan_builder.race_minutes(race, rules) == 65.5
    assert plan_builder.race_minutes({"sport": "run", "distance_m": 10000}, rules) == 60.0
    assert plan_builder.race_minutes({"sport": "run", "distance_m": 10000}, {}) is None


# --- F32: recovery after a race -----------------------------------------------------------------


def test_no_test_or_hard_session_in_the_recovery_after_a_race(kb) -> None:  # noqa: F811
    """A B half marathon (about two hours at 6 min a km): the KB gives it three days of
    recovery. Monday to Wednesday after it hold no test and no key or hard session; without
    the rule only the race's easy day after it holds, and the plan names the rule."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    _b_half(kb)
    lacking: set[str] = set()
    race = {"sport": "run", "distance_m": 21100, "priority": "B"}
    rules = season_method.parse(f"```toml\n{SEASON_KB}\n```")
    assert plan_builder.recovery_days(race, rules, lacking) == 3 and not lacking
    season = _draft(kb)
    after = {B_RACE + timedelta(days=k) for k in (1, 2, 3)}
    for w in season["weeks"]:
        for s in w["sessions"]:
            if _day(s) in after and not s.get("fixed") and s["sport"] in ("run", "ride", "swim"):
                assert s.get("role") != "test", s
                assert not (s.get("role") in KEYS and not s.get("eased_for")), s
                assert s.get("load") != "hard", s
    case = _case(_race(B_RACE, "run", 21.1, "B"))
    assert not plan_invariants._race_recovery(None, case, season, None, _kb(kb))
    # Without the rule: as before, and named.
    _season_kb(kb, SEASON_KB.replace("recovery_days = [", "old_recovery_days = ["))
    plain = _draft(kb)
    assert {"races.B.recovery_days", "races.C.recovery_days"} & {
        n.get("rule") for n in plain["notes"]
    }
    assert plan_builder.recovery_days(race, {}, lacking) is None
    assert "races.B.recovery_days" in lacking


# --- F34: one calm notice for the hours the sessions cannot hold ---------------------------------


def test_the_hours_the_sessions_cannot_hold_are_one_calm_notice() -> None:
    below = {
        "ride": [("2027-02-01", 90.0), ("2027-02-08", 120.0)],
        "run": [("2027-02-08", 45.0)],
        "swim": [("2027-03-01", 30.0)],
    }
    note = plan_builder.limits_note(below)
    assert note["kind"] == "limits"
    assert note["sports"] == {"ride": 2.0, "run": 0.8, "swim": 0.5}
    assert note["weeks"] == ["2027-02-01", "2027-02-08", "2027-03-01"]
    text = note["text"]
    assert text.startswith("Je urendoel is in 3 weken hoger dan de sessies kunnen bevatten")
    assert "fietsen tot 2,0 u en hardlopen tot 0,8 u en zwemmen tot 0,5 u" in text
    assert "Je hoeft niets te doen" in text and "voeg dan een dag voor die sport toe" in text
    (one,) = [n for n in plan_builder.completeness_notes([], 0, below) if n["kind"] == "limits"]
    assert one == note


def test_hours_the_sessions_cannot_hold_raise_no_alarm() -> None:
    from vibesynergy import alerts, i18n

    tr = i18n.translator("en")
    calm = {"reason": "Made-up change", "flags": [{"kind": "limits", "text": "x"}]}
    assert "Not every week" not in alerts.plan_revision_text(calm, tr)
    short = {"reason": "Made-up change", "flags": [{"kind": "incomplete", "text": "x"}]}
    assert "Not every week" in alerts.plan_revision_text(short, tr)


# --- #734: a race's own time counts in its week, recovery grows with its length ------------------


LOAD_KB = SEASON_KB.replace(
    "[races.C]\n", "[races.C]\nrace_load_share = 1.0\nrace_load_max_share = 0.8\n"
).replace("[races.B]\n", "[races.B]\nrace_load_share = 1.0\nrace_load_max_share = 0.8\n")


def test_a_long_c_race_counts_in_its_weeks_hours(kb) -> None:  # noqa: F811
    """A 30 km trail run as a C race on a Sunday (three hours at 6 min a km): its time comes
    off the week's hours, so the other sessions are shorter than without the rule, and the
    invariant ``week.race_load`` holds. Without the rule the week keeps its hours and the
    rule is named."""
    sunday = B_RACE + timedelta(days=0)
    _season_kb(kb, LOAD_KB)
    _settings(kb, rhythm="3:1")
    add_race(kb.engine, "Ridge trail", sunday, "C", sport="run", distance_m=30000)
    season = _draft(kb)
    week = _week_of(season, sunday)
    assert week["race_hours"] > 0
    assert week["race_load"][0]["minutes"] == 180.0
    case = _case(_race(sunday, "run", 30.0, "C"))
    rules = _kb(kb)
    assert not plan_invariants._race_own_load(None, case, season, None, rules)
    _season_kb(kb, SEASON_KB)
    plain = _draft(kb)
    assert {n.get("rule") for n in plain["notes"]} & {
        "races.B.race_load_share",
        "races.C.race_load_share",
    }
    before = _week_of(plain, sunday)
    assert before.get("race_hours", 0) == 0
    assert before["hours"] > week["hours"]
    # Counting the race on top of the full week fails the invariant.
    broken = plan_invariants._race_own_load(None, case, plain, None, rules)
    assert broken and broken[0].invariant == "week.race_load"


def test_the_race_that_closes_the_season_has_its_own_week(kb) -> None:  # noqa: F811
    """#969: a C race after the main one ends the season in a race week of its own. Its time
    is not taken off those hours, so it is not held against them either."""
    last = MAIN_RACE + timedelta(days=21)
    _season_kb(kb, LOAD_KB)
    _settings(kb, rhythm="3:1")
    add_race(kb.engine, "Ridge trail", last, "C", sport="run", distance_m=30000)
    season = _draft(kb)
    week = _week_of(season, last)
    assert (week["kind"], week["race_hours"], week["race_load"]) == ("race", 0, [])
    case = _case(_race(last, "run", 30.0, "C"))
    assert not plan_invariants._race_own_load(None, case, season, None, _kb(kb))


def test_race_time_is_capped_by_the_kb_share() -> None:
    rules = {
        "races": {"C": {"race_load_share": 1.0, "race_load_max_share": 0.5}},
        "race_length": {"minutes_per_km": {"run": 6.0}},
    }
    race = {"sport": "run", "distance_m": 50000, "priority": "C"}
    own, raw = plan_builder.race_own_hours([race], rules, 6.0, set())
    assert own == 3.0 and raw == 300.0
    target, back = plan_builder.week_target(3.0, [race], rules)
    assert (target, back) == (6.0, 3.0)
    lacking: set[str] = set()
    assert plan_builder.race_own_hours([race], {}, 6.0, lacking) == (0.0, 0.0)
    assert lacking == {"races.C.race_load_share"}


def test_c_recovery_grows_with_the_race_length() -> None:
    """The season method's rows: a longer C race never recovers faster, and an ultra takes a
    week or more."""
    from pathlib import Path

    body = (Path(__file__).parent.parent / "docs/kb/season-method.md").read_text()
    rules = season_method.parse(body)
    days = []
    for km in (5, 10, 21.1, 30, 50, 100):
        race = {"sport": "run", "distance_m": km * 1000, "priority": "C"}
        days.append(plan_builder.recovery_days(race, rules, set()))
    assert days == sorted(days) and days[-1] >= 7 and days[0] < days[-1], days
