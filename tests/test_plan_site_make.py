"""A plan from a visitor's answers: whole or refused in plain words, the same every time, and
without a trace of the visitor."""

from __future__ import annotations

import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

import pytest
from plan_site_cases import TODAY, known, made, maker, plan, refused, unknown

from vibesynergy.plan_site import answers, make, view, words
from vibesynergy.plan_site.answers import parse
from vibesynergy.query import template_season


@pytest.fixture(autouse=True)
def templates_on(monkeypatch) -> None:
    """The site has no plans without the templates; CI also runs these tests with them off."""
    monkeypatch.setenv(template_season.ENV, "1")


GOALS = [
    (sport, goal)
    for sport, goal in words.GOALS
    if (sport, goal) not in {("run", "ultra"), ("triathlon", "super_sprint")}
]


def test_what_is_offered_and_what_is_coming() -> None:
    found = {(g.sport, g.id): g for g in maker().goals()}
    assert set(found) == set(words.GOALS)
    assert {k for k, g in found.items() if g.coming} == set(words.GOALS) - set(GOALS)
    assert found["run", "half"].methods[0] == "pyramidal"  # the advice of the knowledge base
    assert set(found["run", "half"].methods) == {"pyramidal", "polarised", "8020"}
    assert found["triathlon", "full"].methods == ("friel",)
    assert found["run", "half"].measures == ("heart_rate", "pace", "power", "feel")
    assert found["swim", "1500m"].measures == ("pace", "feel")


def test_it_does_not_open_with_the_templates_off(monkeypatch) -> None:
    monkeypatch.setenv(template_season.ENV, "0")
    with pytest.raises(RuntimeError, match=template_season.ENV):
        make.Maker.open()


def whole(found: make.Plan) -> None:
    a = found.answers
    assert a.start and a.start.weekday() == 0
    weeks = found.season["weeks"]
    starts = [date.fromisoformat(w["start"]) for w in weeks]
    assert starts == [a.start + timedelta(weeks=n) for n in range(len(weeks))]
    if a.race_date:
        assert starts[-1] <= a.race_date < starts[-1] + timedelta(days=7)
        assert found.season["outlook"]["state"] != "not_enough"
    assert all(w["sessions"] for w in weeks)
    if a.days:
        on = {date.fromisoformat(s["date"]).weekday() for s in found.sessions}
        assert on <= set(a.days)


@pytest.mark.parametrize(("sport", "goal"), GOALS)
def test_every_goal_and_way_of_training_gives_a_whole_plan(sport, goal) -> None:
    offer = next(g for g in maker().goals() if (g.sport, g.id) == (sport, goal))
    for method in offer.methods:
        found = plan(known(sport, goal, method=method))
        whole(found)
        for measure in offer.measures:
            shown = view.of(replace(found, answers=replace(found.answers, measure=measure)), "nl")
            steered = set(shown.measures.values())
            assert steered == {measure} or sport == "triathlon"
            assert measure in steered


@pytest.mark.parametrize(("sport", "goal"), GOALS)
def test_i_dont_know_everywhere_gives_a_plan_or_a_plain_no(sport, goal) -> None:
    found = made(unknown(sport, goal))
    if isinstance(found, make.Plan):
        whole(found)
        assert set(view.of(found, "nl").measures.values()) == {"feel"}
    else:
        assert found.reason.endswith(".") and found.helps


@pytest.mark.parametrize("sport", ["run", "ride", "swim", "triathlon"])
def test_i_dont_know_at_one_question_at_a_time(sport) -> None:
    goal = {"run": "10k", "ride": "time_trial", "swim": "750m", "triathlon": "sprint"}[sport]
    everything = known(sport, goal)
    for question in ("days", "long_day", "hours_max", "strength", "measure", "now"):
        found = made(everything | {question: None})
        assert isinstance(found, make.Plan) or found.helps
    part = answers.PARTS[sport][-1]
    for question in ("week_min", "longest_min", "faster", "sessions", "result", "thresholds"):
        now = {**everything["now"], part: {**everything["now"][part], question: None}}
        found = made(everything | {"now": now})
        assert isinstance(found, make.Plan) or found.helps


@pytest.mark.parametrize(
    ("day", "said"),
    [
        ("2026-12-20", "Deze datum is al geweest."),
        ("2027-01-03", "Je wedstrijd is te snel"),
        ("2027-01-08", "Je wedstrijd is te snel"),
        ("2028-02-29", "Je wedstrijd is over meer dan een jaar."),
        (None, "Voor een wedstrijdschema is de datum van je wedstrijd nodig."),
    ],
)
def test_a_date_that_does_not_work_is_said_at_the_date(day, said) -> None:
    found = refused(known("run", "10k", race_date=day))
    assert found.field == "race_date"
    assert found.reason.startswith(said) and found.helps


def test_a_goal_out_of_reach_says_what_does_work() -> None:
    found = refused(known("run", "marathon", race_date="2027-02-21"))
    assert "01-2027" not in found.reason and found.helps
    assert any(char.isdigit() for char in " ".join(found.helps))


def test_what_is_not_offered_is_refused() -> None:
    assert refused(unknown("run", "ultra")).field == "goal"
    assert refused(unknown("run", "nothing")).field == "goal"
    assert refused(unknown("run", "half", method="friel")).field == "method"
    assert refused(unknown("run", "half", start="2029-01-01")).field == "start"
    now = {"run": {"result": {"metres": 10_000, "seconds": 600}}}
    assert refused(unknown("run", "half", now=now)).field == "now.run.result"


def test_the_same_answers_give_the_same_plan_days_later() -> None:
    first = plan(known("run", "10k"))
    later = maker().make(first.answers, TODAY + timedelta(days=40))
    assert isinstance(later, make.Plan)
    assert view.of(later, "en") == view.of(first, "en")
    assert plan(known("run", "10k"), TODAY + timedelta(days=1)).answers.start == date(2027, 1, 4)


def mixed() -> list[dict]:
    some = [
        known("run", "half"),
        known("swim", "1500m", language="en"),
        known("swim", "1500m", now={"swim": {"thresholds": {"pace": 140}}}),
        known("ride", "gran_fondo", days=[1, 3, 5, 6]),
        known("triathlon", "olympic", language="en"),
        known("run", "10k", method="polarised", measure="feel"),
        unknown("run", "fit", language="en"),
        known("run", "marathon", race_date="2027-02-21"),
        unknown("swim", "base"),
        known("run", "half", strength=False, hours_max=5, language="en"),
    ]
    return some * 2


def outcome(data: dict) -> object:
    found = made(data)
    if isinstance(found, make.Plan):
        return view.of(found, data["language"])
    return found.reason, found.helps


def test_twenty_visitors_at_once_get_what_each_gets_alone() -> None:
    alone = [outcome(data) for data in mixed()[:10]] * 2
    with ThreadPoolExecutor(20) as pool:
        together = list(pool.map(outcome, mixed()))
    assert together == alone


SECRET = "MARK-OF-A-VISITOR"


def test_an_error_of_ours_says_nothing_of_the_visitor(monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise ValueError(SECRET)

    monkeypatch.setattr(make.plan_builder, "draft", broken)
    with pytest.raises(make.MakeError) as caught:
        made(known("run", "10k"))
    assert SECRET not in str(caught.value) and "ValueError" in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_nothing_about_a_visitor_is_logged(caplog) -> None:
    maker()
    with caplog.at_level(logging.DEBUG):
        refused(known("run", "marathon", race_date="2027-02-21"))
        plan(known("run", "10k"))
        logging.getLogger("vibesynergy.test").info("another %s", "line")
    texts = {r.getMessage() for r in caplog.records}
    assert texts == {make.LEFT_OUT, "another line"}


OPENED: list[str] | None = None


def _hook(event: str, args: tuple) -> None:
    if OPENED is None:
        return
    if event == "open":
        path, mode, flags = args
        writes = (isinstance(mode, str) and set(mode) & set("wax+")) or (flags or 0) & 3
        OPENED.append(f"{'write' if writes else 'read'} {path}")
    elif event == "sqlite3.connect":
        OPENED.append(f"sqlite {args[0]}")
    elif event in ("os.mkdir", "os.rename", "tempfile.mkstemp", "tempfile.mkdtemp"):
        OPENED.append(f"write {args[0]}")


def test_no_file_is_written_and_no_data_folder_is_read() -> None:
    global OPENED
    maker()
    sys.addaudithook(_hook)
    OPENED = []
    try:
        view.of(plan(known("triathlon", "sprint")), "en")
        refused(known("run", "marathon", race_date="2027-02-21"))
        seen = list(OPENED)
    finally:
        OPENED = None
    assert "sqlite :memory:" in seen
    assert not [x for x in seen if x.startswith("write") or x.startswith("sqlite /")]
    elsewhere = [x for x in seen if x.startswith("read") and str(make.NOWHERE) not in x]
    assert all("vibesynergy" in x or "python" in x for x in elsewhere), elsewhere
    assert not [x for x in elsewhere if x.endswith((".sqlite", "preferences.json"))]


def test_the_place_for_data_cannot_exist() -> None:
    with pytest.raises(OSError):
        make.NOWHERE.mkdir(parents=True)


def test_a_result_sets_a_threshold_unless_one_was_given() -> None:
    run = plan(known("run", "10k")).thresholds["run"]
    assert run["pace"].estimated and not run["heart_rate"].estimated
    assert parse(known("run", "10k")).of("run").result == (10_000, 3150)
