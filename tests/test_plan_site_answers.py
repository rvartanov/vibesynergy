"""The answers of a visitor of the plan site: what is taken, and what is refused without ever
saying back what was sent."""

from __future__ import annotations

import json
from datetime import date

import pytest
from plan_site_cases import known, unknown

from vibesynergy.plan_site.answers import VERSION, AnswerError, Answers, Now, parse

MARK = "person-a-was-here"


def refusal(data) -> AnswerError:
    with pytest.raises(AnswerError) as caught:
        parse(data)
    assert MARK not in str(caught.value)
    assert 0 < len(caught.value.text) < 160
    return caught.value


@pytest.mark.parametrize("sport", ["run", "ride", "swim", "triathlon"])
def test_answers_come_back_the_same_from_a_file(sport) -> None:
    goal = {"run": "half", "ride": "gran_fondo", "swim": "1500m", "triathlon": "olympic"}[sport]
    for data in (known(sport, goal), unknown(sport, goal)):
        found = parse(data)
        assert found.version == VERSION
        assert parse(json.loads(json.dumps(found.data()))) == found


def test_only_a_sport_and_a_goal_are_needed() -> None:
    found = parse({"language": "en", "sport": "run", "goal": "5k"})
    assert found == Answers("en", "run", "5k")
    assert found.of("run") == Now("run")


def test_a_race_date_does_not_count_without_a_race() -> None:
    assert parse(known("run", "fit", race_date="2027-06-20")).race_date is None


def test_nothing_shows_when_answers_are_printed() -> None:
    found = parse(known("run", "half"))
    assert "half" not in repr(found) and "180" not in f"{found} {found.now}"


HUGE = 10**400
RUN = {"language": "nl", "sport": "run", "goal": "half"}


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({MARK: 1}, "answers"),
        ({"version": 2}, "version"),
        ({"version": True}, "version"),
        ({"language": MARK}, "language"),
        ({"language": ["nl"]}, "language"),
        ({"sport": MARK}, "sport"),
        ({"sport": {"run": 1}}, "sport"),
        ({"goal": MARK * 1000}, "goal"),
        ({"goal": None}, "goal"),
        ({"race_date": "2027-02-29"}, "race_date"),
        ({"race_date": "20-06-2027"}, "race_date"),
        ({"race_date": "2027-06-20" + MARK}, "race_date"),
        ({"race_date": 20270620}, "race_date"),
        ({"start": "2027-01-05"}, "start"),
        ({"days": [1]}, "days"),
        ({"days": [1, 1]}, "days"),
        ({"days": [1, 7]}, "days"),
        ({"days": [True, 2]}, "days"),
        ({"days": list(range(1000))}, "days"),
        ({"days": MARK}, "days"),
        ({"days": [1, 3], "long_day": 6}, "long_day"),
        ({"long_day": 1.5}, "long_day"),
        ({"hours_max": 0}, "hours_max"),
        ({"hours_max": HUGE}, "hours_max"),
        ({"hours_max": -HUGE}, "hours_max"),
        ({"hours_max": float("nan")}, "hours_max"),
        ({"hours_max": float("inf")}, "hours_max"),
        ({"hours_max": "6"}, "hours_max"),
        ({"strength": "no"}, "strength"),
        ({"strength": 1}, "strength"),
        ({"measure": MARK}, "measure"),
        ({"method": f"../{MARK}"}, "method"),
        ({"now": [1]}, "now"),
        ({"now": {"ride": {}}}, "now"),
        ({"now": {"run": MARK}}, "now.run"),
        ({"now": {"run": {MARK: 1}}}, "now.run"),
        ({"now": {"run": {"week_min": HUGE}}}, "now.run.week_min"),
        ({"now": {"run": {"longest_min": -1}}}, "now.run.longest_min"),
        ({"now": {"run": {"sessions": 2.5}}}, "now.run.sessions"),
        ({"now": {"run": {"faster": MARK}}}, "now.run.faster"),
        ({"now": {"run": {"result": {"metres": 5000}}}}, "now.run.result"),
        ({"now": {"run": {"result": {"metres": 5000, "seconds": None}}}}, "now.run.result"),
        ({"now": {"run": {"result": {"metres": HUGE, "seconds": 1}}}}, "now.run.result"),
        ({"now": {"run": {"thresholds": {"heart_rate": 20}}}}, "now.run.thresholds.heart_rate"),
        ({"now": {"run": {"thresholds": {MARK: 20}}}}, "now.run.thresholds"),
    ],
)
def test_an_answer_that_cannot_be_used_is_refused_at_its_question(change, field) -> None:
    assert refusal(RUN | change).field == field


@pytest.mark.parametrize("data", [None, [], MARK, 3, {"deep": [[[[]]]]}])
def test_something_else_than_answers_is_refused(data) -> None:
    assert refusal(data).field in ("answers", "language")


def test_a_refusal_is_in_the_language_of_the_visitor() -> None:
    assert refusal(RUN | {"days": [1]}).text == "Kies minstens 2 trainingsdagen per week."
    assert refusal(RUN | {"days": [1], "language": "en"}).text.startswith("Choose at least 2")


def test_a_measure_belongs_to_the_sport() -> None:
    assert refusal({**RUN, "sport": "swim", "goal": "1500m", "measure": "power"}).field == "measure"
    assert (
        parse({**RUN, "sport": "triathlon", "goal": "full", "measure": "power"}).measure == "power"
    )


def test_a_leap_day_that_exists_is_taken() -> None:
    assert parse(RUN | {"race_date": "2028-02-29"}).race_date == date(2028, 2, 29)
