"""Race blocks: a B or C race in another sport than the season's (#254).

The A race's sport and the chosen training method set the season's backbone: its phases,
rhythm, taper and intensity (``plan_builder._season``). A B or C race in a sport the season
does not train (a run in a cycling season, say) gets a **race block** for that sport: a
maintenance dose all season, sharpening weeks before the race (B only, by the KB), then the
taper and the easy days around it that the B/C rules in ``season-method`` give.

Every coaching value comes from the KB season method's ``[blocks]`` table, never from code
(the shape is in ``docs/plan-methods/README.md``). Without that table no block is made and
the build names the missing rule. Per sport (``[blocks.<sport>]``): the sport method to
suggest when the main method names none (``method``), which roles fill the block's
sessions (``roles``) and, for the builder without a method article, which templates
(``templates``); per distance a dose (``[[blocks.<sport>.doses]]``): sessions and minutes
per week, the sharpening weeks, the long session, the specific sessions, a ``finish``
variant and the priority VS proposes for such a race. ``max_borrow_share`` says how much of
a week's hours a block may take: it borrows from the main sport's easy volume (the
endurance sessions share what is left), never from its key sessions.

When the hours or the weeks do not cover the dose the block is built as far as it fits and a
note of kind ``block`` says so, with the athlete's choices: lower the goal to "finish",
move the race to C, raise the hours or accept the risk. Nothing is dropped silently.

The builder settings this module reads: ``block_sports`` (per sport whether it gets blocks;
missing: yes) and ``race_blocks`` (per race id the athlete's choice ``finish`` or
``accept``).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

# A race's sport as a plan sport: what a block trains (taxonomy, not a coaching value).
SPORT_OF = {"run": "run", "trail": "run", "ride": "ride", "swim": "swim"}
PLAN_SPORTS = ("run", "ride", "swim")
# A multi-sport race and the sports it needs: no block of its own when the season lacks one.
MULTI = {"triathlon": {"swim", "ride", "run"}, "duathlon": {"run", "ride"}}
CHOICES = ("finish", "accept")
# The block's three kinds of session and the role key that names their role in the KB.
KINDS = ("maintenance", "long", "specific")
STAGES = ("maintain", "sharpen", "taper", "race")
# The dose keys a row must have (``finish`` may override any of them).
DOSE_KEYS = (
    "maintenance_sessions",
    "maintenance_minutes",
    "sharpen_weeks",
    "min_sharpen_weeks",
    "sharpen_sessions",
    "long_from_minutes",
    "long_to_minutes",
    "specific_per_week",
)
MAX_HOURS = 40.0  # the builder's own limit on hours per week (``plan_builder.validate``)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


def config(kb: dict[str, Any]) -> dict[str, Any] | None:
    """The season method's ``[blocks]`` table, or None without one."""
    found = kb.get("blocks")
    return found if isinstance(found, dict) else None


def sport_of(race: dict[str, Any]) -> str | None:
    """The plan sport a race is in (run, ride or swim), or None (a triathlon, duathlon or a
    race without a sport: no single sport to make a block for)."""
    return SPORT_OF.get(str(race.get("sport") or "").lower())


def race_km(race: dict[str, Any]) -> float | None:
    extra = _dict(race.get("extra"))
    metres = extra.get("distance") if extra else race.get("distance_m")
    value = _num(metres)
    return value / 1000 if value else None


def race_key(race: dict[str, Any]) -> str:
    """The id a choice is stored under: the race id (a race not saved yet: the id it will
    get, its slug)."""
    from vibesynergy.query import races

    ident = str(race.get("race_id") or race.get("source_id") or race.get("id") or "")
    if ident.startswith("~pending"):
        day = race["date"] if isinstance(race["date"], date) else date.fromisoformat(race["date"])
        return races.slug(day, str(race.get("title") or race.get("name") or ""))
    return ident


def choice(current: dict[str, Any], race: dict[str, Any]) -> str | None:
    """The athlete's choice for a race whose block does not fit: ``finish``, ``accept`` or
    None."""
    chosen = _dict(current.get("race_blocks"))
    found = chosen.get(race_key(race))
    return found if found in CHOICES else None


def wanted(current: dict[str, Any], sport: str) -> bool:
    """Whether the athlete wants blocks for this sport (``block_sports``; default yes)."""
    return _dict(current.get("block_sports")).get(sport) is not False


def dose(
    cfg: dict[str, Any], sport: str, km: float | None, goal: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """The dose for a race of this sport and distance: the first ``[[blocks.<sport>.doses]]``
    row whose ``up_to_km`` covers the distance (a row without it covers the rest), with its
    ``finish`` values on top when the goal is to finish. Else None and the reason:
    ``distance`` (the race has no distance) or the missing rule."""
    rows = _dict(cfg.get(sport)).get("doses")
    if not isinstance(rows, list) or not rows:
        return None, f"blocks.{sport}.doses"
    if km is None:
        return None, "distance"
    for row in rows:
        if not isinstance(row, dict):
            continue
        limit = _num(row.get("up_to_km"))
        if limit is not None and km > limit:
            continue
        missing = [k for k in DOSE_KEYS if _num(row.get(k)) is None]
        if missing:
            return None, f"blocks.{sport}.doses.{row.get('name') or '?'}.{missing[0]}"
        out = {k: row[k] for k in DOSE_KEYS}
        out["name"] = str(row.get("name") or "")
        out["propose"] = row.get("propose") if row.get("propose") in ("B", "C") else None
        out["has_finish"] = isinstance(row.get("finish"), dict)
        if goal == "finish" and isinstance(row.get("finish"), dict):
            out.update(
                {k: v for k, v in row["finish"].items() if k in DOSE_KEYS and _num(v) is not None}
            )
        return out, None
    return None, f"blocks.{sport}.doses (up_to_km {km:g})"


def sharpens(kb: dict[str, Any], priority: str | None) -> bool | None:
    """Whether a race of this priority gets sharpening weeks (``[blocks.priority.<P>]``
    ``sharpen``), or None when the KB does not say."""
    found = _dict(_dict(config(kb) or {}).get("priority")).get(priority or "")
    value = _dict(found).get("sharpen")
    return value if isinstance(value, bool) else None


def suggested_method(
    engine: Any, current: dict[str, Any], sport: str, kb: dict[str, Any]
) -> str | None:
    """The sport method VS suggests for a block sport: the one the main method names for it
    (``[method] sport_methods``), else ``[blocks.<sport>] method``."""
    from vibesynergy.query import plan_custom_distance, plan_methods

    chosen = _dict(current.get("sport_methods")).get(sport)
    if isinstance(chosen, str):
        return chosen
    current = plan_custom_distance.shown(engine, current)
    main = plan_methods.get(engine, current.get("method") or plan_methods.BUILTIN)
    if main is not None:
        data = plan_methods.resolved(main, current.get("sport"), current.get("distance"))
        named = _dict(_dict(data.get("method")).get("sport_methods")).get(sport)
        if isinstance(named, str):
            return main.id if named == "self" else named
    found = _dict(_dict(config(kb) or {}).get(sport)).get("method")
    return found if isinstance(found, str) else None


def method_choices(engine: Any, sport: str, workout: Any) -> list[dict[str, Any]]:
    """The sport methods the athlete can choose for a sport: complete methods of kind
    ``sport`` with roles for it."""
    from vibesynergy.query import plan_methods

    out = []
    for ident, defn in sorted(plan_methods.definitions(engine).items()):
        if "sport" not in defn.kinds or not _dict(_dict(defn.data.get("roles")).get(sport)):
            continue
        if plan_methods.usable(defn, workout):
            continue
        out.append({"id": ident, "name": defn.name()})
    return out


def propose(kb: dict[str, Any], race: dict[str, Any], a_day: date | None) -> str | None:
    """The priority VS proposes for a race without one (#254): C when it is within
    ``[blocks.propose] c_within_days`` of the A race, else the dose row's ``propose``, else
    None (the KB does not say)."""
    cfg = config(kb) or {}
    day = race["date"] if isinstance(race["date"], date) else date.fromisoformat(race["date"])
    near = _num(_dict(cfg.get("propose")).get("c_within_days"))
    if a_day is not None and near is not None and abs((a_day - day).days) <= near:
        return "C"
    sport = sport_of(race)
    if sport is None:
        return None
    found, _ = dose(cfg, sport, race_km(race))
    return (found or {}).get("propose")


# --- the block over the season --------------------------------------------------------------


def _week_index(frame: list[dict[str, Any]], day: date) -> int | None:
    for i, w in enumerate(frame):
        if w["monday"] <= day <= w["monday"] + timedelta(days=6):
            return i
    return None


def _sessions(stage: str, d: dict[str, Any], step: int, steps: int, taper_share: float):
    """The block's sessions this week as (kind, minutes or None for a set length)."""
    maint = float(d["maintenance_minutes"])
    if stage == "maintain":
        return [("maintenance", maint)] * int(d["maintenance_sessions"])
    if stage == "sharpen":
        start, end = float(d["long_from_minutes"]), float(d["long_to_minutes"])
        long = start + (end - start) * (step / max(steps - 1, 1))
        specific = int(d["specific_per_week"])
        rest = max(int(d["sharpen_sessions"]) - 1 - specific, 0)
        return [("long", long)] + [("specific", None)] * specific + [("maintenance", maint)] * rest
    # Taper and race week: the maintenance sessions, shorter by the KB's taper share.
    out: list[tuple[str, float | None]] = [("maintenance", maint * taper_share)] * int(
        d["maintenance_sessions"]
    )
    return out


def layout(
    kb: dict[str, Any],
    current: dict[str, Any],
    side: list[dict[str, Any]],
    frame: list[dict[str, Any]],
    main: set[str] | frozenset[str],
) -> dict[str, Any]:
    """The blocks of a season: per frame week and block sport the race it serves and its
    sessions this week, a summary per race, the notes (missing rules, a dose that does not
    fit by weeks) and the block sports.

    ``side``: the season's B and C races; ``frame``: its weeks (``monday``); ``main``: the
    sports the season trains itself."""
    from vibesynergy.query import season_method

    cfg = config(kb)
    out: dict[str, Any] = {"weeks": [{} for _ in frame], "blocks": [], "notes": [], "sports": []}
    others = [
        r for r in side if sport_of(r) not in (None, *main) and r.get("priority") in ("B", "C")
    ]
    for r in side:
        needs = MULTI.get(str(r.get("sport") or ""))
        if needs and not needs <= set(main) and r.get("priority") in ("B", "C"):
            out["notes"].append(
                {
                    "kind": "block",
                    "reason": "sport",
                    "race": _race_info(r),
                    "text": f"{r['title']} ({r['priority']}) is een {r['sport']}: daar maakt "
                    "het schema geen eigen blok voor; de race krijgt zijn rustige dagen.",
                }
            )
    if not others or not frame:
        return out
    if cfg is None:
        out["notes"].append({"kind": "kb_rule_missing", "rule": "blocks"})
        return out
    taper_share = _num(cfg.get("taper_share"))
    if taper_share is None:
        out["notes"].append({"kind": "kb_rule_missing", "rule": "blocks.taper_share"})
        taper_share = 1.0
    # Per sport its races in date order: each week serves the next race of that sport.
    by_sport: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(others, key=lambda r: r["date"]):
        sport = sport_of(r)
        if sport is None:
            continue
        if not wanted(current, sport):
            continue
        by_sport.setdefault(sport, []).append(r)
    out["sports"] = sorted(by_sport)
    for sport, found in by_sport.items():
        begin = 0
        for r in found:
            at = _week_index(frame, r["date"])
            if at is None:
                continue
            goal = choice(current, r)
            d, missing = dose(cfg, sport, race_km(r), "finish" if goal == "finish" else None)
            info = _race_info(r)
            if d is None:
                if missing == "distance":
                    out["notes"].append(
                        {
                            "kind": "block",
                            "reason": "distance",
                            "race": info,
                            "text": f"{r['title']} heeft geen afstand: geef die op, dan krijgt "
                            "de race zijn blok. Nu alleen de rustige dagen rond de race.",
                        }
                    )
                else:
                    out["notes"].append({"kind": "kb_rule_missing", "rule": missing})
                begin = at + 1
                continue
            sharpen = sharpens(kb, r.get("priority"))
            if sharpen is None:
                out["notes"].append(
                    {"kind": "kb_rule_missing", "rule": f"blocks.priority.{r['priority']}"}
                )
                sharpen = False
            taper_found = season_method.number(kb, "races", r["priority"], "taper_weeks")
            taper = int(taper_found or 0)
            taper_from = max(at - taper, begin)
            room = max(taper_from - begin, 0)
            sharpen_n = min(int(d["sharpen_weeks"]), room) if sharpen else 0
            sharpen_from = taper_from - sharpen_n
            # The long session builds over the season's load weeks; a recovery week in
            # between keeps the step before (and is shortened with the week).
            loads = [
                i for i in range(sharpen_from, taper_from) if frame[i].get("kind") != "recovery"
            ]
            for i in range(begin, at + 1):
                if i == at:
                    stage = "race"
                elif i >= taper_from:
                    stage = "taper"
                elif i >= sharpen_from:
                    stage = "sharpen"
                else:
                    stage = "maintain"
                step = max(len([x for x in loads if x <= i]) - 1, 0)
                out["weeks"][i][sport] = {
                    "race": r,
                    "key": race_key(r),
                    "stage": stage,
                    "sessions": _sessions(stage, d, step, len(loads), taper_share),
                    "accept": goal == "accept",
                }
            short = sharpen and sharpen_n < int(d["min_sharpen_weeks"])
            out["blocks"].append(
                {
                    "race": info,
                    "key": race_key(r),
                    "sport": sport,
                    "dose": d["name"],
                    "goal": goal,
                    "from_week": begin + 1,
                    "from": frame[begin]["monday"].isoformat(),
                    "sharpen_from_week": sharpen_from + 1 if sharpen_n else None,
                    "sharpen_weeks": sharpen_n,
                    "taper_weeks": at - taper_from,
                    "sessions_before": int(d["maintenance_sessions"]),
                    "sessions_sharpen": int(d["sharpen_sessions"]) if sharpen_n else None,
                    "long_to_minutes": float(d["long_to_minutes"]) if sharpen_n else None,
                    "specific_per_week": int(d["specific_per_week"]) if sharpen_n else 0,
                    "has_finish": d["has_finish"] and goal != "finish",
                    "short_weeks": bool(short),
                    "borrowed_hours": 0.0,
                    "fits": not short,
                    "needed_ratio": 1.0,
                    "eased_specific": 0,
                }
            )
            begin = at + 1
    return out


def _race_info(r: dict[str, Any]) -> dict[str, Any]:
    day = r["date"]
    return {
        "id": str(r.get("race_id") or r.get("source_id") or ""),
        "title": r.get("title"),
        "date": day.isoformat() if isinstance(day, date) else str(day),
        "priority": r.get("priority"),
        "sport": r.get("sport"),
    }


def borrow_cap(kb: dict[str, Any]) -> float | None:
    """The share of a week's hours a block may take (``blocks.max_borrow_share``)."""
    return _num(_dict(config(kb)).get("max_borrow_share"))


def hard_gap_days(kb: dict[str, Any]) -> int | None:
    """Days between a hard block session and a hard session of the main sport
    (``blocks.hard_gap_days``), for a season without a method's own ``min_gap_h``."""
    found = _num(_dict(config(kb)).get("hard_gap_days"))
    return int(found) if found is not None else None


def role_of(kb: dict[str, Any], sport: str, kind: str) -> str | None:
    """The role that fills one of the block's kinds of session (``[blocks.<sport>] roles``)."""
    found = _dict(_dict(_dict(config(kb)).get(sport)).get("roles")).get(kind)
    return found if isinstance(found, str) else None


def own_template(kb: dict[str, Any], sport: str, role: str) -> str | None:
    """The template for a role without a sport method (``[blocks.<sport>] templates``)."""
    found = _dict(_dict(_dict(config(kb)).get(sport)).get("templates")).get(role)
    return found if isinstance(found, str) else None


# --- fit, choices and the explanation -------------------------------------------------------


def finish_notes(blocks: list[dict[str, Any]], current: dict[str, Any]) -> list[dict[str, Any]]:
    """A ``block`` note per race whose block does not fit, with the choices; one per race
    whose risk the athlete accepted."""
    out = []
    high = float(current.get("hours_max") or 10)
    for b in blocks:
        race = b["race"]
        name = f"{race['title']} ({race['priority']})"
        if b["goal"] == "accept":
            if not b["fits"] or b["needed_ratio"] > 1.0 or b["short_weeks"]:
                out.append(
                    {
                        "kind": "block",
                        "reason": "accepted",
                        "race": race,
                        "text": f"{name}: het blok past niet helemaal in je uren of weken; je "
                        "accepteert dat risico, het schema bouwt het hele blok.",
                    }
                )
            continue
        reasons = []
        if b["short_weeks"]:
            reasons.append("weeks")
        if b["needed_ratio"] > 1.0:
            reasons.append("hours")
        if b["eased_specific"] and b["specific_per_week"]:
            reasons.append("hard_days")
        b["fits"] = not reasons
        if not reasons:
            continue
        choices: list[dict[str, Any]] = []
        if b["has_finish"]:
            choices.append({"choice": "finish"})
        if race["priority"] == "B":
            choices.append({"choice": "C"})
        needed = math.ceil(high * b["needed_ratio"] * 2) / 2
        if "hours" in reasons and needed <= MAX_HOURS:
            # Both ends of the range rise by what the tightest load week lacked.
            low = math.ceil(float(current.get("hours_min") or 6) * b["needed_ratio"] * 2) / 2
            choices.append({"choice": "hours", "hours_min": min(low, needed), "hours_max": needed})
        choices.append({"choice": "accept"})
        what = " en ".join(
            {
                "weeks": "de weken tot de race",
                "hours": "je uren per week",
                "hard_days": "de harde dagen van je methode",
            }[r]
            for r in reasons
        )
        out.append(
            {
                "kind": "block",
                "reason": reasons[0],
                "reasons": reasons,
                "race": race,
                "key": b["key"],
                "needed_hours": needed if "hours" in reasons else None,
                "choices": choices,
                "text": f"{name}: {what} zijn te krap voor het hele blok. Het schema bouwt "
                "wat past; kies wat je wilt: doel 'uitlopen', de race naar C, meer uren of "
                "het risico accepteren.",
            }
        )
    return out


# What ``summary_text`` is written from; the revision stores it with the line (#273).
SUMMARY_KEYS = (
    "sport",
    "from_week",
    "sessions_before",
    "sessions_sharpen",
    "long_to_minutes",
    "taper_weeks",
    "borrowed_hours",
)


def summary_text(b: dict[str, Any]) -> str:
    """The block in one Dutch line for the revision's notes and the AI coach (the portal
    writes its own from the fields): "Halve marathon (B): loopblok vanaf week 18, 2→3
    sessies, lange duurloop tot 1u45, 1 week taper"."""
    sport = {"run": "loopblok", "ride": "fietsblok", "swim": "zwemblok"}[b["sport"]]
    race = b["race"]
    bits = [f"{race['title']} ({race['priority']}): {sport} vanaf week {b['from_week']}"]
    if b["sessions_sharpen"]:
        bits.append(f"{b['sessions_before']}→{b['sessions_sharpen']} sessies")
        minutes = round(b["long_to_minutes"] or 0)
        bits.append(f"lange sessie tot {minutes // 60}u{minutes % 60:02d}")
    else:
        bits.append(f"{b['sessions_before']} sessies per week")
    if b["taper_weeks"]:
        bits.append(f"{b['taper_weeks']} week taper")
    if b["borrowed_hours"]:
        bits.append(f"leent tot {b['borrowed_hours']:g} u per week")
    return ", ".join(bits)
