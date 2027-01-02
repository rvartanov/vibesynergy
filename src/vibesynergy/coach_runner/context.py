"""Preloaded context for harness tasks (layer 3).

Every task gets the fixed base (``registry.BASE_CONTEXT``) plus its own chain. Each block is
built from ``vibesynergy.query`` only, has a character budget and a version, and never fails
the run: a block that cannot be built says so in one line and the model can still fetch it
through its tools.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from vibesynergy import ai_view
from vibesynergy.coach_runner import recent_words, registry
from vibesynergy.core import localisation
from vibesynergy.core.timeutil import Window
from vibesynergy.query import plain_words

log = logging.getLogger(__name__)

# Bump when the chain format or a base block changes shape (2: the safety block, #88;
# 3: replies carry their id and the daily advice gets ``coach_team``, #118; 4: the daily
# advice gets ``day_thread``, #115; 5: the safety block's ``sleep_check`` is the night's
# sleep check, #100; 6: the insight gets ``insight_rewrite`` and the activity's notes are
# marked context only, #114; 7: the athlete's own words of the last days in ``recent_words``
# for every advice task and the insight, and today's check-in note only there, #170; 8: the
# replan task's ``revision`` and ``revision_comments``, #229 phase 3; 9: the knowledge-base
# care task's ``kb_comments``, the athlete's comments on grounded KB changes, #236; 10: the
# stable base blocks move into the shared cached prefix and the races leave ``athlete`` for
# ``race_calendar``, #260; 11: the safety block's floor has ``sports``,
# ``restricted_sessions``, ``restrictions`` and ``skips_to_reconsider``, and each injury its
# body part and latest pattern, #328; 12: the base block ``coach_profile``, #468;
# 13: training volume in the selected distance unit, #436; 14: the safety floor carries
# ``level_meaning`` and ``rule_meanings``, the codes in plain words, #766; 15: the laps of a
# structured workout name their step, and the evening review gets ``done_laps``, #125;
# 16: a session whose match is uncertain names the activities it could be, ``could_be``;
# 17: an activity carries ``intensity``, and a rewrite says what was ``added_after_it``;
# 18: after a night that does not count, ``readiness_parts`` says which parts still do, #125).
VERSION = 18

# The base blocks that change only when the athlete or the AI coach changes them (#260): the
# profile, thresholds and notes, the communication rule and the coach memory. The runner puts
# them in the shared prompt prefix that is cached for every task (``caching``); nothing in
# them may change per run or per day (no dates, no fresh data).
PREFIX_BLOCKS = ("athlete", "communication_rule", "coach_memory", "coach_profile")


@dataclass(frozen=True)
class Block:
    name: str
    title: str
    budget: int  # characters of JSON
    build: Callable[[Any, date, dict[str, Any]], Any]
    version: int = 1
    # False: the block fits itself to its budget and is never cut afterwards, because a cut
    # could drop what must stay (the athlete's own words in ``activity``, #158).
    cut: bool = True


DESCRIPTION_CHARS = 700  # a session's step text in a block; the tools have the rest


def _short(text: Any) -> Any:
    if isinstance(text, str) and len(text) > DESCRIPTION_CHARS:
        return text[:DESCRIPTION_CHARS] + " …"
    return text


def _volume(found: dict[str, Any]) -> list[dict[str, Any]]:
    """Volume buckets, compact: hours and distance per period and sport. A multisport holder is
    left out, its parts count, so a brick is not counted twice."""
    from vibesynergy.query.multisport import is_multisport

    loc = localisation.active()
    return [
        {
            "period": b.get("period"),
            "sport": b.get("sport"),
            "n": b.get("count"),
            "h": round((b.get("moving_s") or 0) / 3600, 2),
            loc.distance: round(localisation.distance_value(b.get("distance_m") or 0, loc), 1),
        }
        for b in found.get("buckets") or []
        if not is_multisport(b.get("sport"))
    ]


def _series_ends(points: Any) -> Any:
    """A daily series as where it started and ended in the window, and how many points."""
    if not isinstance(points, list) or not points:
        return points
    first, last = points[0], points[-1]
    return {"from": first, "to": last, "n": len(points)}


def _brief(rt, day: date, cache: dict[str, Any]) -> dict[str, Any]:
    if "brief" not in cache:
        from vibesynergy.query import coach_brief

        cache["brief"] = coach_brief.today_brief(rt, day)
    return cache["brief"]


def _athlete(rt, day, cache):
    """Profile, thresholds and notes: stable, so part of the cached prefix (#260). The races
    depend on the day and are in ``race_calendar``."""
    from vibesynergy.query import coach

    found = coach.athlete_for_coach(rt.engine, rt.settings)
    found.pop("races", None)
    if localisation.configured():
        found["profile"]["unit_guidance"] = (
            "Use the localisation units in prose and each tool's declared units for its arguments."
        )
    return found


def _race_calendar(rt, day, cache):
    from vibesynergy.query import coach

    return coach.athlete_for_coach(rt.engine, rt.settings).get("races")


def _communication(rt, day, cache):
    from vibesynergy.coach_runner import report
    from vibesynergy.query import kb_language

    # The coach language, else the portal language, else Dutch: one order (#686 U04), also
    # without a chosen coach profile. The routine prompts are Dutch and say "Stijl:
    # Nederlands"; only another language adds a line (#273).
    chosen = report.language(rt.settings, rt.engine)
    language = (
        f"Taal van alles wat je schrijft: {kb_language.NAMES[chosen]} (de taal die de atleet "
        "koos; gaat voor een 'Stijl: Nederlands' in de opdracht). "
        if chosen != kb_language.SOURCE
        else ""
    )
    return (
        language + "Advies eerst, gewone coachtaal, hoogstens één kanttekening, cijfers "
        "vertaald naar betekenis, kort. Bronnen en herkomst alleen intern."
    )


def _coach_profile(rt, day, cache):
    """The athlete's chosen AI coach profile (#468): stable, so part of the cached prefix. It
    comes after the fixed prompt, whose safety knowledge and wording rules win."""
    from vibesynergy.coach_runner import report
    from vibesynergy.query import coach_profiles

    return coach_profiles.block(rt.engine, report.language(rt.settings))


def _injury_log(rt, day) -> list[dict[str, Any]]:
    from vibesynergy.query import journal

    out = []
    for row in journal.injuries(rt.engine, day, days=14):
        item = {
            "title": row.get("title"),
            "status": row.get("status"),
            "latest_pain": row.get("latest_pain"),
            "warnings": row.get("warnings"),
        }
        latest = row.get("latest") or {}
        # The pattern of the latest pain entry (#328): what is not there is unknown, not 0.
        pattern = {k: latest[k] for k in journal.PATTERN_FIELDS if latest.get(k) is not None}
        if pattern:
            item.update(
                body_part=row.get("body_part"),
                side=row.get("side"),
                latest_date=latest.get("date"),
                pattern=pattern,
            )
        out.append(item)
    return out


def _safety(rt, day, cache):
    """The safety outcome every task starts from (#88): what the fixed rules decided and
    why, the night's measurement gaps, and what the athlete reported. Each part stands on
    its own: an empty injury log does not hide a floor that fired, and a part that cannot
    be built says so instead of dropping the rest."""

    def part(build):
        try:
            return build()
        except Exception as exc:
            log.warning("safety context part failed: %s", exc)
            return f"niet beschikbaar ({type(exc).__name__}); haal op met vibesynergy_today"

    injuries = part(lambda: _injury_log(rt, day))
    if cache.get("task") == "insight":
        # The insight writes a public line (INS-2): it keeps the injury log it always had
        # and gets no check-in, measurements or floor.
        return {"injuries": injuries}
    brief = part(lambda: _brief(rt, day, cache))
    if not isinstance(brief, dict):
        return {"floor": brief, "injuries": injuries}
    safety = brief.get("safety") or {}
    checkin = _checkin(brief.get("checkin"), cache)
    language = _athlete_language(rt)
    return {
        "floor": {
            "level": safety.get("level"),
            "colour": safety.get("colour"),
            # The codes are for you; the athlete never reads them (#766). What they mean, in
            # his language, is next to them: say that, never the code.
            "level_meaning": plain_words.level_meaning(safety.get("level"), language),
            "rules": safety.get("rules") or [],
            "rule_meanings": plain_words.rule_meanings(safety.get("rules"), language),
            "reasons": safety.get("reasons") or [],
            "notes": safety.get("notes") or [],
            # Per sport and per complaint (#328), only when a complaint restricts a sport.
            **(
                {
                    "sports": safety["sports"],
                    "restricted_sessions": safety.get("restricted_sessions") or [],
                }
                if safety.get("sports")
                else {}
            ),
            **({"restrictions": safety["restrictions"]} if safety.get("restrictions") else {}),
        },
        # Plan skips that a newer pain entry may no longer call for (#328): reconsider them;
        # nothing is put back on its own.
        **_reconsider(rt, day, safety),
        # The night's sleep check (#100): the mark, the reasons, the metrics that do not
        # count and the athlete's own choice (override), which beats the check.
        "sleep_check": _sleep_check(brief.get("sleep_check")),
        **_readiness_parts(brief.get("readiness_parts")),
        "measurement": brief.get("measurement"),
        "checkin": checkin,
        "complaints": brief.get("complaints") or [],
        "pain_today": brief.get("pain_today") or [],
        "injuries": injuries,
        # The athlete's limits (#332): lasting conditions to train around. They narrow what
        # the method offers, never loosen a safety rule; the plan builder applies them.
        "limits": part(lambda: _limits(rt, day)),
        **({} if _writes_public_text(cache) else _lab_signal(rt, day, part, cache)),
    }


# Tools that put text where others read it (Strava, Garmin). A chat function that has one
# gets no lab results in its context (#219).
PUBLIC_TEXT_TOOLS = frozenset(
    {
        "vibesynergy_activity_set_texts",
        "vibesynergy_activity_restore_text",
        "vibesynergy_activity_publish",
    }
)


def _writes_public_text(cache) -> bool:
    """Whether this run can write a public text: the insight, or a chat function with a tool
    that does (Texts, #665)."""
    if cache.get("task") == "insight":
        return True
    from vibesynergy.coach_runner import functions

    found = functions.FUNCTIONS.get(str(cache.get("function_id") or ""))
    return found is not None and bool(found.tools & PUBLIC_TEXT_TOOLS)


def _lab_signal(rt, day, part, cache) -> dict[str, Any]:
    """Lab results outside their reference range (#219), only when there are any: something
    to weigh, never a block, and never part of a public line."""
    from vibesynergy.query import lab_results

    found = part(lambda: lab_results.outside_range(rt.engine, day))
    if not found or not isinstance(found, list):
        return {}
    if cache.get("task") in ("chat", "function"):
        # The chat looks them up when they matter: only an answer that did is known to hold
        # lab values and kept from other readers (``chat.read_labs``).
        return {
            "lab_outside_range": "Een recente labuitslag valt buiten de referentie. Weeg dat "
            "mee als het ertoe doet: zoek hem op met vibesynergy_lab_results."
        }
    return {
        "lab_outside_range": found,
        # Advice and messages can be on a shared page and are read by apps without the lab
        # right, so the names and numbers stay out of everything the coach writes.
        "lab_privacy": "Gezondheidsgegevens, alleen om mee te wegen: noem testnamen en "
        "waarden in geen enkele tekst die je schrijft (advies, bericht, notitie, publieke "
        "regel); zeg hooguit 'je recente labuitslag' en raad waar passend de huisarts aan.",
    }


def _athlete_language(rt) -> str:
    from vibesynergy.coach_runner import report

    try:
        return report.language(rt.settings, rt.engine)
    except Exception as exc:
        log.warning("athlete language failed: %s", exc)
        return "nl"


def _limits(rt, day) -> list[dict[str, Any]]:
    from vibesynergy.query import limits

    return limits.for_coach(rt.engine, day)


def _reconsider(rt, day, safety) -> dict[str, Any]:
    from vibesynergy.query import injury_reassess

    try:
        found = injury_reassess.skips_to_reconsider(rt.engine, day, safety)
    except Exception as exc:
        log.warning("skips to reconsider failed: %s", exc)
        return {}
    return {"skips_to_reconsider": found} if found else {}


NOTE_IN_RECENT_WORDS = "volledig in blok recent_words"


def _checkin(found: Any, cache: dict[str, Any]) -> Any:
    """The check-in; with ``recent_words`` in the run its note is only there, in full (#170)."""
    if isinstance(found, dict) and found.get("note") and recent_words.in_chain(cache):
        return {**found, "note": NOTE_IN_RECENT_WORDS}
    return found


def _readiness_parts(found: Any) -> dict[str, Any]:
    """The parts of the morning readiness, only after a night that takes some of them out."""
    if not isinstance(found, dict):
        return {}
    if found.get("score_counts", True) and all(p.get("counts") for p in found.get("parts") or []):
        return {}
    return {"readiness_parts": found}


def _sleep_check(found: Any) -> dict[str, Any] | None:
    if not isinstance(found, dict):
        return None
    keys = ("date", "state", "auto_state", "override", "metrics", "not_counted_metrics")
    out = {k: found.get(k) for k in keys}
    out["reasons"] = found.get("reasons") or []
    return out


def _memory(rt, day, cache):
    from vibesynergy.query import coach

    active = coach.state(rt.engine, "context").get("active") or {}
    return [
        {"kind": row.get("kind"), "text": row.get("text"), "days": row.get("days") or []}
        for row in (active.get("payload") or {}).get("constraints") or []
        if row.get("active", True)
    ]


def _today(rt, day, cache):
    brief = _brief(rt, day, cache)
    keys = ("date", "checkin", "complaints", "pain_today", "load", "today", "tomorrow")
    out = {k: brief.get(k) for k in keys} | {"race": brief.get("race")}
    out["checkin"] = _checkin(out["checkin"], cache)
    return out


def _done_laps(rt, day, cache):
    """The day's activities that followed a structured workout on the watch, with their laps
    per step: the day brief's ``done_recent`` (#125)."""
    keys = ("id", "sport", "distance_m", "duration_s", "laps")
    return [
        {k: a.get(k) for k in keys}
        for a in _brief(rt, day, cache).get("done_recent") or []
        if a.get("laps") and a.get("date") == str(day)
    ]


def _recovery(rt, day, cache):
    return _brief(rt, day, cache).get("recovery")


def _horizon_days(rt) -> int:
    """The plan horizon in days (the one setting, ``prefs.horizon_days``, #229)."""
    from vibesynergy.portal import prefs

    return prefs.horizon_days(getattr(getattr(rt, "settings", None), "data_dir", None))


def _plan_review(rt, day, cache) -> dict[str, Any]:
    """What the independent plan review found (#61), only when there is something. Not for
    the review itself, which must look with fresh eyes."""
    found = None if cache.get("task") == "plan_review" else _brief(rt, day, cache)["plan_review"]
    if not found:
        return {}
    return {
        "review": found,
        "review_note": "Gevonden door een onafhankelijke plancontrole, niet door de atleet. Weeg "
        "het zelf: pas het plan aan waar het klopt. Wat de atleet negeerde (ignored_by_athlete) "
        "laat je zo, en je leest waarom (athlete_says).",
    }


def _plan_horizon(rt, day, cache):
    from vibesynergy.coach_runner import report
    from vibesynergy.query import plan_model, template_season

    last = day + timedelta(days=_horizon_days(rt) - 1)
    found = plan_model.view(rt.engine, day, last)
    return {
        # The horizon: its length and last day (the day the morning run fills).
        "days": _horizon_days(rt),
        "through": last.isoformat(),
        "version": found.get("version"),
        # Only with a plan that a holiday makes tight for its goal: that, and by how much.
        **template_season.goal_outlook(rt.engine, day, report.language(rt.settings, rt.engine)),
        "sessions": [
            {
                **{k: s.get(k) for k in ("date", "sport", "name", "status")},
                "description": _short(s.get("description")),
            }
            for s in found.get("sessions") or []
        ],
        "weeks": [
            {k: w.get(k) for k in ("monday", "phase", "note")} for w in found.get("weeks") or []
        ],
        "guard": _brief(rt, day, cache).get("horizon"),
        **_plan_review(rt, day, cache),  # last: a block that is too long is cut at its end
    }


def _plan_next_week(rt, day, cache):
    from vibesynergy.query import plan_model

    monday = day + timedelta(days=7 - day.weekday())
    found = plan_model.view(rt.engine, monday, monday + timedelta(days=6))
    return [
        {k: s.get(k) for k in ("date", "sport", "name", "status")}
        for s in found.get("sessions") or []
    ]


def _week(rt, day, cache):
    from vibesynergy.query import coach_brief

    monday = cache.get("week_monday") or day - timedelta(days=day.weekday())
    found = coach_brief.week_brief(rt, monday, monday + timedelta(days=6), day)
    found.pop("progress", None)  # per-day detail; the items and totals carry the week
    return found


def _diary(rt, day, cache):
    """The diary note the athlete wants to talk about (``note``, when one is chosen) and the
    other notes of the last two weeks, oldest first (#382)."""
    from vibesynergy.query import journal

    def row(n: dict[str, Any]) -> dict[str, Any]:
        out = {
            "id": n["id"],
            "from": n["start_date"],
            "to": n["end_date"],
            "tags": n["tags"],
            "text": _short(n["text"]),
        }
        if n.get("activity"):
            out["activity"] = n["activity"]
        return out

    chosen = cache.get("note_id")
    out: dict[str, Any] = {}
    if chosen:
        try:
            out["note"] = row(journal.get_note(rt.engine, chosen))
        except ValueError:
            out["note"] = None
    found = journal.notes(rt.engine, Window(day - timedelta(days=14), day))
    out["recent"] = [row(n) for n in found if n["id"] != chosen]
    return out


def _race_change(rt, day, cache):
    """The race or event the athlete says changed (``race``, when one is chosen), with the
    weeks it touches as the plan builder counts them (taper and recovery, from the knowledge
    base). Without a chosen one the athlete's words say what changed (#382)."""
    from vibesynergy.query import plan_changes, race_events

    chosen = cache.get("race_id")
    if not chosen:
        return {"race": None}
    found = next(
        (i for i in race_events.listing(rt.engine, since=None, today=day) if i["id"] == chosen),
        None,
    )
    if found is None:
        return {"race": None, "gone": True}
    out: dict[str, Any] = {"race": found}
    weeks = plan_changes.race_weeks(rt.engine, rt.settings.data_dir, found)
    if weeks:
        out["weeks"] = weeks
    return out


def _weather(rt, day, cache):
    from vibesynergy.query import activity_weather

    found = activity_weather.forecast(rt)
    # The plan horizon; a new dict, because the forecast is cached for the other readers.
    return {**found, "days": (found.get("days") or [])[: _horizon_days(rt)]}


def _replies(rt, day, cache):
    from vibesynergy.query import coach_replies

    return [
        {"reply_id": r["id"], "entry_id": r["entry_id"], "at": r["at"], "text": r["text"]}
        for r in coach_replies.unread(rt.engine)
    ]


def _coach_team(rt, day, cache):
    """More than one AI coach (#118): the advisory AI coaches' second opinions for the day
    this run's advice is for, with where each differs from the current advice, and the
    plan proposals that wait for the athlete or were decided in the last two days."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import daily_advice, plan_proposals
    from vibesynergy.store.schema import plan_proposal

    target = daily_advice.target_day(str(cache.get("task") or ""), day)
    opinions = [
        {
            "from": "adviserende AI-coach",
            "entry_id": o["id"],
            "at": o["at"],
            "advice": str(o["advice"] or "")[:400],
            "safety_level": o["safety_level"],
            "reasons": o["reasons"],
            "sessions": o["sessions"],
            "differs_from_your_advice": o["differences"],
        }
        for o in daily_advice.thread_opinions(rt, target)
    ]
    since = utc_now() - timedelta(hours=plan_proposals.APPROVAL_HOURS)
    with rt.engine.connect() as conn:
        rows = conn.execute(
            plan_proposal.select()
            .where(
                (plan_proposal.c.status == plan_proposals.OPEN)
                | (plan_proposal.c.decided_at >= since)
            )
            .order_by(plan_proposal.c.id)
        ).mappings()
        proposals = [
            {
                "approval_id": f"proposal:{r['id']}",
                "status": r["status"],
                "by": "jij" if r["role"] == "primary" else "adviserende AI-coach",
                "change": r["summary"],
                "reason": str(r["reason"])[:200],
            }
            for r in rows
        ]
    if not opinions and not proposals:
        return None
    return {"second_opinions": opinions, "plan_proposals": proposals}


THREAD_TEXT_CHARS = 400


def _by(version: dict[str, Any]) -> str:
    """Who wrote a version, in the words of the thread."""
    if version.get("via") == "runner":
        return "AI-coach in VibeSynergy"
    if version.get("role") == "own":
        return "eigen agent van de atleet"
    return "AI-coach via MCP"


def _day_thread(rt, day, cache):
    """The day thread (#115): every earlier version of the advice for the day this run's
    advice is for, oldest first, with what changed and why and the athlete's replies on
    each; for the evening run also the day it reviews. ``current`` is the version a new
    one replaces: cite its id in ``changed_because``."""
    from vibesynergy.query import daily_advice

    target = daily_advice.target_day(str(cache.get("task") or ""), day)
    out = []
    for when in sorted({day, target}):
        found = daily_advice.thread(rt, when)
        versions = [
            {
                "id": v["id"],
                "version": v["version"],
                "status": {"current": "huidig", "replaced": "vervangen", "invalid": "ongeldig"}[
                    v["status"]
                ],
                "at": v["at"],
                "by": _by(v),
                "colour": v["colour"],
                "safety_level": v["safety_level"],
                "advice": str(v["advice"] or "")[:THREAD_TEXT_CHARS],
                "sessions": v["sessions"],
                "changed_because": (v.get("changed_because") or {}).get("reason"),
                "new_data_before_it": v["changes"],
                "replies": [
                    {
                        "reply_id": r["reply_id"],
                        "at": r["at"],
                        "text": r["text"][:300],
                        "by": "AI coach" if r.get("by_coach") else "athlete",
                    }
                    for r in v["replies"]
                ],
            }
            for v in found["versions"]
        ]
        current = next((v["id"] for v in versions if v["status"] == "huidig"), None)
        out.append(
            {
                "advice_for": when.isoformat(),
                "this_run": when == target,
                "current": current,
                "versions": versions,
            }
        )
    if not any(d["versions"] for d in out):
        return "nog geen advies voor deze dag: jouw entry is de eerste versie"
    return out


def _recent_reports(rt, day, cache):
    from vibesynergy.query import predictions

    rows = predictions.coach_entries(rt.engine, Window(day - timedelta(days=6), day))
    return [
        {
            "for_date": r.get("for_date"),
            "entry_type": r.get("entry_type"),
            "text": str(r.get("text") or "")[:400],
        }
        for r in rows[:6]
    ]


def _fitness(rt, day, cache):
    from vibesynergy.query import training

    found = training.fitness(rt.engine, Window(day - timedelta(days=27), day))
    return {
        group: {name: _series_ends(points) for name, points in (values or {}).items()}
        for group, values in found.items()
    }


def _month_bounds(day: date) -> tuple[date, date, date]:
    """The month the report is about (the one before ``day``'s), and the one before that."""
    end = day.replace(day=1) - timedelta(days=1)
    start = end.replace(day=1)
    before = (start - timedelta(days=1)).replace(day=1)
    return before, start, end


def _month(rt, day, cache):
    from vibesynergy.query import training

    before, start, end = _month_bounds(day)
    return {
        "month": start.strftime("%Y-%m"),
        "this": _volume(training.volume(rt.engine, Window(start, end), granularity="month")),
        "previous": _volume(
            training.volume(
                rt.engine, Window(before, start - timedelta(days=1)), granularity="month"
            )
        ),
    }


def _block(rt, day, cache):
    """The phase that ends: its weeks with targets, the volume done per week, and the
    first weeks of the next phase."""
    from vibesynergy.query import plan_model, training

    found = plan_model.view(rt.engine, day - timedelta(days=7 * 16), day + timedelta(days=21))
    weeks = sorted(found.get("weeks") or [], key=lambda w: w["monday"])
    past = [w for w in weeks if w["monday"] <= day.isoformat()]
    if not past:
        return None
    phase = past[-1].get("phase")
    block = []
    for w in reversed(past):
        if w.get("phase") != phase:
            break
        block.insert(0, w)
    start = date.fromisoformat(block[0]["monday"])
    return {
        "phase": phase,
        "weeks": [
            {k: w.get(k) for k in ("monday", "kind", "hours", "note", "targets")} for w in block
        ],
        "done": _volume(training.volume(rt.engine, Window(start, day), granularity="week")),
        "next": [
            {k: w.get(k) for k in ("monday", "phase", "kind", "hours", "note")}
            for w in weeks
            if w["monday"] > day.isoformat()
        ],
    }


def _threshold_signals(rt, day, cache):
    from vibesynergy.query import thresholds

    return {
        "signals": thresholds.signals(rt.engine, day, rt.parquet),
        "current": thresholds.current_values(rt.engine),
    }


def _thresholds(rt, day, cache):
    """The thresholds the athlete has now and how old they are, with the signals that say one
    may be off, so a test can be placed where it helps (#382)."""
    from vibesynergy.query import thresholds

    current: dict[str, dict[str, Any]] = {}
    for sport, metrics in thresholds.current_values(rt.engine).items():
        for metric, row in metrics.items():
            since = row.get("date_set")
            try:
                age = (day - date.fromisoformat(str(since)[:10])).days if since else None
            except ValueError:
                age = None
            current.setdefault(sport, {})[metric] = {
                "value": row["value"],
                "unit": row["unit"],
                "method": row["method"],
                "date_set": since,
                "age_days": age,
            }
    return {"current": current, "signals": thresholds.signals(rt.engine, day, rt.parquet)}


KB_PER_MONTH = 5


def _kb_due(rt, day, cache):
    """The articles longest without an update (five a month) and what is already pending."""
    from vibesynergy.query import knowledge

    # Only the articles in use: an archived or draft one is never due for a check (#331).
    active = knowledge.active_articles(rt.engine)
    due = sorted(active, key=lambda a: a.get("updated_at") or "")[:KB_PER_MONTH]
    return {
        "check": due,
        "pending": [
            {k: p.get(k) for k in ("id", "kind", "target", "summary")}
            for p in knowledge.pending_proposals(rt.engine)
        ],
        "articles": len(active),
    }


def _races(rt, day, cache):
    """The races, and where today stands toward the primary race as the plan has it
    (``plan_phase``: race week, taper or build, from the plan's weeks, #229)."""
    from vibesynergy.query import plan

    phase = plan.race_phase(rt.engine, day)
    return {
        "races": plan.calendar_races(rt.engine, day),
        "next_race": phase.get("next_race"),
        "plan_phase": phase.get("plan_phase"),
    }


ACTIVITY_BUDGET = 8000  # characters for the whole block: a brick of up to five activities
MAX_ACTIVITIES = 5  # a brick: the holder and its parts

# The summary numbers of the merged activity, as stored (seconds, metres, bpm, watts).
_SUMMARY = (
    "sport",
    "local_date",
    "start_utc",
    "elapsed_s",
    "moving_s",
    "distance_m",
    "ascent_m",
    "avg_hr",
    "max_hr",
    "avg_power",
    "norm_power",
    "training_load",
    "purpose",
)


def own_text(description: Any) -> str | None:
    """What the athlete wrote in a provider description, without VibeSynergy's block
    (``workout_texts.own_text``)."""
    from vibesynergy.query import workout_texts

    return workout_texts.own_text(description)


def _number(value: Any, digits: int = 0) -> Any:
    if isinstance(value, float):
        return round(value, digits) if digits else round(value)
    return value


PRIVATE_IS = "context only: never quote it in a public text"


def _own_words(detail: dict[str, Any], stored: dict[str, str] | None = None) -> dict[str, Any]:
    """The athlete's own words for one activity.

    When VibeSynergy holds texts of its own for the workout (``stored``, #114): its name,
    public text and private text, plus the linked notes that are not already in them. The
    private text is context only and never goes into a public text.

    Otherwise: per source the title and the description without VibeSynergy's block, and the
    linked notes (text only). A text that is already there (the Strava description the
    diary imported as a note) is given once."""
    from vibesynergy.query import workout_texts

    seen: set[str] = set()
    if stored:
        out: dict[str, Any] = {}
        for field in workout_texts.FIELDS:
            text = (stored.get(field) or "").strip()
            if field == "name":
                if text:
                    out["name"] = text
                continue
            new = workout_texts.unseen(text, seen)
            if new:
                out[field] = new
        if "private" in out:
            out["private_is"] = PRIVATE_IS
        notes = []
        for found in detail.get("notes") or []:
            new = workout_texts.unseen(str(found.get("text") or ""), seen)
            if new:
                notes.append(new)
        if notes:
            out["notes"] = notes
            out["notes_are"] = PRIVATE_IS
        return out
    sources = []
    for member in detail.get("sources") or []:
        if member.get("removed_at"):
            continue
        extra = member.get("extra") if isinstance(member.get("extra"), dict) else {}
        text = own_text(extra.get("description"))
        row: dict[str, Any] = {"source": str(member.get("id") or "").split(":", 1)[0]}
        if member.get("name"):
            row["title"] = member["name"]
        if text and text not in seen:
            row["description"] = text
            seen.add(text)
        sources.append(row)
    notes = []
    for found in detail.get("notes") or []:
        text = str(found.get("text") or "").strip()
        if text and text not in seen:
            notes.append(text)
            seen.add(text)
    out = {"sources": sources, "notes": notes}
    if notes:
        out["notes_are"] = PRIVATE_IS
    return out


def _stored_texts(rt, group: str) -> dict[str, str]:
    from vibesynergy.query import workout_texts

    try:
        if not workout_texts.stored(rt.engine, group):
            return {}
        # A field VibeSynergy holds no version of yet still follows from the sources.
        found = workout_texts.texts(rt.engine, group)
        return {f: found[f]["text"] for f in workout_texts.FIELDS if found[f]["text"]}
    except Exception as exc:  # the block goes on with the descriptions and notes
        log.warning("workout texts for the activity block failed: %s", exc)
        return {}


def _effort(rt, group: str) -> dict[str, Any] | None:
    from vibesynergy.query import activity_effort

    try:
        found = activity_effort.for_activity(rt.engine, rt.raw, group)
    except Exception as exc:  # the block goes on without it
        log.warning("effort for the activity block failed: %s", exc)
        return None
    out = {
        field: {k: found[field].get(k) for k in ("value", "label", "source")}
        for field in activity_effort.FIELDS
        if (found.get(field) or {}).get("value") is not None
    }
    return out or None


def _lap(lap: dict[str, Any]) -> dict[str, Any]:
    units = lap.get("sport_units") or {}
    found = lap.get("extra")
    extra: dict[str, Any] = found if isinstance(found, dict) else {}
    row = {
        "i": lap.get("lap_index"),
        "duration": units.get("duration"),
        "distance": units.get("distance"),
        "avg_hr": _number(lap.get("avg_hr")),
        "avg_power": _number(lap.get("avg_power")),
        "pace_or_speed": units.get("pace_or_speed"),
        "intensity": extra.get("intensityType"),
        # The step of the structured workout on the watch the lap belongs to (#125).
        "step": extra.get("wktStepIndex"),
    }
    return {k: v for k, v in row.items() if v is not None}


def _zones(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for z in rows:
        out.setdefault(str(z.get("kind")), []).append(
            {"zone": z.get("zone"), "s": _number(z.get("seconds")), "from": _number(z.get("low"))}
        )
    return out


HIGH_ZONE = 4  # heart-rate zones from here up are counted together as time at or near threshold


def _intensity(
    rt, group: str, unified: dict[str, Any], zones: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """How hard the session was, as ready facts next to the raw numbers: minutes per
    heart-rate zone and from ``HIGH_ZONE`` up, the average and peak heart rate against the
    threshold heart rate of that day, and Garmin's own label and training effect. Each part
    only when its data is there; nothing here judges the session."""
    out: dict[str, Any] = {}
    seconds = {
        int(z["zone"]): float(z.get("seconds") or 0)
        for z in zones
        if z.get("kind") == "hr" and z.get("zone") is not None
    }
    if sum(seconds.values()) > 0:
        out["hr_minutes_by_zone"] = {
            str(zone): round(s / 60) for zone, s in sorted(seconds.items()) if s >= 30
        }
        out["hr_minutes_zone_4_up"] = round(
            sum(s for zone, s in seconds.items() if zone >= HIGH_ZONE) / 60
        )
    try:
        from vibesynergy.query import training
        from vibesynergy.query.plan import family

        day = date.fromisoformat(str(unified.get("local_date")))
        lthr = training.threshold_timeline(rt.engine).value(
            family(unified.get("sport")) or "other", "lthr", day
        )
    except Exception as exc:  # the block goes on without the comparison
        log.warning("threshold for the activity block failed: %s", exc)
        lthr = None
    if lthr:
        out["threshold_hr"] = round(lthr)
        if unified.get("avg_hr"):
            out["avg_hr_percent_of_threshold"] = round(100 * float(unified["avg_hr"]) / lthr)
        if unified.get("max_hr"):
            out["peak_hr_minus_threshold"] = round(float(unified["max_hr"]) - lthr)
    try:
        from vibesynergy.query import publication_format

        garmin = publication_format.garmin_fields(rt, group)
    except Exception as exc:
        log.warning("Garmin's label for the activity block failed: %s", exc)
        garmin = {}
    if garmin.get("te_label"):
        out["garmin_label"] = garmin["te_label"]
    for key in ("aerobic_te", "anaerobic_te"):
        if garmin.get(key) is not None:
            out[f"garmin_{key}"] = round(float(garmin[key]), 1)
    return out or None


def activity_view(rt, activity_id: str) -> dict[str, Any]:
    """One activity for the AI coach, compact and purpose-built (#158): the athlete's own
    words first, then the summary numbers, effort, intensity (``_intensity``), laps and time
    in zones. No provider
    ``extra``, no account, profile or owner fields."""
    from vibesynergy.query import views

    detail = views.activity_detail(rt.engine, rt.parquet, activity_id)
    unified = detail.get("activity") or {}
    group = str(unified.get("group_id") or activity_id)
    summary = {k: _number(unified.get(k)) for k in _SUMMARY if unified.get(k) is not None}
    units = {k: v for k, v in (unified.get("sport_units") or {}).items() if k != "family"}
    laps = [_lap(lap) for lap in detail.get("laps") or []]
    out: dict[str, Any] = {
        "id": group,
        "own_words": _own_words(detail, _stored_texts(rt, group)),
        "summary": summary | units,
        # Where the session was, for the workout name of an outdoor workout (#188).
        "place": _place(rt, group),
        "effort": _effort(rt, group),
        "intensity": _intensity(rt, group, unified, detail.get("zones") or []),
        "laps": laps,
        "zones": _zones(detail.get("zones") or []),
    }
    return {k: v for k, v in out.items() if v not in (None, [], {})}


def _place(rt, group: str) -> str | None:
    from vibesynergy.query import activity_weather

    try:
        return activity_weather.place(rt, group)
    except Exception:  # the place is a nicety; the view goes without it
        return None


def _size(data: Any) -> int:
    return len(json.dumps(data, ensure_ascii=False, default=str))


def fit_activities(found: list[dict[str, Any]], budget: int) -> list[dict[str, Any]]:
    """The views within ``budget`` characters of JSON. What gives way, in order: the laps
    (from the end, a count stays), then the zones, the effort and last the summary. The
    athlete's own words are never cut."""
    out = [dict(v) for v in found]
    totals = {i: len(v.get("laps") or []) for i, v in enumerate(out)}
    keep = max(totals.values(), default=0)
    while _size(out) > budget and keep > 0:
        keep = keep // 2 if keep > 4 else keep - 1
        for i, view in enumerate(out):
            if totals[i] > keep:
                view["laps"] = (found[i].get("laps") or [])[:keep]
                view["laps_total"] = totals[i]
    for key in ("zones", "effort", "summary"):
        if _size(out) <= budget:
            break
        for view in out:
            view.pop(key, None)
    return out


def _recent_words(rt, day, cache):
    return recent_words.build(rt, day, cache)


def _activity(rt, day, cache):
    ids = cache.get("activity_ids") or []
    found = [activity_view(rt, str(i)) for i in ids[:MAX_ACTIVITIES]]
    return fit_activities(found, ACTIVITY_BUDGET) or None


def _plan_match(rt, day, cache):
    """The day's planned sessions with what was done for each (#116): ``planned`` and
    ``done`` lines, the content ``check`` and the ``deviation``. A session that is
    ``changed`` (another workout, or another size or intensity) was not done as prescribed."""
    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import plan as plan_q
    from vibesynergy.query import plan_match, plan_model

    if cache.get("function_id") == "activity":
        if not cache.get("activity_day"):
            return []
        day = cache["activity_day"]
    found = plan_model.view(rt.engine, day, day)
    try:
        calendar = plan_q.plan(
            rt.engine, Window(day, day), day, include_calendar=False, include_sync_status=False
        )
        matched = {i.get("session_id"): i for i in calendar["items"] if i.get("session_id")}
    except Exception as exc:  # the sessions still go in, without what was done
        log.warning("plan match context failed: %s", exc)
        matched = {}
    out = []
    for s in found.get("sessions") or []:
        row = {
            **{k: s.get(k) for k in ("session_id", "sport", "name", "status")},
            "description": _short(s.get("description")),
        }
        item = matched.get(s.get("session_id"))
        # A session that could not be given to one activity (several of that sport that
        # day): the activities it could be, so the AI coach asks instead of guessing.
        unsure = (
            ((item or {}).get("completion_match") or {}).get("candidates") or []
            if (item or {}).get("status") == "uncertain"
            else []
        )
        if cache.get("function_id") == "activity" and not any(
            a["id"] in cache["activity_ids"] for a in [*(item or {}).get("done_by", []), *unsure]
        ):
            continue
        if item is not None:
            row["match"] = item.get("status")
            row |= plan_match.for_coach(item)
            if unsure:
                row["could_be"] = [
                    {
                        "id": a["id"],
                        "name": a.get("name"),
                        "minutes": round((a.get("moving_s") or a.get("elapsed_s") or 0) / 60),
                    }
                    for a in unsure
                ]
                row["match_is"] = MATCH_UNSURE
        out.append(row)
    return out


# What an uncertain match means for whoever reads the block (a fact about the data).
MATCH_UNSURE = (
    "not known which activity did this session: this plan text does not describe any "
    "activity; what an activity was follows from its own data and the athlete's words"
)


def _test_result(rt, day, cache):
    """What VibeSynergy computed from the test (#84): per threshold the value and how it was
    found, or why there is none (in plain words), and its proposals. The task explains and
    judges this; it does not compute again.

    The proposals are made here when the sync has not made them yet (``propose`` is
    idempotent, #317), so every value the AI coach reads is a proposal the athlete can take
    over, and the coach never announces a proposal that does not exist."""
    from vibesynergy.query import threshold_tests

    out = []
    for activity_id in (cache.get("activity_ids") or [])[:MAX_ACTIVITIES]:
        try:
            found = threshold_tests.propose(
                rt.engine, rt.parquet, str(activity_id), newer_than_current=True
            )
        except LookupError:
            continue
        found.pop("protocol", None)
        found.pop("proposed", None)
        found["proposals"] = threshold_tests.sources_of(rt.engine, str(activity_id))
        if any(p["status"] == "proposed" for p in found["proposals"]):
            found["take_over"] = TAKE_OVER
        out.append(found)
    return out or None


# Where the athlete takes a threshold proposal over: never by a reply to the coach (#317).
TAKE_OVER = (
    "De atleet neemt een drempelvoorstel zelf over onder Training → Zones & drempels in "
    "VibeSynergy (de mail linkt ernaar). Een antwoord 'akkoord' neemt geen drempel over."
)


REWRITE_CORRECTIONS = 3  # the newest corrections the rewrite gets


def _insight_rewrite(rt, day, cache):
    """Per activity of the run that already has a public insight (#114, phase 4): that
    insight, which of the athlete's texts changed after it was written, and the athlete's
    corrections of it (private, newest first). None for a first insight."""
    from vibesynergy.coach_runner import insight_rewrite
    from vibesynergy.query import publication_insight, workout_texts

    out = []
    for activity_id in (cache.get("activity_ids") or [])[:MAX_ACTIVITIES]:
        current = publication_insight.for_activity(rt.engine, str(activity_id))
        if current is None:
            continue
        written = insight_rewrite._when(current["at"])
        versions = workout_texts.history(rt.engine, str(activity_id))
        later = [
            v
            for v in versions
            if v["kind"] in ("edit", "restore")
            and v["source"] != "ai"
            and (written is None or (insight_rewrite._when(v["at"]) or written) > written)
        ]
        row: dict[str, Any] = {
            "id": str(activity_id),
            "current_insight": current["text"],
            "written_at": current["at"],
        }
        changed = sorted({v["field"] for v in later if v["field"] in workout_texts.FIELDS})
        if changed:
            row["texts_changed_after_it"] = changed
        told = insight_rewrite.changed_after(rt, str(activity_id), written)
        if told:
            # A note or the athlete's own RPE or feel saved after the insight: both are in
            # the ``activity`` block as they are now.
            row["added_after_it"] = told
        fixes = [
            {"at": v["at"], "text": v["text"], "new": v in later}
            for v in workout_texts.corrections(rt.engine, str(activity_id))
        ][:REWRITE_CORRECTIONS]
        if fixes:
            row["athlete_corrections"] = fixes
            row["corrections_are"] = (
                "private: what the athlete says is not right in the insight; take it into "
                "account in the new insight, never quote it"
            )
        out.append(row)
    return out or None


def _revision(rt, day, cache):
    """The replan run's revision (#229 phase 3): its cause, the first affected week, the
    per-week before and after, the flags and what was kept; or why there is none."""
    from vibesynergy.query import plan_revision

    prepared = cache.get("replan") or {}
    out: dict[str, Any] = {
        "cause": prepared.get("cause"),
        "from_day": prepared.get("from_day"),
        "horizon_through": prepared.get("horizon_end"),
    }
    if prepared.get("method"):
        # The training method the plan follows (#253): its adjust rules, split and hard days.
        out["method"] = prepared["method"]
    builder = prepared.get("builder") or {}
    if builder.get("error"):
        out["builder_error"] = builder["error"]
    if prepared.get("revision"):
        found = plan_revision.get(rt.engine, prepared["revision"], full=False)
        out["revision"] = {
            k: found.get(k) for k in ("id", "status", "reason", "flags", "counts", "weeks")
        }
        out["kept"] = builder.get("kept") or []
        out["season"] = builder.get("season")
    else:
        out["revision"] = None
    return out


def _revision_comments(rt, day, cache):
    """The athlete's comments on plan revisions that no replan run has read yet."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import plan_revision

    return [
        {k: c.get(k) for k in ("id", "revision_id", "at", "author", "text", "revision")}
        for c in plan_revision.open_comments(rt.engine, exclude_author=RUNNER_AUTHOR)
    ] or None


def _kb_comments(rt, day, cache):
    """The athlete's comments on grounded KB changes (#236) that no run has read yet, each
    with the change it is about and whether it still stands."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import change_entry

    return [
        {
            "id": c["id"],
            "change_id": c["subject_id"],
            "at": c["at"],
            "author": c["author"],
            "text": c["text"],
            "change": c["about"],
        }
        for c in change_entry.open_comments(
            rt.engine, subject=change_entry.KB_CHANGE, exclude_author=RUNNER_AUTHOR
        )
    ] or None


# --- the context packs of a chat function (#382 step 3b) -------------------------------------


def _plan_methods(rt, day, cache):
    """The training methods the knowledge base has, with whether each is on offer for the
    athlete's sport and distance and why not, the article to read, and the builder's
    one-line explanations; the method chosen in the form with its card text."""
    from vibesynergy.query import (
        plan_blocks,
        plan_builder,
        plan_custom_distance,
        plan_methods,
        workout_method,
    )

    current = {
        **plan_builder.defaults(rt.engine, day),
        **plan_builder.chosen_settings(rt.settings.data_dir),
    }
    judged = plan_custom_distance.shown(rt.engine, current)
    found = plan_methods.offered(
        rt.engine, judged.get("sport"), judged.get("distance"), workout_method.load(rt.engine)
    )
    chosen = cache.get("method")
    told = plan_blocks.told(current, plan_builder.chosen_settings(rt.settings.data_dir))
    out: dict[str, Any] = {
        "sport": current.get("sport"),
        **({"distance": current.get("distance")} if "distance" in told else {}),
        "methods": [
            {
                "id": m["id"],
                "name": m["name"],
                "article": plan_methods.PREFIX + m["id"],
                "offered": m["offered"],
                "sports": m["sports"],
                "no_race": m["no_race"],
                **({"missing": m["missing"]} if m["missing"] else {}),
            }
            for m in found
            if m["season"]
        ],
        "help": (plan_methods.help_texts(rt.engine) or {}).get("options"),
    }
    defn = plan_methods.get(rt.engine, chosen) if chosen else None
    if defn is not None:
        out["chosen"] = {"id": defn.id, "name": defn.name(), "card": defn.card}
    return out


def _plan_settings(rt, day, cache):
    """What the plan builder has stored: sport, distance, goal, training days, hours, fixed
    moments, day preferences, strength, mobility and core, method. Facts to start from; the
    athlete's request and choices in the chat come first."""
    from vibesynergy.query import plan_blocks, plan_builder

    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    current = plan_blocks.told_now(rt.engine, chosen, day)
    keys = (
        "goal",
        "sport",
        "distance",
        "type",
        "method",
        "hours_min",
        "hours_max",
        "rhythm",
        "taper_weeks",
        "training_days",
        "strength",
        "strength_a_week",
        "mobility",
        "core",
        "agreements",
        "tests",
        "calm_start",
        "starting_point",
        "preferences",
        "block_sports",
        "sport_methods",
    )
    # Fixed moments are repeating events since #424: the AI coach reads them with the events.
    return {
        "chosen_by_athlete": sorted(plan_blocks.told(chosen, chosen)),
        **{k: current.get(k) for k in keys if k in current},
    }


TRAINING_WEEKS = 12


def _training_history(rt, day, cache):
    """What the athlete trained the last ``TRAINING_WEEKS`` weeks: hours, distance and sessions
    per week and sport."""
    from vibesynergy.query import training

    start = day - timedelta(days=day.weekday() + 7 * TRAINING_WEEKS)
    return {
        "weeks": TRAINING_WEEKS,
        "per_week": _volume(training.volume(rt.engine, Window(start, day), granularity="week")),
    }


SEASON_WEEKS = 40


def _plan_season(rt, day, cache):
    """The present plan from this week on: per week its phase, kind, hours and note, and
    its planned sessions per sport; None without a plan."""
    from vibesynergy.query import plan_model

    monday = day - timedelta(days=day.weekday())
    found = plan_model.view(rt.engine, monday, monday + timedelta(days=7 * SEASON_WEEKS - 1))
    weeks = sorted(found.get("weeks") or [], key=lambda w: w["monday"])
    if not weeks and not found.get("sessions"):
        return None
    per_week: dict[str, dict[str, int]] = {}
    for s in found.get("sessions") or []:
        if s.get("status") != "planned":
            continue
        when = date.fromisoformat(str(s["date"])[:10])
        key = (when - timedelta(days=when.weekday())).isoformat()
        sport = str(s.get("sport") or "other")
        per_week.setdefault(key, {})[sport] = per_week.get(key, {}).get(sport, 0) + 1
    return {
        "version": found.get("version"),
        "weeks": [
            {
                **{k: w.get(k) for k in ("monday", "phase", "kind", "hours", "note")},
                "sessions": per_week.get(str(w["monday"]), {}),
            }
            for w in weeks
        ],
    }


BLOCKS: dict[str, Block] = {
    b.name: b
    for b in (
        # Version 2 (#260): without the races (``race_calendar``), so it can be cached.
        Block("athlete", "Atleet", 3000, _athlete, version=2),
        Block("race_calendar", "Wedstrijdkalender", 1500, _race_calendar),
        Block("communication_rule", "Communicatieregel", 400, _communication),
        Block(
            "safety",
            "Veiligheid: regeluitkomst, slaapcheck, meetgaten, check-in, klachten, blessures,"
            " beperkingen",
            4000,
            _safety,
            # Version 5 (#332): with the athlete's limits. Version 6 (#219): with the lab
            # results outside their range.
            version=6,
        ),
        Block("coach_memory", "Coachgeheugen", 2000, _memory),
        Block("coach_profile", "Coachprofiel", 8000, _coach_profile, cut=False),
        # Version 3 (#170): with ``recent_words`` in the run the check-in note is there.
        Block("today", "Vandaag", 3000, _today, version=3),
        Block("recovery", "Herstel", 1200, _recovery),
        Block(
            "done_laps",
            "Rondes van de gestructureerde trainingen van die dag, per stap van de workout "
            "(seconden, meters, m/s)",
            4000,
            _done_laps,
            cut=False,
        ),
        # Version 2 (#153): Garmin workouts and events that are not VibeSynergy's own
        # (Garmin Coach, added by hand) are gone from the guard and the week. Version 3
        # (#229): the window is the plan horizon setting, with ``days`` and ``through``.
        # Version 4 (#61): with what the plan review found. Version 5 (#1237): that a holiday
        # makes the plan tight for its goal.
        Block("plan_horizon", "Plan: de horizon", 13000, _plan_horizon, version=5),
        Block("plan_next_week", "Plan volgende week", 2500, _plan_next_week),
        Block("week", "Deze week", 6000, _week, version=2),
        Block(
            "diary",
            "Dagboek: de gekozen notitie (note) en de andere notities van de laatste twee weken "
            "(recent), met datums en labels",
            4000,
            _diary,
        ),
        Block(
            "race_change",
            "De gekozen wedstrijd of het evenement (race) en de weken die het raakt (weeks); "
            "gone: het is niet meer in de kalender",
            3000,
            _race_change,
        ),
        Block("weather", "Weer", 2000, _weather),
        Block("replies", "Antwoorden op eerdere rapporten", 3000, _replies, version=2),
        Block("recent_reports", "Recente rapporten", 3000, _recent_reports),
        Block(
            "day_thread",
            "Dagdraad: de eerdere versies van het advies en de antwoorden, oudste eerst",
            6000,
            _day_thread,
        ),
        Block(
            "coach_team",
            "Second opinions van adviserende AI-coaches en planvoorstellen",
            3000,
            _coach_team,
        ),
        Block("fitness", "Fitheid", 2500, _fitness),
        # Version 2 (#158): a compact view, the athlete's own words first; no raw provider
        # data, so the Strava description and the notes are never cut off.
        Block(
            "activity",
            "Activiteit: eerst de eigen titel, beschrijving en notities van de atleet, "
            "dan de cijfers",
            ACTIVITY_BUDGET,
            _activity,
            version=4,  # 4: ``intensity``, the numbers as ready facts
            cut=False,
        ),
        # #170: the moving context. Fits itself to its budget by compressing older days, so
        # it is never cut afterwards.
        Block(
            "recent_words",
            "Eigen woorden van de atleet, afgelopen dagen: check-in-notities, klachten, "
            "notities en per workout de eigen naam, openbare en privétekst",
            recent_words.BUDGET,
            _recent_words,
            cut=False,
        ),
        Block("plan_match", "Gepland en gedaan op die dag", 2500, _plan_match, version=3),
        # #84: the thresholds VibeSynergy computed from the test. Self-describing, so the
        # test prompt needs no change.
        Block(
            "test_result",
            "Testuitslag, berekend door VibeSynergy: per drempel de waarde en hoe die gevonden "
            "is (values), of waarom er geen is (missing, met why in gewone woorden), en de "
            "voorstellen die klaarstaan voor de atleet (proposals). Reken niet opnieuw en stel "
            "deze drempels niet opnieuw voor: leg de uitkomst uit en beoordeel of de test "
            "geldig was. Noem alleen waarden uit values. Staat een drempel in missing, noem er "
            "dan geen getal voor (ook niet zelf berekend) en zeg in gewone woorden waarom. "
            "Noem een voorstel alleen als proposals er een met status proposed heeft; de "
            "atleet neemt het over onder Zones & drempels (take_over), niet met 'akkoord'",
            2500,
            _test_result,
            version=2,
        ),
        # #114, phase 4: an insight written again after the texts changed or the athlete
        # corrected it. Self-describing, so the insight prompt needs no change.
        Block(
            "insight_rewrite",
            "Opnieuw schrijven: het huidige publieke inzicht, welke eigen teksten de atleet "
            "daarna veranderde, of hij daarna een notitie of zijn inspanning toevoegde, en "
            "zijn correcties op het inzicht (privé: verwerk wat hij "
            "rechtzet in het nieuwe inzicht, citeer het niet)",
            2500,
            _insight_rewrite,
            version=2,
        ),
        Block("month", "Vorige maand", 4000, _month),
        # Version 2 (#111): VibeSynergy's own races; the primary race is the next A race.
        # Version 3 (#229): with the next race and the phase from the plan (race week,
        # taper or build), for the race brief and the block review.
        Block("races", "Wedstrijden en fase", 2500, _races, version=3),
        Block("kb_due", "Kennisbank: te controleren", 3000, _kb_due),
        Block("threshold_signals", "Drempelsignalen", 4000, _threshold_signals),
        Block(
            "thresholds",
            "Huidige drempels met hun leeftijd in dagen, en signalen dat er één niet meer klopt",
            4000,
            _thresholds,
        ),
        Block("block", "Blok dat eindigt", 6000, _block),
        # #229 phase 3: the replan task's revision and the comments on revisions.
        Block(
            "revision",
            "Herziening van deze run: aanleiding, eerste week, per week voor en na, vlaggen, "
            "wat bewaard bleef",
            16000,
            _revision,
        ),
        Block(
            "revision_comments",
            "Open opmerkingen van de atleet op herzieningen (beantwoord ze met answers)",
            4000,
            _revision_comments,
        ),
        # #236: comments on KB changes applied without approval, for the KB care task.
        Block(
            "kb_comments",
            "Open opmerkingen van de atleet op kennisbankwijzigingen (beantwoord ze met "
            "vibesynergy_change_comment, answer_to; een vervolgwijziging is een nieuwe "
            "vibesynergy_kb_propose_change met request_ref comment:<id>)",
            4000,
            _kb_comments,
        ),
        # #382 step 3b: the context packs of "make my plan" in the chat.
        Block(
            "plan_methods",
            "Trainingsmethodes in de kennisbank: welke passen bij sport en afstand en waarom "
            "niet, het artikel om te lezen, en de uitleg bij de keuzes",
            8000,
            _plan_methods,
        ),
        Block(
            "plan_settings",
            "Wat de planbouwer heeft opgeslagen (feiten om van uit te gaan; het verzoek en de "
            "keuzes in het gesprek gaan voor)",
            5000,
            _plan_settings,
        ),
        Block(
            "training_history",
            "Training van de afgelopen weken: uren, {distance_unit} en sessies per week en sport",
            5000,
            _training_history,
        ),
        Block(
            "plan_season",
            "Het huidige schema vanaf deze week: per week fase, soort, uren en notitie, en "
            "geplande sessies per sport",
            8000,
            _plan_season,
        ),
    )
}


def _render(block: Block, data: Any) -> str:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    if block.cut and len(text) > block.budget:
        text = text[: block.budget] + " …(ingekort; haal de rest op met de tools)"
    return text


def _rendered(block: Block, rt, day: date, cache: dict[str, Any]) -> tuple[str, bool]:
    try:
        data = block.build(rt, day, cache)
        ok = True
    except Exception as exc:  # one block never sinks the run
        log.warning("context block %s failed: %s", block.name, exc)
        data = f"Niet beschikbaar ({type(exc).__name__}); gebruik de tools."
        ok = False
    if data in (None, [], {}):
        data = "geen"
    text = _render(block, data)
    head = f'<context name="{block.name}" v="{block.version}">'
    title = block.title
    if "{distance_unit}" in title:
        title = title.format(distance_unit=localisation.active().distance)
    return f"{head}\n{title}: {text}\n</context>", ok


@ai_view.only
def stable(rt, day: date) -> dict[str, Any]:
    """The ``PREFIX_BLOCKS`` for the shared cached prefix (#260): ``{"text", "parts":
    {name: text}, "blocks": [...]}``. Byte-identical from run to run and day to day while
    the athlete's profile, thresholds, notes and the coach memory stay the same."""
    cache: dict[str, Any] = {"task": "prefix"}
    parts: dict[str, str] = {}
    report: list[dict[str, Any]] = []
    for name in PREFIX_BLOCKS:
        block = BLOCKS[name]
        text, ok = _rendered(block, rt, day, cache)
        parts[name] = text
        report.append({"name": name, "version": block.version, "chars": len(text), "ok": ok})
    return {"text": "\n".join(parts.values()), "parts": parts, "blocks": report}


@ai_view.only
def packs(rt, names: tuple[str, ...], day: date, **extra: Any) -> dict[str, Any]:
    """The named blocks, rendered as ``preload`` renders a task's chain (a chat function's
    context packs, #382 step 3b): ``{"text", "blocks": [...]}``."""
    cache: dict[str, Any] = {**extra, "task": "function"}
    parts: list[str] = []
    report: list[dict[str, Any]] = []
    for name in names:
        block = BLOCKS.get(name)
        if block is None:
            report.append({"name": name, "version": None, "chars": 0, "ok": False})
            continue
        text, ok = _rendered(block, rt, day, cache)
        parts.append(text)
        report.append({"name": name, "version": block.version, "chars": len(text), "ok": ok})
    return {"version": VERSION, "text": "\n".join(parts), "blocks": report}


@ai_view.only
def preload(
    rt, task_id: str, day: date, *, skip: tuple[str, ...] = (), **extra: Any
) -> dict[str, Any]:
    """The task's context, block by block: ``{"text", "blocks": [{name, version, chars, ok}]}``.

    Unknown chain names (a block not built yet) and failing blocks are listed, not raised.
    ``skip``: blocks the run already has elsewhere (the runner's cached prefix, #260).
    """
    cache: dict[str, Any] = {**extra, "task": task_id}
    parts: list[str] = []
    report: list[dict[str, Any]] = []
    for name in registry.chain_for(task_id):
        if name in skip:
            continue
        block = BLOCKS.get(name)
        if block is None:
            report.append({"name": name, "version": None, "chars": 0, "ok": False})
            continue
        text, ok = _rendered(block, rt, day, cache)
        parts.append(text)
        report.append({"name": name, "version": block.version, "chars": len(text), "ok": ok})
    return {"version": VERSION, "text": "\n".join(parts), "blocks": report}
