"""Fitness, fatigue and form: Banister's performance management model, VibeSynergy's only one.

- Load per activity: ``own_load`` (power, pace or heart rate; an hour at threshold is 100),
  per day the sum of ``training.activity_loads``.
- Fitness (CTL) and fatigue (ATL) are exponentially weighted averages of the daily load with
  42- and 7-day time constants: ``ctl += (load - ctl) * (1 - e^(-1/42))``.
- Form (TSB) is the same day's fitness minus fatigue; the ramp rate is the change in fitness
  over 7 days.
- Form zones are Joe Friel's five, on form as a percentage of fitness: transition, fresh,
  grey zone, optimal and high risk (#247). Their bounds are a coaching fact and live in the
  knowledge base, never in code: the article ``form-zones`` holds one fenced ``toml`` block
  with a ``[zones]`` table, each zone's lower bound in % of fitness (high risk has none:
  everything below optimal). Migration 0077 adds the article once; from then on it changes
  only through the knowledge base. Without it (or with a bound missing) no zone is named.
"""

from __future__ import annotations

import itertools
import math
import re
import tomllib
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

CTL_DAYS = 42
ATL_DAYS = 7
K_CTL = 1 - math.exp(-1 / CTL_DAYS)
K_ATL = 1 - math.exp(-1 / ATL_DAYS)
# The five form zones, high to low. Only their names live here; the bounds come from the
# knowledge base (``zones``).
ZONE_NAMES = ("transition", "fresh", "grey", "optimal", "high_risk")
ZONES_SLUG = "form-zones"
_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)

# ((lower bound in % of fitness, zone), ...) high to low, the last one without a bound.
Zones = tuple[tuple[float | None, str], ...]


def parse_zones(body_md: str | None) -> Zones | None:
    """The zones in an article's ``[zones]`` table, or None when one is missing or the
    bounds do not go down from transition to optimal."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return None
    try:
        table = tomllib.loads(found.group(1)).get("zones")
    except tomllib.TOMLDecodeError:
        return None
    if not isinstance(table, dict):
        return None
    bounds: list[float] = []
    for name in ZONE_NAMES[:-1]:
        value = table.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        bounds.append(float(value))
    if any(low <= lower for low, lower in itertools.pairwise(bounds)):
        return None
    return (*zip(bounds, ZONE_NAMES[:-1], strict=True), (None, ZONE_NAMES[-1]))


def zones(engine: Engine | None) -> Zones | None:
    """The form zones from the active ``form-zones`` article, or None without one."""
    if engine is None:
        return None
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        row = (
            conn.execute(select(kb_article).where(kb_article.c.slug == ZONES_SLUG))
            .mappings()
            .first()
        )
    if row is None or row["status"] != "active":
        return None
    return parse_zones(row["body_md"])


def form_pct(ctl: float | None, tsb: float | None) -> float | None:
    """Form as a percentage of fitness."""
    if ctl is None or tsb is None or ctl <= 0:
        return None
    return round(tsb / ctl * 100, 1)


def form_zone(ctl: float | None, tsb: float | None, found: Zones | None) -> str | None:
    """The zone of this form, on the bounds ``found`` (``zones``); None without them."""
    pct = form_pct(ctl, tsb)
    if pct is None or not found:
        return None
    for low, name in found:
        if low is None or pct > low:
            return name
    return None  # pragma: no cover


def legacy_form(tsb: float | None) -> str | None:
    """The older absolute-TSB band other modules still read (safety rules, dashboard)."""
    if tsb is None:
        return None
    if tsb > 5:
        return "fresh"
    if tsb > -10:
        return "neutral"
    if tsb > -30:
        return "optimal training"
    return "overreaching risk"


def step(ctl: float, atl: float, load: float) -> tuple[float, float]:
    """One day of the model."""
    return ctl + (load - ctl) * K_CTL, atl + (load - atl) * K_ATL


def project(
    ctl: float,
    atl: float,
    start: date,
    loads: dict[date, float],
    end: date,
    found: Zones | None = None,
) -> list[dict[str, Any]]:
    """Fitness, fatigue and form from the day after ``start`` through ``end`` if the
    athlete does exactly ``loads`` (a planned load per day; days without one rest)."""
    out = []
    day = start + timedelta(days=1)
    while day <= end:
        ctl, atl = step(ctl, atl, loads.get(day, 0.0))
        tsb = ctl - atl
        out.append(
            {
                "date": str(day),
                "load": round(loads.get(day, 0.0), 1),
                "ctl": round(ctl, 1),
                "atl": round(atl, 1),
                "tsb": round(tsb, 1),
                "form_pct": form_pct(ctl, tsb),
                "form_zone": form_zone(ctl, tsb, found),
            }
        )
        day += timedelta(days=1)
    return out
