"""What a visitor answers, checked. The answers also come back from a file the visitor kept, so
nothing in them is trusted, and a refusal never repeats what was sent.

Every question but the sport and the goal can be answered with "I don't know": None, or left
out. What somebody does now is asked per sport (``Now``), so a triathlon asks it three times.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from vibesynergy import i18n
from vibesynergy.query import template_season as ts
from vibesynergy.query import thresholds as th

VERSION = 1
LANGUAGES = ("nl", "en")
TRIATHLON = "triathlon"
# The sports a plan trains, in the order of a race.
PARTS = {"run": ("run",), "ride": ("ride",), "swim": ("swim",), TRIATHLON: ("swim", "ride", "run")}
HEART_RATE, PACE, POWER, FEEL = "heart_rate", "pace", "power", "feel"
# What each sport can be steered by, next to how it feels.
MEASURES = {"run": (HEART_RATE, PACE, POWER), "ride": (HEART_RATE, POWER), "swim": (PACE,)}
FASTER = ("never", "sometimes", "weekly")
# Goals without a race; every other goal is a distance or a kind of race.
NO_RACE = ("fit", "base")
# Per sport the recent result or test that tells a threshold, by the fields of the answers file.
RESULTS = {"run": ("metres", "seconds"), "ride": ("watts",), "swim": ("long_s", "short_s")}
# Wide enough for everybody; the season builder judges what is in between.
RESULT_RANGE = {
    "metres": (1000, 100_000),
    "seconds": (120, 86_400),
    "watts": (50, 600),
    "long_s": (180, 1800),
    "short_s": (80, 900),
}
# The threshold behind a measure, as the app stores it: sport and metric.
METRIC = {
    ("run", HEART_RATE): ("run", "lthr"),
    ("run", PACE): ("run", "threshold_pace"),
    ("run", POWER): ("run", "threshold_power"),
    ("ride", HEART_RATE): ("bike", "lthr"),
    ("ride", POWER): ("bike", "ftp"),
    ("swim", PACE): ("swim", "css"),
}
HOURS = (1, 40)
LEAST_DAYS = 2
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NAME = re.compile(r"[a-z0-9_]{1,30}")


class AnswerError(ValueError):
    """An answer that cannot be used: the question (``field``) and a sentence in the visitor's
    language. Neither holds what was sent."""

    def __init__(self, field: str, text: str) -> None:
        super().__init__(f"{field}: {text}")
        self.field = field
        self.text = text


@dataclass(frozen=True, repr=False)
class Now:
    """What somebody does now in one sport, in minutes; None: they do not know."""

    sport: str
    week_min: float | None = None
    sessions: int | None = None
    longest_min: float | None = None
    faster: str | None = None
    result: tuple[float, ...] | None = None  # by the fields of ``RESULTS``
    thresholds: tuple[tuple[str, float], ...] = ()  # (measure, value), in the app's units


@dataclass(frozen=True, repr=False)
class Answers:
    """All answers. Printing them shows nothing: they never belong in a log."""

    language: str
    sport: str
    goal: str
    race_date: date | None = None
    start: date | None = None  # a Monday; None: the next one
    now: tuple[Now, ...] = ()
    days: tuple[int, ...] | None = None  # 0 is Monday
    long_day: int | None = None
    hours_max: float | None = None
    strength: bool | None = None
    measure: str | None = None
    method: str | None = None
    version: int = field(default=VERSION)

    @property
    def parts(self) -> tuple[str, ...]:
        return PARTS[self.sport]

    def of(self, sport: str) -> Now:
        return next((n for n in self.now if n.sport == sport), Now(sport))

    def data(self) -> dict[str, Any]:
        """The answers as plain data, for a file the visitor keeps; ``parse`` reads it back."""
        return {
            "version": self.version,
            "language": self.language,
            "sport": self.sport,
            "goal": self.goal,
            "race_date": self.race_date.isoformat() if self.race_date else None,
            "start": self.start.isoformat() if self.start else None,
            "now": {n.sport: _now_data(n) for n in self.now},
            "days": None if self.days is None else list(self.days),
            "long_day": self.long_day,
            "hours_max": self.hours_max,
            "strength": self.strength,
            "measure": self.measure,
            "method": self.method,
        }


def _now_data(n: Now) -> dict[str, Any]:
    return {
        "week_min": n.week_min,
        "sessions": n.sessions,
        "longest_min": n.longest_min,
        "faster": n.faster,
        "result": n.result and dict(zip(RESULTS[n.sport], n.result, strict=True)),
        "thresholds": dict(n.thresholds),
    }


FIELDS = frozenset(Answers("en", "run", "5k").data())
NOW_FIELDS = frozenset(_now_data(Now("run")))


def parse(data: Any) -> Answers:
    """The answers in ``data`` (read from JSON), or an ``AnswerError`` about the first that
    cannot be used."""
    language = data.get("language") if isinstance(data, dict) else None
    tr = i18n.translator(language if language in LANGUAGES else "en")
    if not isinstance(data, dict) or not set(data) <= FIELDS:
        raise AnswerError("answers", tr("This is not a file with answers of the plan builder."))
    if type(data.get("version", VERSION)) is not int or data.get("version", VERSION) != VERSION:
        raise AnswerError(
            "version", tr("These answers are of another version. Fill them in again.")
        )
    if language not in LANGUAGES:
        raise AnswerError("language", tr("Choose Dutch or English."))
    return _Reader(data, tr).answers()


class _Reader:
    def __init__(self, data: dict[str, Any], tr: i18n.Translator) -> None:
        self.data, self.tr = data, tr

    def answers(self) -> Answers:
        data, tr = self.data, self.tr
        sport = _one_of(data.get("sport"), tuple(PARTS))
        if sport is None:
            raise AnswerError("sport", tr("Choose a sport."))
        goal = data.get("goal")
        if not isinstance(goal, str) or not _NAME.fullmatch(goal):
            raise AnswerError("goal", tr("Choose a goal."))
        race = None if goal in NO_RACE else self.day("race_date")
        start = self.day("start")
        if start and start.weekday():
            raise AnswerError("start", tr("A plan starts on a Monday."))
        days = self.days()
        long_day = self.number("long_day", data.get("long_day"), (0, 6), whole=True)
        if long_day is not None and days is not None and long_day not in days:
            raise AnswerError(
                "long_day", tr("Choose the day of your long workout from your training days.")
            )
        return Answers(
            language=data["language"],
            sport=sport,
            goal=goal,
            race_date=race,
            start=start,
            now=self.now(sport),
            days=days,
            long_day=None if long_day is None else int(long_day),
            hours_max=self.number("hours_max", data.get("hours_max"), HOURS),
            strength=self.choice("strength", data.get("strength"), (True, False)),
            measure=self.choice("measure", data.get("measure"), measures(sport)),
            method=self.method(),
        )

    def now(self, sport: str) -> tuple[Now, ...]:
        said = self.data.get("now")
        if said is None:
            return ()
        if not isinstance(said, dict) or not set(said) <= set(PARTS[sport]):
            raise AnswerError("now", self.tr("Say what you do now in the sport of your goal."))
        return tuple(self.one(s, said[s]) for s in PARTS[sport] if said.get(s) is not None)

    def one(self, sport: str, said: Any) -> Now:
        at = f"now.{sport}"
        if not isinstance(said, dict) or not set(said) <= NOW_FIELDS:
            raise AnswerError(at, self.tr("Say what you do now in the sport of your goal."))
        week = self.number(f"{at}.week_min", said.get("week_min"), (0, ts.MOST["week"]))
        longest = self.number(f"{at}.longest_min", said.get("longest_min"), (0, ts.MOST["longest"]))
        if week is not None and longest is not None and week == 0 < longest:
            week = None  # no usual week, but there was a workout: not nothing
        most = (0, ts.MOST[ts.SESSIONS])
        sessions = self.number(f"{at}.sessions", said.get("sessions"), most, whole=True)
        return Now(
            sport=sport,
            week_min=week,
            sessions=None if sessions is None else int(sessions),
            longest_min=longest,
            faster=self.choice(f"{at}.faster", said.get("faster"), FASTER),
            result=self.result(f"{at}.result", sport, said.get("result")),
            thresholds=self.thresholds(f"{at}.thresholds", sport, said.get("thresholds")),
        )

    def result(self, at: str, sport: str, said: Any) -> tuple[float, ...] | None:
        if said is None:
            return None
        if not isinstance(said, dict) or set(said) != set(RESULTS[sport]):
            raise AnswerError(
                at, self.tr("Fill in the whole result, or choose that you don't know.")
            )
        found = tuple(self.number(at, said[k], RESULT_RANGE[k]) for k in RESULTS[sport])
        whole = tuple(x for x in found if x is not None)
        if len(whole) != len(found):
            raise AnswerError(
                at, self.tr("Fill in the whole result, or choose that you don't know.")
            )
        return whole

    def thresholds(self, at: str, sport: str, said: Any) -> tuple[tuple[str, float], ...]:
        if said is None:
            return ()
        if not isinstance(said, dict) or not set(said) <= set(MEASURES[sport]):
            raise AnswerError(at, self.tr("This threshold does not belong to this sport."))
        out = []
        for measure in MEASURES[sport]:
            limits = th.RANGES[METRIC[sport, measure][1]]
            value = self.number(f"{at}.{measure}", said.get(measure), limits)
            if value is not None:
                out.append((measure, value))
        return tuple(out)

    def day(self, name: str) -> date | None:
        said = self.data.get(name)
        if said is None:
            return None
        try:
            if isinstance(said, str) and _DAY.fullmatch(said):
                return date.fromisoformat(said)
        except ValueError:  # 29 February of most years
            pass
        raise AnswerError(name, self.tr("This date does not exist. Check the day, month and year."))

    def days(self) -> tuple[int, ...] | None:
        said = self.data.get("days")
        if said is None:
            return None
        fits = isinstance(said, list) and len(said) <= 7
        if not fits or any(type(d) is not int or not 0 <= d <= 6 for d in said):
            raise AnswerError("days", self.tr("Choose your training days."))
        if len(set(said)) < LEAST_DAYS:
            raise AnswerError(
                "days", self.tr("Choose at least {n} training days a week.", n=LEAST_DAYS)
            )
        return tuple(sorted(set(said)))

    def method(self) -> str | None:
        said = self.data.get("method")
        if said is None:
            return None
        if not isinstance(said, str) or not _NAME.fullmatch(said):
            raise AnswerError("method", self.tr("Choose one of the ways of training."))
        return said

    def choice[T](self, at: str, said: Any, among: tuple[T, ...]) -> T | None:
        if said is None:
            return None
        found = _one_of(said, among)
        if found is None:
            raise AnswerError(at, self.tr("Choose one of the answers."))
        return found

    def number(
        self, at: str, said: Any, limits: tuple[float, float], *, whole: bool = False
    ) -> float | None:
        """A number within ``limits``. Compared before anything is done with it, so a number of
        a thousand digits is only out of range."""
        if said is None:
            return None
        low, high = limits
        fits = isinstance(said, (int, float)) and not isinstance(said, bool)
        if fits and low <= said <= high and (not whole or said == int(said)):
            return float(said)
        raise AnswerError(
            at, self.tr("Fill in a number from {low} to {high}.", low=f"{low:g}", high=f"{high:g}")
        )


def _one_of[T](said: Any, among: tuple[T, ...]) -> T | None:
    """The choice that ``said`` is, by value and kind (1 is not True)."""
    return next((x for x in among if type(x) is type(said) and x == said), None)


def measures(sport: str) -> tuple[str, ...]:
    found = {m for part in PARTS[sport] for m in MEASURES[part]}
    return (*(m for m in (HEART_RATE, PACE, POWER) if m in found), FEEL)
