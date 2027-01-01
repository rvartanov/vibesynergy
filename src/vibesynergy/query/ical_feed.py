"""A subscribable iCal feed of the VibeSynergy plan (#132, #229 phase 4).

One feed: the whole season of the current plan, generated on request (RFC 5545):

- every planned session as an all-day event on its day: its name as the title, and in the
  description the sport, the planned duration, the full workout text and, beyond the plan
  horizon, that it is planned but can still change;
- every race and event as an all-day event (an event over several days spans them); an
  event that has a planned session (a RunSynergy training with its workout, a club training
  the plan made a session of: ``workout_id``)
  is that session, with the event's name and start time in its description, and a coaching
  event on a day whose plan has its own "Training geven" session is that session too, so a
  training is never in the calendar twice;
- the week notes, as an all-day event on the week's Monday.

Dates are ``VALUE=DATE`` (floating, no time of day, so no ``VTIMEZONE``): a session has a
day, not a start time. Each event has a stable ``UID`` (from the session's, race's or
week's own id), so a moved session moves in the calendar app and a removed one disappears;
``SEQUENCE`` is its plan version. Text is escaped and lines are folded at 75 octets.

The feed is served by the public app at ``<public_url>/vibesynergy/calendar/<token>.ics``,
where calendar apps can fetch it, like share links. The token is a secret (encrypted in
the secret store, so Settings can show the link again); renewing it makes a new one and the
old link stops working at once. Without a token, or with a wrong one, the answer is a plain
404 that says nothing about the plan.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_model, race_events, races
from vibesynergy.store.schema import plan_session, plan_week

STORE = "ical_feed"
DOC = "feed"
PRODID = "-//VibeSynergy//Plan feed//EN"
DOMAIN = "vibesynergy"
PAST_DAYS = 28  # the feed keeps the last four weeks, so a calendar shows what was planned
LINE_OCTETS = 75
PATH = "/vibesynergy/calendar"
SUFFIX = ".ics"
CACHE_SECONDS = 300  # calendar apps poll; the feed may be five minutes old


# --- the token ---------------------------------------------------------------------------------


def _store(settings: Any) -> SecretStore:
    return SecretStore(settings.secrets_dir, STORE)


def token(settings: Any) -> str | None:
    """The feed's secret, or None while there is no feed."""
    found = _store(settings).get(DOC) or {}
    value = found.get("token") if isinstance(found, dict) else None
    return str(value) if value else None


def renew(settings: Any) -> str:
    """A new secret: the feed's address changes and the old one stops working."""
    value = secrets.token_urlsafe(32)
    _store(settings).set(DOC, {"token": value, "created_at": utc_now().isoformat()})
    return value


def stop(settings: Any) -> None:
    """No feed: every address stops working."""
    _store(settings).delete(DOC)


def matches(settings: Any, given: str | None) -> bool:
    """``given`` is the feed's secret (compared in constant time)."""
    current = token(settings)
    if not current or not given:
        return False
    return hmac.compare_digest(current.encode(), str(given).encode())


def address(settings: Any) -> str | None:
    """The feed's address for a calendar app, on the public address (``[server]
    public_url``), where the public app serves it; None without a feed or that address."""
    current = token(settings)
    base = (getattr(settings, "public_url", None) or "").rstrip("/")
    if not current or not base:
        return None
    return f"{base}{PATH}/{current}{SUFFIX}"


def etag(body: bytes) -> str:
    """A weak ETag of the feed's content, without the DTSTAMP lines (they change each time)."""
    lines = [line for line in body.split(b"\r\n") if not line.startswith(b"DTSTAMP:")]
    return 'W/"' + hashlib.sha256(b"\r\n".join(lines)).hexdigest()[:32] + '"'


# --- RFC 5545 text -----------------------------------------------------------------------------


def escape(text: str) -> str:
    """A TEXT value (RFC 5545 3.3.11): backslash, semicolon, comma and newlines escaped."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\n", "\\n")


def fold(line: str) -> str:
    """One content line folded at 75 octets (RFC 5545 3.1), never inside a UTF-8 character."""
    data = line.encode()
    if len(data) <= LINE_OCTETS:
        return line
    parts: list[str] = []
    current = ""
    size = 0
    limit = LINE_OCTETS
    for char in line:
        width = len(char.encode())
        if size + width > limit:
            parts.append(current)
            current, size = "", 0
            limit = LINE_OCTETS - 1  # a continuation line starts with one space
        current += char
        size += width
    parts.append(current)
    return "\r\n ".join(parts)


def _day(value: date) -> str:
    return value.strftime("%Y%m%d")


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y%m%dT%H%M%SZ")


def uid(kind: str, ident: str) -> str:
    """A stable UID per session, race or week: the same item keeps it when it moves."""
    digest = hashlib.sha256(f"{kind}:{ident}".encode()).hexdigest()[:32]
    return f"{kind}-{digest}@{DOMAIN}"


def _event(
    *,
    ident: str,
    start: date,
    end: date,
    summary: str,
    description: str,
    stamp: str,
    sequence: int = 0,
    categories: str | None = None,
    url: str | None = None,
) -> list[str]:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{ident}",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{_day(start)}",
        f"DTEND;VALUE=DATE:{_day(end)}",
        f"SEQUENCE:{max(0, int(sequence))}",
        f"SUMMARY:{escape(summary)}",
        "TRANSP:TRANSPARENT",
    ]
    if description:
        lines.append(f"DESCRIPTION:{escape(description)}")
    if categories:
        lines.append(f"CATEGORIES:{escape(categories)}")
    if url:
        lines.append(f"URL:{url}")
    lines.append("END:VEVENT")
    return lines


# --- the feed ----------------------------------------------------------------------------------

SPORTS = {
    "run": "Running",
    "ride": "Cycling",
    "swim": "Swimming",
    "walk": "Walking",
    "strength": "Strength",
    "mobility": "Mobility",
    "core": "Core & stability",
}
EVENT_KINDS = {
    "workout": "Workout",
    "camp": "Training camp",
    "tocht": "Challenge",
    "group_training": "Group training",
    "coaching_session": "Coaching a session",
    "holiday": "Holiday",
    "unavailable": "Not available",
    "other": "Other event",
}


def _minutes(seconds: Any) -> str | None:
    try:
        total = round(float(seconds) / 60)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    hours, minutes = divmod(total, 60)
    return f"{hours}:{minutes:02d}" if hours else f"{minutes} min"


def _sessions(engine: Engine, plan_id: str, start: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_session)
                .where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date >= start,
                )
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]


def _weeks(engine: Engine, plan_id: str, start: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_week)
                .where(plan_week.c.plan_id == plan_id, plan_week.c.monday >= start)
                .order_by(plan_week.c.n)
            ).mappings()
        ]


def _absorbed(
    events: list[dict[str, Any]], sessions: list[dict[str, Any]], is_coached: Any
) -> dict[str, list[dict[str, Any]]]:
    """Per planned session id, the events that are the same moment: the events that link it
    (``workout_id``) on its day, and a coaching event on a day without a link whose plan has a
    "Training geven" session of its own. The feed shows these once, as the session."""
    days = {str(s["id"]): s["date"] for s in sessions}
    out: dict[str, list[dict[str, Any]]] = {}
    for e in events:
        if hit := race_events.shown_as(e.get("workout_id"), e["date"], days):
            out.setdefault(hit, []).append(e)
    claimed = set(out)
    for e in events:
        if e.get("event_kind") != "coaching_session" or e.get("workout_id"):
            continue
        for s in sessions:
            if s["date"] == e["date"] and str(s["id"]) not in claimed and is_coached(s):
                out.setdefault(str(s["id"]), []).append(e)
                claimed.add(str(s["id"]))
                break
    return out


def _training_line(event: dict[str, Any]) -> str:
    """The event's name and start time, for the description of the session that stands for it."""
    at = event.get("event_start")
    name = str(event.get("title") or "").strip()
    return f"{name} ({at})" if name and at else name or str(at or "")


def render(
    engine: Engine,
    today: date,
    horizon_end: date,
    *,
    tr: Any,
    portal: str | None = None,
    now: datetime | None = None,
) -> bytes:
    """The feed as one ``VCALENDAR``: the plan's sessions from four weeks ago to the end of
    the season, the races and events, and the week notes. ``portal`` is the app's own
    address (``hosts.canonical_url``) for a link to the day; ``tr`` the athlete's language."""
    from vibesynergy.query import group_training
    from vibesynergy.query.plan import family, plan_core_family

    stamp = _stamp(now or utc_now())
    start = today - timedelta(days=PAST_DAYS)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape(tr('VibeSynergy training plan'))}",
        f"X-WR-CALDESC:{escape(tr('Your training plan from VibeSynergy.'))}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    plan_id = plan_model.current_plan_id(engine)
    base = (portal or "").rstrip("/")
    sessions = _sessions(engine, plan_id, start) if plan_id else []
    events = races.event_rows(engine, start, today=today)
    absorbed = _absorbed(events, sessions, group_training.is_coached)
    if plan_id:
        for s in sessions:
            sport = "core" if plan_core_family(s.get("slot")) else family(s.get("sport")) or ""
            facts = []
            if sport in SPORTS:
                facts.append(tr("Sport: {sport}", sport=tr(SPORTS[sport])))
            if duration := _minutes(s.get("duration_s")):
                facts.append(tr("Planned duration: {duration}", duration=duration))
            if s["date"] > horizon_end:
                facts.append(tr("Planned, can still change."))
            text = plan_model.session_text(s).strip()
            for e in absorbed.get(str(s["id"]), []):
                facts.append(_training_line(e))
            description = "\n".join(facts) + (f"\n\n{text}" if text else "")
            lines += _event(
                ident=uid("session", str(s["id"])),
                start=s["date"],
                end=s["date"] + timedelta(days=1),
                summary=s.get("name") or tr(SPORTS.get(sport, "Training")),
                description=description,
                stamp=stamp,
                sequence=int(s.get("version") or 0),
                categories=tr(SPORTS[sport]) if sport in SPORTS else None,
                url=f"{base}/#/schedule?date={s['date'].isoformat()}" if base else None,
            )
        for w in _weeks(engine, plan_id, start):
            note = (w.get("note") or "").strip()
            if not note:
                continue
            lines += _event(
                ident=uid("week", f"{plan_id}:{w['n']}"),
                start=w["monday"],
                end=w["monday"] + timedelta(days=1),
                summary=plan_model.week_title(w),
                description=note,
                stamp=stamp,
                sequence=int(w.get("version") or 0),
            )
    for r in races.rows(engine, today, since=start):
        priority = r.get("priority")
        summary = r["title"] if not priority else f"{r['title']} ({priority})"
        lines += _event(
            ident=uid("race", str(r["race_id"])),
            start=r["date"],
            end=r["date"] + timedelta(days=1),
            summary=summary,
            description=tr("Race") + (f" ({priority})" if priority else ""),
            stamp=stamp,
            categories=tr("Race"),
        )
    taken = {id(e) for found in absorbed.values() for e in found}
    for e in events:
        if id(e) in taken:
            continue
        end = date.fromisoformat(e["extra"]["end"])
        kind = e.get("event_kind") or "other"
        lines += _event(
            ident=uid("event", str(e["source_id"])),
            start=e["date"],
            end=end,
            summary=e["title"],
            description=tr(EVENT_KINDS.get(kind, "Other event")),
            stamp=stamp,
        )
    lines.append("END:VCALENDAR")
    return ("\r\n".join(fold(line) for line in lines) + "\r\n").encode()
