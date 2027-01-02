"""What a visitor reads: every step with its length and how hard, in words anybody knows."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from functools import cache

import pytest
from plan_site_cases import known, maker, plan, unknown

from vibesynergy.i18n import dutch_catalogue
from vibesynergy.plan_site import make, view, words
from vibesynergy.query import plan_templates as pt
from vibesynergy.query import template_season


@pytest.fixture(autouse=True)
def templates_on(monkeypatch) -> None:
    """The site has no plans without the templates; CI also runs these tests with them off."""
    monkeypatch.setenv(template_season.ENV, "1")


CASES = {
    "run": known("run", "half"),
    "marathon": known("run", "marathon", method="polarised"),
    "ride": known("ride", "gran_fondo"),
    "swim": known("swim", "3800m"),
    "triathlon": known("triathlon", "middle"),
    "fit": unknown("run", "fit"),
    "base": known("ride", "base"),
    "feel": known("run", "10k", method="8020", measure="feel", now=None),
}


@cache
def made(name: str) -> make.Plan:
    return plan(CASES[name])


@cache
def shown(name: str, language: str) -> view.PlanView:
    return view.of(made(name), language)


every = pytest.mark.parametrize("name", list(CASES))
both = pytest.mark.parametrize("language", ["nl", "en"])


@every
def test_each_step_has_a_length_and_says_how_hard(name) -> None:
    found = shown(name, "nl")
    for w in found.workouts:
        assert w.name and w.why and (w.feel or w.exercises), w.id
        assert bool(w.groups) != bool(w.exercises), w.id
        for g in w.groups:
            assert g.times >= 1 and g.steps
            for s in g.steps:
                assert s.length and s.what and (s.seconds or s.metres), w.id
                assert s.rest or (s.feel and s.effort and 1 <= s.effort[0] <= s.effort[1] <= 10)
        timed = [(g.times, s) for g in w.groups for s in g.steps]
        if timed and all(s.seconds for _, s in timed):
            assert abs(sum(n * s.seconds for n, s in timed) / 60 - w.minutes) <= 1, w.id
        for x in w.exercises:
            assert x.name and x.amount


@every
def test_the_weeks_add_up(name) -> None:
    found = shown(name, "en")
    assert [w.number for w in found.weeks] == list(range(1, len(found.weeks) + 1))
    assert (found.phases[0].first, found.phases[-1].last) == (1, len(found.weeks))
    ids = [w.id for w in found.workouts]
    assert len(ids) == len(set(ids)) == sum(found.counts.values())
    for w in found.weeks:
        assert sorted(x for day in w.days for x in day) == sorted(x.id for x in w.workouts)
        assert w.minutes == sum(w.minutes_by.values()) == sum(x.minutes for x in w.workouts)
        assert w.load == sum(w.load_by.values()) > 0
        assert w.says.endswith((".", '".'))
    assert sum(w.race is not None for w in found.weeks) == (1 if found.race_date else 0)


def test_a_run_in_every_measure_at_once() -> None:
    found = shown("run", "nl")
    w = next(x for x in found.workouts if x.template == "run_threshold")
    assert re.fullmatch(r"Drempelintervallen, \d keer \d+ minuten", w.name)
    work = next(s for g in w.groups if g.times > 1 for s in g.steps)
    assert set(work.targets) == {"heart_rate", "pace", "power"}
    assert re.fullmatch(rf"1\d\d{view.TO}1\d\d slagen per minuut", work.targets["heart_rate"].text)
    assert re.fullmatch(rf"\d:\d\d{view.TO}\d:\d\d per km", work.targets["pace"].text)
    assert work.targets["pace"].low > work.targets["pace"].high  # the slow side first
    assert work.feel.startswith("gevoel ")
    assert w.key and w.hard and re.fullmatch(r"±\d+(,5)? km", w.distance)


def test_kilometres_only_where_they_are_known() -> None:
    assert all(w.km for w in shown("run", "nl").weeks)
    assert all(w.km is None and w.distance == "" for w in shown("feel", "nl").weeks)
    assert all(x.km for x in shown("swim", "nl").workouts if x.sport == "swim")
    assert all(x.km is None for x in shown("ride", "nl").workouts)


def test_a_swim_has_its_pace_and_explains_its_exercises() -> None:
    found = shown("swim", "nl")
    w = next(x for x in found.workouts if x.template == "swim_css")
    work = next(s for g in w.groups if g.times > 1 for s in g.steps)
    assert re.fullmatch(rf"\d:\d\d{view.TO}\d:\d\d per 100 m", work.targets["pace"].text)
    technique = next(x for x in found.workouts if x.template == "swim_technique")
    drills = [s for g in technique.groups for s in g.steps if s.how]
    assert drills and all(len(s.how) > 40 and not s.targets for s in drills)
    assert {g.times for g in technique.groups if g.steps[0].how} == {2}  # twice in a row


def test_strength_has_its_exercises_explained_once() -> None:
    found = shown("run", "nl")
    used = {x.id for w in found.workouts for x in w.exercises if x.id}
    assert used and {x.id for x in found.exercises} == used
    assert all(len(x.steps) >= 3 for x in found.exercises)
    assert any(x.weight for w in found.workouts for x in w.exercises)


def test_the_outlook_says_no_finish_time_and_what_is_a_guess() -> None:
    found = shown("run", "nl")
    assert found.outlook.state in ("on_course", "tight")
    assert "niets over je eindtijd" in found.outlook.notes[0]
    assert any("langste loop" in n for n in found.outlook.notes)
    assert any("geschat" in n for n in found.outlook.notes)
    assert {f.estimated for f in found.thresholds} == {True, False}
    assert shown("fit", "nl").outlook.state == "block"


def test_only_words_that_are_used_are_explained() -> None:
    ids = {t.id for t in shown("run", "nl").glossary}
    assert {"load", "feel", "threshold", "key", "recovery", "taper", "strides"} <= ids
    assert "brick" not in ids
    assert "brick" in {t.id for t in shown("triathlon", "nl").glossary}
    assert "taper" not in {t.id for t in shown("fit", "nl").glossary}


# --- words -------------------------------------------------------------------------------------


def texts(x: object, at: str = "") -> Iterator[tuple[str, str]]:
    """Every text of a view that somebody reads, with where it stands."""
    if isinstance(x, str):
        yield at, x
    elif isinstance(x, dict):
        for key, value in x.items():
            yield from texts(value, f"{at}.{key}")
    elif isinstance(x, (list, tuple)):
        for value in x:
            yield from texts(value, at)
    elif is_dataclass(x):
        for f in fields(x):
            if f.name not in CODES:
                yield from texts(getattr(x, f.name), f"{at}.{f.name}")


# For a program, not for a reader.
CODES = {"id", "template", "method", "measure", "measures", "sport", "sports", "goal", "phase"} | {
    "kind",
    "state",
    "language",
    "days",
}
# Books, writers, brands and places of other methods.
NAMES = [
    "friel",
    "coggan",
    "seiler",
    "daniels",
    "fitzgerald",
    "hansons",
    "hanson",
    "lydiard",
    "pfitzinger",
    "maffetone",
    "maf",
    "galloway",
    "higdon",
    "mcmillan",
    "canova",
    "80/20",
    "8020",
    "vdot",
    "swim.?smooth",
    "trainingpeaks",
    "trainerroad",
    "garmin",
    "strava",
    "zwift",
    "polar",
    "suunto",
    "coros",
    "wahoo",
    "intervals\\.icu",
    "apple",
    "fitbit",
    "whoop",
    "ironman",
    "peloton",
    "stryd",
    "concept2",
    "norwegian",
    "noorse",
    "piramidaal",
    "pyramidal",
    "gepolariseerd",
    "polari[sz]ed",
]
DENIED = re.compile(r"(?<!\w)(?:" + "|".join(NAMES) + r")(?!\w)", re.IGNORECASE)
JARGON = re.compile(
    r"\bZ\d\b|\bRPE\b|\bLTHR\b|\bFTP\b|\bCSS\b|\bTSS\b|\bL\d\b|\bLT\d\b|\bHR\b|\bPNF\b"
    r"|\d+x\d+|\d'|\bzones? \d|\[|\]|[A-Z]+-\d+|\{|\}"
    r"|brick|sweet ?spot|cadan[sc]e?|\bdrills?\b|cooling|cool-down|aero?b|falen|failure",
    re.IGNORECASE,
)


@every
@both
def test_plain_words_and_no_names(name, language) -> None:
    for at, text in texts(shown(name, language)):
        assert not DENIED.search(text), (at, text)
        assert not JARGON.search(text), (at, text)


@every
def test_each_language_is_one_language(name) -> None:
    dutch = {"het", "een", "niet", "voor", "geen", "je", "van", "met", "rustig"}
    english = {"the", "your", "you", "with", "and", "from", "not", "easy"}
    for language, other in (("nl", english), ("en", dutch)):
        for at, text in texts(shown(name, language)):
            assert not set(re.findall(r"\w+", text.lower())) & other, (at, text)


def test_every_workout_of_a_template_has_a_plain_name() -> None:
    found = made("run")
    assert set(pt.load()["steps"]) <= set(words.WORKOUTS)
    assert {s["template"] for s in found.sessions} <= set(words.WORKOUTS)
    methods = {m for g in maker().goals() for m in g.methods}
    assert methods == set(words.METHODS)


def own_texts(x: object) -> Iterator[str]:
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for value in x.values():
            yield from own_texts(value)
    elif isinstance(x, tuple):
        for value in x:
            yield from own_texts(value)


def test_the_sites_own_words_are_in_dutch_too() -> None:
    tables = (words.GOALS, words.METHODS, words.SPORTS, words.PHASES, words.KINDS)
    tables += (words.MEASURES, words.THRESHOLDS, words.WORKOUTS, words.STEPS, words.EASY)
    nl = dutch_catalogue()
    said = {text for table in (*tables, words.GLOSSARY) for text in own_texts(table) if text}
    assert not {text for text in said if text not in nl}
    for text in (*said, *(nl[text] for text in said)):
        assert not DENIED.search(text) and not JARGON.search(text), text


@every
def test_a_view_is_the_same_every_time(name) -> None:
    assert view.of(made(name), "nl") == shown(name, "nl")
