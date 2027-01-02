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
from vibesynergy.query import (
    athlete_threshold,
    plan_blocks,
    plan_next_block,
    plan_revision,
    template_season,
)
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


def _make(who: Life, goal: str, method: str, days: str = "1356", **settings: Any) -> dict[str, Any]:
    """The answers of the form, as its page sends them, through the preview to the calendar."""
    start = who.get("plan/form")["start"]
    left = {
        k: settings.pop(k) for k in ("leave_out", "core", "mobility") if k in settings
    }  # elsewhere
    answers = {
        "goal": goal,
        "method": method,
        "days": [*days],
        "details": {
            "settings": {
                "builder": "template",
                "hours_max": 7,
                "starting_point": {"day": str(who.day), "again": start},
                **settings,
            }
        },
    }
    if settings.get("hours_max", 7) is None:  # no limit
        answers["details"]["settings"].pop("hours_max")
        answers["details"]["cleared"] = ["hours_max"]
    made = who.ask("chat/functions/plan/settings", {"answers": answers})
    edits = [{"subject": "settings", "settings": made["settings"] | left}]
    seen = who.ask("plan/preview", {"edits": edits})
    assert seen.get("token"), seen
    return who.ask("plan/changes", {"edits": edits, "token": seen["token"]})


def _waiting(who: Life) -> list[dict[str, Any]]:
    found = who.get("inbox")["decisions"]
    return [d for d in found if (d.get("change") or {}).get("action") == plan_next_block.NEXT]


def _test_day(who: Life) -> date:
    (found,) = [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    return found["date"]


def _threshold(
    who: Life, value: float, day: date, *, confirm: bool = True, method: str = "test"
) -> None:
    row = athlete_threshold.propose_threshold(
        who.rt.engine,
        sport="run",
        metric="threshold_pace",
        value=value,
        unit="s_per_km",
        method=method,
        date_set=day,
    )
    if confirm:
        athlete_threshold.confirm_threshold(who.rt.engine, row["id"])


def _to_test(who: Life, gave: float | None = 300) -> date:
    """Everything done until and with the test, and the threshold that came out of it."""
    day = _test_day(who)
    who.live(day + timedelta(days=1), lambda _row: 1.0)
    if gave:
        _threshold(who, gave, day)
    return day


def _race(who: Life, weeks: int, km: float = 10, priority: str = "A") -> str:
    """A run on the Sunday so many weeks after the block began."""
    body = {"name": "Made-up Race", "date": str(MONDAY + timedelta(weeks=weeks, days=6))}
    body |= {"sport": "run", "priority": priority}
    return str(who.ask("races", body | {"distance_km": km})["race"]["id"])


def _yes(who: Life) -> None:
    (found,) = _waiting(who)
    who.ask(f"plan_proposals/{found['id']}/approve", {})
    assert who.said[-1][2] == 200, who.said[-1]


def _behind(who: Life) -> bool:
    """Whether the ordinary notice says that the plan runs out."""
    return "horizon_behind" in {n["kind"] for n in who.get("inbox")["notices"]}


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
    _to_test(who, 290)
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
    day = _to_test(who, None)
    _threshold(who, value, day, confirm=confirm)
    found = plan_next_block.test_outcome(who.rt.engine, "run", MONDAY, END, who.day)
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
    day = _to_test(who, 290)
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


def test_a_proposal_nothing_can_come_of_any_more_is_taken_back(who):
    """A swim block and then no pool: a yes could only fail, so the ordinary notice speaks."""
    _make(who, "block:fit:swim", "stayfit")
    who.live(END - timedelta(days=1), lambda _row: 1.0)
    who.night()
    assert len(_waiting(who)) == 1
    who.settings(equipment={"off": ["pool"]})
    assert who.said[-1][2] == 200, who.said[-1]
    who.night()
    assert _waiting(who) == []
    who.at(END)
    who.night()
    assert _waiting(who) == [] and _behind(who)
    # With a pool again there is a next block again.
    who.settings(equipment={"off": []})
    who.night()
    assert len(_waiting(who)) == 1 and not _behind(who)
    _yes(who)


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
    who.live(MONDAY + timedelta(weeks=2), lambda _row: 1.0)
    _race(who, 24)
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
    monkeypatch.setenv(template_season.ENV, "0")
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


# --- which race may take the place of the next block -----------------------------------------


@pytest.mark.parametrize(
    ("weeks", "km", "priority"),
    [(20, 5, "C"), (29, 10, "B"), (15, 42.195, "A"), (8, 10, "C")],
    ids=["a small one", "a second one", "too soon after", "inside the block"],
)
def test_another_race_leaves_the_next_block_as_the_proposal(who, weeks, km, priority):
    """Only a goal the athlete can still reach takes its place, and the yes always works."""
    who.live(MONDAY + timedelta(weeks=2), lambda _row: 1.0)
    _race(who, weeks, km, priority)
    assert who.get("plan/form")["offer"] is None
    _to_test(who)
    who.night()
    (found,) = _waiting(who)
    assert not found["change"]["race"]
    assert who.get("plan/form")["offer"]["goal"] == "block:fit"
    _yes(who)
    assert _key(who).startswith("run:block:fit:stayfit:")
    assert who.sessions(AFTER, AFTER + timedelta(days=6))


def test_a_main_race_within_the_next_block_is_said_to_be_left_out(who):
    who.live(MONDAY + timedelta(weeks=2), lambda _row: 1.0)
    _race(who, 15, 42.195)
    _to_test(who)
    who.night()
    (found,) = _waiting(who)
    assert "een wedstrijd in deze weken" in found["why"], found["why"]


def test_a_race_that_was_there_before_the_block_is_no_news(tmp_path, monkeypatch, env):
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "me"))
    monkeypatch.setenv(template_season.ENV, "1")
    rt = Runtime.open(load_settings())
    rt.migrate()
    me = Life(rt, monkeypatch)
    me.trained(**RUNS)
    me.thresholds("pace")
    _race(me, 29)
    assert _make(me, "block:fit:run", "stayfit")["revision"]
    me.live(MONDAY + timedelta(weeks=2), lambda _row: 1.0)
    assert me.get("plan/form")["offer"] is None
    _to_test(me)
    me.night()
    (found,) = _waiting(me)
    assert not found["change"]["race"]
    rt.close()


# --- a yes that works, and an end that is never silent ----------------------------------------


def test_what_the_athlete_left_out_goes_along_to_the_next_block(who):
    """ "A calm start" has no place in a template: left out of this block by the athlete."""
    key = f"run:block:fit:stayfit:{END}"
    left = {"goal": key, "what": ["calm_start", "recent"]}
    done = _make(who, "block:fit:run", "stayfit", calm_start=True, recent=False, leave_out=left)
    assert not done["error"], done
    _to_test(who)
    who.night()
    _yes(who)
    assert _key(who) == f"run:block:fit:stayfit:{AFTER + timedelta(weeks=12, days=-1)}"


def test_a_week_without_weekend_training_ends_as_quietly(who):
    assert _make(who, "block:fit:run", "stayfit", days="024")["revision"]
    for day in range(-9, 10, 2):
        who.at(END + timedelta(days=day))
        who.night()
        assert not _behind(who), who.day


def test_the_end_of_a_block_of_the_ai_coach_gets_the_ordinary_notice(who):
    from sqlalchemy import text

    with who.rt.engine.begin() as conn:
        conn.execute(
            text(
                "update plan_revision set cause = json_set(cause, '$.builder.kind', 'weeks', "
                "'$.builder.by', 'coach') where json_extract(cause, '$.builder') is not null"
            )
        )
    who.at(END)
    who.night()
    assert _waiting(who) == []
    assert _behind(who)


def test_with_the_switch_off_the_ordinary_notice_comes_and_a_setting_says_why(who, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "0")
    who.at(END - timedelta(weeks=3))
    said = str(who.settings(hours_max=5))
    assert "no main race" not in said and "geen hoofdwedstrijd" not in said, said
    assert "stays as it is" in said or "blijft zoals het is" in said, said
    who.at(END)
    who.night()
    assert _behind(who)


@pytest.mark.parametrize("day", [LAST + timedelta(days=2), AFTER + timedelta(days=2)])
def test_a_setting_in_the_last_week_and_after_it_points_to_the_next_block(who, day):
    who.at(day)
    said = str(who.settings(hours_max=5))
    assert "next block" in said or "volgende blok" in said, said


def test_making_the_next_block_in_the_form_takes_the_proposal_away_at_once(who):
    _to_test(who)
    who.night()
    assert len(_waiting(who)) == 1
    offer = who.get("plan/form")["offer"]
    assert _make(who, f"{offer['goal']}:{offer['kind']}", offer["method"])["revision"]
    assert _waiting(who) == []


# --- only true sentences ------------------------------------------------------------------------


def _state(who: Life) -> dict[str, Any]:
    return plan_next_block.test_outcome(who.rt.engine, "run", MONDAY, END, who.day)


def test_a_skipped_test_is_called_skipped(who):
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_session

    (test,) = [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    with who.rt.engine.begin() as conn:
        conn.execute(
            update(plan_session).where(plan_session.c.id == test["id"]).values(status="skipped")
        )
    who.at(END)
    assert _state(who)["state"] == "skipped"
    who.night()
    assert "overgeslagen" in _waiting(who)[0]["why"]


def test_a_threshold_typed_in_after_the_test_is_named_so(who):
    _to_test(who, None)
    _threshold(who, 290, who.day, method="manual")
    assert _state(who)["state"] == "typed"
    who.night()
    (found,) = _waiting(who)
    assert "4:50" in found["why"] and "zelf" in found["why"], found["why"]


def test_a_result_that_was_not_taken_over_is_named_so(who):
    from sqlalchemy import update

    from vibesynergy.store.schema import athlete_threshold as table

    day = _to_test(who, None)
    _threshold(who, 290, day, confirm=False)
    with who.rt.engine.begin() as conn:
        conn.execute(update(table).where(table.c.status == "proposed").values(status="rejected"))
    assert _state(who)["state"] == "declined"


def test_an_easy_run_on_the_day_of_the_test_is_no_test(who):
    _to_test(who, None)
    who.night()
    assert _state(who)["state"] == "unclear"
    assert _waiting(who) == []
    who.at(END - timedelta(days=1))
    who.night()
    assert "geen test herkend" in _waiting(who)[0]["why"]


def test_a_test_moved_forward_brings_the_proposal_in_the_last_week(who):
    """Not before: the next block would otherwise begin within the one there is."""
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_session

    (test,) = [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    day = test["date"] - timedelta(weeks=2)
    with who.rt.engine.begin() as conn:
        conn.execute(update(plan_session).where(plan_session.c.id == test["id"]).values(date=day))
    who.live(day + timedelta(days=1), lambda _row: 1.0)
    _threshold(who, 290, day)
    who.night()
    assert _state(who)["state"] == "better"
    assert _waiting(who) == [] and who.get("plan/form")["offer"] is None
    who.at(LAST)
    who.night()
    (found,) = _waiting(who)
    assert found["change"]["first"] == str(AFTER)
    _yes(who)
    assert _key(who) == f"run:block:fit:stayfit:{found['change']['date']}"


def test_a_test_of_another_sport_is_not_the_test_of_this_block(who):
    from sqlalchemy import insert, select

    from vibesynergy.store.schema import plan_session

    day = _test_day(who)
    with who.rt.engine.begin() as conn:
        row = dict(
            conn.execute(
                select(plan_session).where(
                    plan_session.c.date == day, plan_session.c.name.ilike("%test%")
                )
            )
            .mappings()
            .one()
        )
        row |= {"id": "made-up-ride-test", "sport": "Ride", "name": "FTP-test", "workout": None}
        conn.execute(insert(plan_session).values(row))
    who.live(day, lambda _row: 1.0)
    who.act(day, "cycling", 60)
    who.at(day + timedelta(days=1))
    who._read(day, who.day)
    assert _state(who)["state"] == "open"


@pytest.mark.parametrize(
    ("method", "state"),
    [("test", "better"), ("manual", "better"), ("device_auto", "first"), ("estimate", "first")],
)
def test_a_test_is_compared_with_a_test_or_the_athletes_own_threshold(who, method, state):
    from sqlalchemy import update

    from vibesynergy.store.schema import athlete_threshold as table

    with who.rt.engine.begin() as conn:
        conn.execute(update(table).where(table.c.metric == "threshold_pace").values(method=method))
    _to_test(who, 290)
    assert _state(who)["state"] == state
    who.night()
    assert ("niets om hem mee te vergelijken" in _waiting(who)[0]["why"]) == (state == "first")


FEW = (
    ("block:fit:run", "stayfit"),
    ("block:fit:ride", "stayfit"),
    ("block:fit:swim", "stayfit"),
    ("block:base:run", "pyramidal"),
    ("block:base:ride", "coggan"),
    ("block:base:swim", "css"),
)


@pytest.mark.parametrize(("goal", "method"), FEW)
@pytest.mark.parametrize("hours", [1, 2, 2.5, 3])
def test_few_hours_are_never_refused_and_strength_gets_less_first(who, goal, method, hours):
    """Within the hours from two a week on; with less the plan says which weeks are over them."""
    done = _make(who, goal, method, hours_max=hours, strength=True)
    assert done["revision"], done
    weeks = [
        who.sessions(MONDAY + timedelta(weeks=n), MONDAY + timedelta(weeks=n, days=6))
        for n in range(12)
    ]
    sport = {"run": "Run", "ride": "Ride", "swim": "Swim"}[goal.rpartition(":")[2]]
    assert all(any(s["sport"] == sport for s in week) for week in weeks)
    counted = [[s for s in w if s["sport"] == sport or _strong(s)] for w in weeks]
    most = max(sum(s["duration_s"] for s in week) for week in counted) / 3600
    flags = who.get("plan/revisions")["revisions"][0]["flags"]
    over = [f for f in flags if f.get("kind") == "template_hours"]
    assert over or most <= hours + 0.25, most
    assert hours < 2 or not over, (most, over)
    strong = max(sum(_strong(s) for s in week) for week in weeks)
    assert strong <= 1 or hours > 2, strong
    assert strong == 1 or hours != 2.5 or sport == "Ride", strong  # it stays as long as it fits


def _strong(s: dict[str, Any]) -> bool:
    """A strength workout; core and mobility do not count in the hours."""
    return s["sport"] == "WeightTraining" and s["name"].startswith("Kracht")


def test_the_note_of_the_plan_names_its_method(who):
    revision = who.get("plan/revisions")["revisions"][0]
    flags = [f for f in revision["flags"] if f.get("kind") == "goal_build"]
    assert flags and "met methode Fit blijven" in flags[0]["text"], flags


def _week_minutes(who: Life) -> list[float]:
    """The minutes of every week of the block, as the calendar and the chart show them."""
    days = [(MONDAY + timedelta(weeks=n), MONDAY + timedelta(weeks=n, days=6)) for n in range(12)]
    return [sum(s["duration_s"] for s in who.sessions(*span)) / 60 for span in days]


def _flags(who: Life) -> dict[str, dict[str, Any]]:
    return {f["kind"]: f for f in who.get("plan/revisions")["revisions"][0]["flags"]}


@pytest.mark.parametrize(("goal", "method"), FEW)
@pytest.mark.parametrize("hours", [2, 3, 5])
def test_what_the_method_adds_by_itself_stays_within_the_hours(who, goal, method, hours):
    """Its core and mobility count too: no week of the preview is over the hours in silence."""
    done = _make(who, goal, method, days="136", hours_max=hours, strength=True)
    assert done["revision"], done
    most, flags = max(_week_minutes(who)), _flags(who)
    assert most <= 60 * hours or "template_hours" in flags, most


def test_core_and_mobility_go_before_strength_and_the_sport(who):
    _make(who, "block:fit:run", "stayfit", days="136", hours_max=3, strength=True)
    made = who.sessions(MONDAY, END)
    assert not [s for s in made if s["sport"] == "Yoga" or s["name"].startswith("Core")]
    assert any(_strong(s) for s in made)
    assert "geen core of mobiliteit" in _flags(who)["template_outlook"]["text"]


def test_core_the_athlete_chose_comes_on_top_and_the_preview_says_how_much(who):
    on = {"on": True}
    _make(
        who,
        "block:fit:run",
        "stayfit",
        days="136",
        hours_max=3,
        strength=True,
        core=on,
        mobility=on,
    )
    weeks = _week_minutes(who)
    assert max(weeks) > 180
    (top,) = [r for r in _flags(who)["template_outlook"]["reasons"] if r["code"] == "on_top"]
    assert top["what"] == ["core", "mobility"]
    assert max(weeks) - top["minutes"] <= 180
    said = f"Boven op je 3 uur komt core en mobiliteit: tot {top['minutes']} minuten per week."
    assert said in _flags(who)["template_outlook"]["text"]


def _as_the_coach_reads(who: Life) -> dict[str, Any]:
    from vibesynergy.coach_runner import context

    return context._plan_settings(who.rt, who.day, {})


def test_the_ai_coach_reads_what_the_plan_holds_and_no_race(who):
    """Core and mobility are in every week, and there is no distance and no taper."""
    told = _as_the_coach_reads(who)
    assert told["core"]["on"] is True and told["mobility"]["on"] is True
    assert not {"distance", "type", "taper_weeks"} & {*told}
    assert told["goal"]["block"] == "fit" and told["method"] == "stayfit"
    _make(who, "block:fit:run", "stayfit", days="136", hours_max=3, strength=True)
    told = _as_the_coach_reads(who)
    assert told["core"]["on"] is False and told["mobility"]["on"] is False
    assert told["strength_a_week"] == 1


def test_the_mcp_answer_has_no_distance_or_taper_of_an_earlier_race(who):
    from vibesynergy.mcp.tools import races
    from vibesynergy.query import plan_builder

    who.settings(taper_weeks=3)
    stored = plan_builder.chosen_settings(who.rt.settings.data_dir)
    assert stored["taper_weeks"] == 3
    shown = races._shown(stored)["settings"]
    assert not {"distance", "taper_weeks"} & {*shown} and shown["goal"]["block"] == "fit"
    race = {**stored, "goal": {"race": "made-up"}, "distance": "10k"}
    assert races._shown(race)["settings"]["taper_weeks"] == 3


@pytest.mark.parametrize("weeks", [14, 20])
def test_a_main_race_with_too_little_time_is_named_with_the_next_block(who, weeks):
    who.live(MONDAY + timedelta(weeks=2), lambda _row: 1.0)
    _race(who, weeks, km=42.195)
    _to_test(who)
    who.night()
    offer = who.get("plan/form")["offer"]
    assert offer["race"] is False and offer["short_for"]["name"] == "Made-up Race"


def _seasons(who: Life, **chosen: Any) -> dict[str, Any]:
    """The season these settings make, without storing it."""
    from vibesynergy.portal import prefs

    data_dir = who.rt.settings.data_dir
    now = {**prefs.load(data_dir)["plan_builder"], **chosen}
    prefs.save(data_dir, {"plan_builder": {k: v for k, v in now.items() if v is not None}})
    season = template_season.answer(who.rt.engine, data_dir, who.day).season
    assert season is not None, chosen
    return season


@pytest.mark.parametrize("strength", [None, True, False], ids=["unanswered", "yes", "no"])
@pytest.mark.parametrize(("block", "quality"), [("fit", None), ("fit", 15), ("base", None)])
def test_more_hours_never_give_less_strength(who, block, quality, strength):
    """From one and a half to eight hours, with every answer about strength, from the training
    there is and from what the athlete says to do now."""
    method = "stayfit" if block == "fit" else "pyramidal"
    _make(who, f"block:{block}:run", method, days="136")
    start: dict[str, Any] = {"day": str(who.day)}
    if quality:
        start["run"] = {"week": 120, "longest": 60, "quality": quality}
    before, table = 0, []
    for half in range(3, 17):
        hours = half / 2
        season = _seasons(
            who, hours_min=1, hours_max=hours, strength=strength, starting_point=start
        )
        weeks = [w["sessions"] for w in season["weeks"]]
        most = max(sum(s["sport"] == "strength" for s in w) for w in weeks)
        full = max(sum(s["minutes"] for s in w) for w in weeks)
        said = "template_hours" in {n["kind"] for n in season["notes"]}
        table.append((hours, most, round(full), said))
        assert said or full <= 60 * hours, table
        assert most >= before, table
        before = most
    assert bool(before) is (strength is not False), table


def test_the_ai_coach_reads_whether_there_is_a_test(who):
    """The block ends with a test, whatever the method does in a season with a race."""
    assert _test_day(who)
    assert _as_the_coach_reads(who)["tests"] is True
    _make(who, "block:fit:run", "stayfit", tests=False)
    assert not [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    assert _as_the_coach_reads(who)["tests"] is False
    _make(who, "block:fit:run", "stayfit", days="136", hours_max=1, tests=True)
    held = [s for s in who.sessions(LAST, END) if "test" in s["name"].lower()]
    assert _as_the_coach_reads(who)["tests"] is bool(held)


@pytest.mark.parametrize("sport", ["run", "ride"])
def test_the_ai_coach_reads_the_taper_the_plan_has(who, sport):
    """The weeks of the template, the race week included, and not what the method usually does."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_week as w

    kind: dict[str, Any] = {}
    if sport == "run":
        race = _race(who, 16)
    else:
        day = str(MONDAY + timedelta(weeks=16, days=6))
        body = {"name": "Made-up Ride", "date": day, "sport": "ride", "distance_km": 40}
        race = str(who.ask("races", body | {"priority": "A"})["race"]["id"])
        start = {"week": 300, "longest": 120, "quality": 15}
        kind = {"distance": "time_trial"}
        kind["starting_point"] = {"day": str(who.day), "ride": start}
    _make(who, race, {"run": "pyramidal", "ride": "coggan"}[sport], **kind)
    assert template_season.stored(who.rt.engine, who.plan_id())["kind"] == "template"
    with who.rt.engine.connect() as conn:
        phases = conn.execute(select(w.c.phase).where(w.c.plan_id == who.plan_id())).scalars()
        taper = sum(phase in ("taper", "race") for phase in phases)
    assert taper == {"run": 1, "ride": 2}[sport]
    assert _as_the_coach_reads(who)["taper_weeks"] == taper


@pytest.mark.parametrize("chosen", [False, True], ids=["of-the-method", "chosen"])
def test_every_total_of_a_block_counts_the_same(who, chosen):
    """The sentence below the chart, the chart and the calendar all have core and mobility."""
    more = {"core": {"on": True}, "mobility": {"on": True}} if chosen else {}
    _make(who, "block:fit:run", "stayfit", days="1356", hours_max=5, strength=True, **more)
    weeks = _week_minutes(who)
    chart = who.get("season-chart")["weeks"]
    drawn = [sum(x["s"] or 0 for x in w["planned"].values()) / 60 for w in chart]
    assert max(drawn) == pytest.approx(max(weeks), abs=1)
    first = who.get("schedule", start=str(MONDAY), end=str(MONDAY + timedelta(days=6)))
    assert first["week_goal_s"][str(MONDAY)] / 60 == pytest.approx(weeks[0], abs=1)


@pytest.mark.parametrize(("goal", "core"), [("block", True), ("race", True), ("race", False)])
def test_the_sentence_below_the_chart_counts_as_the_chart_or_says_what_it_leaves_out(
    who, goal, core
):
    from vibesynergy.query import plan_builder

    if goal == "race":
        _make(who, _race(who, 16), "pyramidal", core={"on": core}, mobility={"on": core})
    season = template_season.answer(who.rt.engine, who.rt.settings.data_dir, who.day).season
    assert season is not None
    seen = plan_builder.glance(season)
    loads = [w for w in season["weeks"] if w["kind"] == "load"]
    totals = [sum(s["minutes"] for s in w["sessions"]) for w in loads]
    light = [
        sum(s["minutes"] for s in w["sessions"] if s["sport"] in ("core", "mobility"))
        for w in season["weeks"]
    ]
    if goal == "block":
        assert max(light) > 0 and "on_top" not in seen
        assert seen["first_hours"] * 60 == pytest.approx(totals[0], abs=1)
        assert seen["peak_hours"] * 60 == pytest.approx(max(totals), abs=1)
    elif core:
        assert seen["on_top"] == {"minutes": max(light), "what": ["core", "mobility"]}
        assert seen["peak_hours"] * 60 <= max(totals)
    else:
        assert "on_top" not in seen


def _light(s: dict[str, Any]) -> bool:
    """A core or mobility session: outside the hours of a plan for a race."""
    made = ((s["workout"] or {}).get("template") or {}).get("id") or ""
    return made.startswith(("core_", "mobility_"))


@pytest.mark.parametrize(("goal", "days"), [("block", "1356"), ("race", "1356"), ("race", "136")])
def test_every_total_of_a_preview_is_what_its_workouts_take(who, goal, days):
    """The chart, the list per week, the heaviest week and the sentence below the chart, each
    to the minute the athlete reads, next to the workouts the plan then has."""
    on = {"core": {"on": True}, "mobility": {"on": True}}
    if goal == "race":
        run = {"week": 150, "longest": 60, "quality": 15}
        start = {"day": str(who.day), "run": run}
        more = {"strength": days == "1356", "starting_point": start, **on}
        _make(who, _race(who, 16), "pyramidal", days=days, hours_max=6, **more)
    else:
        # After a much smaller one, so that every week of the block is in the list.
        _make(who, "block:fit:run", "stayfit", hours_max=2, strength=False)
        _make(who, "block:fit:run", "stayfit", hours_max=6, strength=True)
    (seen,) = [said[3]["data"] for said in who.said if said[1] == "plan/preview"][-1:]
    last = MONDAY + timedelta(weeks=17)
    weeks: dict[str, list[dict[str, Any]]] = {}
    for s in who.sessions(MONDAY, last):
        weeks.setdefault(str(s["date"] - timedelta(days=s["date"].weekday())), []).append(s)
    took = {day: round(sum(s["duration_s"] or 0 for s in w) / 60) for day, w in weeks.items()}
    chart = {
        w["start"]: round(sum(x["s"] or 0 for x in w["planned"].values()) / 60)
        for w in seen["chart"]["weeks"]
        if w["planned"]
    }
    assert chart == took
    listed = {w["monday"]: round(60 * w["after"]["hours"]) for w in seen["weeks"] if w["after"]}
    assert len(listed) > 6 and listed == {day: took[day] for day in listed}
    light = {
        day: round(sum(s["duration_s"] for s in w if _light(s)) / 60) for day, w in weeks.items()
    }
    kinds = {w["start"]: w["kind"] for w in seen["chart"]["weeks"]}
    beside = light if goal == "race" else dict.fromkeys(light, 0)
    loads = [took[day] - beside[day] for day in sorted(took) if kinds[day] == "load"]
    glance = seen["glance"]
    assert round(60 * glance["first_hours"]) == loads[0]
    assert round(60 * glance["peak_hours"]) == max(loads)
    if days == "136":  # a second easy day in the recovery weeks only, so twice as much there
        assert max(light.values()) > max(m for day, m in light.items() if kinds[day] == "load")
    if goal == "race":
        assert glance["on_top"] == {"minutes": max(light.values()), "what": ["core", "mobility"]}
    else:
        assert "on_top" not in glance and max(loads) == max(chart.values())


def test_switching_core_on_shows_in_the_hours_of_every_week_of_the_list(who):
    """The week's own hours stay as they are, but its workouts take longer."""
    _make(who, _race(who, 16), "pyramidal", hours_max=6)
    edits = [{"subject": "settings", "settings": {"core": {"on": True}}}]
    seen = who.ask("plan/preview", {"edits": edits})
    chart = {w["start"]: w for w in seen["chart"]["weeks"]}
    rows = [w for w in seen["weeks"] if w["sessions"]["added"]]
    assert rows
    for row in rows:
        week = chart[row["monday"]]
        for side, drawn in (("before", week["was"]), ("after", week)):
            total = sum(x["s"] or 0 for x in drawn["planned"].values())
            assert row[side] and round(60 * row[side]["hours"]) == round(total / 60), row


def test_a_block_is_no_smaller_than_its_hours_ask(who):
    """Running 147 minutes a week now: at three hours the running of week 1 is what two hours
    have, with the strength beside it, and not less because the steps down were large."""
    run = {"week": 147, "longest": 60, "quality": 15}
    start = {"day": str(who.day), "run": run}
    weeks = {}
    for hours in (2, 3):
        chosen = {"hours_min": None, "hours_max": hours, "strength": True}
        season = _seasons(who, training_days=[1, 3, 6], starting_point=start, **chosen)
        weeks[hours] = [w["sessions"] for w in season["weeks"]]
        assert max(sum(s["minutes"] for s in w) for w in weeks[hours]) <= 60 * hours

    def running(hours: int) -> int:
        return sum(s["minutes"] for s in weeks[hours][0] if s["sport"] == "run")

    assert running(3) >= running(2) > 90
    assert any(s["sport"] == "strength" for s in weeks[3][0])


def _everything(who: Life) -> dict[str, list[tuple[Any, ...]]]:
    """The weeks, the goals per week and the sessions of the plan as they are stored."""
    from sqlalchemy import select

    from vibesynergy.store import schema

    out = {}
    with who.rt.engine.connect() as conn:
        for name in ("plan_week", "plan_target", "plan_session"):
            table = getattr(schema, name)
            kept = [c for c in table.c if c.name not in ("version", "created_at", "updated_at")]
            rows = conn.execute(select(*kept).where(table.c.plan_id == who.plan_id())).all()
            out[name] = sorted(tuple(map(str, r)) for r in rows)
        end = select(schema.plan.c.end).where(schema.plan.c.id == who.plan_id())
        out["end"] = [(str(conn.execute(end).scalar()),)]
    return out


def test_nothing_of_an_earlier_plan_stays_after_the_block_and_the_preview_says_so(who):
    """A plan for a later race is there; the block ends before it. What is left of that plan
    goes, the race and what the athlete agreed on stay, and an undo brings it all back."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_week as w

    race = _race(who, 20)
    _make(who, race, "pyramidal")
    later = who.sessions(AFTER, AFTER + timedelta(weeks=12))
    assert len(later) > 20
    mine = next(s for s in later if s["date"] >= AFTER + timedelta(weeks=2))
    to = mine["date"] + timedelta(days=1)
    who.ask("plan/session/move", {"session_id": mine["id"], "date": str(to)})
    before = _everything(who)
    _make(who, "block:fit:run", "stayfit")
    left = who.sessions(AFTER, AFTER + timedelta(weeks=12))
    assert [(s["name"], s["date"]) for s in left] == [(mine["name"], to)]
    with who.rt.engine.connect() as conn:
        last = conn.execute(select(w.c.monday).where(w.c.plan_id == who.plan_id())).scalars()
        assert max(last) == LAST
    (seen,) = [said[3]["data"] for said in who.said if said[1] == "plan/preview"][-1:]
    (note,) = [x["text"] for x in seen["warnings"] if x["kind"] == "after_plan"]
    assert f"{len(later) - 1} trainingen" in note and "gaan eruit" in note
    drawn = {c["start"] for c in seen["chart"]["weeks"] if c["planned"]}
    assert max(drawn) == str(to - timedelta(days=to.weekday()))
    assert race in {r["id"] for r in who.races()}
    revision = who.get("plan/revisions")["revisions"][0]
    who.ask(f"plan/revisions/{revision['id']}/revert", {})
    assert _everything(who) == before


def _weeks(who: Life, race: str) -> dict[str, Any]:
    """A plan from the week calculation, through the preview to the calendar."""
    chosen = {"goal": {"race": race}, "sport": "run", "distance": "10k", "type": "road"}
    chosen |= {"method": "pyramidal", "training_days": [1, 3, 5, 6], "hours_max": 7}
    edits = [{"subject": "settings", "settings": chosen}]
    seen = who.ask("plan/preview", {"edits": edits})
    return who.ask("plan/changes", {"edits": edits, "token": seen["token"]})


def _told(who: Life, kind: str) -> list[str]:
    (seen,) = [said[3]["data"] for said in who.said if said[1] == "plan/preview"][-1:]
    return [x["text"] for x in seen["warnings"] if x["kind"] == kind]


@pytest.mark.parametrize("switch", ["0", "1"])
@pytest.mark.parametrize("race", ["gone", "main", "smaller"])
def test_a_plan_for_an_earlier_race_leaves_nothing_of_a_plan_whose_race_is_gone(
    who, monkeypatch, switch, race
):
    """The plan was for a race in week 20, and the next one is for a race in week 11. With the
    later race gone, what is left of its plan goes, and the preview says how much and from which
    day; else the training goes on to it, and the preview says that."""
    monkeypatch.setenv(template_season.ENV, switch)

    def make(ident: str) -> None:
        _weeks(who, ident) if switch == "0" else _make(who, ident, "pyramidal")

    after = MONDAY + timedelta(weeks=12)
    old = _race(who, 20)
    make(old)
    later = who.sessions(after, after + timedelta(weeks=12))
    assert len(later) > 20
    mine = next(s for s in later if s["date"] >= after + timedelta(weeks=2))
    to = mine["date"] + timedelta(days=1)
    who.ask("plan/session/move", {"session_id": mine["id"], "date": str(to)})
    if race == "gone":
        who.ask(f"races/{old}/delete", {})
    elif race == "smaller":
        body = {"name": "Made-up Race", "date": str(MONDAY + timedelta(weeks=20, days=6))}
        who.ask(f"races/{old}", body | {"sport": "run", "priority": "B", "distance_km": 10})
    before = _everything(who)
    make(_race(who, 11))
    left = who.sessions(after, after + timedelta(weeks=12))
    if race == "gone":
        assert [(s["name"], s["date"]) for s in left] == [(mine["name"], to)]
        (note,) = _told(who, "after_plan")
        first = min(s["date"] for s in later)
        assert f"{len(later) - 1} trainingen" in note and f"{first:%d-%m-%Y}" in note
        assert not _told(who, "goes_on")
    else:
        assert len(left) > 20 and mine["name"] in {s["name"] for s in left if s["date"] == to}
        (note,) = _told(who, "goes_on")
        assert "Made-up Race" in note and not _told(who, "after_plan")
    revision = who.get("plan/revisions")["revisions"][0]
    who.ask(f"plan/revisions/{revision['id']}/revert", {})
    assert _everything(who) == before


@pytest.mark.parametrize("added", [False, True])
def test_a_running_plan_before_a_triathlon_names_the_sports_that_go_out(who, added):
    """The triathlon is still there, so the training goes on to it, with running only, and with
    the swims the AI coach added where the week is as it was (``added``)."""
    day = MONDAY + timedelta(weeks=20, days=6)
    who.settings(
        goal={"race": who.race(day, "triathlon", 51.5)},
        sport="triathlon",
        distance="olympic",
        type="road",
        method="friel",
        hours_min=5,
        hours_max=9,
    )
    after = MONDAY + timedelta(weeks=12)

    def sports() -> dict[str, int]:
        rows = [s["sport"] for s in who.sessions(after, day)]
        return {x: sum(x in name for name in rows) for x in ("Swim", "Ride", "Run")}

    if added:
        busy = {s["date"] for s in who.sessions(after, day)}
        free = [
            after + timedelta(days=n) for n in range(49) if after + timedelta(days=n) not in busy
        ]
        plan_revision.amend(
            who.rt.engine,
            who.get("plan/revisions")["revisions"][0]["id"],
            today=who.day,
            horizon_end=who.day + timedelta(days=14),
            sessions=[
                {
                    "id": f"{who.plan_id()}-{d}",
                    "date": d,
                    "sport": "Swim",
                    "name": "Made-up swim",
                    "description": "- 30m Z2 HR",
                    "duration_s": 1800,
                }
                for d in free
            ],
            own=True,
            reason="more swimming",
            author="client:agent-a",
        )
    had, before = sports(), _everything(who)
    assert had["Swim"] > 5 and had["Ride"] > 5
    _weeks(who, _race(who, 11))
    now = sports()
    assert now["Ride"] == 0 < now["Run"] and (now["Swim"] > 0) == added
    (note,) = _told(who, "goes_on")
    assert f"zwemmen ({had['Swim'] - now['Swim']})" in note and f"fietsen ({had['Ride']})" in note
    assert "hardlopen" not in note
    revision = who.get("plan/revisions")["revisions"][0]
    who.ask(f"plan/revisions/{revision['id']}/revert", {})
    assert _everything(who) == before


@pytest.mark.parametrize("how", ["replan", "setting", "confirmed"])
def test_a_rebuild_without_a_preview_takes_nothing_of_an_earlier_plan_out(who, how):
    """Without a preview nobody is told, so what is left stays until the athlete looks."""
    from vibesynergy.query import plan_changes, plan_replan

    old = _race(who, 20)
    _make(who, old, "pyramidal")
    after = MONDAY + timedelta(weeks=12)
    later = [(s["id"], s["date"]) for s in who.sessions(after, after + timedelta(weeks=12))]
    who.ask(f"races/{old}/delete", {})
    new = _race(who, 11)
    here = (who.rt.engine, who.rt.settings.data_dir, who.day)

    def left() -> list[tuple[str, date]]:
        return [(s["id"], s["date"]) for s in who.sessions(after, after + timedelta(weeks=12))]

    if how == "replan":
        plan_changes.save_settings(here[1], {"goal": {"race": new}}, engine=here[0], today=who.day)
        assert plan_replan.apply(*here, reason="made up", author="client:agent-a")["revision"]
    elif how == "setting":  # the AI coach's settings tool
        plan_changes.save_settings(
            here[1], {"goal": {"race": new}, "hours_max": 6}, engine=here[0], today=who.day
        )
        done = plan_changes.follow(
            who.rt, settings=["goal", "hours_max"], author="client:agent-a", today=who.day
        )
        assert done["revision"], done
    else:  # confirmed without a preview
        who.settings(goal={"race": new})
    assert left() == later
    if how == "setting":  # the next change with a preview names it and takes it out
        edits = [{"subject": "settings", "settings": {"hours_max": 7}}]
        # What an AI coach reads before it changes a setting: that takes nothing out.
        read = plan_changes.preview(here[0], here[1], who.day, edits, previewed=False)
        assert read["error"] is None and "after_plan" not in {x["kind"] for x in read["warnings"]}
        seen = who.ask("plan/preview", {"edits": edits})
        assert len(_told(who, "after_plan")) == 1
        who.ask("plan/changes", {"edits": edits, "token": seen["token"]})
        assert left() == []


@pytest.mark.parametrize("tuned", [False, True])
@pytest.mark.parametrize("how", ["fits", "off", "hours"])
def test_the_strength_the_ai_coach_set_stays_in_a_template_plan_while_it_fits(who, how, tuned):
    """Another number of hours builds the plan again. The goal goes when strength is off or the
    week would be longer than the hours, and the preview says so."""
    from sqlalchemy import select

    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_target as t
    from vibesynergy.store.schema import plan_week as w

    def goal(n: int) -> float | None:
        with who.rt.engine.connect() as conn:
            mine = (t.c.plan_id == who.plan_id(), t.c.week == n, t.c.sport == "strength")
            return conn.execute(select(t.c.time_s).where(*mine)).scalar()

    start = {"day": str(who.day), "run": {"week": 200, "longest": 75, "quality": 15}}
    _make(who, _race(who, 16), "pyramidal", hours_max=7, strength=True, starting_point=start)
    n = next(n for n in range(3, 12) if goal(n))
    seconds = 18000 if how == "hours" else 5400
    assert goal(n) != seconds
    why = {"reason": "more strength", "author": "client:agent-a"}
    if tuned:  # as its own change in the revision that made the plan
        with who.rt.engine.connect() as conn:
            here = (w.c.plan_id == who.plan_id(), w.c.n == n)
            monday = conn.execute(select(w.c.monday).where(*here)).scalar()
        plan_revision.amend(
            who.rt.engine,
            who.get("plan/revisions")["revisions"][0]["id"],
            today=who.day,
            horizon_end=who.day + timedelta(days=14),
            targets=[{"monday": monday, "sport": "strength", "time_s": seconds}],
            own=True,
            **why,
        )
    else:
        plan_model.set_target(who.rt.engine, week=n, sport="strength", time_s=seconds, **why)
    assert goal(n) == seconds
    change = {"strength": False} if how == "off" else {"hours_max": 5}
    edits = [{"subject": "settings", "settings": change}]
    seen = who.ask("plan/preview", {"edits": edits})
    done = who.ask("plan/changes", {"edits": edits, "token": seen["token"]})
    assert done["revision"], done
    told = _told(who, "coach_strength")
    if how == "fits":
        assert goal(n) == seconds and told == []
    else:
        assert goal(n) != seconds and len(told) == 1
        assert ("uit staat" if how == "off" else "past niet meer") in told[0]
