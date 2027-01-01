"""A plan week's hours as separate fields (#679 P04).

A week's hours target and what its sessions can hold are different things, and so are the
minutes that count toward the target and the minutes that do not (core, mobility and a fixed
moment the athlete did not choose to count). Nothing here is stored: every field is derived
from the week's target and its sessions, so the builder, the stored plan, the MCP tools, the
revision diffs and the plan audit read the same numbers.

``week_hours`` gives, in minutes:

- ``target_min``: the week's hours target (None without one);
- ``feasible_min`` / ``feasible_max``: the least and the most the week's counting sessions
  can hold within the knowledge base's limits per session (``feasible_max`` None: a session
  has no maximum, so the week has no upper bound);
- ``counted_min``: the minutes of the sessions that count toward the target;
- ``non_counting_min``: the minutes of the sessions that do not;
- ``covers``: what ``hours_max`` and the target cover (see ``COVERS``): ``all`` (all training
  except core and mobility) or ``endurance`` (swim, ride and run only; strength, core,
  mobility and other classes are counted apart, in ``non_counting_min``);
- ``reason``: None while the target lies within the feasible range, else
  ``minima_above_target`` (the sessions cannot be shorter than their minimum, together that
  is more than the target) or ``maxima_below_target`` (they cannot be longer than their
  maximum, together that is less than the target).

A plan from a template gives each session its own length and the week's target is their sum.
Such a week carries ``own_lengths``: the KB's limits per session, made for weeks that share out
an hours target, do not say what it can hold, so only more work than the target gives a reason.

The code only reports: the AI coach and the athlete decide what to do with a week whose
target and feasible range differ.
"""

from __future__ import annotations

from typing import Any

ROUND_MIN = 5
# The shortest an endurance session without a KB minimum is built (as the builder does).
SHARED_FLOOR = 20
NON_COUNTING_SPORTS = ("mobility", "core")
# Sessions that share what the week has left; every other session keeps its own length.
SHARED_ROLES = ("easy", "recovery", "steady", "long")
ENDURANCE = ("run", "ride", "swim")
# What the athlete's hours (``hours_max``, the week's target) cover (plan setting
# ``hours_covers``): all training (the default), or the endurance sports only.
COVERS_ALL = "all"
COVERS_ENDURANCE = "endurance"
COVERS = (COVERS_ALL, COVERS_ENDURANCE)
MINIMA_ABOVE_TARGET = "minima_above_target"
MAXIMA_BELOW_TARGET = "maxima_below_target"
REASONS = (MINIMA_ABOVE_TARGET, MAXIMA_BELOW_TARGET)
KEYS = (
    "target_min",
    "feasible_min",
    "feasible_max",
    "counted_min",
    "non_counting_min",
    "covers",
    "reason",
)


def covers_of(settings: Any) -> str:
    """What the hours cover in these plan settings (``all`` when not chosen)."""
    found = settings.get("hours_covers") if isinstance(settings, dict) else None
    return found if found in COVERS else COVERS_ALL


def moment_key(moment: dict[str, Any]) -> str:
    """A fixed moment's stable key: its event's id when it comes from an event, else its kind,
    weekday and name. A session made from it carries the key (``moment``), so it is linked
    to its moment without comparing names."""
    if moment.get("event_id") is not None:
        return f"event:{moment['event_id']}"
    return f"{moment.get('kind')}:{moment.get('day')}:{moment.get('name')}"


def _endurance(sport: str) -> str:
    """``sport``, a type of an endurance sport ("Run", "VirtualRide") as that sport."""
    from vibesynergy.query.plan import family

    found = family(sport)
    return found if found in ENDURANCE else sport


def counts(
    session: dict[str, Any], moments: Any = (), covers: str = COVERS_ALL, own_lengths: bool = False
) -> bool:
    """Whether a session counts toward the week's hours. Core and mobility never do, and with
    ``covers`` = ``endurance`` no session of another sport (strength, a class) does either; a
    fixed moment only when it was chosen to (the session's own ``counts``, else the moment its
    key names, else the moment its name is part of, for a plan stored before the key).

    A fixed moment has its type as sport ("Run"). In a week of a template (``own_lengths``) a
    club run is running. The week calculation shares its hours without it when they cover the
    endurance sports only, and its weeks keep being checked that way."""
    if session["sport"] in NON_COUNTING_SPORTS:
        return False
    sport = _endurance(session["sport"]) if own_lengths else session["sport"]
    if covers == COVERS_ENDURANCE and sport not in ENDURANCE:
        return False
    if not session.get("fixed"):
        return True
    if session.get("counts") is not None:
        return bool(session["counts"])
    found = next((m for m in moments if moment_key(m) == session.get("moment")), None)
    if found is None:
        found = next((m for m in moments if m["name"] in (session.get("name") or "")), None)
    return bool(found and found.get("counts_toward_hours"))


def per_sport(
    sessions: list[dict[str, Any]], sports: Any, covers: str = COVERS_ALL
) -> dict[str, float]:
    """The hours per sport of the sessions that count, the target a week from a template is
    stored with: together they are the week's hours. Each sport (``sports``, also without a
    session) keeps its own; strength and a class are entries of their own."""
    from vibesynergy.query.plan import family

    minutes: dict[str, float] = dict.fromkeys(sports, 0)
    for s in sessions:
        if counts(s, (), covers, True):
            sport = family(s["sport"]) or s["sport"]  # a fixed moment has its type: "Run"
            minutes[sport] = minutes.get(sport, 0) + s["minutes"]
    return {sport: round(total / 60, 2) for sport, total in minutes.items()}


def _bounds(
    session: dict[str, Any], limit: Any, own_lengths: bool = False
) -> tuple[float, float | None]:
    """(least, most) minutes this session can have within the KB's limits. The KB's own
    minimum and maximum hold whatever the session's length is now: a session outside them is
    what the feasible range must show. Only the builder's floor for a session without a KB
    minimum yields to a shorter one."""
    minutes = float(session["minutes"])
    sport, role = session["sport"], session.get("role")
    if session.get("fixed") or sport not in ENDURANCE or role not in SHARED_ROLES:
        return minutes, minutes  # a fixed length: it neither shrinks nor grows
    if own_lengths:
        return minutes, None
    bound = limit(sport, role) if limit is not None else None
    if bound is None:
        top = getattr(limit, "top", None)
        top = top(sport) if top is not None else None
        bound = (None, top)
    low, high = bound
    least = float(low) if low is not None else min(float(SHARED_FLOOR), minutes)
    return least, None if high is None else float(high)


def week_hours(
    target_hours: float | None,
    sessions: list[dict[str, Any]],
    limit: Any = None,
    moments: Any = (),
    covers: str = COVERS_ALL,
    own_lengths: bool = False,
) -> dict[str, Any]:
    """The week's hours as separate fields (see the module text). ``sessions``: dicts with
    ``sport``, ``minutes`` and, where known, ``role``, ``fixed``, ``counts`` and ``moment``.
    ``limit``: ``plan_builder.WeekLimits`` of the week, or None (no KB limits). ``covers``:
    what the hours cover (``COVERS``). ``own_lengths``: a template gave the sessions their
    length, which is then the least they take."""
    counting = [s for s in sessions if counts(s, moments, covers, own_lengths)]
    spread = [_bounds(s, limit, own_lengths) for s in counting]
    least = sum(b[0] for b in spread)
    most = None if any(b[1] is None for b in spread) else sum(b[1] or 0 for b in spread)
    counted = sum(s["minutes"] for s in counting)
    other = sum(s["minutes"] for s in sessions) - counted
    target = None if target_hours is None else round(float(target_hours) * 60, 1)
    reason = None
    if target is not None:
        slack = ROUND_MIN * max(len(counting), 1)
        if least > target + slack:
            reason = MINIMA_ABOVE_TARGET
        elif most is not None and most < target - slack:
            reason = MAXIMA_BELOW_TARGET
    return {
        "target_min": target,
        "feasible_min": round(least, 1),
        "feasible_max": None if most is None else round(most, 1),
        "counted_min": round(counted, 1),
        "non_counting_min": round(other, 1),
        "covers": covers,
        "reason": reason,
    }


def for_week(
    week: dict[str, Any],
    kb: Any,
    plan: Any,
    distance: str | None,
    moments: Any = (),
    covers: str = COVERS_ALL,
):
    """``week_hours`` of a season week (the builder's shape, or a stored plan's): its target
    is the week's ``hours`` (none for a stored week without configured hours, ``no_target``),
    its limits are the KB's for the week's keys, or the sessions' own (``own_lengths``)."""
    from vibesynergy.query import plan_builder

    table = plan_builder.limits_table(kb, plan) if kb is not None else None
    limit = (
        plan_builder.WeekLimits(table, plan_builder.week_keys(week, plan), distance)
        if table is not None
        else None
    )
    target = None if week.get("no_target") else week.get("hours")
    return week_hours(
        target, week["sessions"], limit, moments, covers, bool(week.get("own_lengths"))
    )
