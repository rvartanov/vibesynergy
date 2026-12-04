"""#254: mixed-sport seasons. The A race sets the backbone; a B or C race in another sport
gets a race block from the KB season method's ``[blocks]``.

All names, dates and data are synthetic."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_coach_runner import KEY
from test_plan_preview import _next_monday, _revisions, _snapshot, _today
from tests_helpers import add_race

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.query import knowledge, plan_builder, plan_changes, plan_model, race_blocks
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import plan_session

TODAY = date(2026, 11, 9)  # a Monday
A_RACE = date(2027, 5, 23)  # a Sunday, 28 weeks on
B_RACE = date(2027, 3, 28)  # a Sunday, 20 weeks on

SEASON = """
[races.A]
recovery_weeks = 1

[races.B]
taper_weeks = 1
week_hours_share = 0.8
easy_days_before = 2
easy_days_after = 1
long_share = 0.5
recovery_days = [
  { up_to_minutes = 75, days = 2 },
  { up_to_minutes = 150, days = 3 },
  { days = 5 },
]

[races.C]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0
long_share = 1.0
recovery_days = [
  { up_to_minutes = 75, days = 1 },
  { up_to_minutes = 150, days = 2 },
  { days = 3 },
]

[race_length]
minutes_per_km = { run = 6.0, ride = 2.2, swim = 25.0, triathlon = 3.0 }
"""

BLOCKS = """
[blocks]
max_borrow_share = 0.3
taper_share = 0.6
hard_gap_days = 2

[blocks.priority.B]
sharpen = true

[blocks.priority.C]
sharpen = false

[blocks.propose]
c_within_days = 21

[blocks.run]
method = "pyramidal"
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "run_easy", long = "run_long", key1 = "run_intervals" }

[[blocks.run.doses]]
name = "5-10 km"
up_to_km = 10.5
maintenance_sessions = 2
maintenance_minutes = 40
sharpen_weeks = 4
min_sharpen_weeks = 2
sharpen_sessions = 3
long_from_minutes = 50
long_to_minutes = 70
specific_per_week = 1
finish = { specific_per_week = 0, sharpen_sessions = 2, long_to_minutes = 60 }
propose = "C"

[[blocks.run.doses]]
name = "halve marathon"
up_to_km = 21.5
maintenance_sessions = 2
maintenance_minutes = 40
sharpen_weeks = 6
min_sharpen_weeks = 3
sharpen_sessions = 3
long_from_minutes = 60
long_to_minutes = 105
specific_per_week = 1
finish = { specific_per_week = 0, long_to_minutes = 90, min_sharpen_weeks = 2 }
propose = "B"

[blocks.ride]
method = "coggan"
roles = { maintenance = "easy", long = "long", specific = "key1" }
templates = { easy = "ride_endurance", long = "ride_endurance", key1 = "ride_sweetspot" }

[[blocks.ride.doses]]
name = "tot 130 km"
up_to_km = 130
maintenance_sessions = 1
maintenance_minutes = 75
sharpen_weeks = 6
min_sharpen_weeks = 3
sharpen_sessions = 3
long_from_minutes = 120
long_to_minutes = 210
specific_per_week = 1
propose = "B"
"""


@pytest.fixture
def rt(runtime):
    """The runner on, and the replan task switched on (as in test_plan_preview)."""
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _season_kb(app, blocks: str = BLOCKS) -> None:
    knowledge.upsert_article(
        app.engine,
        slug="season-method",
        title="Seizoensmethode",
        topic="workout-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{SEASON}\n{blocks}\n```\n",
        author="athlete",
        status="active",
    )


def _settings(app, **extra: Any) -> None:
    prefs.save(
        app.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown Gran Fondo", "date": A_RACE.isoformat()}},
                "sport": "ride",
                "distance": "gran_fondo",
                "type": "road",
                "method": "friel",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
                "doubles": True,
                "recent": False,
                **extra,
            }
        },
    )


def _half(app, priority: str = "B", day: date = B_RACE, km: float | None = 21.1) -> str:
    return add_race(
        app.engine,
        "Riverside Half",
        day,
        priority,
        sport="run",
        distance_m=km * 1000 if km else None,
    )


def _draft(app) -> dict[str, Any]:
    return plan_builder.draft(app.engine, app.settings.data_dir, TODAY)


def _runs(week: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in week["sessions"] if s["sport"] == "run"]


def _hard_rides(week: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (s["date"], s["template"])
        for s in week["sessions"]
        if s["sport"] == "ride" and s.get("load") == "hard"
    ]


def _block(season: dict[str, Any]) -> dict[str, Any]:
    (found,) = season["blocks"]
    return found


def _block_notes(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for n in season["notes"] if n.get("kind") == "block"]


# --- the season engine ------------------------------------------------------------------------


def test_a_bike_a_and_run_b_season_gets_a_run_block_with_the_kb_dose(runtime) -> None:
    _season_kb(runtime)
    _settings(runtime, hours_min=8, hours_max=14)
    base = _draft(runtime)
    _half(runtime)
    season = _draft(runtime)
    block = _block(season)
    assert block["sport"] == "run" and block["dose"] == "halve marathon" and block["fits"]
    assert block["from_week"] == 1 and block["sharpen_weeks"] == 6 and block["taper_weeks"] == 1
    assert not _block_notes(season)
    race_week = next(i for i, w in enumerate(season["weeks"]) if w["start"] == "2027-03-22")
    sharpen = range(block["sharpen_from_week"] - 1, race_week - 1)
    for i, (before, week) in enumerate(zip(base["weeks"], season["weeks"], strict=True)):
        runs = _runs(week)
        # The bike's key sessions stay as they were, and the week's hours stay in the range;
        # the week after the race moves them past its recovery days (#290 F32: a half
        # marathon takes three days in the synthetic season method).
        if i == race_week + 1:
            assert len(_hard_rides(week)) == len(_hard_rides(before))
            assert all(day > "2027-03-31" for day, _ in _hard_rides(week))
        else:
            assert _hard_rides(week) == _hard_rides(before)
        assert week["hours"] <= before["hours"] <= 14  # less only in the B race's week
        assert sum(s["minutes"] for s in week["sessions"]) <= week["hours"] * 60 + 10
        if i > race_week:
            assert not runs  # the block ends with its race
        elif i < sharpen.start and week["kind"] == "load":
            # Maintenance all season: the KB's sessions and minutes.
            assert [(s["template"], s["minutes"]) for s in runs] == [("run_easy", 40)] * 2
        elif i in sharpen and week["kind"] == "load":
            templates = sorted(s["template"] for s in runs)
            assert templates == ["run_easy", "run_intervals", "run_long"]
            # The specific session keeps the hard-day spacing with the bike's key session.
            hard = next(s for s in runs if s["template"] == "run_intervals")
            for day, _ in _hard_rides(week):
                gap = abs((date.fromisoformat(day) - date.fromisoformat(hard["date"])).days)
                assert gap >= 2
    longs = [s["minutes"] for w in season["weeks"] for s in _runs(w) if s["template"] == "run_long"]
    assert max(longs) == 105  # the KB's long run for a half, in the last load week
    assert "loopblok vanaf week 1" in block["text"]
    assert any(n.get("kind") == "block_plan" for n in season["notes"])


def test_with_methods_the_sport_method_fills_the_block_and_the_hard_days_count_together(
    runtime,
) -> None:
    from test_plan_methods import _method_kb, _workout_kb

    _workout_kb(runtime)
    _method_kb(runtime)
    _season_kb(runtime)
    _settings(runtime, method="coggan", hours_min=8, hours_max=14)
    base = _draft(runtime)
    _half(runtime)
    season = _draft(runtime)
    # Coggan names pyramidal for running: its roles fill the block.
    assert season["block_methods"] == {"run": "pyramidal"}
    block = _block(season)
    for before, week in zip(base["weeks"], season["weeks"], strict=True):
        if week["races"]:
            # The B race is one of its week's hard days (``race_counts``, #290 F9).
            assert set(_hard_rides(week)) < set(_hard_rides(before))
        else:
            assert _hard_rides(week) == _hard_rides(before)
        hard_runs = [s for s in _runs(week) if s.get("load") == "hard"]
        # Coggan's hard days are the bike's: a hard run beyond them is eased, never a ride.
        assert len({d for d, _ in _hard_rides(week)} | {s["date"] for s in hard_runs}) <= 2
    eased = [s for w in season["weeks"] for s in _runs(w) if s.get("eased_for") == "hard_days"]
    assert eased and block["eased_specific"]
    (note,) = _block_notes(season)
    assert "hard_days" in note["reasons"]
    assert {c["choice"] for c in note["choices"]} >= {"finish", "C", "accept"}


def test_an_impossible_combination_warns_with_the_choices(runtime) -> None:
    _season_kb(runtime)
    _settings(runtime, hours_min=4, hours_max=5)
    ident = _half(runtime)
    season = _draft(runtime)
    (note,) = _block_notes(season)
    assert note["reasons"] == ["hours"] and note["race"]["id"] == ident
    choices = {c["choice"]: c for c in note["choices"]}
    assert set(choices) == {"finish", "C", "hours", "accept"}
    assert choices["hours"]["hours_max"] > 5
    # The block is still built as far as it fits: nothing silently dropped.
    assert any(_runs(w) for w in season["weeks"])
    assert not _block(season)["fits"]


def test_too_few_weeks_warns_without_the_hours_choice(runtime) -> None:
    _season_kb(runtime)
    _settings(runtime, hours_min=8, hours_max=14)
    _half(runtime, day=TODAY + timedelta(days=20))  # three weeks on
    season = _draft(runtime)
    (note,) = _block_notes(season)
    assert note["reasons"] == ["weeks"]
    assert {c["choice"] for c in note["choices"]} == {"finish", "C", "accept"}


def test_the_athletes_choices_change_the_block(runtime) -> None:
    _season_kb(runtime)
    ident = _half(runtime)
    # Finish: the KB's finish dose, no specific session, a shorter long run.
    _settings(runtime, hours_min=4, hours_max=5, race_blocks={ident: "finish"})
    season = _draft(runtime)
    runs = [s for w in season["weeks"] for s in _runs(w)]
    assert not [s for s in runs if s["template"] == "run_intervals"]
    assert _block(season)["goal"] == "finish" and _block(season)["long_to_minutes"] == 90
    # Accept: the whole dose, and only a note that the risk is his.
    _settings(runtime, hours_min=4, hours_max=5, race_blocks={ident: "accept"})
    season = _draft(runtime)
    (note,) = _block_notes(season)
    assert note["reason"] == "accepted" and "choices" not in note
    longs = [s["minutes"] for w in season["weeks"] for s in _runs(w) if s["template"] == "run_long"]
    assert max(longs) == 105
    # C: maintenance only, no sharpening.
    _settings(runtime, hours_min=4, hours_max=5)
    add_race(
        runtime.engine,
        "Riverside Half",
        B_RACE,
        "C",
        sport="run",
        distance_m=21100.0,
        id="other-half",
    )
    with runtime.engine.begin() as conn:
        from vibesynergy.store.schema import race

        conn.execute(race.delete().where(race.c.id == ident))
    season = _draft(runtime)
    templates = {s["template"] for w in season["weeks"] for s in _runs(w)}
    assert templates == {"run_easy"}
    assert _block(season)["sharpen_weeks"] == 0


def test_no_block_when_the_athlete_says_no_or_the_kb_has_no_rule(runtime) -> None:
    _half(runtime)
    _settings(runtime)
    season = _draft(runtime)
    assert not any(_runs(w) for w in season["weeks"])
    assert {"kind": "kb_rule_missing", "rule": "blocks"} in season["notes"]
    _season_kb(runtime)
    _settings(runtime, block_sports={"run": False})
    season = _draft(runtime)
    assert not season["blocks"] and not any(_runs(w) for w in season["weeks"])


def test_a_race_without_a_distance_is_named(runtime) -> None:
    _season_kb(runtime)
    _settings(runtime)
    _half(runtime, km=None)
    season = _draft(runtime)
    (note,) = _block_notes(season)
    assert note["reason"] == "distance" and not season["blocks"]


def test_the_builder_lists_the_season_races_with_proposals(runtime) -> None:
    _season_kb(runtime)
    goal = add_race(runtime.engine, "Hometown Gran Fondo", A_RACE, "A", sport="ride")
    _settings(runtime, goal={"race": goal})
    half = _half(runtime, priority=None)  # type: ignore[arg-type]
    ten = add_race(
        runtime.engine, "Park 10K", date(2027, 1, 17), None, sport="run", distance_m=10000.0
    )
    near = add_race(
        runtime.engine,
        "Late 10K",
        A_RACE - timedelta(days=14),
        None,
        sport="run",
        distance_m=21000.0,
    )
    info = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    found = {r["id"]: r for r in info["season_races"]}
    assert found[goal]["proposed"] == "A" and found[goal]["goal"]
    assert found[half]["proposed"] == "B" and found[half]["block"]
    assert found[ten]["proposed"] == "C"
    assert found[near]["proposed"] == "C"  # too close to the A race
    (sport,) = info["choices"]["block_sports"]
    assert sport["sport"] == "run" and sport["suggested"] == "pyramidal" and sport["on"]


def test_block_settings_are_checked() -> None:
    assert plan_builder.validate({"block_sports": {"run": False}}) == {
        "block_sports": {"run": False}
    }
    assert plan_builder.validate({"race_blocks": {"x": "finish"}}) == {
        "race_blocks": {"x": "finish"}
    }
    for bad in (
        {"block_sports": {"trail": True}},
        {"block_sports": {"run": "no"}},
        {"race_blocks": {"x": "skip"}},
        {"race_blocks": ["x"]},
    ):
        with pytest.raises(ValueError):
            plan_builder.validate(bad)


def test_the_kb_seed_reads_and_every_dose_is_complete() -> None:
    from vibesynergy.query import season_method

    kb = season_method.parse(f"```toml\n{SEASON}\n{BLOCKS}\n```")
    cfg = race_blocks.config(kb)
    assert cfg is not None
    for sport in ("run", "ride"):
        for row in cfg[sport]["doses"]:
            found, missing = race_blocks.dose(cfg, sport, row.get("up_to_km", 500))
            assert found is not None and missing is None


# --- an event added to an active plan (#245 preview, Doorvoeren) ------------------------------


def _ride_season(app) -> date:
    today = _today(app)
    a_race = _next_monday(today) + timedelta(weeks=19, days=6)
    plan_model.create_plan(
        app.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=7 * 12),
        reason="new season",
        author="athlete",
    )
    _season_kb(app)
    prefs.save(
        app.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown Gran Fondo", "date": a_race.isoformat()}},
                "sport": "ride",
                "distance": "gran_fondo",
                "type": "road",
                "hours_min": 8,
                "hours_max": 14,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
            }
        },
    )
    plan_builder.apply(
        app.engine,
        app.settings.data_dir,
        today,
        reason="Seizoen opgebouwd",
        author="athlete",
        horizon_end=today + timedelta(days=8),
    )
    return a_race


def _run_sessions(app) -> list[dict[str, Any]]:
    with app.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(plan_session.c.sport == "Run")
            ).mappings()
        ]


def test_adding_a_run_race_previews_the_block_and_carries_out_one_revision(rt) -> None:
    a_race = _ride_season(rt)
    assert not _run_sessions(rt)
    day = a_race - timedelta(weeks=8)
    edit = {
        "subject": "race",
        "action": "add",
        "values": {
            "kind": "race",
            "name": "Canal Half",
            "date": day.isoformat(),
            "sport": "run",
            "priority": "B",
            "distance_km": 21.1,
        },
    }
    before = _snapshot(rt)
    found = plan_changes.preview(rt.engine, rt.settings.data_dir, _today(rt), [edit])
    assert _snapshot(rt) == before
    (block,) = found["blocks"]
    assert block["sport"] == "run" and block["borrowed_hours"] > 0
    # Running is new to this plan: the preview asks whether to add it, and with which method.
    (question,) = found["new_sports"]
    assert question["sport"] == "run" and question["suggested"] == "pyramidal"
    assert found["sessions"]["added"] > 0
    answer = {"subject": "settings", "settings": {"block_sports": {"run": True}}}
    revisions = len(_revisions(rt))
    done = plan_changes.commit(
        rt,
        [answer, edit],
        author="portal",
        builder_author="athlete",
        today=_today(rt),
        reason="test",
    )
    assert done["revision"] and len(_revisions(rt)) == revisions + 1
    assert _run_sessions(rt)
    again = plan_changes.preview(
        rt.engine,
        rt.settings.data_dir,
        _today(rt),
        [{"subject": "settings", "settings": {"rest_days": []}}],
    )
    assert not again["new_sports"]


def test_a_choice_for_a_race_being_added_patches_that_race(rt) -> None:
    a_race = _ride_season(rt)
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                **plan_builder.chosen_settings(rt.settings.data_dir),
                "hours_min": 4,
                "hours_max": 5,
            }
        },
    )
    edit = {
        "subject": "race",
        "action": "add",
        "values": {
            "kind": "race",
            "name": "Canal Half",
            "date": (a_race - timedelta(weeks=8)).isoformat(),
            "sport": "run",
            "priority": "B",
            "distance_km": 21.1,
        },
    }
    found = plan_changes.preview(rt.engine, rt.settings.data_dir, _today(rt), [edit])
    (warning,) = [w for w in found["warnings"] if w["kind"] == "block"]
    choices = {c["choice"]: c["edit"] for c in warning["choices"]}
    assert choices["C"] == {"pending": True, "values": {"priority": "C"}}
    assert choices["hours"]["settings"]["hours_max"] > 5
    key = race_blocks.race_key(
        {"id": "~pending", "date": a_race - timedelta(weeks=8), "title": "Canal Half"}
    )
    assert choices["finish"]["settings"]["race_blocks"] == {key: "finish"}
    # The finish choice applies to the race once it is saved under that id.
    chosen = plan_changes.preview(
        rt.engine, rt.settings.data_dir, _today(rt), [choices["finish"], edit]
    )
    (block,) = chosen["blocks"]
    assert block["goal"] == "finish"
