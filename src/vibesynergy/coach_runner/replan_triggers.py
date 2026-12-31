"""More replan triggers, each from its KB rule (#259).

The replan fingerprint (``replan``) knew races and events, the builder settings, an injury
start, a fully missed week and a comment. This module adds the signals in the training,
the body and the season that ask for a revision too. Which signals exist, their thresholds
and what each does come only from the knowledge base:

- the season method (``season-method``) has a table ``[triggers.<id>]`` per trigger;
- the chosen training method (``method-<id>``, #253) may override it with its own
  ``[triggers.<id>]`` (deep merge: only the keys it gives), switch one off (``on = false``)
  or declare its own (``kind`` names the detector, for example MAF's stagnation is a
  ``test_trend``). A trigger only the method has fires only for that method;
- a sport method in a plan with several sports (Coggan for the bike, CSS for the swim) has
  triggers that act on its own sport only: they replace the season's trigger of the same id
  for that sport.

Every rule names its ``action``, the lightest that works: ``tune`` (the AI coach adjusts
inside the horizon), ``rerender`` (the planned sessions are built again from their templates
with the new values, same structure, ``workout_rerender``) or ``replan`` (the builder
rebuilds from next Monday). A trigger without its rule, or with a key missing or not valid,
stays off and is named (``off``): never a value from code.

The code only knows how to *detect* each kind (``FAMILIES``); a detector returns one key
per occurrence (a week, a session, a race, a threshold value, the start of a streak). The
replan fingerprint keeps the keys; a new key is a change, so each occurrence gives at most
one revision, through the replan's own debounce and daily limit. A trigger that appears for
the first time (a new KB rule) only sets its baseline.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)

TABLE = "triggers"
ACTIONS = ("tune", "rerender", "replan")
# Detectors that read more data are recomputed at most this often (a technical interval,
# no coaching value); in between the previous answer stands.
HEAVY_EVERY = timedelta(minutes=15)
STREAK_DAYS_MAX = 120  # how far back a streak's start is looked for (technical bound)
PLAN_SPORTS = ("run", "ride", "swim")
_THRESHOLD_SPORT = {"run": "run", "bike": "ride", "ride": "ride", "swim": "swim"}

# What each kind of trigger reads from its rule. Kinds of value: "days" a whole number of 1
# or more, "count" a whole number of 2 or more, "number" 0 or more, "signed" any number,
# "share" 0 to 1, "strings" a list of texts, "ints" a list of whole numbers, "text" a text.
# ``any_of``: at least one of these. ``uses``: a rule elsewhere in the season method.
# ``data``: False when VibeSynergy has no data for it yet (the trigger stays off, named).
FAMILIES: dict[str, dict[str, Any]] = {
    "partial_week": {"keys": {}, "uses": ("recent.missed_share",)},
    "missed_key": {"keys": {"roles": "strings", "grace_days": "number", "lookback_days": "days"}},
    "extra_load": {
        "keys": {"lookback_days": "days"},
        "any_of": {"min_load": "number", "min_hours": "number", "races": "flag"},
        "heavy": True,
    },
    "injury_cleared": {"keys": {"kinds": "strings", "lookback_days": "days"}},
    "low_readiness": {
        "keys": {"days": "days", "baseline_days": "count"},
        "any_of": {"hrv_z_below": "signed", "rhr_up_bpm": "number", "readiness_below": "number"},
        "heavy": True,
    },
    "new_threshold": {"keys": {"metrics": "strings", "min_change_pct": "number"}},
    "fitness_drift": {"keys": {"weeks": "days", "margin_pct": "number"}, "heavy": True},
    "race_result": {"keys": {"priorities": "strings", "lookback_days": "days"}},
    "season_end": {"keys": {"lookback_days": "days"}},
    "intensity_drift": {
        "keys": {"zones": "ints", "max_share": "share", "weeks": "days", "zone_kind": "text"},
        "heavy": True,
    },
    "test_trend": {
        "keys": {"tests": "count", "min_gain_pct": "signed", "direction": "text", "measure": "text"}
    },
    "lactate": {"keys": {"above_mmol": "number"}, "data": False},
}
# The triggers of #259 every season should have; one that the KB lacks is named as off.
CORE = (
    "partial_week",
    "missed_key",
    "extra_load",
    "injury_cleared",
    "low_readiness",
    "new_threshold",
    "fitness_drift",
    "race_result",
    "season_end",
)
_TEXTS = {"direction": ("stagnant", "improving"), "measure": ("speed", "power")}
_ZONE_KINDS = ("hr", "power", "pace")


class Off(Exception):
    """A trigger that cannot run: the rule or data it needs is not there."""


@dataclass
class Instance:
    """One trigger as it applies to this plan."""

    id: str
    family: str
    action: str
    rule: dict[str, Any]
    source: str  # the article whose rule it is
    sports: list[str] | None = None  # None: every sport of the plan
    exclude: list[str] = field(default_factory=list)  # sports a sport method took over

    def applies(self, sport: str | None) -> bool:
        if sport in self.exclude:
            return False
        return self.sports is None or sport in self.sports


@dataclass
class Ctx:
    engine: Engine
    today: date
    plan_id: str
    sports: list[str]
    kb: dict[str, Any]
    role_tables: list[tuple[dict[str, Any], str | None]]  # (roles table, sport scope)
    previous: dict[str, Any]


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --- the rules --------------------------------------------------------------------------------


def _valid(kind: str, value: Any) -> bool:
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "flag":
        return isinstance(value, bool)
    if kind == "days":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 1
    if kind == "count":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 2
    if kind == "number":
        return number and value >= 0
    if kind == "signed":
        return number
    if kind == "share":
        return number and 0 <= value <= 1
    if kind == "strings":
        return isinstance(value, list) and bool(value) and all(isinstance(v, str) for v in value)
    if kind == "ints":
        return (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
        )
    return isinstance(value, str) and bool(value)


def missing_keys(tid: str, rule: dict[str, Any], kb: dict[str, Any]) -> list[str]:
    """What a rule lacks (``triggers.<id>.<key>``); empty when it is complete."""
    family = rule.get("kind", tid)
    if family not in FAMILIES:
        return [f"{TABLE}.{tid}.kind"]
    spec = FAMILIES[family]
    out: list[str] = []
    if rule.get("action") not in ACTIONS:
        out.append(f"{TABLE}.{tid}.action")
    for key, kind in spec["keys"].items():
        value = rule.get(key)
        if not _valid(kind, value) or (key in _TEXTS and value not in _TEXTS[key]):
            out.append(f"{TABLE}.{tid}.{key}")
        if key == "zone_kind" and value not in _ZONE_KINDS:
            out.append(f"{TABLE}.{tid}.{key}")
    anyof = spec.get("any_of") or {}
    given = [k for k in anyof if k in rule]
    if anyof and not given:
        out.append(f"{TABLE}.{tid}.{'|'.join(anyof)}")
    out += [f"{TABLE}.{tid}.{k}" for k in given if not _valid(anyof[k], rule[k])]
    if "sports" in rule and not _valid("strings", rule["sports"]):
        out.append(f"{TABLE}.{tid}.sports")
    for path in spec.get("uses") or ():
        table, key = path.split(".")
        value = _dict(kb.get(table)).get(key)
        if not _valid("share", value):
            out.append(path)
    return sorted(set(out))


def _deep(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep(out[key], value)
        else:
            out[key] = value
    return out


def _methods(engine: Engine, chosen: dict[str, Any], sports: list[str]):
    """(the season method's resolved tables and slug, {sport: (tables, slug)} of the sport
    methods that differ from it). Only complete definitions count."""
    from vibesynergy.query import plan_custom_distance, plan_methods

    found = plan_methods.definitions(engine)
    chosen = plan_custom_distance.shown(engine, chosen)
    sport, distance = chosen.get("sport"), chosen.get("distance")
    defn = found.get(chosen.get("method") or plan_methods.BUILTIN)
    if defn is None or not defn.complete:
        return None, {}
    data = plan_methods.resolved(defn, sport, distance)
    season = (data, plan_methods.PREFIX + defn.id)
    per_sport: dict[str, tuple[dict[str, Any], str]] = {}
    wanted = _dict(chosen.get("sport_methods"))
    default = _dict(_dict(data.get("method")).get("sport_methods"))
    for plan_sport in sports:
        ident = wanted.get(plan_sport) or default.get(plan_sport)
        if not ident or ident in ("self", defn.id):
            continue
        other = found.get(ident)
        if other is None or not other.complete or "sport" not in other.kinds:
            continue
        per_sport[plan_sport] = (
            plan_methods.resolved(other, sport, distance),
            plan_methods.PREFIX + other.id,
        )
    return season, per_sport


def rules(
    engine: Engine, chosen: dict[str, Any], sports: list[str], kb: dict[str, Any] | None = None
) -> tuple[list[Instance], list[dict[str, Any]], list[tuple[dict[str, Any], str | None]]]:
    """(the triggers that are on, the ones that are off with what they lack, the role tables
    of the methods). ``chosen``: the builder settings; ``sports``: the plan's sports."""
    from vibesynergy.query import season_method

    kb = season_method.load(engine) if kb is None else kb
    merged: dict[str, dict[str, Any]] = {}
    source: dict[str, str] = {}
    for tid, rule in _dict(kb.get(TABLE)).items():
        if isinstance(rule, dict):
            merged[tid], source[tid] = dict(rule), season_method.SLUG
    season, per_sport = _methods(engine, chosen, sports)
    role_tables: list[tuple[dict[str, Any], str | None]] = []
    if season is not None:
        data, slug = season
        role_tables.append((_dict(data.get("roles")), None))
        for tid, rule in _dict(data.get(TABLE)).items():
            if isinstance(rule, dict):
                merged[tid] = _deep(merged.get(tid) or {}, rule)
                source[tid] = slug
    on: list[Instance] = []
    off: list[dict[str, Any]] = []
    scoped: list[Instance] = []
    for plan_sport, (data, slug) in sorted(per_sport.items()):
        role_tables.append((_dict(data.get("roles")), plan_sport))
        for tid, rule in _dict(data.get(TABLE)).items():
            if not isinstance(rule, dict):
                continue
            full = _deep(merged.get(tid) or {}, rule)
            name = f"{tid}.{plan_sport}"
            if full.get("on") is False:
                off.append({"id": name, "source": slug, "missing": [], "why": "off"})
                scoped.append(Instance(name, "", "", {}, slug, [plan_sport]))
                continue
            lacks = missing_keys(tid, full, kb)
            if lacks:
                off.append({"id": name, "source": slug, "missing": lacks, "why": "rule"})
                continue
            scoped.append(
                Instance(name, full.get("kind", tid), full["action"], full, slug, [plan_sport])
            )
    for tid, rule in sorted(merged.items()):
        if rule.get("on") is False:
            off.append({"id": tid, "source": source[tid], "missing": [], "why": "off"})
            continue
        lacks = missing_keys(tid, rule, kb)
        family = rule.get("kind", tid)
        if not lacks and FAMILIES[family].get("data") is False:
            off.append({"id": tid, "source": source[tid], "missing": [], "why": "no_data"})
            continue
        if lacks:
            off.append({"id": tid, "source": source[tid], "missing": lacks, "why": "rule"})
            continue
        sports_rule = rule.get("sports")
        taken = [s.id.rsplit(".", 1)[1] for s in scoped if s.id.rsplit(".", 1)[0] == tid]
        on.append(
            Instance(
                tid,
                family,
                rule["action"],
                rule,
                source[tid],
                list(sports_rule) if isinstance(sports_rule, list) else None,
                taken,
            )
        )
    on += [s for s in scoped if s.action]
    for tid in CORE:
        if tid not in merged:
            off.append(
                {
                    "id": tid,
                    "source": season_method.SLUG,
                    "missing": [f"{TABLE}.{tid}"],
                    "why": "rule",
                }
            )
    off.sort(key=lambda o: o["id"])
    return on, off, role_tables


# --- the data ---------------------------------------------------------------------------------


def _done_hours(engine: Engine, first: date, last: date) -> dict[date, dict[str, float]]:
    from vibesynergy.query import recent_start

    return recent_start._done(  # pyright: ignore[reportPrivateUsage]
        engine, first, last, {*PLAN_SPORTS, "strength"}
    )


def _activities(engine: Engine, first: date, last: date) -> list[dict[str, Any]]:
    from vibesynergy.query import own_load, training
    from vibesynergy.query import plan as plan_q
    from vibesynergy.store.schema import activity_load
    from vibesynergy.store.schema import activity_unified as t

    second = training.second_records(engine, first, last)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t, activity_load.c.load.label("own_load"))
            .select_from(t.outerjoin(activity_load, activity_load.c.group_id == t.c.group_id))
            .where(t.c.local_date.between(first, last), t.c.group_id.not_in(second))
            .order_by(t.c.start_utc)
        ).mappings()
        out = []
        for r in rows:
            if str(r["sport"] or "").lower() in own_load.PARENT_SPORTS:
                continue
            item = dict(r)
            item["family"] = plan_q.family(r["sport"])
            out.append(item)
        return out


def _sessions(ctx: Ctx, first: date, last: date) -> list[dict[str, Any]]:
    from vibesynergy.query import plan as plan_q
    from vibesynergy.store.schema import plan_session

    with ctx.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == ctx.plan_id, plan_session.c.date.between(first, last)
            )
        ).mappings()
        return [{**dict(r), "family": plan_q.family(r["sport"])} for r in rows]


def _sticky(ctx: Ctx, tid: str, prefix: str, key: str) -> str:
    """A streak keeps the key it had when it started, so it fires once."""
    for old in (ctx.previous.get(tid) or {}).get("keys") or []:
        if str(old).startswith(prefix + "@"):
            return str(old)
    return key


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(float(value), digits)


# --- the detectors ----------------------------------------------------------------------------
# Each returns {key: data}; ``Off`` when what it needs is not there.


def _partial_week(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """Last week's done hours under ``[recent] missed_share`` of its planned hours (and not
    nothing at all: that is the missed week)."""
    from vibesynergy.store.schema import plan_week

    share = float(ctx.kb["recent"]["missed_share"])
    monday = _monday(ctx.today) - timedelta(days=7)
    with ctx.engine.connect() as conn:
        hours = conn.execute(
            select(plan_week.c.hours).where(
                plan_week.c.plan_id == ctx.plan_id, plan_week.c.monday == monday
            )
        ).scalar()
    planned = sum(
        float(v) for s, v in _dict(hours).items() if isinstance(v, (int, float)) and inst.applies(s)
    )
    if planned <= 0:
        return {}
    done = sum(
        v
        for s, v in _done_hours(ctx.engine, monday, monday + timedelta(days=6))
        .get(monday, {})
        .items()
        if inst.applies(s)
    )
    if not 0 < done < share * planned:
        return {}
    return {
        monday.isoformat(): {
            "monday": monday.isoformat(),
            "done_h": _round(done),
            "planned_h": _round(planned),
            "missed_share": share,
        }
    }


def _key_templates(ctx: Ctx, roles: list[str]) -> dict[str, set[str]]:
    """The templates that fill the method's key and long roles, per sport (None: any)."""
    out: dict[str, set[str]] = {}

    def walk(node: Any, sport: str, role: str | None = None) -> None:
        if isinstance(node, str):
            if role in roles:
                out.setdefault(sport, set()).add(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                walk(value, sport, key if isinstance(value, str) else role)

    for table, scope in ctx.role_tables:
        for sport, node in table.items():
            if scope is None or scope == sport:
                walk(node, sport)
    return out


def _missed_key(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """A key or long session (the method's roles) still not done ``grace_days`` after its
    day: the AI coach did not move it inside the horizon."""
    rule = inst.rule
    templates = _key_templates(ctx, list(rule["roles"]))
    if not templates:
        raise Off("roles")
    last = ctx.today - timedelta(days=math.floor(rule["grace_days"]) + 1)
    first = ctx.today - timedelta(days=int(rule["lookback_days"]))
    if last < first:
        return {}
    done = {
        (a["local_date"], a["family"]) for a in _activities(ctx.engine, first, last) if a["family"]
    }
    out: dict[str, dict[str, Any]] = {}
    for s in _sessions(ctx, first, last):
        made = _dict(_dict(s["workout"]).get("template")).get("id")
        fam = s["family"]
        if s["status"] != "planned" or not made or not inst.applies(fam):
            continue
        if made not in templates.get(fam or "", set()) or (s["date"], fam) in done:
            continue
        out[s["id"]] = {
            "session_id": s["id"],
            "date": s["date"].isoformat(),
            "name": s["name"],
            "sport": fam,
            "template": made,
        }
    return out


def _extra_load(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """An unplanned session above the KB's load or hours, or an unplanned race."""
    rule = inst.rule
    first = ctx.today - timedelta(days=int(rule["lookback_days"]))
    planned = {
        (s["date"], s["family"])
        for s in _sessions(ctx, first, ctx.today)
        if s["status"] != "skipped"
    }
    out: dict[str, dict[str, Any]] = {}
    for a in _activities(ctx.engine, first, ctx.today):
        fam = a["family"]
        if (a["local_date"], fam) in planned or not inst.applies(fam):
            continue
        hours = float(a["moving_s"] or a["elapsed_s"] or 0) / 3600
        load = a["own_load"]
        why = []
        if "min_load" in rule and load is not None and load >= rule["min_load"]:
            why.append("load")
        if "min_hours" in rule and hours >= rule["min_hours"]:
            why.append("hours")
        if rule.get("races") is True and a["purpose"] == "race":
            why.append("race")
        if why:
            out[a["group_id"]] = {
                "date": a["local_date"].isoformat(),
                "sport": fam,
                "name": a["name"],
                "hours": _round(hours),
                "load": _round(load, 0),
                "why": why,
            }
    return out


def _injury_cleared(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """An injury of the KB's kinds that ended (resolved) in the last ``lookback_days``."""
    from vibesynergy.store.schema import injury

    first = ctx.today - timedelta(days=int(inst.rule["lookback_days"]))
    with ctx.engine.connect() as conn:
        rows = conn.execute(
            select(injury.c.id, injury.c.title, injury.c.onset, injury.c.resolved_on).where(
                injury.c.kind.in_(list(inst.rule["kinds"])),
                injury.c.status == "resolved",
                injury.c.resolved_on.between(first, ctx.today),
            )
        ).all()
    return {
        f"{r.id}@{r.resolved_on.isoformat()}": {
            "injury": r.id,
            "title": r.title,
            "onset": r.onset.isoformat(),
            "resolved_on": r.resolved_on.isoformat(),
            "days": (r.resolved_on - r.onset).days,
        }
        for r in rows
    }


_READINESS = {
    "hrv_z_below": "hrv.night_avg",
    "rhr_up_bpm": "hr.resting",
    "readiness_below": "recovery.readiness",
}


def _low_readiness(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """HRV, resting HR or readiness past the KB's line on each of the last ``days`` days."""
    from vibesynergy.store.schema import daily_unified

    rule = inst.rule
    n, base = int(rule["days"]), int(rule["baseline_days"])
    first = ctx.today - timedelta(days=STREAK_DAYS_MAX + base)
    wanted = {k: m for k, m in _READINESS.items() if k in rule}
    with ctx.engine.connect() as conn:
        rows = conn.execute(
            select(daily_unified.c.date, daily_unified.c.metric, daily_unified.c.value).where(
                daily_unified.c.metric.in_(list(wanted.values())),
                daily_unified.c.date.between(first, ctx.today),
            )
        ).all()
    series: dict[str, dict[date, float]] = {}
    for day, metric, value in rows:
        series.setdefault(metric, {})[day] = float(value)
    if not series:
        return {}

    def hits(day: date) -> list[str]:
        out = []
        for key, metric in wanted.items():
            values = series.get(metric) or {}
            value = values.get(day)
            if value is None:
                continue
            if key == "readiness_below":
                if value <= rule[key]:
                    out.append(key)
                continue
            past = [v for d, v in values.items() if day - timedelta(days=base) <= d < day]
            if len(past) < 2:
                continue
            mean = sum(past) / len(past)
            if key == "rhr_up_bpm" and value - mean >= rule[key]:
                out.append(key)
            elif key == "hrv_z_below":
                std = math.sqrt(sum((v - mean) ** 2 for v in past) / (len(past) - 1))
                if std > 0 and (value - mean) / std < rule[key]:
                    out.append(key)
        return out

    last = ctx.today
    if not any(last in s for s in series.values()):
        last -= timedelta(days=1)  # today's values are not in yet
    streak: list[tuple[date, list[str]]] = []
    day = last
    while day >= ctx.today - timedelta(days=STREAK_DAYS_MAX):
        found = hits(day)
        if not found:
            break
        streak.append((day, found))
        day -= timedelta(days=1)
    if len(streak) < n:
        return {}
    since = streak[-1][0]
    key = _sticky(ctx, inst.id, "low", f"low@{since.isoformat()}")
    return {
        key: {
            "since": since.isoformat(),
            "days": len(streak),
            "signals": sorted({s for _, found in streak for s in found}),
        }
    }


def _new_threshold(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """A confirmed threshold (FTP, LTHR, CSS, threshold pace...) that moved at least
    ``min_change_pct`` from the value the plan last followed (``ref``)."""
    from vibesynergy.query import athlete_threshold

    rule = inst.rule
    ref = dict(_dict((ctx.previous.get(inst.id) or {}).get("ref")))
    out: dict[str, dict[str, Any]] = {}
    current = athlete_threshold.current_thresholds(ctx.engine)
    for sport, metrics in sorted(current.items()):
        fam = _THRESHOLD_SPORT.get(sport, sport)
        if not inst.applies(fam):
            continue
        for metric in rule["metrics"]:
            row = metrics.get(metric)
            if row is None:
                continue
            value = float(row["value"])
            name = f"{sport}.{metric}"
            old = ref.get(name)
            before = None
            if old is None:
                ref[name] = value
            elif old and abs(value - old) / abs(old) * 100 >= rule["min_change_pct"]:
                before, ref[name] = old, value
            out[f"{name}={ref[name]:g}"] = {
                "sport": fam,
                "metric": metric,
                "value": ref[name],
                "before": before,
                "unit": row.get("unit"),
            }
    out["_ref"] = ref  # kept with the signal, not a key
    return out


def _ctl(loads: dict[date, float], first: date, last: date, start: tuple[float, float]):
    from vibesynergy.query import fitness_model

    ctl, atl = start
    out: dict[date, float] = {}
    day = first
    while day <= last:
        ctl, atl = fitness_model.step(ctl, atl, loads.get(day, 0.0))
        out[day] = ctl
        day += timedelta(days=1)
    return out, (ctl, atl)


def _fitness_drift(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """Fitness (CTL) behind or ahead of the plan's curve by more than ``margin_pct`` at the
    end of each of the last ``weeks`` weeks. The plan's curve starts from the real fitness
    at the start of the window and follows the planned sessions' load."""
    from vibesynergy.query import planned_load, training

    rule = inst.rule
    n = int(rule["weeks"])
    end = _monday(ctx.today) - timedelta(days=1)  # last Sunday
    window = (n + 4) * 7
    start = end - timedelta(days=window - 1)
    actual: dict[date, float] = {}
    for a in _activities(ctx.engine, start - timedelta(days=126), end):
        if a["own_load"] is not None:
            actual[a["local_date"]] = actual.get(a["local_date"], 0.0) + float(a["own_load"])
    if not actual:
        return {}
    _warm, state = _ctl(actual, start - timedelta(days=126), start - timedelta(days=1), (0.0, 0.0))
    real, _ = _ctl(actual, start, end, state)
    inputs = training.ThresholdTimeline(ctx.engine).on(ctx.today)
    plan_loads: dict[date, float] = {}
    for s in _sessions(ctx, start, end):
        if s["status"] == "skipped" or not s["family"]:
            continue
        steps = _dict(s["workout"]).get("steps") or []
        found = planned_load.planned_load(steps, s["family"], inputs)
        if found is not None:
            plan_loads[s["date"]] = plan_loads.get(s["date"], 0.0) + float(found[0])
    if not plan_loads:
        return {}
    planned, _ = _ctl(plan_loads, start, end, state)
    weeks = []
    sunday = end
    while sunday >= start:
        want, got = planned[sunday], real[sunday]
        diff = (got - want) / want * 100 if want > 0 else 0.0
        side = (
            "behind"
            if diff <= -rule["margin_pct"]
            else "ahead"
            if diff >= rule["margin_pct"]
            else None
        )
        weeks.append((sunday, side, diff, got, want))
        sunday -= timedelta(days=7)
    side = weeks[0][1]
    if side is None:
        return {}
    streak = []
    for item in weeks:
        if item[1] != side:
            break
        streak.append(item)
    if len(streak) < n:
        return {}
    since = _monday(streak[-1][0])
    key = _sticky(ctx, inst.id, side, f"{side}@{since.isoformat()}")
    _, _, diff, got, want = streak[0]
    return {
        key: {
            "direction": side,
            "weeks": len(streak),
            "diff_pct": round(diff, 1),
            "ctl": round(got, 1),
            "ctl_planned": round(want, 1),
        }
    }


def _race_rows(ctx: Ctx, first: date, last: date) -> list[dict[str, Any]]:
    from vibesynergy.store.schema import calendar_item

    with ctx.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(calendar_item).where(
                    calendar_item.c.kind == "race",
                    calendar_item.c.deleted_at.is_(None),
                    calendar_item.c.date.between(first, last),
                )
            ).mappings()
        ]


def _race_result(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """A B or C race (the KB's priorities) that was raced: an activity of its sport that
    day. Its result updates the predicted fitness and the method's targets."""
    from vibesynergy.query import plan as plan_q

    first = ctx.today - timedelta(days=int(inst.rule["lookback_days"]))
    last = ctx.today - timedelta(days=1)
    races = [r for r in _race_rows(ctx, first, last) if r["priority"] in inst.rule["priorities"]]
    if not races:
        return {}
    acts = _activities(ctx.engine, first, last)
    out: dict[str, dict[str, Any]] = {}
    for r in races:
        fam = plan_q.family(r["sport"]) if r["sport"] else None
        if not inst.applies(fam) and fam is not None:
            continue
        done = [
            a for a in acts if a["local_date"] == r["date"] and (fam is None or a["family"] == fam)
        ]
        if not done:
            continue
        best = max(done, key=lambda a: float(a["distance_m"] or 0))
        out[r["id"]] = {
            "race": r["id"],
            "name": r["name"],
            "date": r["date"].isoformat(),
            "priority": r["priority"],
            "sport": fam,
            "distance_m": _round(best["distance_m"], 0),
            "time_s": _round(best["moving_s"] or best["elapsed_s"], 0),
            "activity": best["group_id"],
        }
    return out


def _season_end(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """An A race is over: a recovery block, and the prompt for the next season when no
    later A race is planned."""
    first = ctx.today - timedelta(days=int(inst.rule["lookback_days"]))
    done = [
        r for r in _race_rows(ctx, first, ctx.today - timedelta(days=1)) if r["priority"] == "A"
    ]
    if not done:
        return {}
    later = [
        r
        for r in _race_rows(ctx, ctx.today, ctx.today + timedelta(days=3660))
        if r["priority"] == "A"
    ]
    return {
        r["id"]: {
            "race": r["id"],
            "name": r["name"],
            "date": r["date"].isoformat(),
            "next_a": later[0]["date"].isoformat() if later else None,
        }
        for r in done
    }


def _intensity_drift(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """More than ``max_share`` of the training time in the KB's ``zones`` (polarised and
    80/20: the grey zone) in each of the last ``weeks`` weeks."""
    from vibesynergy.store.schema import activity_zone_own

    rule = inst.rule
    n = int(rule["weeks"])
    end = _monday(ctx.today) - timedelta(days=1)
    start = end - timedelta(days=(n + 4) * 7 - 1)
    acts = {
        a["group_id"]: a
        for a in _activities(ctx.engine, start, end)
        if a["family"] in PLAN_SPORTS and inst.applies(a["family"])
    }
    if not acts:
        return {}
    with ctx.engine.connect() as conn:
        rows = conn.execute(
            select(activity_zone_own.c.group_id, activity_zone_own.c.zones).where(
                activity_zone_own.c.kind == rule["zone_kind"],
                activity_zone_own.c.group_id.in_(list(acts)),
            )
        ).all()
    weeks: dict[date, list[float]] = {}
    zones = {str(z) for z in rule["zones"]}
    for gid, table in rows:
        week = weeks.setdefault(_monday(acts[gid]["local_date"]), [0.0, 0.0])
        for zone, seconds in _dict(table).items():
            week[1] += float(seconds or 0)
            if str(zone) in zones:
                week[0] += float(seconds or 0)
    streak = []
    monday = _monday(end)
    while monday >= start:
        inside, total = weeks.get(monday, [0.0, 0.0])
        if total <= 0 or inside / total <= rule["max_share"]:
            break
        streak.append((monday, inside / total))
        monday -= timedelta(days=7)
    if len(streak) < n:
        return {}
    key = _sticky(ctx, inst.id, "over", f"over@{streak[-1][0].isoformat()}")
    return {
        key: {
            "zones": sorted(rule["zones"]),
            "weeks": len(streak),
            "share": round(streak[0][1], 3),
            "max_share": rule["max_share"],
        }
    }


def _test_trend(ctx: Ctx, inst: Instance) -> dict[str, dict[str, Any]]:
    """The last ``tests`` tests (activities with purpose test) of a sport: their speed or
    power gained less than ``min_gain_pct`` (``stagnant``: MAF, stay in base) or at least
    that much (``improving``: Lydiard, the phase criterion is met)."""
    from vibesynergy.store.schema import activity_unified as t

    rule = inst.rule
    column = t.c.avg_speed if rule["measure"] == "speed" else t.c.avg_power
    with ctx.engine.connect() as conn:
        rows = conn.execute(
            select(t.c.group_id, t.c.local_date, t.c.sport, column.label("value"))
            .where(t.c.purpose == "test", t.c.local_date <= ctx.today, column.is_not(None))
            .order_by(t.c.local_date)
        ).all()
    from vibesynergy.query import plan as plan_q

    by_sport: dict[str, list[Any]] = {}
    for r in rows:
        fam = plan_q.family(r.sport)
        if fam and inst.applies(fam):
            by_sport.setdefault(fam, []).append(r)
    out: dict[str, dict[str, Any]] = {}
    for fam, tests in by_sport.items():
        last = tests[-int(rule["tests"]) :]
        if len(last) < int(rule["tests"]) or not last[0].value:
            continue
        gain = (float(last[-1].value) - float(last[0].value)) / float(last[0].value) * 100
        stagnant = gain < rule["min_gain_pct"]
        if stagnant != (rule["direction"] == "stagnant"):
            continue
        out[last[-1].group_id] = {
            "sport": fam,
            "tests": len(last),
            "gain_pct": round(gain, 1),
            "direction": rule["direction"],
            "since": last[0].local_date.isoformat(),
            "last": last[-1].local_date.isoformat(),
        }
    return out


DETECTORS = {
    "partial_week": _partial_week,
    "missed_key": _missed_key,
    "extra_load": _extra_load,
    "injury_cleared": _injury_cleared,
    "low_readiness": _low_readiness,
    "new_threshold": _new_threshold,
    "fitness_drift": _fitness_drift,
    "race_result": _race_result,
    "season_end": _season_end,
    "intensity_drift": _intensity_drift,
    "test_trend": _test_trend,
}


# --- the signals ------------------------------------------------------------------------------


def plan_sports(engine: Engine, plan_id: str, today: date, chosen: dict[str, Any]) -> list[str]:
    """The plan's sports: those with planned hours from four weeks back on, else the
    builder's sport."""
    from vibesynergy.store.schema import plan_week

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_week.c.hours).where(
                plan_week.c.plan_id == plan_id,
                plan_week.c.monday >= _monday(today) - timedelta(days=28),
            )
        ).scalars()
        found = {s for hours in rows for s in _dict(hours) if s in PLAN_SPORTS}
    if found:
        return sorted(found)
    sport = chosen.get("sport")
    if sport == "triathlon":
        return list(PLAN_SPORTS)
    return [sport] if sport in PLAN_SPORTS else []


def signals(
    rt, today: date, previous: dict[str, Any] | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """Every trigger's current keys: ``{"on": {id: {"family", "action", "source", "keys",
    "data", "at"?, "ref"?}}, "off": [...]}``. Empty without a plan."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_model, season_method

    engine = rt.engine
    plan_id = plan_model.leading_plan(engine)
    if plan_id is None:
        return {"on": {}, "off": []}
    now = now or utc_now()
    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    chosen = (prefs.load(data_dir).get("plan_builder") or {}) if data_dir is not None else {}
    kb = season_method.load(engine)
    sports = plan_sports(engine, plan_id, today, chosen)
    instances, off, role_tables = rules(engine, chosen, sports, kb)
    previous = _dict(_dict(previous).get("on"))
    ctx = Ctx(engine, today, plan_id, sports, kb, role_tables, previous)
    out: dict[str, Any] = {}
    for inst in instances:
        before = _dict(previous.get(inst.id))
        heavy = FAMILIES[inst.family].get("heavy")
        rule_digest = _digest([inst.rule, inst.sports, inst.exclude])
        if (
            heavy
            and before.get("rule") == rule_digest
            and before.get("at")
            and now - datetime.fromisoformat(before["at"]) < HEAVY_EVERY
        ):
            out[inst.id] = before
            continue
        try:
            found = DETECTORS[inst.family](ctx, inst)
        except Off as exc:
            off.append({"id": inst.id, "source": inst.source, "missing": [str(exc)], "why": "data"})
            continue
        except Exception:  # one detector never stops the others or the replan check
            log.exception("replan trigger %s failed", inst.id)
            if before:
                out[inst.id] = before
            continue
        ref = found.pop("_ref", None)
        entry: dict[str, Any] = {
            "family": inst.family,
            "action": inst.action,
            "source": inst.source,
            "sports": inst.sports,
            "rule": rule_digest,
            "keys": sorted(found),
            "data": found,
        }
        if heavy:
            entry["at"] = now.isoformat()
        if ref is not None:
            entry["ref"] = ref
        out[inst.id] = entry
    off.sort(key=lambda o: o["id"])
    return {"on": out, "off": off}


def fired(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The new occurrences, ``{"<id>:<key>": info}``. A trigger that was not there before
    (a new KB rule, the first check) only sets its baseline."""
    old = _dict(_dict(before).get("on"))
    out: dict[str, dict[str, Any]] = {}
    for tid, entry in _dict(after.get("on")).items():
        if tid not in old:
            continue
        seen = set(old[tid].get("keys") or [])
        for key in entry.get("keys") or []:
            if key in seen:
                continue
            out[f"{tid}:{key}"] = {
                "trigger": tid,
                "family": entry["family"],
                "action": entry["action"],
                "source": entry["source"],
                "sports": entry.get("sports"),
                "data": _dict(entry.get("data")).get(key) or {},
            }
    return out


# --- the cause in the athlete's language ------------------------------------------------------


def text(tr, info: dict[str, Any]) -> str:
    """One fired trigger as a line for the revision's cause."""
    from vibesynergy.core.user_datetime import format_user_date, format_user_short_day

    d = _dict(info.get("data"))
    family = info.get("family")
    lang = getattr(tr, "lang", "en")

    def day(value: Any, *, weekday: bool = False) -> str:
        """A week's Monday as a date; a session's day with its weekday (#373)."""
        try:
            when = date.fromisoformat(str(value))
        except ValueError:
            return str(value)
        return format_user_short_day(when, lang) if weekday else format_user_date(when)

    if family == "partial_week":
        return tr(
            "Partial week: the week of {date} ({done} of {planned} hours)",
            date=day(d.get("monday")),
            done=d.get("done_h"),
            planned=d.get("planned_h"),
        )
    if family == "missed_key":
        return tr(
            "Key session missed: {name} on {date}",
            name=d.get("name"),
            date=day(d.get("date"), weekday=True),
        )
    if family == "extra_load":
        return tr(
            "Unplanned extra load: {name} on {date}",
            name=d.get("name"),
            date=day(d.get("date"), weekday=True),
        )
    if family == "injury_cleared":
        return tr("Injury cleared: {title}", title=d.get("title"))
    if family == "low_readiness":
        return tr(
            "Low readiness for {days} days since {date}",
            days=d.get("days"),
            date=day(d.get("since")),
        )
    if family == "new_threshold":
        return tr(
            "New threshold: {sport} {metric} {value}",
            sport=d.get("sport"),
            metric=d.get("metric"),
            value=f"{d.get('value'):g}"
            if isinstance(d.get("value"), (int, float))
            else d.get("value"),
        )
    if family == "fitness_drift":
        if d.get("direction") == "ahead":
            return tr("Fitness ahead of the plan for {weeks} weeks", weeks=d.get("weeks"))
        return tr("Fitness behind the plan for {weeks} weeks", weeks=d.get("weeks"))
    if family == "race_result":
        return tr("Race result: {name}", name=d.get("name"))
    if family == "season_end":
        if d.get("next_a"):
            return tr("A race over: {name}; recovery before the next block", name=d.get("name"))
        return tr(
            "Season over: {name}. Plan your next season in the plan builder.", name=d.get("name")
        )
    if family == "intensity_drift":
        return tr(
            "Too much time in zone {zones} for {weeks} weeks",
            zones="/".join(str(z) for z in d.get("zones") or []),
            weeks=d.get("weeks"),
        )
    if family == "test_trend":
        if d.get("direction") == "improving":
            return tr("Tests improving over the last {tests} tests", tests=d.get("tests"))
        return tr("Tests not improving over the last {tests} tests", tests=d.get("tests"))
    return tr("Plan signal: {name}", name=info.get("trigger"))
