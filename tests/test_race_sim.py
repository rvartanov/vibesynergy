"""#786: the race profile, the race simulation check and the BRICK-2 pair count.

Synthetic data only: sessions as dicts, the profile from the seed knowledge base."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from test_long_sessions import _draft, _settings
from test_long_sessions import kb as kb

from vibesynergy.query import brick_pairs, plan_invariants, race_profile, season_method


def _found() -> dict[str, Any]:
    return race_profile.load(None)


def _sim(*parts: tuple[str, str, str]) -> dict[str, Any]:
    sessions = [
        {
            "date": "2027-05-01",
            "slot": f"ms{i}-{sport}",
            "sport": sport,
            "name": "Sim",
            "description": text,
        }
        for i, (sport, text, _) in enumerate(parts, 1)
    ]
    return {"weeks": [{"sessions": sessions}]}


def _check(season: dict[str, Any], distance: str = "full") -> list[Any]:
    case = SimpleNamespace(id="synthetic", sport="triathlon", distance=distance)
    ctx = SimpleNamespace(engine=None)
    return plan_invariants._race_sim_matches(ctx, case, season, None, None)  # pyright: ignore[reportPrivateUsage]


def test_the_seed_has_a_profile_per_format_and_distance() -> None:
    profile = race_profile.profile_for(_found(), "triathlon", "full")
    assert profile is not None
    assert profile["terrain"]["ride"] == "road"
    assert profile["sim"]["ride"] == (0.65, 0.75)
    assert race_profile.profile_for(_found(), "triathlon", "nope") is None


def test_a_simulation_that_matches_the_profile_passes() -> None:
    season = _sim(
        ("swim", "open water, 1900 m", ""),
        ("ride", "wegrit at 65-75% FTP", ""),
        ("run", "wegloop, 5 km", ""),
    )
    assert _check(season) == []


def test_a_terrain_that_is_not_the_races_is_named_from_any_part() -> None:
    season = _sim(
        ("swim", "open water", ""),
        ("ride", "endurance at 70% FTP", ""),
        ("run", "run the MTB course", ""),
    )
    (f,) = _check(season)
    assert f.invariant == "race_sim.matches_race" and f.severity == "warning"
    assert f.seen == "terrain ride mtb, race road"


def test_a_band_that_differs_needs_a_reason_in_the_text() -> None:
    bare = _sim(("ride", "steady at 72-78% FTP", ""), ("run", "off the bike", ""))
    (f,) = _check(bare)
    assert f.seen == "band ride 72-78, race 65-75, no reason"
    said = _sim(("ride", "72-78% FTP because the bike is shorter", ""), ("run", "x", ""))
    assert _check(said) == []


def test_a_sport_that_is_no_leg_of_the_race_is_named() -> None:
    season = _sim(("ride", "x", ""), ("strength", "x", ""))
    assert [f.seen for f in _check(season)] == ["sport strength is no leg of the race"]


def test_no_profile_or_no_simulation_gives_nothing() -> None:
    assert _check(_sim(("ride", "MTB 80-90% FTP", ""), ("run", "x", "")), "sprint") == []
    assert (
        _check({"weeks": [{"sessions": [{"date": "2027-05-01", "slot": "run", "sport": "run"}]}]})
        == []
    )


PAIR = (
    "```toml\n[brick_pair.full]\nlast_weeks = 10\ncount_min = 2\ncount_max = 3\nride_min = 240\n"
    "ride_max = 330\nrun_min = 30\nrun_max = 45\ndays_before_race = 14\n"
    'ride_templates = ["ride_brick"]\n```'
)
RULE = brick_pairs.rule(season_method.parse(PAIR), "full")


def _day(date: str, ride: int | None, run: int | None, template: str = "ride_brick") -> list[dict]:
    out = []
    if ride:
        out.append(
            {"date": date, "sport": "ride", "minutes": ride, "template": template, "role": "long"}
        )
    if run:
        out.append(
            {"date": date, "sport": "run", "minutes": run, "template": "run_brick", "role": "brick"}
        )
    return out


def _season(*days: list[dict]) -> dict[str, Any]:
    return {
        "race_date": "2027-06-20",
        "weeks": [{"start": "2027-06-14", "sessions": [s for d in days for s in d]}],
    }


def test_the_rule_is_read_from_the_method() -> None:
    assert RULE is not None and RULE["ride_templates"] == ["ride_brick"]
    assert brick_pairs.rule({}, "full") is None


def test_a_simulation_in_your_own_words_is_a_pair() -> None:
    def sim(ride: int) -> list[dict]:
        own = [("ride", ride, "ms2-ride"), ("run", 45, "ms3-run")]
        return [{"date": "2027-05-22", "sport": s, "minutes": m, "slot": x} for s, m, x in own]

    assert brick_pairs.count(_season(sim(240)), RULE) == (1, None)
    assert brick_pairs.count(_season(sim(150)), RULE) == (0, "ride_short")
    loose = [{**s, "slot": s["sport"]} for s in sim(240)]
    assert brick_pairs.count(_season(loose), RULE)[0] == 0


def test_only_valid_pairs_count() -> None:
    good = [_day("2027-05-08", 270, 40), _day("2027-05-22", 300, 35)]
    assert brick_pairs.count(_season(*good), RULE) == (2, None)
    assert (
        brick_pairs.count(_season(*good, _day("2027-06-12", 300, 40)), RULE)[0] == 2
    )  # 8 days out


def test_the_blocking_constraint_is_named() -> None:
    assert brick_pairs.count(_season(), RULE) == (0, "no_run")
    assert brick_pairs.count(_season(_day("2027-05-08", None, 40)), RULE) == (0, "no_ride")
    assert brick_pairs.count(_season(_day("2027-05-08", 120, 40)), RULE) == (0, "ride_short")
    plain = _day("2027-05-08", 270, 40, template="ride_endurance")
    assert brick_pairs.count(_season(plain), RULE) == (0, "ride_template")
    assert brick_pairs.count(_season(_day("2027-05-08", 270, 15)), RULE) == (0, "run_short")
    assert brick_pairs.count(_season(_day("2027-06-12", 270, 40)), RULE) == (0, "too_late")
    assert brick_pairs.count(_season(_day("2027-02-01", 270, 40)), RULE) == (0, "too_early")


def test_a_run_counts_only_straight_after_its_ride() -> None:
    def both(ride: dict[str, Any], run: dict[str, Any]) -> tuple[int, str | None]:
        a, b = _day("2027-05-08", 270, 40)
        return brick_pairs.count(_season([{**a, **ride}, {**b, **run}]), RULE)

    apart = (0, "run_apart")
    assert both({"time": "evening"}, {"time": "morning"}) == apart
    assert both({"time": "morning"}, {"time": "evening"}) == apart  # hours between them
    assert both({"slot": "ms2-ride"}, {"slot": "ms1-run"}) == apart
    assert both({"slot": "ms1-ride"}, {"slot": "msb2-run"}) == apart
    assert both({"slot": "ms1-ride"}, {"slot": "run"}) == apart
    assert both({"slot": "ms1-ride"}, {"slot": "ms2-run"}) == (1, None)
    assert both({"slot": "ride"}, {"slot": "run"}) == (1, None)
    assert both({"time": "morning"}, {"time": "morning"}) == (1, None)
    # A second brick run that day does not hide the one that follows the ride.
    ride, run = _day("2027-05-08", 270, 40)
    day = [{**run, "slot": "msb1-run"}, {**ride, "slot": "ms1-ride"}, {**run, "slot": "ms2-run"}]
    assert brick_pairs.count(_season(day), RULE) == (1, None)


def test_brick_grows_fails_without_a_pair_and_names_why(kb) -> None:
    _settings(kb, method="friel")
    season = _draft(kb)
    ctx = SimpleNamespace(engine=kb.engine)
    case = SimpleNamespace(id="synthetic", distance="full", sport="triathlon")
    found = plan_invariants._brick_grows(  # pyright: ignore[reportPrivateUsage]
        ctx, case, season, None, {**season_method.load(kb.engine), **season_method.parse(PAIR)}
    )
    pair = [f for f in found if "valid ride+run pairs" in f.seen]
    assert len(pair) == 1 and pair[0].severity == "error" and "blocked by" in pair[0].seen


def _weeks(n: int) -> list[dict]:
    from datetime import date, timedelta

    first = date(2027, 4, 5)  # a Monday, 11 weeks before the race of the pair tests
    return [
        {"monday": first + timedelta(weeks=i), "kind": "recovery" if i % 4 == 3 else "load"}
        for i in range(n)
    ]


def test_the_planner_picks_the_last_load_weeks_of_the_window() -> None:
    from datetime import date

    plan = brick_pairs.Planner(RULE, date(2027, 6, 20), _weeks(11), set())
    mondays = sorted(plan.targets)
    assert len(mondays) == 2 and all(m <= date(2027, 6, 6) for m in mondays)
    assert mondays[-1] == max(plan.candidates)
    assert plan.wants(mondays[0]) and not plan.wants(date(2027, 4, 5))
    plan.made()
    plan.made()
    assert not plan.wants(mondays[0])


def test_a_week_with_another_race_is_no_candidate() -> None:
    from datetime import date

    busy = {date(2027, 5, 15)}
    plan = brick_pairs.Planner(RULE, date(2027, 6, 20), _weeks(11), busy)
    assert date(2027, 5, 10) not in plan.candidates


def test_a_long_brick_ride_has_race_pace_blocks_and_no_cool_down() -> None:
    from vibesynergy.query import workout_library as wl

    out = wl.render("ride_brick", "en", None, minutes=270)
    assert out["seconds"] == 270 * 60
    assert "cooldown" not in out["text"].lower().split("\n\n", 1)[-1]
    assert out["text"].count("Race pace, steady") == 2
    assert "FUEL-2" in out["text"]
    short = wl.render("ride_brick", "en", None, minutes=105)
    assert "Race pace" not in short["text"]
