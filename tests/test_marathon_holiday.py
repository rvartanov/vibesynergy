"""A new marathon plan with a holiday the athlete planned (#1237): made from 80% of what the
goal asks and called tight, with the holiday as the reason; any other plan keeps its line.

All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_mcp import call
from test_template_advice import _advice
from test_template_events import _event
from test_template_life import switch_on
from test_template_season import (
    MONDAY,
    TODAY,
    _activity,
    _answer,
    _apply,
    _choose,
    _notes,
    _plan,
    _record,
    _rows,
    _run_as_planned,
    _settings,
    _synchronised,
)

from vibesynergy.coach_runner import context
from vibesynergy.query import (
    limits,
    plan_builder,
    plan_changes,
    plan_goal,
    plan_texts,
    race_events,
    season_chart,
    template_season,
)
from vibesynergy.query import plan_templates as pt

WEEKS = 20
RUNNER = {"longest": 105, "week": 320, "quality": 25}
DAYS = [0, 1, 3, 5, 6]
LONG = "longest run 125 of 150 minutes"


@pytest.fixture(autouse=True)
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _asks(rt, **more: Any) -> date:
    """A marathon that is reached without a holiday."""
    chosen = {"weeks": WEEKS, "distance": "marathon", "hours_max": 8, "training_days": DAYS}
    said = {"day": TODAY.isoformat(), "run": RUNNER}
    return _settings(rt, **{"starting_point": said, **chosen, **more})


def _holiday(rt, race: date, weeks: int = 9, days: int = 14) -> int:
    """Away for ``days`` days from a Monday; its last week is ``weeks`` weeks before the race."""
    first = race - timedelta(weeks=weeks + -(-days // 7) - 1, days=6)
    last = first + timedelta(days=days - 1)
    return _event(rt, "unavailable", first, end_date=last.isoformat())


def _tight(rt, **more: Any) -> tuple[date, int]:
    race = _asks(rt, **more)
    return race, _holiday(rt, race)


def _refused(rt) -> dict[str, Any]:
    with pytest.raises(plan_builder.Stays) as stays:
        _answer(rt)
    return stays.value.flag


def _shares(outlook: dict[str, Any]) -> list[float]:
    return [r["reached"] / r["wanted"] for r in outlook["reasons"] if r.get("wanted")]


def _said(rt) -> list[str | None]:
    """Everywhere a stored plan says something about its goal."""
    language = plan_changes.plan_language(rt.settings.data_dir)
    chart = season_chart.season(rt.engine, TODAY, data_dir=rt.settings.data_dir)
    seen = context.BLOCKS["plan_horizon"].build(rt, TODAY, {})
    found = [
        template_season.short_text(rt.engine, TODAY, language),
        chart.get("short"),
        (seen.get("goal_outlook") or {}).get("text"),
    ]
    for tool in ("vibesynergy_plan_model", "vibesynergy_plan"):
        found.append((call(rt, tool)["data"].get("goal_outlook") or {}).get("text"))
    return found


def test_a_holiday_makes_a_marathon_plan_tight_and_the_preview_says_why(runtime):
    race, _ = _tight(runtime)
    out = _apply(runtime, dry_run=True)
    assert not _rows(runtime)
    shown = out["season"]["template"]
    assert shown["outlook"]["state"] == "tight"
    season = _answer(runtime).season
    outlook = season["outlook"]
    assert outlook["because"] == "holiday" and 0.8 <= min(_shares(outlook)) < 0.9
    for language, word, why in (
        ("en", "tight", "because of your holiday"),
        ("nl", "krap", "door je vakantie"),
    ):
        text = plan_texts.build({"kind": "template_outlook", **outlook}, language)
        assert word in text and why in text
        assert all(x in text for x in plan_texts.lacks(outlook["reasons"], language))
    assert "on course" not in shown["outlook"]["text"].lower()
    asked = season["goal"]
    assert asked["asks"] == {"run": 120} and asked["gaps"] == []
    off = race - timedelta(weeks=10, days=6)
    away = {(off + timedelta(days=n)).isoformat() for n in range(14)}
    assert not away & {s["date"] for w in season["weeks"] for s in w["sessions"]}


def test_nothing_is_squeezed_in_for_the_line(runtime, monkeypatch):
    """The season is the one the template lays out for that holiday, whatever the line is."""
    _tight(runtime)
    found = _answer(runtime).season
    monkeypatch.setattr(pt, "holiday_share", lambda *a: None)
    monkeypatch.setattr(pt, "tight_share", lambda *a: 0.0)
    plain = _answer(runtime).season
    assert found["weeks"] == plain["weeks"] and "because" not in plain["outlook"]


def test_the_stored_plan_and_the_ai_coach_say_it_and_it_is_no_notice(runtime):
    _tight(runtime)
    out = _apply(runtime)
    (note,) = [n for n in _notes(out, "template_outlook") if n["state"] == "tight"]
    assert note["because"] == "holiday"
    assert _record(runtime)["tight"] == note["reasons"] and "short" not in _record(runtime)
    texts = _said(runtime)
    assert len(set(texts)) == 1 and texts[0]
    assert "holiday" in texts[0] or "vakantie" in texts[0]
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


def test_a_plan_without_a_holiday_says_nothing_to_the_ai_coach(runtime):
    _asks(runtime)
    _apply(runtime)
    assert _said(runtime) == [None] * 5 and "tight" not in _record(runtime)


@pytest.mark.parametrize("days", [14, 4])
def test_a_holiday_that_goes_or_gets_shorter_takes_the_word_away(runtime, days):
    race, change = _tight(runtime)
    _apply(runtime)
    race_events.revert(runtime.engine, change, reason="made up", author="portal")
    if days == 4:
        _holiday(runtime, race, days=days)
    _apply(runtime, whole=True)
    assert "tight" not in _record(runtime) and set(_said(runtime)) == {None}
    assert "because" not in _answer(runtime).season["outlook"]


def test_a_rebuild_never_freezes_a_tight_plan(runtime):
    """Before it begins and under way: below 90% is what this plan is."""
    _tight(runtime)
    _apply(runtime)
    for weeks in (1, 4, 8, 12, 16):
        now = MONDAY + timedelta(weeks=weeks)
        _run_as_planned(runtime, now)
        season = _answer(runtime, now).season
        assert season["outlook"]["state"] == "tight", weeks
        assert season["outlook"]["because"] == "holiday", weeks
        _apply(runtime, now, whole=True)
        assert _record(runtime)["tight"], weeks


@pytest.mark.parametrize("limit", [False, True])
def test_a_plan_that_has_not_begun_is_asked_again_whether_it_is_the_holiday(runtime, limit):
    """Tight at first. From a lower start it lacks as much without the holiday: refused, and
    after a limit, which holds at once, stored without the holiday as the reason."""
    race, change = _tight(runtime, weeks=16)
    _apply(runtime)
    assert _record(runtime)["tight"]
    low = {"longest": 70, "week": 200, "quality": 10}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": low})
    race_events.revert(runtime.engine, change, reason="made up", author="portal")
    _refused(runtime)
    _holiday(runtime, race, days=4)
    if not limit:
        _refused(runtime)
        return
    found = template_season.answer(runtime.engine, runtime.settings.data_dir, TODAY, limit=True)
    assert found.season["outlook"]["state"] == "not_enough"
    assert "tight" not in found.season[template_season.RECORD]


def test_a_holiday_that_went_is_no_reason_any_more_before_the_plan_is_made_again(runtime):
    _, change = _tight(runtime)
    _apply(runtime)
    race_events.revert(runtime.engine, change, reason="made up", author="portal")
    _event(runtime, "unavailable", MONDAY, end_date=str(MONDAY + timedelta(days=4)))  # another
    (said,) = set(_said(runtime))
    assert said and "125" in said and "150" in said
    assert "holiday" not in said and "vakantie" not in said
    told = template_season.goal_outlook(runtime.engine, TODAY, "en")["goal_outlook"]
    assert told == {"state": "tight", "text": "It is tight for your goal: " + LONG + "."}


def _ran(rt, until: date, *missed: int) -> None:
    """All runs as planned but those of the weeks ``missed``, and the watch was read."""
    for row in _rows(rt):
        asked = row["sport"] == "Run" and row["date"] < until
        if asked and (row["date"] - MONDAY).days // 7 not in missed:
            _activity(rt, row["date"], "running", row["duration_s"] / 60)
    _synchronised(rt, MONDAY - timedelta(weeks=4), until)


def test_a_tight_plan_under_way_that_gets_worse_keeps_the_word_with_the_numbers_of_now(runtime):
    _tight(runtime)
    _apply(runtime)
    before = _record(runtime)
    now = MONDAY + timedelta(weeks=18)
    _ran(runtime, now, 16, 17)
    _choose(runtime, training_days=[0, 2, 4, 5, 6])  # so that there is something to store
    _apply(runtime, now, whole=True)
    record = _record(runtime)
    assert {r["code"] for r in record["tight"]} == {"long", "average", "missed"}
    assert record["tight"] != before["tight"] and record["holidays"] == before["holidays"]
    told = template_season.goal_outlook(runtime.engine, now, "en")["goal_outlook"]
    assert told["because"] == "holiday" and "2 weeks missed" in told["text"]


def test_a_tight_plan_that_falls_short_for_now_keeps_its_holiday(runtime):
    """Lighter weeks the athlete took: short of the goal, and that is what is said."""
    _tight(runtime)
    _apply(runtime)
    now = MONDAY + timedelta(weeks=16)
    _ran(runtime, now, 13, 14)
    where = (runtime.engine, runtime.settings.data_dir, now)
    record = template_season.answer(*where, lighter=True).season[template_season.RECORD]
    assert record["short"] and record["holidays"]


def test_a_later_race_is_no_promise(runtime):
    _tight(runtime)
    outlook = _answer(runtime).season["outlook"]
    for language, said in (("en", "can give more room"), ("nl", "kan meer ruimte geven")):
        text = plan_texts.build({"kind": "template_outlook", **outlook}, language)
        assert said in text and said in plan_texts.tight_holiday(outlook["reasons"], language)


def test_a_day_that_is_offered_was_tried_and_says_when_it_is_only_tight(runtime, monkeypatch):
    race = _asks(runtime, weeks=18)
    _holiday(runtime, race, days=21)
    tried: dict[date, bool] = {}
    works = template_season._Maker._works

    def watched(self: Any, **other: Any) -> bool:
        found = works(self, **other)
        if "race" in other:
            tried[other["race"]] = found
        return found

    monkeypatch.setattr(template_season._Maker, "_works", watched)
    flag = _refused(runtime)
    day = flag["helps"]["from"]
    assert tried[date.fromisoformat(day)] and flag["helps"]["tight"] == ["from"]
    assert "(tight because of your holiday)" in plan_texts.build(flag, "en")
    assert "(krap door je vakantie)" in plan_texts.build(flag, "nl")
    shown = template_season.blocked(flag, "nl")
    assert shown and "(krap door je vakantie)" in shown["what"][0]
    _choose(runtime, goal={"new": {"name": "Made-up Race", "date": day}})
    assert _answer(runtime).season["outlook"]["because"] == "holiday"


def test_a_page_hears_that_the_offered_day_is_only_tight(runtime):
    low = {"longest": 60, "week": 170, "quality": 0}
    said = {"day": TODAY.isoformat(), "run": low}
    race = _asks(runtime, weeks=16, hours_max=7, starting_point=said)
    _holiday(runtime, race, weeks=3)
    flag = _refused(runtime)
    shown = template_season.no_time(runtime.engine, flag, "en")
    assert shown and shown["from"] and shown["from_tight"]


def test_with_too_few_hours_the_hours_that_work_are_offered(runtime):
    race = _asks(runtime, hours_max=6.5)
    _holiday(runtime, race)
    flag = _refused(runtime)
    assert flag["more"]["tight"] and "hours a week (tight" in plan_texts.build(flag, "en")
    _choose(runtime, hours_max=flag["more"]["hours"])
    assert _answer(runtime).season["outlook"]["because"] == "holiday"


def test_a_limit_on_a_tight_plan_leaves_the_word(runtime):
    _tight(runtime)
    _apply(runtime)
    found = template_season.answer(runtime.engine, runtime.settings.data_dir, TODAY, limit=True)
    assert found.season["outlook"]["because"] == "holiday"


def test_below_80_percent_the_plan_is_refused_and_every_advice_works(runtime):
    race = _asks(runtime)
    _holiday(runtime, race, weeks=5, days=21)
    flag = _refused(runtime)
    assert flag["reasons"] == [template_season.EVENTS] and flag["lacks"]
    assert not _rows(runtime)
    advice = _advice(flag, DAYS)
    assert "leave" in advice and "from" in advice
    before = plan_builder.chosen_settings(runtime.settings.data_dir)
    for name, settings in advice.items():
        _choose(runtime, **settings)
        assert _answer(runtime).season is not None, name
        _choose(runtime, **{key: before.get(key) for key in settings})


def _limit(rt, race: date) -> None:
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import athlete_limit

    first, now = race - timedelta(weeks=10, days=6), utc_now()
    until = (first + timedelta(days=13)).isoformat()
    reading = {**limits.parse("made up", TODAY), "sports": ["run"], "until": until}
    row = {
        "id": "made-up",
        "subject_id": 1,
        "text": "made up",
        "reading": reading,
        "read_by": limits.PARSER,
        "status": limits.ACTIVE,
        "started_on": first,
        "created_at": now,
        "updated_at": now,
    }
    with rt.engine.begin() as conn:
        conn.execute(athlete_limit.insert().values(**row))


@pytest.mark.parametrize("why", ["limit", "single days", "hours", "start"])
def test_only_a_planned_holiday_gets_the_lower_line(runtime, monkeypatch, why):
    """The same gap by a limit, loose days, too few hours or a low start is refused as before."""
    low = {"longest": 60, "week": 170, "quality": 0}
    more: dict[str, Any] = {"hours_max": 4} if why == "hours" else {}
    if why == "start":
        more = {"weeks": 16, "starting_point": {"day": TODAY.isoformat(), "run": low}}
    race = _asks(runtime, **more)
    if why == "limit":
        _limit(runtime, race)
    elif why == "single days":
        for n in range(0, 14, 2):
            _event(runtime, "unavailable", race - timedelta(weeks=10, days=6 - n))
            _event(runtime, "unavailable", race - timedelta(weeks=10, days=5 - n))
    else:
        _holiday(runtime, race)
    _refused(runtime)


def test_another_distance_keeps_its_line():
    kb = pt.load()
    assert [g for g in kb["goals"] if pt.holiday_share(kb, g) is not None] == ["marathon"]


def test_a_plan_under_way_that_was_not_tight_by_a_holiday_is_not_called_so(runtime, monkeypatch):
    """Also when it has one: what the update changes is a new plan."""
    _tight(runtime)
    _apply(runtime)
    stored = template_season.stored
    monkeypatch.setattr(
        template_season,
        "stored",
        lambda *a: (
            {k: v for k, v in (stored(*a) or {}).items() if k not in ("tight", "holidays")} or None
        ),
    )
    now = MONDAY + timedelta(weeks=4)
    _run_as_planned(runtime, now)
    found = _answer(runtime, now).season
    assert found["outlook"]["state"] == "tight" and "because" not in found["outlook"]
    assert "tight" not in found[template_season.RECORD]


def test_the_check_of_the_goal_holds_a_tight_plan_to_its_own_line(runtime):
    _tight(runtime)
    season = _answer(runtime).season
    long = plan_goal.longest(season["weeks"], "run")[0][0]
    assert long >= season["goal"]["asks"]["run"]
