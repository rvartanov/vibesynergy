"""#251: the plan builder builds on your recent training (a checkbox, on by default): the
first new week starts from the hours you actually trained, the rhythm and the phase go on
where they are, and a recent race, an open injury, a recent test and missed weeks count.
Every coaching value comes from the KB season method's ``[recent]``; without it the build
names the missing rule and is the same as with the checkbox off. Synthetic data only."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from tests_helpers import add_race, free_start

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import (
    knowledge,
    plan_builder,
    plan_changes,
    plan_model,
    plan_revision,
    recent_start,
    thresholds,
)
from vibesynergy.store.schema import activity_unified, injury

TODAY = date(2026, 11, 9)  # a Monday
THIS_MONDAY = TODAY
RACE = date(2027, 4, 25)  # a Sunday, about 24 weeks on
RECENT = """[recent]
lookback_weeks = 4
max_ramp = 0.1
missed_share = 0.5
missed_in_average = false
missed_is_recovery = true
injury_max_ramp = 0.0
hold_below_form_pct = -30
test_fresh_weeks = 6"""


def _kb(rt, body: str = RECENT) -> None:
    knowledge.upsert_article(
        rt.engine,
        slug="season-method",
        title="Seizoensmethode",
        topic="workout-method",
        body_md=f"# Seizoensmethode\n\n```toml\n{body}\n```\n",
        author="athlete",
        status="active",
    )


def _settings(rt, **extra: Any) -> None:
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown 70.3", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 12,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": True,
                **extra,
            }
        },
    )


def _plan(rt, kinds: list[tuple[str, str]]) -> None:
    """A plan that started ``len(kinds) - 1`` weeks ago; ``kinds`` are its weeks' (phase,
    kind) up to and including this week."""
    start = THIS_MONDAY - timedelta(days=7 * (len(kinds) - 1))
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * 30 - 1),
        reason="new season",
        author="athlete",
    )
    for n, (phase, kind) in enumerate(kinds, start=1):
        plan_model.set_week(
            rt.engine,
            week=n,
            phase=phase,
            kind=kind,
            hours={"run": 4.0, "ride": 4.0},
            reason="season layer",
            author="athlete",
        )


_IDS = iter(range(1, 100_000))


def _activity(rt, day: date, sport: str, hours: float) -> None:
    now = utc_now()
    ident = f"act-{next(_IDS)}"
    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert(),
            {
                "group_id": ident,
                "subject_id": 1,
                "start_utc": free_start(rt.engine, day, sport),
                "local_date": day,
                "sport": sport,
                "name": "Training",
                "elapsed_s": hours * 3600,
                "moving_s": hours * 3600,
                "primary_source": "garmin",
                "sources": [f"garmin:{ident}"],
                "updated_at": now,
            },
        )


def _trained(rt, weeks: int = 4, *, run: float = 5.0, ride: float = 3.0, skip=()) -> None:
    """``run`` and ``ride`` hours in each of the last ``weeks`` whole weeks."""
    for k in range(1, weeks + 1):
        if k in skip:
            continue
        monday = THIS_MONDAY - timedelta(days=7 * k)
        _activity(rt, monday + timedelta(days=1), "running", run)
        _activity(rt, monday + timedelta(days=5), "cycling", ride)


def _season(rt) -> dict[str, Any]:
    return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)


def _kinds(season: dict[str, Any], n: int) -> list[str]:
    return [w["kind"] for w in season["weeks"][:n]]


# --- the KB rule ----------------------------------------------------------------------------


def test_the_rule_reads_every_value_and_names_what_is_missing() -> None:
    from vibesynergy.query import season_method

    values, missing = recent_start.rule(season_method.parse(f"```toml\n{RECENT}\n```"))
    assert missing == [] and values is not None
    assert values["lookback_weeks"] == 4 and values["hold_below_form_pct"] == -30
    assert recent_start.rule({}) == (None, ["recent"])
    partial = season_method.parse("```toml\n[recent]\nlookback_weeks = 4\nmax_ramp = -1\n```")
    values, missing = recent_start.rule(partial)
    assert values is None
    assert "recent.max_ramp" in missing and "recent.lookback_weeks" not in missing


def test_the_setting_is_on_by_default_and_checked() -> None:
    assert plan_builder.validate({"recent": False}) == {"recent": False}
    with pytest.raises(ValueError):
        plan_builder.validate({"recents": True})


# --- on: where the athlete is ---------------------------------------------------------------


def test_after_a_recovery_week_the_first_week_is_load_week_1_near_the_recent_average(
    runtime,
) -> None:
    _kb(runtime)
    _settings(runtime)
    # Base: three load weeks, then this week a recovery week.
    _plan(runtime, [("base", "load")] * 3 + [("base", "recovery")] + [("base", "recovery")])
    _trained(runtime)  # 8 hours a week
    season = _season(runtime)
    first = season["weeks"][0]
    assert (first["phase"], first["kind"]) == ("base", "load")
    # 8 h a week and a ramp of 10 %: 8.75 h, not the range's 6 h.
    assert first["hours"] == 8.75
    assert _kinds(season, 4) == ["load", "load", "load", "recovery"]
    # Each next load week at most 10 % above the one before.
    loads = [w["hours"] for w in season["weeks"][:3]]
    assert all(b <= a * 1.1 + 0.25 for a, b in pairwise(loads))
    point = season["start_point"]
    assert point["used"] and point["average"] == 8.0 and point["sports"]["run"] == 5.0
    assert point["text"].startswith(
        "Laatste 4 weken gemiddeld 8 u (hardlopen 5 · fietsen 3); start week 6"
    )
    assert "herstelweek 9 volgt je ritme" in point["text"]
    assert season["notes"][0]["kind"] == "recent"


def test_mid_block_the_rhythm_goes_on(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    # A recovery week, then load week 1 last week and load week 2 this week (3:1).
    _plan(runtime, [("base", "load"), ("base", "recovery"), ("base", "load"), ("base", "load")])
    _trained(runtime)
    season = _season(runtime)
    assert _kinds(season, 3) == ["load", "recovery", "load"]
    assert season["start_point"]["position"] == 2


def test_phase_progress_is_kept_so_base_does_not_restart(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    done = [("base", "load")] * 3 + [("base", "recovery")]
    _plan(runtime, done * 2 + [("build", "load")])
    _trained(runtime)
    season = _season(runtime)
    assert season["weeks"][0]["phase"] == "build"
    assert not [w for w in season["weeks"] if w["phase"] == "base"]
    assert season["start_point"]["base_done"] == 8 and season["start_point"]["build_done"] == 1
    # Off: the same plan starts its base again.
    _settings(runtime, recent=False)
    assert _season(runtime)["weeks"][0]["phase"] == "base"


def test_an_open_complaint_changes_nothing_unless_the_athlete_chooses_it(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _plan(runtime, [("base", "recovery")])
    _trained(runtime)
    before = [w["hours"] for w in _season(runtime)["weeks"][:3]]
    now = utc_now()
    with runtime.engine.begin() as conn:
        conn.execute(
            injury.insert(),
            {
                "id": "inj_1",
                "subject_id": 1,
                "body_part": "calf",
                "side": "left",
                "kind": "niggle",
                "title": "Niggle",
                "onset": TODAY - timedelta(days=3),
                "status": "active",
                "notes": "",
                "created_at": now,
                "updated_at": now,
            },
        )
    season = _season(runtime)
    assert [w["hours"] for w in season["weeks"][:3]] == before
    offered = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)
    assert offered["choices"]["open_complaint"] is True
    assert offered["settings"]["calm_start"] is False
    # His choice. injury_max_ramp 0: the load weeks up to the first recovery week stay at 8 hours.
    _settings(runtime, calm_start=True)
    season = _season(runtime)
    assert [w["hours"] for w in season["weeks"][:3]] == [8.0, 8.0, 8.0] != before
    assert season["start_point"]["calm"] is True
    assert "zoals je koos" in season["start_point"]["text"]


def test_a_recent_a_race_brings_its_recovery_weeks_first(runtime) -> None:
    _kb(runtime, RECENT + "\n[races.A]\nrecovery_weeks = 2")
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3)
    _trained(runtime)
    add_race(runtime.engine, "Hometown Marathon", TODAY - timedelta(days=1), priority="A")
    season = _season(runtime)
    # The race was last week; this week is the first recovery week, next week the second.
    assert _kinds(season, 2) == ["recovery", "load"]
    assert season["start_point"]["race_recovery_weeks"] == 1
    assert season["start_point"]["position"] == 0  # a new season after the race


def test_a_missed_week_does_not_pull_the_average_down(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 4 + [("base", "recovery")])
    _trained(runtime, skip=(2,))  # two weeks ago: nothing
    season = _season(runtime)
    point = season["start_point"]
    assert point["missed"] == 1 and point["average"] == 8.0
    assert "1 gemiste week telt niet mee" in point["text"]


def test_a_recent_test_is_not_planned_again_yet(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _plan(runtime, [("base", "recovery")])
    _trained(runtime)
    thresholds.set_value(
        runtime.engine,
        sport="bike",
        metric="ftp",
        value=250,
        date_set=TODAY - timedelta(days=7),
        today=TODAY,
    )
    season = _season(runtime)
    recovery = next(w for w in season["weeks"] if w["kind"] == "recovery")
    templates = {s["template"] for s in recovery["sessions"]}
    assert "ride_ftp_test" not in templates and "run_test" in templates
    assert season["start_point"]["tests_later"] == ["ride"]


def test_a_minimum_above_the_recent_level_is_named_and_built_up_to(runtime) -> None:
    _kb(runtime)
    _settings(runtime, hours_min=10)
    _plan(runtime, [("base", "recovery")])
    _trained(runtime, run=3.0, ride=2.0)  # 5 hours a week
    season = _season(runtime)
    assert season["weeks"][0]["hours"] == 5.5
    note = next(n for n in season["notes"] if n.get("setting") == "hours_min")
    assert note["chosen"] == 10 and note["used"] == 5.5


# --- off, or without the KB rule: as before ---------------------------------------------------


def test_off_builds_from_the_settings_alone(runtime) -> None:
    _kb(runtime)
    _settings(runtime, recent=False)
    _plan(runtime, [("base", "load")] * 3 + [("base", "recovery")] * 2)
    _trained(runtime)
    season = _season(runtime)
    assert season["start_point"] is None
    assert season["weeks"][0]["hours"] == 6.0  # the range's low end, as before
    assert _kinds(season, 4) == ["load", "load", "load", "recovery"]
    assert not [n for n in season["notes"] if n["kind"] == "recent"]
    # The same as a build that never had the setting.
    _settings(runtime)
    _kb(runtime, "[stability]\nmax_weeks = 2")
    plain = _season(runtime)
    assert [(w["phase"], w["kind"], w["hours"]) for w in plain["weeks"]] == [
        (w["phase"], w["kind"], w["hours"]) for w in season["weeks"]
    ]


def test_without_the_kb_rule_the_rule_is_named_and_the_build_is_as_off(runtime) -> None:
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3 + [("base", "recovery")] * 2)
    _trained(runtime)
    season = _season(runtime)
    assert season["start_point"]["used"] is False
    assert season["start_point"]["reason"] == "kb_rule_missing"
    assert {"kind": "kb_rule_missing", "rule": "recent"} in season["notes"]
    assert season["weeks"][0]["hours"] == 6.0


def test_without_recent_training_it_says_so_and_builds_as_off(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _plan(runtime, [("base", "recovery")])
    season = _season(runtime)
    assert season["start_point"]["reason"] == "no_history"
    assert season["weeks"][0]["hours"] == 6.0


# --- the preview and the revision -------------------------------------------------------------


def test_the_preview_shows_the_starting_point_and_the_revision_names_it(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3 + [("base", "recovery")] * 2)
    _trained(runtime)
    found = plan_changes.preview(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        [{"subject": "settings", "settings": {"hours_max": 11}}],
    )
    assert found["start_point"]["used"] is True
    assert found["start_point"]["first"]["hours"] == 8.75
    assert not [w for w in found["warnings"] if w["kind"] == "recent"]
    done = plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="Builder settings",
        author="athlete",
        horizon_end=TODAY + timedelta(days=8),
    )
    assert done["season"]["start_point"]["used"] is True
    entry = plan_revision._entry_text("Builder settings", done["flags"])
    assert "Startpunt: Laatste 4 weken gemiddeld 8 u" in entry


# --- #793: a race in the days just before the first new week -------------------------------

LONG_RACE_RULES = (
    "\n[races.A]\nrecovery_weeks = 2\n"
    "\n[races.C]\nrecovery_week_over_minutes = 150\nrecovery_week_long_share = 0.5\n"
    "\n[race_length.minutes_per_km]\nrun = 6.0\n"
)


def test_an_a_race_before_the_first_new_week_brings_its_recovery_weeks(runtime) -> None:
    _kb(runtime, RECENT + "\n[races.A]\nrecovery_weeks = 2")
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3)
    _trained(runtime)
    # This Thursday, so after "today" but before next Monday, where the first new week starts.
    add_race(runtime.engine, "Hometown Marathon", TODAY + timedelta(days=3), priority="A")
    season = _season(runtime)
    assert _kinds(season, 3) == ["recovery", "recovery", "load"]
    assert season["start_point"]["race_recovery_weeks"] == 2


def test_a_long_c_race_before_the_first_new_week_makes_it_a_recovery_week(runtime) -> None:
    _kb(runtime, RECENT + LONG_RACE_RULES)
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3)
    _trained(runtime)
    add_race(
        runtime.engine,
        "Hillside Trail",
        TODAY + timedelta(days=6),
        priority="C",
        sport="run",
        distance_m=42000,
    )
    season = _season(runtime)
    first = season["weeks"][0]
    assert first["kind"] == "recovery" and first["after_race"] == "C"
    assert season["start_point"]["race_recovery_weeks"] == 1
    assert season["start_point"]["race"]["title"] == "Hillside Trail"


def test_a_short_c_race_before_the_first_new_week_changes_nothing(runtime) -> None:
    _kb(runtime, RECENT + LONG_RACE_RULES)
    _settings(runtime)
    _plan(runtime, [("base", "load")] * 3)
    _trained(runtime)
    add_race(
        runtime.engine,
        "Parkside 10k",
        TODAY + timedelta(days=6),
        priority="C",
        sport="run",
        distance_m=10000,
    )
    season = _season(runtime)
    assert not season["weeks"][0].get("after_race")
    assert season["start_point"]["race_recovery_weeks"] == 0


def test_the_form_in_the_chat_may_send_every_plan_setting_the_page_has() -> None:
    """The page's list and the server's: a setting in only one of them refuses the whole form."""
    from vibesynergy.coach_runner import functions

    page = Path(functions.__file__).parents[1] / "portal" / "static" / "js" / "plan_builder.js"
    line = re.search(r"const DETAIL_KEYS = (\[.*?\]);", page.read_text(encoding="utf-8"), re.S)
    assert line and tuple(json.loads(line.group(1))) == functions.DETAIL_KEYS
