"""#290 R1, R2, R7: what one day holds, hard sessions per day and week, and race-pace
blocks that fit the minutes asked.

Every athlete, race and moment here is made up. The seasons are built on the seed KB (the
method articles in ``docs/plan-methods``, the workout method's seed and the synthetic
season method of the plan audit)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

import pytest
from test_plan_audit import DEFS, SYNTHETIC

from vibesynergy.query import (
    plan_audit,
    plan_builder,
    plan_invariants,
    plan_methods,
    workout_library,
    workout_method,
)
from vibesynergy.query.plan_audit import Case

LIGHT = ("mobility", "core")


@pytest.fixture(scope="module")
def kb(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("day"), missing=SYNTHETIC) as rt:
        yield rt


def _season(rt: Any, case: Case) -> dict[str, Any]:
    season, refused, error = plan_audit.build(rt, case)
    assert season is not None, (refused, error)
    return season


def _days(w: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for s in w["sessions"]:
        if s["sport"] not in LIGHT:
            out.setdefault(s["date"], []).append(s)
    return out


def _hard(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        s
        for s in found
        if s.get("load") == "hard" and s["sport"] not in ("strength", *LIGHT) and not s.get("fixed")
    ]


def _rules(method: str) -> dict[str, Any]:
    defn = DEFS[method]
    return plan_methods.SeasonPlan(defn, defn.data, {}, None).day_load()[0]


# --- R1: few training days -------------------------------------------------------------------


def test_two_training_days_never_pile_a_week_onto_one_day(kb) -> None:
    """Friel full distance on Saturday and Sunday only: each day holds at most the method's
    sessions, one hard session, and its share of the week's hours; what did not fit is
    named in the notes."""
    case = Case("friel", "triathlon", "full", 20, (9.0, 13.0), rest_days=(0, 1, 2, 3, 4))
    season = _season(kb, case)
    rules = _rules("friel")
    assert (rules["sessions"], rules["hard"], rules["hard_per_sport"]) == (2, 2, 1)
    for w in season["weeks"]:
        cap = rules["week_share"] * w["hours"] * 60 + plan_builder.ROUND_DAY
        for day, found in _days(w).items():
            assert date.fromisoformat(day).weekday() in (5, 6)
            assert len(found) <= rules["sessions"], (day, [s["name"] for s in found])
            assert len(_hard(found)) <= rules["hard"], day
            assert len({s["sport"] for s in _hard(found)}) == len(_hard(found)), day
            if len(found) > 1:
                assert sum(s["minutes"] for s in found) <= cap, day
    named = [
        n
        for n in season["notes"]
        if n.get("kind") == "incomplete" and "dag" in n["text"] and n.get("problem")
    ]
    assert named, "the sessions that did not fit are named"
    assert not [n for n in season["notes"] if n.get("rule") == "day_load"]


def test_a_marathon_on_two_days_has_no_third_session_on_a_day(kb) -> None:
    """Hansons on Tuesday and Friday: speed, the long run and strength never share a day."""
    case = Case("hansons", "run", "marathon", 20, (6.0, 9.0), rest_days=(0, 2, 3, 5, 6))
    season = _season(kb, case)
    for w in season["weeks"]:
        for day, found in _days(w).items():
            assert len(found) <= 2, (day, [(s["sport"], s.get("role")) for s in found])


def test_a_full_day_keeps_the_sessions_the_method_keeps_first() -> None:
    """The order a full day gives up its sessions is the method's ``keep``."""
    assert _rules("friel")["keep"][0] == "key1"
    assert _rules("friel")["keep"][-1] == "strength"


def test_a_method_without_day_load_uses_the_labelled_fallback_and_names_it(kb) -> None:
    defn = DEFS["polarised"]
    data = {k: v for k, v in defn.data.items() if k != "day_load"}
    plan = plan_methods.SeasonPlan(defn, data, {}, None)
    rules, missing = plan.day_load()
    assert rules == plan_methods.DAY_LOAD_FALLBACK
    assert missing == [f"day_load.{k}" for k in plan_methods.DAY_LOAD_FALLBACK]
    # A seed article has the whole table, so a season built on it names nothing.
    assert plan_methods.SeasonPlan(defn, defn.data, {}, None).day_load()[1] == []


def test_a_day_load_in_the_wrong_form_is_a_problem_of_the_article() -> None:
    defn = DEFS["polarised"]
    data = {**defn.data, "day_load": {"sessions": "two", "hard": 1, "keep": "key1"}}
    _, problems = plan_methods.check(data, "polarised")
    assert {"day_load.sessions", "day_load.keep"} <= set(problems)


# --- R2: hard sessions per day and per week --------------------------------------------------


def test_block_counts_hard_sessions_and_reads_the_week_kind(kb) -> None:
    """Block periodisation for a triathlon: a HIT week has the method's 5 hard sessions
    (not 5 per sport), a load week of the blocks phase its own number, and no day holds
    more than one hard session."""
    case = Case("block", "triathlon", "olympic", 16, (8.0, 12.0), rhythm="block")
    season = _season(kb, case)
    defn = DEFS["block"]
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    hit = [w for w in season["weeks"] if w.get("week_kind") == "hit_week"]
    assert hit
    for w in hit:
        # ``per_week`` counts hard days (#290 R2): five, each with one hard session a sport.
        assert len({s["date"] for s in _hard(w["sessions"])}) <= 5
        assert w["intensity"]["split"] == defn.data["intensity"]["hit_week"]
    for w in season["weeks"]:
        for day, found in _days(w).items():
            hard = _hard(found)
            assert len(hard) <= 2, (day, [s["name"] for s in found])
            assert len({s["sport"] for s in hard}) == len(hard), day
    # The table is read per week kind (it was never looked up before #290 R2).
    assert plan.per_week("blocks", "build", "load", "load") == 1
    assert plan.per_week("blocks", "build", "load", "hit_week") == 5
    load = plan.intensity("blocks", "build", "load", "load")
    assert load is not None and load["split"]["z3"] == 0.10


def test_the_norwegian_method_keeps_its_double_threshold_day(kb) -> None:
    """A method that says so holds two hard sessions on one day: Norwegian's double
    threshold day stays, also in a plan of running alone."""
    assert (_rules("norwegian")["hard"], _rules("norwegian")["hard_per_sport"]) == (2, 2)
    case = Case("norwegian", "run", "10k", 16, (6.0, 9.0))
    season = _season(kb, case)
    doubles = [
        day for w in season["weeks"] for day, found in _days(w).items() if len(_hard(found)) == 2
    ]
    assert doubles
    for w in season["weeks"]:
        for day, found in _days(w).items():
            assert len(_hard(found)) <= 2, day


def test_the_invariants_catch_a_stacked_day() -> None:
    """``day.load`` and ``hard.per_day`` on a made-up week with one overfull day."""
    monday = "2026-11-16"

    def s(sport: str, role: str, minutes: int, load: str) -> dict[str, Any]:
        return {"date": "2026-11-21", "sport": sport, "role": role, "minutes": minutes,
                "load": load}  # fmt: skip

    week = {
        "start": monday,
        "hours": 10.0,
        "kind": "load",
        "races": [],
        "sessions": [
            s("ride", "key1", 75, "hard"),
            s("run", "key1", 50, "hard"),
            s("ride", "long", 270, "easy"),
            s("swim", "easy", 35, "easy"),
        ],
    }
    # Three hard sessions, two of them rides: over the day's 2 and the ride's 1.
    week["sessions"].append(s("ride", "key2", 60, "hard"))
    season = {"weeks": [week], "notes": []}
    case = Case("friel", "triathlon", "full", 20, (9.0, 13.0))
    found = plan_invariants._day_load(None, case, season, None, {})  # pyright: ignore[reportPrivateUsage]
    assert {f.invariant for f in found} == {"day.load"}
    defn = DEFS["friel"]
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    found = plan_invariants._hard_per_day(None, case, season, plan, {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["hard.per_day", "hard.per_day"]
    week["sessions"] = week["sessions"][:2]
    assert not plan_invariants._hard_per_day(None, case, season, plan, {})  # pyright: ignore[reportPrivateUsage]
    week["sessions"] = [s("ride", "long", 270, "easy"), s("swim", "easy", 35, "easy")]
    assert not plan_invariants._day_load(None, case, season, None, {})  # pyright: ignore[reportPrivateUsage]


# --- Which session a full day gives up (#290 review) -----------------------------------------


def _friel(**more: Any) -> Case:
    """Friel full distance, 20 weeks, 9-13 hours: the made-up athlete of the review."""
    return Case("friel", "triathlon", "full", 20, (9.0, 13.0), **more)


SAT_SUN = (0, 1, 2, 3, 4)


def _load_weeks(season: dict[str, Any], phase: str | None = None) -> list[dict[str, Any]]:
    return [
        w for w in season["weeks"] if w["kind"] == "load" and (phase is None or w["phase"] == phase)
    ]


def _of(w: dict[str, Any], sport: str, role: str) -> list[dict[str, Any]]:
    return [
        s
        for s in w["sessions"]
        if s["sport"] == sport and s.get("role") == role and not s.get("fixed")
    ]


def _ratio(season: dict[str, Any]) -> float:
    found = [
        sum(s["minutes"] for s in w["sessions"] if not s.get("fixed")) / 60 / w["hours"]
        for w in season["weeks"]
        if w["hours"]
    ]
    return sum(found) / len(found)


def test_an_eased_key_session_ranks_as_an_easy_one() -> None:
    eased = {"sport": "run", "role": "key1", "load": "easy", "eased_for": "day_hard"}
    assert plan_builder.keep_role(eased) == "easy"
    assert plan_builder.keep_role({**eased, "eased_for": "day_minutes"}) == "key1"
    assert plan_builder.keep_role({"sport": "strength"}) == "strength"


def test_two_weekend_days_keep_the_long_ride_before_an_eased_run(kb) -> None:
    """Friel full on Saturday and Sunday: a build week does not keep an eased run key and
    leave the long ride out (it kept 4.7 of 12 hours)."""
    season = _season(kb, _friel(rest_days=SAT_SUN))
    build = _load_weeks(season, "build")
    assert build
    for w in build:
        assert _of(w, "ride", "long"), w["start"]
        assert not [s for s in w["sessions"] if plan_builder.keep_role(s) == "easy"], w["start"]
    assert _ratio(season) >= 0.6


def test_a_long_run_takes_the_place_of_an_easy_session_on_another_day(kb) -> None:
    """Friel full on Tuesday, Thursday and Sunday: the long run is never left out while an
    easy session stays in its week."""
    season = _season(kb, _friel(rest_days=(0, 2, 4, 5)))
    for w in _load_weeks(season, "build") + _load_weeks(season, "peak"):
        assert _of(w, "run", "long"), w["start"]
        assert _of(w, "ride", "long"), w["start"]


def test_two_days_with_two_fixed_saturday_moments_still_ride(kb) -> None:
    """Saturday holds the athlete's two moments, so Sunday is the only day with room: the
    rides keep their place there (it left 4 rides in a whole Ironman season)."""
    fixed = (
        {"day": 5, "kind": "swim", "name": "Club swim", "minutes": 60, "time": "morning",
         "load": "easy", "frequency": "weekly"},
        {"day": 5, "kind": "run", "name": "Run group", "minutes": 60, "time": "evening",
         "load": "easy", "frequency": "weekly"},
    )  # fmt: skip
    season = _season(kb, _friel(rest_days=SAT_SUN, fixed=fixed))
    rides = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "ride"]
    assert len(rides) >= 15
    strength = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "strength"]
    assert not strength, "strength ranks last and never takes the only free slot"


def test_the_minutes_cap_gives_up_by_the_method_order(kb) -> None:
    """Hansons on Tuesday and Friday: the key run with strides stays, an easy run gives
    way (the cap took the longest candidate, so the key went and the easy 75' stayed)."""
    season = _season(
        kb, Case("hansons", "run", "marathon", 20, (6.0, 9.0), rest_days=(0, 2, 3, 5, 6))
    )
    for w in _load_weeks(season):
        assert _of(w, "run", "key1"), w["start"]
        dropped = [c for c in w["checks"] if c["kind"] == "dropped" and c.get("role") == "key1"]
        assert not dropped, w["start"]


def test_block_keeps_key1_before_strength_and_swims_in_the_hit_week(kb) -> None:
    """Block triathlon: the base week's one hard slot goes to key1, not strength; the HIT
    week keeps its swims and shares its hard sessions over the sports."""
    case = Case("block", "triathlon", "olympic", 16, (8.0, 12.0), rhythm="block")
    season = _season(kb, case)
    first = season["weeks"][0]
    keys = [s for s in first["sessions"] if s.get("role") == "key1" and s.get("load") == "hard"]
    assert keys, [(s["sport"], s.get("role"), s.get("load")) for s in first["sessions"]]
    assert not [s for s in first["sessions"] if s["sport"] == "strength" and s["load"] == "hard"]
    hit = [w for w in season["weeks"] if w.get("week_kind") == "hit_week"]
    assert hit
    for w in hit:
        assert [s for s in w["sessions"] if s["sport"] == "swim"], w["start"]
        sports = {s["sport"] for s in _hard(w["sessions"])}
        assert len(sports) >= 2, w["start"]


def test_a_week_far_below_its_target_says_so(kb) -> None:
    """A week the caps leave under 80% of its target hours gets one note with planned and
    target hours; the draft week carries them for the portal."""
    season = _season(kb, _friel(rest_days=SAT_SUN))
    notes = [n for n in season["notes"] if n.get("kind") == "week_short"]
    assert notes
    weeks = {w["start"]: w for w in season["weeks"]}
    assert len({n["week"] for n in notes}) == len(notes)
    for n in notes:
        w = weeks[n["week"]]
        assert w["short"] == {"planned": n["planned"], "target": n["target"]}
        assert n["planned"] < plan_builder.WEEK_SHORT * n["target"]
        assert "gepland" in n["text"] and "doel" in n["text"]
    # A week with every day free is near its target: no note.
    full = _season(kb, _friel())
    assert not [n for n in full["notes"] if n.get("kind") == "week_short"]


def test_the_norwegian_fallback_keeps_the_double_threshold_day() -> None:
    """Without ``[day_load]`` (the live KB until it syncs) the fallback reads the method's
    own pattern: Norwegian (doubles ``includes``, two keys on one day) keeps two hard
    sessions a day; a method without that keeps one."""
    defn = DEFS["norwegian"]
    data = {k: v for k, v in defn.data.items() if k != "day_load"}
    rules, missing = plan_methods.SeasonPlan(defn, data, {}, None).day_load()
    assert (rules["hard"], rules["hard_per_sport"]) == (2, 2)
    assert {"day_load.hard", "day_load.hard_per_sport"} <= set(missing)
    defn = DEFS["friel"]
    data = {k: v for k, v in defn.data.items() if k != "day_load"}
    multi = plan_methods.SeasonPlan(defn, data, {}, None, sport="triathlon").day_load()[0]
    assert (multi["hard"], multi["hard_per_sport"]) == (2, 1)
    single = plan_methods.SeasonPlan(defn, data, {}, None, sport="run").day_load()[0]
    assert single["hard"] == 1


def test_the_keep_order_invariant_catches_a_long_session_given_up_first() -> None:
    week = {
        "start": "2026-11-16",
        "hours": 10.0,
        "kind": "load",
        "phase": "build",
        "method_phase": "build",
        "races": [],
        "sessions": [
            {"date": "2026-11-21", "sport": "swim", "role": "easy", "minutes": 30, "load": "easy"},
        ],
        "checks": [
            {"kind": "dropped", "sport": "ride", "role": "long", "date": "2026-11-21",
             "why": "day_load", "name": "Long ride"},
        ],
    }  # fmt: skip
    season = {"weeks": [week], "notes": []}
    case = Case("friel", "triathlon", "full", 20, (9.0, 13.0))
    defn = DEFS["friel"]
    plan = plan_methods.SeasonPlan(defn, defn.data, {}, None)
    found = plan_invariants._keep_order(None, case, season, plan, {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["day.keep_order"]
    week["sessions"][0]["role"] = "key1"
    assert not plan_invariants._keep_order(None, case, season, plan, {})  # pyright: ignore[reportPrivateUsage]


# --- Hard sessions per day per method (#290 R2, second review) -------------------------------


def test_every_seed_method_gives_its_hard_sessions_a_day() -> None:
    """Each seed article states ``hard`` and ``hard_per_sport``: two across sports for a
    method that plans triathlon, one of a sport, Norwegian two of one sport; a run-only
    method one. A single-sport plan holds ``hard_per_sport`` a day in all."""
    for ident, defn in DEFS.items():
        table = defn.data["day_load"]
        assert {"hard", "hard_per_sport"} <= set(table), ident
        if ident == "norwegian":
            assert (table["hard"], table["hard_per_sport"]) == (2, 2)
        elif "triathlon" in defn.data["method"]["sports"]:
            assert (table["hard"], table["hard_per_sport"]) == (2, 1), ident
        else:
            assert (table["hard"], table["hard_per_sport"]) == (1, 1), ident
        run = plan_methods.SeasonPlan(defn, defn.data, {}, None, sport="run").day_load()[0]
        assert run["hard"] == (2 if ident == "norwegian" else 1), ident


def test_coggan_keeps_its_pattern_with_two_hard_sessions_on_a_day(kb) -> None:
    """Coggan olympic triathlon, 7-12 h, every day free: ``per_week`` counts hard days, so a
    build week keeps the ride and run key on one day and run and swim on another; never three
    hard sessions on one day, never two of one sport."""
    season = _season(kb, Case("coggan", "triathlon", "olympic", 20, (7.0, 12.0)))
    build = _load_weeks(season, "build")
    assert build
    for w in build:
        days = {d: _hard(found) for d, found in _days(w).items() if _hard(found)}
        assert all(len(h) <= 2 for h in days.values()), w["start"]
        assert all(len({s["sport"] for s in h}) == len(h) for h in days.values())
        pairs = [frozenset(s["sport"] for s in h) for h in days.values() if len(h) == 2]
        assert frozenset({"ride", "run"}) in pairs, (w["start"], pairs)
        assert frozenset({"run", "swim"}) in pairs, (w["start"], pairs)


def test_polarised_keeps_the_ride_key_hard_in_build_weeks(kb) -> None:
    season = _season(kb, Case("polarised", "triathlon", "olympic", 20, (14.0, 14.0)))
    build = _load_weeks(season, "build")
    assert build
    for w in build:
        rides = _of(w, "ride", "key1")
        assert rides and all(s["load"] == "hard" for s in rides), w["start"]


def test_equal_hard_sessions_take_turns_over_the_weeks() -> None:
    """Two key1 sessions of different sports on a day that holds one: never decided by list
    order or sport name; the sport that gave its hard slot up before keeps it next time."""

    def key(sport: str) -> dict[str, Any]:
        return {"date": "2026-11-17", "sport": sport, "role": "key1", "load": "hard",
                "minutes": 60, "name": f"{sport} key", "template": f"{sport}_x"}  # fmt: skip

    gave_up: Counter[str] = Counter()
    eased = []
    for order in (("run", "ride"), ("ride", "run"), ("run", "ride"), ("ride", "run")):
        out = plan_builder._hard_per_day(  # pyright: ignore[reportPrivateUsage]
            [key(sport) for sport in order], None, None, set(), 1, 1, gave_up
        )
        eased += [s["was"]["sport"] for s in out if s.get("was")]
    assert sorted(eased) == ["ride", "ride", "run", "run"]
    assert eased[0] != eased[1]


def test_the_run_key_is_not_the_one_eased_every_week(kb) -> None:
    for case in (
        _friel(rest_days=SAT_SUN),
        Case("coggan", "triathlon", "olympic", 20, (7.0, 12.0)),
    ):
        season = _season(kb, case)
        weeks = [w for w in season["weeks"] if _of(w, "run", "key1") or _of(w, "ride", "key1")]
        eased = [
            w["start"]
            for w in weeks
            if any(s.get("eased_for") == "day_hard" for s in _of(w, "run", "key1"))
        ]
        assert len(eased) < len(weeks), case.method


def test_a_race_week_gets_no_week_short_note(kb) -> None:
    season = _season(kb, _friel(rest_days=SAT_SUN))
    raced = {w["start"] for w in season["weeks"] if w["kind"] == "race" or w["races"]}
    assert raced
    assert not [n for n in season["notes"] if n.get("kind") == "week_short" and n["week"] in raced]


# --- R7: race-pace blocks fit the minutes asked ----------------------------------------------


@pytest.fixture(scope="module")
def method(kb) -> Any:
    return workout_method.load(kb.engine)


@pytest.mark.parametrize("template", ["run_mp", "daniels_m"])
@pytest.mark.parametrize("minutes", [15, 25, 45, 60])
def test_a_race_pace_session_never_runs_over_the_minutes_asked(method, template, minutes):
    done = workout_library.render(template, "nl", method, minutes=minutes)
    assert done["seconds"] <= minutes * 60
    params = workout_library.defaults(template, method)
    share = params["block_minutes"] / params["minutes"]
    assert done["params"]["block_minutes"] <= max(1, round(minutes * share))
    if "block_minutes" in (method.values(template).get("name") or {}).get("nl", ""):
        assert f"{done['params']['block_minutes']}'" in done["name"]


@pytest.mark.parametrize("template", ["run_mp", "daniels_m"])
def test_a_race_pace_session_keeps_its_block_at_its_own_length_and_beyond(method, template):
    params = workout_library.defaults(template, method)
    done = workout_library.render(template, "nl", method, minutes=params["minutes"])
    assert done["params"]["block_minutes"] == params["block_minutes"]
    assert done["seconds"] == params["minutes"] * 60
    longer = workout_library.render(template, "nl", method, minutes=params["minutes"] + 30)
    assert longer["params"]["block_minutes"] == params["block_minutes"]


def test_a_block_the_caller_names_is_kept_within_the_session(method) -> None:
    done = workout_library.render("run_mp", "nl", method, minutes=60, block_minutes=30)
    assert done["params"]["block_minutes"] == 30 and done["seconds"] == 60 * 60
    # A named block as long as the session or longer: the warm-up stays, the block is
    # shorter (the template's own warm-up of 10 minutes).
    short = workout_library.render("run_mp", "nl", method, minutes=20, block_minutes=30)
    assert short["params"]["block_minutes"] == 10 and short["seconds"] == 20 * 60
    same = workout_library.render("run_mp", "nl", method, minutes=30, block_minutes=30)
    assert same["params"]["block_minutes"] == 20 and same["seconds"] == 30 * 60
    assert "Warm" in same["text"] or "warm" in same["text"].lower()


@pytest.mark.parametrize("template", ["run_mp", "daniels_m"])
@pytest.mark.parametrize("minutes", [12, 15, 25])
def test_a_short_race_pace_session_keeps_its_warm_up(method, template, minutes) -> None:
    """The block gives way to the template's warm-up, never the other way round."""
    warm = method.values(template)["steps"]["warmup"]["minutes"]
    done = workout_library.render(template, "nl", method, minutes=minutes)
    assert done["params"]["block_minutes"] <= minutes - warm
    assert done["seconds"] <= minutes * 60


def test_the_matrix_has_the_new_invariants() -> None:
    found = plan_invariants.INVARIANTS
    assert {"day.load", "hard.per_day", "day.keep_order"} <= set(found)
    assert {found["day.load"].severity, found["hard.per_day"].severity} == {"error"}
