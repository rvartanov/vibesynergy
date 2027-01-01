"""A plan without a race lives its twelve weeks (#1226): its test, its end in the calendar, one
proposal for what comes next, and a race that is added later. Everything goes the way the portal
goes. All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from season_life import Life
from test_template_season import MONDAY

from vibesynergy.core.config import load_settings
from vibesynergy.query import athlete_threshold, plan_blocks, plan_next_block, template_season
from vibesynergy.runtime import Runtime

END = MONDAY + timedelta(weeks=12, days=-1)
LAST = END - timedelta(days=6)  # the Monday of the last week
AFTER = END + timedelta(days=1)
RUNS = {"running": ((1, 40), (3, 45), (6, 75))}


@pytest.fixture
def who(tmp_path, monkeypatch, env):
    """A runner with a plan to stay fit, made in the plan form."""
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "me"))
    monkeypatch.setenv(template_season.ENV, "1")
    rt = Runtime.open(load_settings())
    rt.migrate()
    me = Life(rt, monkeypatch)
    me.trained(**RUNS)
    me.thresholds("pace")
    done = _make(me, "block:fit:run", "stayfit")
    assert done["revision"], done
    yield me
    rt.close()


def _make(who: Life, goal: str, method: str, **settings: Any) -> dict[str, Any]:
    """The answers of the form, as its page sends them, through the preview to the calendar."""
    start = who.get("plan/form")["start"]
    answers = {
        "goal": goal,
        "method": method,
        "days": ["1", "3", "5", "6"],
        "details": {
            "settings": {
                "builder": "template",
                "hours_max": 7,
                "starting_point": {"day": str(who.day), "again": start},
                **settings,
            }
        },
    }
    made = who.ask("chat/functions/plan/settings", {"answers": answers})
    edits = [{"subject": "settings", "settings": made["settings"]}]
    seen = who.ask("plan/preview", {"edits": edits})
    assert seen.get("token"), seen
    return who.ask("plan/changes", {"edits": edits, "token": seen["token"]})


def _waiting(who: Life) -> list[dict[str, Any]]:
    found = who.get("inbox")["decisions"]
    return [d for d in found if (d.get("change") or {}).get("action") == plan_next_block.NEXT]


def _test_day(who: Life) -> date:
    (found,) = [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    return found["date"]


def _threshold(who: Life, value: float, day: date, *, confirm: bool = True) -> None:
    row = athlete_threshold.propose_threshold(
        who.rt.engine,
        sport="run",
        metric="threshold_pace",
        value=value,
        unit="s_per_km",
        method="test",
        date_set=day,
    )
    if confirm:
        athlete_threshold.confirm_threshold(who.rt.engine, row["id"])


def _to_test(who: Life) -> date:
    """Everything done until and with the test."""
    day = _test_day(who)
    who.live(day + timedelta(days=1), lambda _row: 1.0)
    return day


def _key(who: Life) -> str:
    return str(template_season.stored(who.rt.engine, who.plan_id())["key"])


def test_a_block_ends_in_the_calendar_and_the_chart_and_nothing_follows(who):
    assert _key(who) == f"run:block:fit:stayfit:{END}"
    assert who.sessions(AFTER, AFTER + timedelta(weeks=8)) == []
    notes = who.get("schedule", start=str(LAST), end=str(END))["events"]
    assert [(e["date"], e["id"]) for e in notes] == [(str(END), None)]
    assert (
        who.get("schedule", start=str(MONDAY), end=str(MONDAY + timedelta(weeks=8)))["events"] == []
    )
    weeks = who.get("season-chart")["weeks"]
    assert [w["start"] for w in weeks if w.get("ends")] == [str(LAST)]
    assert all(w["phase"] != "taper" and w["kind"] != "race" for w in weeks)


def test_no_proposal_comes_before_the_end(who):
    who.live(LAST, lambda _row: 1.0)
    who.night()
    assert _waiting(who) == []
    assert who.get("plan/form")["offer"] is None


def test_the_test_brings_one_proposal_with_its_outcome_and_what_was_done(who):
    day = _to_test(who)
    _threshold(who, 290, day)
    for _ in range(3):
        who.night()
    (found,) = _waiting(who)
    assert "4:50" in found["why"] and "5:00" in found["why"], found["why"]
    assert "138 minuten per week" in found["why"]
    assert found["change"]["first"] == str(AFTER)
    assert found["change"]["date"] == str(AFTER + timedelta(weeks=12, days=-1))
    # It is a question: nothing is in the calendar yet.
    assert who.sessions(AFTER, AFTER + timedelta(weeks=8)) == []
    assert who.get("plan/form")["offer"]["goal"] == "block:fit"


@pytest.mark.parametrize(
    ("value", "confirm", "state"),
    [(290, True, "better"), (300, True, "same"), (310, True, "lower"), (290, False, "better")],
)
def test_the_outcome_is_the_new_threshold_next_to_the_one_before(who, value, confirm, state):
    day = _to_test(who)
    _threshold(who, value, day, confirm=confirm)
    found = plan_next_block.test_outcome(who.rt.engine, "run", END, who.day)
    assert (found["state"], found["confirmed"]) == (state, confirm)


def test_a_test_that_was_not_done_still_gets_the_proposal_at_the_end(who):
    day = _test_day(who)
    who.live(END - timedelta(days=2), lambda row: 0.0 if row["date"] == day else 1.0)
    who.night()
    assert _waiting(who) == []
    who.at(END - timedelta(days=1))
    who.night()
    (found,) = _waiting(who)
    assert "nog niet gedaan" in found["why"]


def test_a_yes_makes_the_next_block_as_one_change_with_undo(who):
    day = _to_test(who)
    _threshold(who, 290, day)
    who.night()
    (found,) = _waiting(who)
    before = len(who.get("plan/revisions")["revisions"])
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    assert who.said[-1][2] == 200, who.said[-1]
    assert _key(who) == f"run:block:fit:stayfit:{AFTER + timedelta(weeks=12, days=-1)}"
    assert who.sessions(AFTER, AFTER + timedelta(days=6))
    # What was left of this week stays.
    assert [s for s in who.sessions(day, END) if s["date"] > day]
    made = who.get("plan/revisions")["revisions"]
    assert len(made) == before + 1
    who.night()
    assert _waiting(who) == []
    who.ask(f"plan/revisions/{made[0]['id']}/revert", {})
    assert _key(who) == f"run:block:fit:stayfit:{END}"
    assert who.sessions(AFTER, AFTER + timedelta(weeks=8)) == []
    who.night()
    assert _waiting(who) == []  # answered once
    assert who.get("plan/form")["offer"]


def test_the_next_block_starts_from_what_was_really_done(who):
    """Who did half starts lower than who did it all."""
    _to_test(who)
    full = plan_next_block._done(who.rt.engine, who.rt.settings.data_dir, "run", who.day)
    with who.rt.engine.begin() as conn:
        conn.exec_driver_sql(
            "update activity set moving_s = moving_s / 2, elapsed_s = moving_s / 2"
        )
    who.rt.derive()
    half = plan_next_block._done(who.rt.engine, who.rt.settings.data_dir, "run", who.day)
    assert half["week"] == pytest.approx(full["week"] / 2, abs=1)
    who.night()
    (found,) = _waiting(who)
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    record = template_season.stored(who.rt.engine, who.plan_id())
    assert record["sports"]["run"]["week"] == pytest.approx(half["week"], abs=1)


def test_a_no_is_kept_and_the_form_still_has_the_offer(who):
    _to_test(who)
    who.night()
    (found,) = _waiting(who)
    who.ask(f"plan_proposals/{found['id']}/reject", {})
    who.at(AFTER + timedelta(days=3))
    who.night()
    assert _waiting(who) == []
    assert who.get("plan/form")["offer"]["first"] == str(AFTER + timedelta(weeks=1))


def test_without_an_answer_the_calendar_stays_empty_and_one_proposal_waits(who):
    _to_test(who)
    for week in range(4):
        who.at(AFTER + timedelta(weeks=week))
        who.night()
        assert len(_waiting(who)) == 1
    assert who.sessions(AFTER, AFTER + timedelta(weeks=12)) == []
    (found,) = _waiting(who)
    assert found["change"]["first"] == str(who.day + timedelta(weeks=1))
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    assert who.sessions(who.day + timedelta(weeks=1), who.day + timedelta(weeks=2))


def test_the_end_of_a_block_is_not_a_plan_that_falls_short(who):
    """One proposal, and no second notice that asks the AI coach to fill the empty days."""
    for day in (LAST, END - timedelta(days=1), END, AFTER, AFTER + timedelta(weeks=2)):
        who.live(day, lambda _row: 1.0)
        who.night()
        assert "horizon_behind" not in {n["kind"] for n in who.get("inbox")["notices"]}, day
        text = str(who.get("today"))
        assert "runs only to" not in text and "loopt maar tot" not in text


def test_another_plan_takes_the_proposal_back(who):
    _to_test(who)
    who.night()
    assert len(_waiting(who)) == 1
    _make(who, "block:base:run", "pyramidal")
    who.night()
    assert _waiting(who) == []


def test_a_race_added_later_is_offered_in_the_form_from_where_the_athlete_is(who):
    who.live(MONDAY + timedelta(weeks=4), lambda _row: 1.0)
    assert who.get("plan/form")["offer"] is None
    ident = who.race(MONDAY + timedelta(weeks=20, days=6), "run", 10)
    offer = who.get("plan/form")["offer"]
    assert (offer["goal"], offer["race"], offer["ends"]) == (ident, True, False)
    fits = next(g for g in who.get("plan/form")["goals"] if g["id"] == ident)["methods"]
    assert offer["method"] in {m["id"] for m in fits if m["reason"] is None}
    who.night()
    assert _waiting(who) == []  # no notice: only the form says it
    done = _make(who, offer["goal"], offer["method"])
    assert done["revision"], done
    assert _key(who).startswith("run:10k:")
    assert who.get("plan/form")["offer"] is None


def test_near_the_end_the_one_proposal_is_the_way_to_that_race(who):
    who.race(MONDAY + timedelta(weeks=24, days=6), "run", 10)
    _to_test(who)
    who.night()
    (found,) = _waiting(who)
    assert found["change"]["race"] and found["change"]["name"] == "Made-up Race"
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    assert who.said[-1][2] == 200, who.said[-1]
    assert _key(who).startswith("run:10k:")


def test_a_yes_to_something_else_than_was_read_is_refused(who):
    _to_test(who)
    who.night()
    (found,) = _waiting(who)
    who.race(MONDAY + timedelta(weeks=24, days=6), "run", 10)
    key = _key(who)
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    assert who.said[-1][2] == 400
    assert _key(who) == key and len(_waiting(who)) == 1


def test_an_ai_coach_cannot_propose_the_next_block(who):
    from vibesynergy.query import plan_proposals

    with pytest.raises(ValueError, match="the app offers"):
        plan_proposals.propose(
            who.rt.engine,
            tool=plan_proposals.SETTINGS_TOOL,
            arguments={plan_next_block.NEXT: _key(who), "settings": {"hours_max": 5}},
            reason="go on",
            author="client:agent-a",
            author_name="agent-a",
            role="primary",
        )


def test_with_the_switch_off_there_is_no_offer(who, monkeypatch):
    _to_test(who)
    monkeypatch.delenv(template_season.ENV)
    who.night()
    assert _waiting(who) == []
    assert plan_next_block.offer(who.rt.engine, who.rt.settings.data_dir, who.day, "en") is None


def test_going_on_keeps_the_last_day_and_starting_again_moves_it(who):
    who.live(MONDAY + timedelta(weeks=3), lambda _row: 1.0)
    who.settings(strength=False)
    assert _key(who) == f"run:block:fit:stayfit:{END}"
    now = who.get("plan/builder")["settings"]
    found = plan_blocks.chosen(who.rt.engine, "block:fit:run", now, who.day)
    assert found["goal"]["until"] == str(END)
    _make(who, "block:fit:run", "stayfit")
    assert _key(who) == f"run:block:fit:stayfit:{who.day + timedelta(weeks=13, days=-1)}"
