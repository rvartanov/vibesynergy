"""RunSynergy trainings become events with their workout (#425).

Builds on what the RunSynergy link already reads (``sources.runsynergy``: the calendar link
and the MCP link merged into ``planned_item`` rows of kind ``group_training``, without
duplicates) and on the trainer workout format (``group_training``). After every RunSynergy
sync, and when the roles are saved, ``reconcile`` brings the events in line:

* **Roles.** Only the roles ticked in the link settings (``runsynergy.roles``) bring
  trainings in: a training he gives (``coach``, also assistant) becomes a
  ``coaching_session`` event with the trainer workout, one he joins as a runner (``athlete``)
  a ``group_training`` event with the group's training. Never chosen: nothing happens here
  (the older workout proposals of ``group_training`` stay).
* **One-off or weekly.** Trainings of one role and running group on the same weekday are one
  weekly series (``race_series``) once there are two of them; a single training on another
  day (a substitute turn) is a one-off event. A date with another start time than its series
  is a one-off of its own and a skipped date of the series. Each event is written through
  ``race_events`` like any other, so it is a visible change with undo and comment.
* **Never twice.** Both routes report the same training once (``wanted``). A hand-made event
  of the same kind on that date is linked instead of adding a second one (a hand-made weekly
  series on that weekday too); it is never converted.
* **Its workout.** The event carries a workout (``session``): the placeholder (kind and
  minutes) until the group schedule has content for that day, which is never sent to a
  watch. With content, the workout is written as a planned session on that day of the plan
  VibeSynergy leads; a "Training geven" session already there takes it, as adopting did.
* **Changes.** A change or cancellation in RunSynergy updates or removes the event and its
  workout. What he changed by hand stays: every field remembers what RunSynergy last said
  (``seen``), and a field that differs from it was changed by hand and is left alone; a
  workout he edited, skipped or removed is never written again, and an event he deleted is
  never brought back.
* **No rebuild.** Nothing here asks the plan builder or the AI coach to replan: the event's
  kind decides what it does to the plan (``race_events.effect``).

The link to RunSynergy is kept in ``calendar_item.links["runsynergy"]``: the training
(``key``) or the weekly series (``series``), the running group, the role, ``seen``, the
skipped dates the sync set (``exdates``) and per date the workout it wrote (``dates``); the
date's workout link itself is ``workout_id`` (``race_events.link_workout``, #424 phase d1).
Read only towards RunSynergy: nothing is ever sent back.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select, update

from vibesynergy.query import (
    event_gone,
    group_training,
    plan,
    plan_lint,
    race_events,
    race_series,
    runsynergy,
)
from vibesynergy.store.schema import calendar_item, plan_session, planned_item

log = logging.getLogger(__name__)

LINK = "runsynergy"  # the key in calendar_item.links
AUTHOR = "runsynergy"
ORIGIN = "runsynergy"
KIND = {"coach": "coaching_session", "runner": "group_training"}
SETTING = {"coach": "coach", "athlete": "runner"}  # a ticked role → the role of a training
NAME = {"coach": "Training geven", "runner": "Groepstraining"}
SPORT = "run"
PLAN_SPORT = "Run"
# The trainer format's own parts, for a training whose minutes RunSynergy does not give.
DEFAULT_MINUTES = (
    group_training.DEFAULT_WARMUP_MIN
    + group_training.DEFAULT_CORE_MIN
    + group_training.DEFAULT_COOLDOWN_MIN
)
SERIES_FROM = 2  # trainings on one weekday that make a weekly series
REASON_ADD = "Training uit RunSynergy"
REASON_LINK = "Gekoppeld aan de training in RunSynergy"
REASON_CHANGE = "Training gewijzigd in RunSynergy"
REASON_CANCEL = "Training afgelast in RunSynergy"
REASON_GONE = "Training staat niet meer in RunSynergy"
REASON_WORKOUT = "Groepsschema uit RunSynergy"
# The same reasons in English, for an athlete who chose English (#273).
REASONS_EN = {
    REASON_ADD: "Training from RunSynergy",
    REASON_LINK: "Linked to the training in RunSynergy",
    REASON_CHANGE: "Training changed in RunSynergy",
    REASON_CANCEL: "Training cancelled in RunSynergy",
    REASON_GONE: "Training is no longer in RunSynergy",
    REASON_WORKOUT: "Group schedule from RunSynergy",
}


def reason(text: str, language: str) -> str:
    """A reason in the athlete's language: Dutch as written, else English."""
    return REASONS_EN.get(text, text) if language == "en" else text


ONE_OFF_FIELDS = ("name", "date", "start_time", "duration_min", "session", "url")
SERIES_FIELDS = ("name", "start_time", "duration_min", "session", "until")


@dataclass(frozen=True)
class Training:
    """One RunSynergy training as the events see it."""

    key: str
    day: date
    start: str | None
    club: str
    role: str  # coach | runner
    cancelled: bool
    extra: dict[str, Any]
    via: str

    @property
    def club_key(self) -> str:
        return " ".join(self.club.casefold().split())

    @property
    def kind(self) -> str:
        return KIND[self.role]

    @property
    def name(self) -> str:
        return " ".join(f"{NAME[self.role]} {self.club}".split())

    @property
    def series_key(self) -> str:
        return f"{self.role}|{self.club_key}|{race_series.WEEKDAYS[self.day.weekday()]}"

    @property
    def minutes(self) -> int:
        return group_training.minutes_of(self.extra) or DEFAULT_MINUTES

    def workout(self, easy: group_training.Easy | None = None, language: str = "nl") -> str | None:
        """The workout text once the group schedule has content; None before that."""
        if not group_training.has_content(self.extra):
            return None
        if self.role == "coach":
            return group_training.build(self.extra, easy, language)[0]
        return group_training.build_runner(self.extra, easy, language)


# Reading -------------------------------------------------------------------------------------


def wanted(engine: Engine, chosen: set[str], today: date) -> list[Training]:
    """The group trainings from today on of the ticked roles, one per training: when both
    the calendar link and the MCP link report it (same role, group and day, and the same or
    an unknown start time), the calendar link's wins."""
    roles = {SETTING[r] for r in chosen if r in SETTING}
    with engine.connect() as conn:
        rows = conn.execute(
            select(planned_item).where(
                planned_item.c.source == runsynergy.SOURCE,
                planned_item.c.kind == "group_training",
                planned_item.c.date >= today,
            )
        ).mappings()
        found = []
        for r in rows:
            extra = dict(r["extra"] or {})
            if str(extra.get("soort") or "groep") != "groep":
                continue  # a test or a race is no training to join or give
            role = runsynergy.role_of(extra)
            if role not in roles:
                continue
            found.append(
                Training(
                    key=str(r["source_id"]),
                    day=r["date"],
                    start=str(extra["start"])[:5] if extra.get("start") else None,
                    club=str(extra.get("club") or ""),
                    role=role,
                    cancelled=bool(extra.get("cancelled")),
                    extra=extra,
                    via="mcp" if extra.get("via") == "mcp" else "calendar_link",
                )
            )
    found.sort(key=lambda t: (t.via == "mcp", t.key))
    kept: list[Training] = []
    for t in found:
        if any(
            o.role == t.role
            and o.club_key == t.club_key
            and o.day == t.day
            and (o.start is None or t.start is None or o.start == t.start)
            for o in kept
        ):
            continue
        kept.append(t)
    return sorted(kept, key=lambda t: (t.day, t.start or "", t.key))


def dropped(engine: Engine, start: date, end: date) -> set[tuple[str, str, str]]:
    """The trainings from ``start`` to ``end`` he took out of the plan by hand, as ``(role,
    club key, ISO date)``: a deleted one-off event, a deleted weekly series (from its first
    date on) and a date he skipped himself (``exdates`` the sync did not set). A deleted row
    of one date is not one: it gives the date back to its series. What the sync removed
    itself (cancelled or gone in RunSynergy) is not in it. The link's own lists leave these
    out, so they follow the plan (#789)."""
    out: set[tuple[str, str, str]] = set()
    for r in _rows(engine):
        info = link_of(r) or {}
        role, club = str(info.get("role") or ""), str(info.get("club") or "")
        if not role or info.get("removed"):
            continue
        rule = r.get("repeat") or {}
        if info.get("series") is not None and rule:
            mine = {d for d in rule.get("exdates") or [] if d not in (info.get("exdates") or [])}
            out |= {(role, club, d) for d in mine}
            if r["deleted_at"] is not None:
                every = race_series.dates({**rule, "exdates": []}, r["date"], start, end)
                out |= {(role, club, d.isoformat()) for d in every}
        elif r["deleted_at"] is not None and info.get("key") is not None:
            out.add((role, club, r["date"].isoformat()))
    return out


def _horizon(engine: Engine) -> date | None:
    """The last day RunSynergy gave any training for: beyond it nothing is known."""
    with engine.connect() as conn:
        return conn.execute(
            select(planned_item.c.date)
            .where(planned_item.c.source == runsynergy.SOURCE)
            .order_by(planned_item.c.date.desc())
            .limit(1)
        ).scalar()


def link_of(row: dict[str, Any]) -> dict[str, Any] | None:
    found = (row.get("links") or {}).get(LINK)
    return dict(found) if isinstance(found, dict) else None


def _rows(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(calendar_item).order_by(calendar_item.c.id)).mappings()
        ]


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _plain(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    out = {f: _iso(row.get(f)) for f in fields if f != "until"}
    if "until" in fields:
        out["until"] = (row.get("repeat") or {}).get("until")
    if out.get("session"):
        out["session"] = {k: out["session"].get(k) for k in ("sport", "duration_min")}
    return out


def _patch(
    current: dict[str, Any], seen: dict[str, Any], new: dict[str, Any], fields: tuple[str, ...]
) -> dict[str, Any]:
    """What RunSynergy changed since it was last seen, in the fields he did not change by
    hand (the event still holds what RunSynergy said before)."""
    return {
        f: new.get(f) for f in fields if new.get(f) != seen.get(f) and current.get(f) == seen.get(f)
    }


def _set_link(engine: Engine, ident: str, info: dict[str, Any] | None) -> None:
    """Store the bookkeeping of the link (not a change of the event: no undo entry), and the
    workout links of its dates (#424 phase d1): a date whose workout the sync wrote, or
    found made by hand, links that session; a date it took its workout from again no longer
    links it."""
    with engine.begin() as conn:
        row = conn.execute(
            select(calendar_item.c.links, calendar_item.c.repeat, calendar_item.c.date).where(
                calendar_item.c.id == ident
            )
        ).first()
        if row is None:
            return
        links = dict(row.links or {})
        before = _workouts(links.get(LINK))
        if info is None:
            links.pop(LINK, None)
        else:
            links[LINK] = info
        conn.execute(update(calendar_item).where(calendar_item.c.id == ident).values(links=links))
        now = _workouts(info)
        for iso in sorted(set(before) | set(now)):
            if now.get(iso) == before.get(iso):
                continue
            target = (
                race_series.occurrence_id(ident, date.fromisoformat(iso)) if row.repeat else ident
            )
            if not row.repeat and iso != row.date.isoformat():
                continue  # a one-off links only the workout of its own date
            if now.get(iso) is None and _linked_to(conn, target) != before.get(iso):
                continue  # linked to another workout since: not the sync's to undo
            race_events.link_workout(conn, target, now.get(iso))


def _workouts(info: dict[str, Any] | None) -> dict[str, str]:
    """The sessions the bookkeeping names per date: written by the sync, or his own."""
    return {
        iso: str(state["session_id"])
        for iso, state in ((info or {}).get("dates") or {}).items()
        if isinstance(state, dict) and state.get("session_id")
    }


def _linked_to(conn: Any, ident: str) -> str | None:
    found = race_events.get_on(conn, ident)
    return str(found["workout_id"]) if found and found.get("workout_id") else None


def _session(t: Training) -> dict[str, Any]:
    return {"sport": SPORT, "duration_min": t.minutes}


def _one_off_values(t: Training) -> dict[str, Any]:
    return {
        "name": t.name,
        "date": t.day.isoformat(),
        "start_time": t.start,
        "duration_min": t.minutes,
        "session": _session(t),
        "url": t.extra.get("url") if str(t.extra.get("url") or "").startswith("http") else None,
    }


# The workout of one date ----------------------------------------------------------------------


def _plan_session(engine: Engine, ident: str) -> dict[str, Any] | None:
    with engine.connect() as conn:
        found = conn.execute(select(plan_session).where(plan_session.c.id == ident)).mappings()
        row = found.first()
    return dict(row) if row else None


def _day_sessions(engine: Engine, plan_id: str, day: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.date == day,
                plan_session.c.status == "planned",
            )
        ).mappings()
        return [dict(r) for r in rows]


def _session_name(t: Training) -> str:
    return f"{t.name} {t.minutes}'"


def _free_slot(engine: Engine, day: date) -> str:
    with engine.connect() as conn:
        taken = {
            r.slot
            for r in conn.execute(select(plan_session.c.slot).where(plan_session.c.date == day))
        }
    return next(s for s in ("event", *(f"event-{n}" for n in range(2, 20))) if s not in taken)


def _fill(
    engine: Engine,
    info: dict[str, Any],
    t: Training,
    plan_id: str | None,
    language: str = "nl",
) -> bool:
    """Write the training's workout for its date, or bring it up to date. Returns whether
    the link's bookkeeping changed. Nothing before the content is there (the placeholder),
    nothing without a plan VibeSynergy leads, and never over his own hand."""
    from vibesynergy.query import plan_model

    text = t.workout(group_training.easy_check(engine), language)
    if text is None or plan_id is None:
        return False
    dates = info.setdefault("dates", {})
    iso = t.day.isoformat()
    state = dates.get(iso)
    if state is not None:
        if state.get("off"):
            return False
        current = _plan_session(engine, str(state.get("session_id")))
        if (
            current is None
            or current["status"] != "planned"
            or not group_training.same_text(group_training.session_text(current), state["text"])
        ):
            # He changed, skipped or removed it: it stays his. One he changed is still the
            # date's workout (#424 phase d1).
            dates[iso] = {"off": True}
            if current is not None and current["status"] == "planned":
                dates[iso]["session_id"] = current["id"]
            return True
        if group_training.same_text(text, state["text"]):
            return False
        name = current["name"] if state.get("taken") else _session_name(t)
        if state.get("taken"):
            name = plan_lint.with_minutes(name or "", round(t.minutes))
        plan_model.set_session(
            engine,
            session_id=current["id"],
            day=t.day,
            name=name or _session_name(t),
            sport=current["sport"],
            description=text,
            reason=reason(REASON_WORKOUT, language),
            author=AUTHOR,
            plan_id=current["plan_id"],
            slot=current["slot"],
            template=plan_model.fixed_stamp(engine, current["id"]),
        )
        state["text"] = text
        return True
    sessions = _day_sessions(engine, plan_id, t.day)
    coached = [s for s in sessions if t.role == "coach" and group_training.is_coached(s)]
    if coached:
        # The plan's own "Training geven" moment takes the workout, as adopting did.
        target = coached[0]
        plan_model.set_session(
            engine,
            session_id=target["id"],
            day=t.day,
            name=plan_lint.with_minutes(target["name"] or "", t.minutes),
            sport=target["sport"],
            description=text,
            reason=reason(REASON_WORKOUT, language),
            author=AUTHOR,
            plan_id=plan_id,
            slot=target["slot"],
            template=plan_model.fixed_stamp(engine, target["id"]),
        )
        dates[iso] = {"session_id": target["id"], "text": text, "taken": True}
        return True
    family = plan.family(PLAN_SPORT)
    for s in sessions:
        workout = s.get("workout") or {}
        if workout.get("template") or workout.get("origin") == plan_model.CONCEPT:
            continue
        if (plan.family(s["sport"]) or (s["sport"] or "").lower()) == family:
            # He made the workout himself: it stays his, and it is this date's workout.
            dates[iso] = {"off": True, "session_id": s["id"]}
            return True
    done = plan_model.set_session(
        engine,
        session_id=None,
        day=t.day,
        name=_session_name(t),
        sport=PLAN_SPORT,
        description=text,
        reason=reason(REASON_WORKOUT, language),
        author=AUTHOR,
        plan_id=plan_id,
        slot=_free_slot(engine, t.day),
    )
    dates[iso] = {"session_id": done["session_id"], "text": text}
    return True


def _unfill(
    engine: Engine, info: dict[str, Any], day: date, reason: str, *, skip: bool = True
) -> bool:
    """Take the workout the sync wrote for ``day`` out of the plan (a skip, which he can
    put back), unless he changed it. With ``skip`` False only the bookkeeping goes: the
    event is gone, and ``event_gone.sync`` takes its sessions out as one revision (#751).
    Returns whether the bookkeeping changed."""
    from vibesynergy.query import plan_model

    state = (info.get("dates") or {}).pop(day.isoformat(), None)
    if state is None:
        return False
    if not skip or state.get("off") or not state.get("session_id"):
        return True
    current = _plan_session(engine, str(state["session_id"]))
    if (
        current is not None
        and current["status"] == "planned"
        and group_training.same_text(group_training.session_text(current), state["text"])
    ):
        plan_model.skip_session(
            engine,
            session_id=current["id"],
            reason=reason,
            author=AUTHOR,
            plan_id=current["plan_id"],
        )
    return True


# Writing events -------------------------------------------------------------------------------


class _Run:
    """One reconcile: what is there, what it did."""

    def __init__(self, engine: Engine, today: date, language: str = "nl") -> None:
        from vibesynergy.query import plan_model

        self.engine = engine
        self.language = language
        self.today = today
        self.plan_id = plan_model.leading_plan(engine)
        self.done: Counter[str] = Counter()
        self.rows = _rows(engine)

    def refresh(self) -> None:
        self.rows = _rows(self.engine)

    def row(self, ident: str) -> dict[str, Any]:
        return next(r for r in self.rows if r["id"] == ident)

    def linked(self) -> list[dict[str, Any]]:
        return [r for r in self.rows if link_of(r) is not None]

    def hand_made(self, kind: str, day: date) -> tuple[str, dict[str, Any]] | None:
        """A live event of ``kind`` on ``day`` that is not linked to RunSynergy: ``one``
        (a single event, or a date of a series changed on its own) or ``series`` (a date of
        a weekly event)."""
        live = [r for r in self.rows if r["deleted_at"] is None and link_of(r) is None]
        for r in race_series.expand(live, day, day, self.today):
            if (r.get("kind") or "") != kind or not r["date"] <= day <= (
                r.get("end_date") or r["date"]
            ):
                continue
            if r.get("series_id") and not r.get("changed"):
                series = next((s for s in live if s["id"] == r["series_id"]), None)
                if series is not None:
                    return "series", series
                continue
            own = next((s for s in live if s["id"] == r["id"]), None)
            if own is not None:
                return "one", own
        return None

    def add(self, values: dict[str, Any], kind: str, info: dict[str, Any]) -> str | None:
        try:
            out = race_events.add(
                self.engine,
                {**values, "kind": kind, "sport": SPORT},
                reason=reason(REASON_ADD, self.language),
                author=AUTHOR,
                expect="event",
                origin=ORIGIN,
            )
        except race_events.RaceError as exc:
            same = exc.values.get("id") if exc.code == "duplicate" else None
            if not same:
                log.warning("RunSynergy event not added: %s", exc)
                return None
            self.refresh()
            if link_of(self.row(str(same))) is not None:
                return None  # already linked to another training of RunSynergy
            _set_link(self.engine, str(same), info)
            self.done["linked"] += 1
            self.refresh()
            return str(same)
        ident = str(out["race"]["id"])
        _set_link(self.engine, ident, info)
        self.done["added"] += 1
        self.refresh()
        return ident

    def change(self, ident: str, values: dict[str, Any], reason: str) -> None:
        if not values:
            return
        try:
            out = race_events.change(self.engine, ident, values, reason=reason, author=AUTHOR)
        except race_events.RaceError as exc:
            log.warning("RunSynergy event %s not changed: %s", ident, exc)
            return
        if out.get("changed"):
            self.done["changed"] += 1
        self.refresh()

    def remove(self, row: dict[str, Any], info: dict[str, Any], reason: str) -> None:
        """Remove a one-off event the sync made or linked, with its workout. A hand-made
        event that was linked loses only the link and the workout the sync wrote."""
        gone = row.get("origin") == ORIGIN
        for iso in list(info.get("dates") or {}):
            _unfill(self.engine, info, date.fromisoformat(iso), reason, skip=not gone)
        if gone:
            try:
                race_events.delete(self.engine, row["id"], reason=reason, author=AUTHOR)
            except race_events.RaceError as exc:
                log.warning("RunSynergy event %s not removed: %s", row["id"], exc)
                return
            _set_link(self.engine, row["id"], {**info, "removed": True})
        else:
            _set_link(self.engine, row["id"], None)
        self.done["removed"] += 1
        self.refresh()


def _one_off(run: _Run, t: Training, by_key: dict[str, dict[str, Any]]) -> str | None:
    """Bring one training that is no part of a series in: its event and its workout.
    ``by_key``: the linked events by the training they stand for."""
    row = by_key.get(t.key)
    if row is None:
        row = next(
            (
                r
                for r in run.linked()
                if r["deleted_at"] is None
                and not r.get("repeat")
                and (info := link_of(r) or {}).get("key") is not None
                and info.get("role") == t.role
                and info.get("club") == t.club_key
                and r["date"] == t.day
            ),
            None,
        )
    if row is not None and row["deleted_at"] is not None:
        if (link_of(row) or {}).get("removed") and not t.cancelled:
            row = None  # removed by the sync before: back as a new event
        else:
            return row["id"]  # he deleted it: it stays deleted
    if t.cancelled:
        if row is not None:
            run.remove(row, link_of(row) or {}, reason(REASON_CANCEL, run.language))
        return row["id"] if row is not None else None
    new = _one_off_values(t)
    if row is None:
        found = run.hand_made(t.kind, t.day)
        if found is not None and found[0] == "series":
            return None  # his own weekly event has this date already
        if found is not None:
            # His own event of this kind on this day: link it, never a second one. What he
            # left empty is filled in; what he filled in stays his.
            own = found[1]
            blanks = {
                k: new[k]
                for k in ("start_time", "duration_min", "session")
                if own.get(k) in (None, "") and new[k] is not None
            }
            info = {
                "key": t.key,
                "club": t.club_key,
                "role": t.role,
                "seen": new,
                "dates": {},
            }
            run.change(own["id"], blanks, reason(REASON_LINK, run.language))
            _set_link(run.engine, own["id"], info)
            run.done["linked"] += 1
            run.refresh()
            row = run.row(own["id"])
        else:
            info = {"key": t.key, "club": t.club_key, "role": t.role, "seen": new, "dates": {}}
            ident = run.add(new, t.kind, info)
            if ident is None:
                return None
            row = run.row(ident)
    else:
        info = link_of(row) or {}
        patch = _patch(_plain(row, ONE_OFF_FIELDS), info.get("seen") or {}, new, ONE_OFF_FIELDS)
        moved = patch.get("date")
        if moved and info.get("dates"):
            for iso in list(info["dates"]):
                _unfill(
                    run.engine, info, date.fromisoformat(iso), reason(REASON_CHANGE, run.language)
                )
        run.change(row["id"], patch, reason(REASON_CHANGE, run.language))
        info.update(key=t.key, seen=new)
        _set_link(run.engine, row["id"], info)
        run.refresh()
        row = run.row(row["id"])
    info = link_of(row) or {}
    if row["date"] == t.day and _fill(run.engine, info, t, run.plan_id, run.language):
        _set_link(run.engine, row["id"], info)
        run.done["workouts"] += 1
        run.refresh()
    return row["id"]


def _linked_one_off(run: _Run, t: Training) -> dict[str, Any] | None:
    """The single event linked to this training: by its key, or the same role, group and
    day. A deleted one counts (he deleted it), one the sync removed does not."""
    for r in run.linked():
        info = link_of(r) or {}
        if r.get("repeat") or info.get("key") is None or info.get("removed"):
            continue
        if info["key"] == t.key or (
            info.get("role") == t.role and info.get("club") == t.club_key and r["date"] == t.day
        ):
            return r
    return None


def _series_start(group: list[Training]) -> str | None:
    starts = Counter(t.start for t in group if t.start)
    return starts.most_common(1)[0][0] if starts else None


def _ended(row: dict[str, Any]) -> bool:
    """Whether the sync ended this series because RunSynergy no longer gave it, and it still
    ends there (the athlete did not undo it)."""
    until = (link_of(row) or {}).get("ended")
    return until is not None and (row.get("repeat") or {}).get("until") == until


def _standing(run: _Run) -> list[dict[str, Any]]:
    """The linked weekly series, without those the sync itself removed or ended because
    RunSynergy no longer gave them: when such a series comes back, it is a new one."""
    return [
        r
        for r in run.linked()
        if r.get("repeat")
        and (info := link_of(r) or {}).get("series") is not None
        and not info.get("removed")
        and not _ended(r)
    ]


def _series(run: _Run, key: str, group: list[Training], ends: date | None) -> set[str]:
    """Bring one weekly series in. Returns the ids of the events it used (one-offs too)."""
    used: set[str] = set()
    found = next((r for r in _standing(run) if (link_of(r) or {})["series"] == key), None)
    if found is not None and found["deleted_at"] is not None:
        return used  # he deleted the series: none of its dates comes back
    start = _series_start(group)
    first = group[0]
    day_code = race_series.WEEKDAYS[first.day.weekday()]
    own_dates: dict[date, Training] = {}
    series_dates: list[Training] = []
    own: dict[str, Any] | None = None
    for t in group:
        if t.start and start and t.start != start and not t.cancelled:
            own_dates[t.day] = t  # another time this week: its own event
        else:
            series_dates.append(t)
    if found is None:
        # His own weekly event of this kind on this weekday: link it.
        own = next(
            (
                r
                for r in run.rows
                if r["deleted_at"] is None
                and link_of(r) is None
                and race_series.is_series(r)
                and r.get("kind") == first.kind
                and (r.get("repeat") or {}).get("byday") == [day_code]
                and race_series.dates(
                    r["repeat"], r["date"], first.day, first.day + timedelta(days=6)
                )
            ),
            None,
        )
    # A date that has an event of its own (linked before, or his own single event of this
    # kind on that day) stays that event: the series skips it, never two.
    for t in series_dates:
        hand = run.hand_made(t.kind, t.day) if own is None else None
        if _linked_one_off(run, t) is not None or (hand is not None and hand[0] == "one"):
            own_dates[t.day] = t
    series_dates = [t for t in series_dates if t.day not in own_dates]
    active = [t for t in series_dates if not t.cancelled]
    minutes = Counter(t.minutes for t in active).most_common(1)
    duration = minutes[0][0] if minutes else first.minutes
    new = {
        "name": first.name,
        "start_time": start,
        "duration_min": duration,
        "session": {"sport": SPORT, "duration_min": duration},
        "until": ends.isoformat() if ends else None,
    }
    if found is None and own is not None:
        blanks = {
            k: new[k]
            for k in ("start_time", "duration_min", "session")
            if own.get(k) in (None, "") and new[k] is not None
        }
        run.change(own["id"], blanks, reason(REASON_LINK, run.language))
        info = {"series": key, "club": first.club_key, "role": first.role, "seen": new}
        _set_link(run.engine, own["id"], info)
        run.done["linked"] += 1
        run.refresh()
        found = run.row(own["id"])
    elif found is None:
        if not active:
            return used | _own_dates(run, own_dates)  # every date of the series cancelled
        rule = {"freq": race_series.FREQ, "interval": 1, "byday": [day_code], "until": new["until"]}
        values = {k: v for k, v in new.items() if k != "until"}
        values.update(date=active[0].day.isoformat(), repeat=rule)
        info = {"series": key, "club": first.club_key, "role": first.role, "seen": new}
        ident = run.add(values, first.kind, info)
        if ident is None:
            return used | _own_dates(run, own_dates)
        found = run.row(ident)
    else:
        info = link_of(found) or {}
        patch = _patch(_plain(found, SERIES_FIELDS), info.get("seen") or {}, new, SERIES_FIELDS)
        if "until" in patch:
            patch["repeat"] = {**(found.get("repeat") or {}), "until": patch.pop("until")}
        run.change(found["id"], patch, reason(REASON_CHANGE, run.language))
        info["seen"] = new
        _set_link(run.engine, found["id"], info)
        run.refresh()
        found = run.row(found["id"])
    used.add(found["id"])
    info = link_of(found) or {}
    # Dates of the rule without an active training of the series, up to the last one
    # RunSynergy gave: skipped. His own skipped dates stay.
    rule = dict(found.get("repeat") or {})
    last = max(t.day for t in group)
    from_day = max(run.today, found["date"])
    active_days = {t.day for t in active}
    synced = sorted(
        d.isoformat()
        for d in race_series.dates(rule, found["date"], from_day, last)
        if d not in active_days
    )
    before = set(info.get("exdates") or [])
    mine = {d for d in rule.get("exdates") or [] if d not in before}
    exdates = sorted(mine | set(synced) | {d for d in before if d < from_day.isoformat()})
    if exdates != sorted(rule.get("exdates") or []):
        run.change(
            found["id"],
            {"repeat": {**rule, "exdates": exdates}},
            reason(REASON_CHANGE, run.language),
        )
    info["exdates"] = synced
    for t in series_dates:
        if t.cancelled or t.day.isoformat() in mine:
            if _unfill(run.engine, info, t.day, reason(REASON_CANCEL, run.language), skip=False):
                run.done["workouts"] += 1
        elif _fill(run.engine, info, t, run.plan_id, run.language):
            run.done["workouts"] += 1
    _set_link(run.engine, found["id"], info)
    run.refresh()
    return used | _own_dates(run, own_dates)


def _own_dates(run: _Run, own_dates: dict[date, Training]) -> set[str]:
    """The dates of a series that are an event of their own (his hand-made event, another
    start time): each a one-off."""
    by_key = _by_key(run)
    return {i for t in own_dates.values() if (i := _one_off(run, t, by_key)) is not None}


def _by_key(run: _Run) -> dict[str, dict[str, Any]]:
    """The linked single events by the training they stand for; a live one wins over one
    deleted before (a training cancelled and back again)."""
    out: dict[str, dict[str, Any]] = {}
    for r in run.linked():
        key = (link_of(r) or {}).get("key")
        if key is not None and (str(key) not in out or r["deleted_at"] is None):
            out[str(key)] = r
    return out


def _ends(group: list[Training], everything: list[Training]) -> date | None:
    """A series ends at its last date when its group trains on in RunSynergy after it
    (later trainings of the same group and role, on other days), else it runs on."""
    last = max(t.day for t in group)
    first = group[0]
    later = [
        t
        for t in everything
        if t.role == first.role
        and t.club_key == first.club_key
        and t.day > last + timedelta(days=7)
    ]
    return last if later else None


def reconcile(engine: Engine, today: date, settings: Any = None) -> dict[str, int]:
    """Bring the events in line with RunSynergy (see the module). Returns what it did:
    ``added``, ``linked``, ``changed``, ``removed`` and ``workouts``."""
    chosen = runsynergy.roles(engine)
    if chosen is None:
        return {}
    from vibesynergy.query import kb_language

    language = kb_language.resolve_language(settings) if settings is not None else "nl"
    run = _Run(engine, today, language)
    trainings = wanted(engine, chosen, today)
    groups: dict[str, list[Training]] = {}
    for t in trainings:
        groups.setdefault(t.series_key, []).append(t)
    linked_series = {(link_of(r) or {})["series"] for r in _standing(run)}
    used: set[str] = set()
    keys_done: set[str] = set()
    for key, group in groups.items():
        if key in linked_series or len(group) >= SERIES_FROM:
            used |= _series(run, key, group, _ends(group, trainings))
            keys_done.add(key)
    by_key = _by_key(run)
    for key, group in groups.items():
        if key in keys_done:
            continue
        for t in group:
            if (ident := _one_off(run, t, by_key)) is not None:
                used.add(ident)
    _gone(run, chosen, trainings, used)
    # The sessions of events that are gone leave the plan as one revision (#751).
    if event_gone.sync(engine, today, settings=settings)["revision"]:
        run.done["workouts"] += 1
    return dict(run.done)


def _gone(run: _Run, chosen: set[str], trainings: list[Training], used: set[str]) -> None:
    """Events of trainings RunSynergy no longer gives (or of a role no longer ticked), from
    today on: a one-off goes, a series ends the day before today. An event he made himself
    stays, without the link."""
    horizon = _horizon(run.engine)
    roles = {SETTING[r] for r in chosen if r in SETTING}
    keys = {t.series_key for t in trainings}
    for row in run.linked():
        info = link_of(row) or {}
        if row["deleted_at"] is not None or row["id"] in used or info.get("removed"):
            continue
        if _ended(row):
            continue
        ticked = info.get("role") in roles
        if row.get("repeat"):
            if ticked and info.get("series") in keys:
                continue
            if ticked and (horizon is None or horizon < run.today + timedelta(days=7)):
                continue  # RunSynergy gave too little ahead to tell
            # The series ends first: a date that no longer exists keeps its workout link, and
            # by that link ``event_gone.sync`` finds the sessions to take out.
            if row["date"] >= run.today or row.get("origin") != ORIGIN:
                # His own weekly event goes on without the link; only what the sync wrote for
                # the coming dates goes.
                dates = info.get("dates") or {}
                info["dates"] = {d: v for d, v in dates.items() if d >= run.today.isoformat()}
                if row.get("origin") != ORIGIN:
                    skipped = set(info.get("exdates") or [])  # the dates the sync skipped
                    kept = [d for d in row["repeat"].get("exdates") or [] if d not in skipped]
                    values = {"repeat": {**row["repeat"], "exdates": kept}}
                    run.change(row["id"], values, reason(REASON_GONE, run.language))
                run.remove(run.row(row["id"]), info, reason(REASON_GONE, run.language))
                continue
            rule = {**row["repeat"], "until": (run.today - timedelta(days=1)).isoformat()}
            run.change(row["id"], {"repeat": rule}, reason(REASON_GONE, run.language))
            for iso in list(info.get("dates") or {}):
                if iso >= run.today.isoformat():
                    _unfill(
                        run.engine,
                        info,
                        date.fromisoformat(iso),
                        reason(REASON_GONE, run.language),
                        skip=False,
                    )
            _set_link(run.engine, row["id"], {**info, "ended": rule["until"]})
            run.refresh()
            continue
        if row["date"] < run.today:
            continue
        if ticked and (horizon is None or row["date"] > horizon):
            continue  # beyond what RunSynergy gives: unknown, not gone
        run.remove(row, info, reason(REASON_GONE, run.language))
