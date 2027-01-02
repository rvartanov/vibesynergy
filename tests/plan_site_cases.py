"""Made-up visitors of the plan site, and one maker for a whole test process."""

from __future__ import annotations

from datetime import date
from functools import cache
from typing import Any

from vibesynergy.plan_site import answers, make

TODAY = date(2027, 1, 2)  # a Saturday
RACE = "2027-06-20"  # far enough for every goal
NOW: dict[str, dict[str, Any]] = {
    "run": {
        "week_min": 180,
        "sessions": 3,
        "longest_min": 75,
        "faster": "sometimes",
        "result": {"metres": 10_000, "seconds": 3150},
        "thresholds": {"heart_rate": 168, "power": 260},
    },
    "ride": {
        "week_min": 300,
        "sessions": 3,
        "longest_min": 150,
        "faster": "sometimes",
        "thresholds": {"heart_rate": 160, "power": 210},
    },
    "swim": {
        "week_min": 90,
        "sessions": 2,
        "longest_min": 45,
        "faster": "sometimes",
        "result": {"long_s": 460, "short_s": 215},
    },
}


@cache
def maker() -> make.Maker:
    return make.Maker.open()


def unknown(sport: str, goal: str, **more: Any) -> dict[str, Any]:
    """Somebody who answers "I don't know" wherever that is possible."""
    race = {} if goal in answers.NO_RACE else {"race_date": RACE}
    return {"language": "nl", "sport": sport, "goal": goal, **race, **more}


def known(sport: str, goal: str, **more: Any) -> dict[str, Any]:
    """Somebody who answers everything, with enough days and hours for every goal."""
    return unknown(sport, goal) | {
        "now": {part: NOW[part] for part in answers.PARTS[sport]},
        "days": [1, 2, 3, 5, 6],
        "long_day": 6,
        "hours_max": 14 if sport == "triathlon" else 10,
        "strength": True,
        "measure": "heart_rate" if sport != "swim" else "pace",
        **more,
    }


def made(data: dict[str, Any], today: date = TODAY) -> make.Plan | make.Refused:
    return maker().make(answers.parse(data), today)


def plan(data: dict[str, Any], today: date = TODAY) -> make.Plan:
    found = made(data, today)
    assert isinstance(found, make.Plan), found.reason
    return found


def refused(data: dict[str, Any], today: date = TODAY) -> make.Refused:
    found = made(data, today)
    assert isinstance(found, make.Refused)
    return found
