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
- The same article holds the absolute form bands (#281), in TSB points, in an ``[absolute]``
  table next to ``[zones]``: the lower bound of ``fresh``, ``neutral`` and
  ``optimal_training``; below the last one is ``overreaching risk``. ``bands`` is the ONE
  reader of them: the label on the load (``current.form``), the safety rules (deep form),
  the dashboard alert and the line in the form chart all take them from it, so they always
  agree. The numbers live in the product seed ``docs/kb/form-zones.md`` (#331) and nowhere in
  code. When the install's article has no valid ``[absolute]`` table (before ``vibesynergy kb
  sync --apply`` brought it), ``bands`` uses the seed's table, says so (``source`` is
  ``fallback``, with the reason) and logs a warning once. Without the seed too the bands are
  ``source: none``: no label and no deep-form signal.
- ``deep_signal`` turns the bands and the daily form into a SIGNAL for the AI coach (value,
  band, since when). Code computes it; it forbids and decides nothing.
"""

from __future__ import annotations

import itertools
import logging
import math
import re
import tomllib
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from typing import Any

from sqlalchemy import func, select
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

log = logging.getLogger(__name__)

# The absolute form bands, high to low: the lower bound in TSB points of each band; below the
# last one is OVERREACHING. Keys of the article's ``[absolute]`` table, and band names.
ABSOLUTE_KEYS = ("fresh", "neutral", "optimal_training")
ABSOLUTE_NAMES = ("fresh", "neutral", "optimal training")
OVERREACHING = "overreaching risk"
_warned: set[str] = set()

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


# Load is compared with the athlete's own last four weeks. Before there are four weeks of
# training, that comparison is with empty days and always reads as a steep rise.
HISTORY_DAYS = 28


@dataclass(frozen=True)
class LoadHistory:
    """How long the athlete has trained on ``day``: the one rule for whether load can be
    judged (load ratio, rising fast, form zone and band)."""

    first: date | None
    day: date

    @property
    def days(self) -> int:
        return (self.day - self.first).days + 1 if self.first else 0

    @property
    def enough(self) -> bool:
        return self.judged(self.day)

    def judged(self, day: date) -> bool:
        """Whether load on ``day`` can be judged."""
        return self.first is not None and (day - self.first).days + 1 >= HISTORY_DAYS

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "first": str(self.first) if self.first else None,
            "days": self.days,
            "needed_days": HISTORY_DAYS,
            "enough": self.enough,
        }
        if not self.enough:
            out["note"] = "Load and form can be judged after four weeks of training."
        return out


def load_history(engine: Engine, day: date) -> LoadHistory:
    """The training history up to ``day``, from the first activity."""
    from vibesynergy.store.schema import activity_unified

    with engine.connect() as conn:
        first = conn.scalar(
            select(func.min(activity_unified.c.local_date)).where(
                activity_unified.c.local_date <= day
            )
        )
    return LoadHistory(first, day)


def short_history(load: Any) -> bool:
    """Whether a load block says its history is too short to judge (``LoadHistory.payload``
    under ``history``); a block without it is judged."""
    found = load.get("history") if isinstance(load, dict) else None
    return isinstance(found, dict) and found.get("enough") is False


@dataclass(frozen=True)
class FormBands:
    """The absolute form bands in use: ``lower`` are the lower bounds (TSB points) of
    ``ABSOLUTE_NAMES``, ``source`` is ``kb`` or ``fallback`` (then ``reason`` says why)."""

    lower: tuple[float, float, float] | None
    source: str
    version: int | None = None
    reason: str | None = None

    @property
    def deep(self) -> float | None:
        """Form below this is the overreaching band (the safety rule, the chart's line)."""
        return self.lower[-1] if self.lower else None

    def label(self, tsb: float | None) -> str | None:
        """The band of this form, high to low; None without a value."""
        if tsb is None or self.lower is None:
            return None
        for low, name in zip(self.lower, ABSOLUTE_NAMES, strict=True):
            if tsb > low:
                return name
        return OVERREACHING

    def payload(self) -> dict[str, Any]:
        """What the portal and the coach read: the same numbers the rules use."""
        return {
            "absolute": dict(zip(ABSOLUTE_KEYS, self.lower, strict=True)) if self.lower else None,
            "deep_tsb": self.deep,
            "source": self.source,
            "version": self.version,
            "reason": self.reason,
        }


def bands_from_payload(found: Any) -> FormBands:
    """The bands out of a ``FormBands.payload`` that travelled with the load numbers (the
    dashboard's load block, the training-load result); the named fallback when they did not."""
    if isinstance(found, dict):
        if found.get("source") == "none" and found.get("absolute") is None:
            return FormBands(None, "none", None, found.get("reason"))
        deep = found.get("absolute")
        if isinstance(deep, dict):
            try:
                lower = tuple(float(deep[key]) for key in ABSOLUTE_KEYS)
            except (KeyError, TypeError, ValueError):
                lower = ()
            if len(lower) == 3 and lower[0] > lower[1] > lower[2]:
                return FormBands(
                    (lower[0], lower[1], lower[2]),
                    str(found.get("source") or "kb"),
                    found.get("version"),
                    found.get("reason"),
                )
    return fallback_bands("the load numbers carried no form bands")


def parse_bands(body_md: str | None) -> tuple[float, float, float] | None:
    """The ``[absolute]`` table of an article, or None when it is missing, not a number or
    the bounds do not go down."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return None
    try:
        table = tomllib.loads(found.group(1)).get("absolute")
    except tomllib.TOMLDecodeError:
        return None
    if not isinstance(table, dict):
        return None
    bounds: list[float] = []
    for key in ABSOLUTE_KEYS:
        value = table.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        bounds.append(float(value))
    if any(low <= lower for low, lower in itertools.pairwise(bounds)):
        return None
    return bounds[0], bounds[1], bounds[2]


@cache
def _seed_lower() -> tuple[float, float, float] | None:
    """The ``[absolute]`` table of the product seed ``kb/form-zones.md``, or None."""
    from vibesynergy.query import kb_seeds

    root = kb_seeds.seed_root()
    path = root / "kb" / "form-zones.md" if root else None
    if path is None or not path.is_file():
        return None
    return parse_bands(path.read_text(encoding="utf-8"))


def fallback_bands(reason: str) -> FormBands:
    """The last resort, named (``source`` fallback) and logged once per reason: the product
    seed's bands; ``source`` none when even the seed cannot be read."""
    lower = _seed_lower()
    if reason not in _warned:
        _warned.add(reason)
        log.warning("form bands: using the product seed (%s)", reason)
    if lower is None:
        return FormBands(None, "none", None, reason)
    return FormBands(lower, "fallback", None, reason)


def bands(engine: Engine | None) -> FormBands:
    """The absolute form bands: the active ``form-zones`` article's ``[absolute]`` table, else
    the named, logged fallback. The one reader every rule, tile, alert and chart uses."""
    if engine is None:
        return fallback_bands("no knowledge base")
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        row = (
            conn.execute(select(kb_article).where(kb_article.c.slug == ZONES_SLUG))
            .mappings()
            .first()
        )
    if row is None or row["status"] != "active":
        return fallback_bands("article form-zones is missing")
    lower = parse_bands(row["body_md"])
    if lower is None:
        return fallback_bands("article form-zones has no valid [absolute] table")
    return FormBands(lower, "kb", row["version"])


def deep_signal(
    rows: list[list[Any]], found: FormBands, today: date | None = None
) -> dict[str, Any] | None:
    """The deep-form signal for the AI coach: today's form, its band, the deep bound and
    since when form has been below it. ``rows`` are the load rows (date, load, ctl, atl,
    form, …), oldest first. None without bands or rows. A signal, not a rule: nothing here
    blocks a session or asks for rest; the AI coach weighs it."""
    deep = found.deep
    if deep is None or not rows:
        return None
    tsb = rows[-1][4]
    below = tsb is not None and tsb < deep
    since = None
    days = 0
    if below:
        for row in reversed(rows):
            if row[4] is None or row[4] >= deep:
                break
            since, days = row[0], days + 1
    return {
        "date": rows[-1][0],
        "tsb": tsb,
        "band": found.label(tsb),
        "deep_tsb": deep,
        "below_deep": below,
        "since": since,
        "days_below": days,
        "window_days": len(rows),
        "bands_source": found.source,
    }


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
    history: LoadHistory | None = None,
) -> list[dict[str, Any]]:
    """Fitness, fatigue and form from the day after ``start`` through ``end`` if the
    athlete does exactly ``loads`` (a planned load per day; days without one rest). With
    ``history`` a day before four weeks of training has no zone."""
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
                "form_zone": form_zone(ctl, tsb, found)
                if history is None or history.judged(day)
                else None,
            }
        )
        day += timedelta(days=1)
    return out
