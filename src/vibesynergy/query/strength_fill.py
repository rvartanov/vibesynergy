"""No strength session in the plan without its weights (#963).

A session of the coming ``plan_weeks`` weeks (the knowledge-base article
``strength-load-method``) gets ``weight=`` and ``src=`` on every loaded exercise line that has
no weight, by the article's decision order (``strength_load``). Without usable history the line
says how heavy it should feel. A weight the athlete or an AI coach wrote is never touched.

``plan_model.session_row`` fills each session as it is written; ``refresh`` does the sessions
that come within those weeks later, and works the filled weights out again after a done session.
The session remembers its filled lines (``workout.filled``: ``was`` and ``now``), so ``unfilled``
gives the text as it was written: a filled weight never makes a session look changed by hand.
"""

from __future__ import annotations

import logging
import shlex
import threading
import weakref
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.engine import Engine

from vibesynergy.query import exercise_time, garmin_strength, strength_load
from vibesynergy.store.schema import (
    activity,
    activity_effort,
    coach_decision_log,
    plan,
    plan_revision,
    plan_session,
    plan_version,
    strength_baseline,
)

log = logging.getLogger(__name__)

KEY = "filled"  # ``workout.filled``: the lines VibeSynergy filled in
AUTHOR = "VibeSynergy"
REASON = "Strength weights filled in from your last sessions: {sessions}"
TIME_REASON = "Planned time set to what the exercises take: {sessions}"
FILL_REASON = "Exercise sessions filled up to their planned time: {sessions}"
# The sports whose exercises have sets to learn from.
EXERCISE_SPORTS = ("strength_training", "mobility", "pilates", "yoga")

Filled = list[dict[str, str]]


def restore(text: str, filled: Filled | None) -> str:
    """``text`` with the lines VibeSynergy filled in as they were written. A filled line that
    was edited since keeps the edit and loses only the filled weight. Each filled line stands
    for one line of the ``[garmin]`` block: a second one with the same weight is the writer's.
    ``beside`` are the writer's own lines of that exercise and weight: when one of them changed
    too, nobody can tell which line was filled, and every weight stays."""
    if not filled:
        return text
    lines = text.split("\n")
    start = next(
        (i for i, x in enumerate(lines) if x.strip().lower() == garmin_strength.MARKER), len(lines)
    )
    end = next((i for i in range(start + 1, len(lines)) if not lines[i].strip()), len(lines))
    left = list(filled)
    edited = []
    for i in range(start + 1, end):
        line = lines[i].strip()
        item = next((x for x in left if x["now"] == line), None) or next(
            (x for x in left if x["was"] == line), None
        )
        if item is None:
            edited.append(i)
            continue
        if line == item["now"]:
            lines[i] = item["was"]
        left.remove(item)
    there = {lines[i].strip() for i in edited}
    left = [x for x in left if set(_beside(x)) <= there]
    own = {line for item in left for line in _beside(item)}
    for i in edited:
        if lines[i].strip() in own:
            continue
        for item in left:
            if (found := _emptied(lines[i], item)) is not None:
                lines[i] = found
                left.remove(item)
                break
    return "\n".join(lines)


def _beside(item: dict[str, str]) -> list[str]:
    """The writer's own lines with the exercise and the weight of a filled line."""
    return [line for line in item.get("beside", "").split("\n") if line]


def _parts(line: str) -> tuple[str, list[str], str]:
    """An exercise line's code, its options and its label."""
    head, *rest = shlex.split(line) or [""]
    label = next((p for p in rest if "=" not in p), "")
    return head, [p for p in rest if "=" in p], label


def _line(head: str, options: list[str], label: str) -> str:
    text = label.replace("\\", "\\\\").replace('"', '\\"')
    return " ".join([head, *options, *([f'"{text}"'] if text else [])])


def _load(options: list[str]) -> set[str]:
    return {p.lower() for p in options if p.lower().startswith(("weight=", "src="))}


def _emptied(line: str, item: dict[str, str]) -> str | None:
    """The line without its weight when that is still the one VibeSynergy filled in for
    ``item``; None when it is another exercise, another weight or no valid line."""
    head, options, label = _parts(item["now"])
    if line.split(maxsplit=1)[0] != head:
        return None
    try:
        words = shlex.split(line)[1:]
    except ValueError:  # an unclosed quote: the block check names it
        return None
    if sum("=" not in p for p in words) > 1:  # a label without quotes: likewise
        return None
    _, given, shown = _parts(line)
    if _load(given) != _load(options):
        return None
    cue = label[len(_parts(item["was"])[2]) :]  # what was put behind the label
    kept = [p for p in given if p.lower() not in _load(options)]
    return _line(head, kept, shown.removesuffix(cue) if cue else shown)


def unfilled(row: dict[str, Any]) -> str:
    """A stored session's text without the filled weights and the learned length: what its
    template or author wrote."""
    from vibesynergy.query import plan_model

    workout = row.get("workout") or {}
    plain = {**row, "workout": exercise_time.as_estimated(workout)}  # a learned time is ours too
    return restore(plan_model.session_text(plain), workout.get(KEY))


def timed(engine: Engine, row: dict[str, Any]) -> dict[str, Any]:
    """The name, length and workout of a session about to be stored, by what its exercises
    take (``exercise_time.fit``). A failure leaves the session as written."""
    from vibesynergy.core.timeutil import user_today

    if not (row.get("workout") or {}).get("garmin_block"):
        return {}
    try:
        return exercise_time.fit(row, exercise_time.learned(engine, user_today()))
    except Exception:
        log.warning("working out the length of %s failed", row.get("name"), exc_info=True)
        return {}


def writers(engine: Engine, plan_id: str, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per session who last wrote its content, when and why. A session moved since has the
    move's plan version, so its own last change is looked up; unknown is left out."""
    ids = [r["id"] for r in rows]
    with engine.connect() as conn:
        versions = {
            r.n: {"by": r.author, "at": r.created_at.isoformat(), "why": r.reason}
            for r in conn.execute(
                select(
                    plan_version.c.n,
                    plan_version.c.author,
                    plan_version.c.reason,
                    plan_version.c.created_at,
                ).where(
                    plan_version.c.plan_id == plan_id,
                    plan_version.c.n.in_({r["version"] for r in rows}),
                )
            )
        }
        log_rows = conn.execute(
            select(coach_decision_log)
            .where(
                coach_decision_log.c.entry_type == "plan_change",
                coach_decision_log.c.session_id.in_(ids),
            )
            .order_by(coach_decision_log.c.id)
        ).all()
        revisions = conn.execute(
            select(
                plan_revision.c.version, plan_revision.c.reverted_version, plan_revision.c.tuning
            )
            .where(plan_revision.c.plan_id == plan_id)
            .order_by(plan_revision.c.version.desc())
        ).all()
    tuned = [t.get("version") for r in revisions for t in r.tuning or []]
    revised = max(
        (n for n in [*tuned, *(n for r in revisions for n in r[:2])] if n is not None), default=0
    )
    moved: set[tuple[str, Any]] = set()
    wrote: dict[str, dict[str, Any]] = {}
    for r in log_rows:
        meta = r.meta or {}
        if (meta.get("plan") or {}).get("action") not in ("session_add", "session_change"):
            moved.add((r.session_id, meta.get("version")))
        elif (meta.get("version") or 0) > revised:  # a later revision may have rewritten it
            wrote[r.session_id] = {"by": r.author, "at": r.at.isoformat(), "why": r.text}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        found = (
            wrote.get(r["id"]) if (r["id"], r["version"]) in moved else versions.get(r["version"])
        )
        if found:
            out[r["id"]] = found
    return out


def weights(row: dict[str, Any], writer: dict[str, Any] | None) -> dict[str, Any] | None:
    """Where the weights of a stored session come from, for an AI coach (#992): the exercises
    VibeSynergy filled in, the ones written by hand, and who last wrote the session
    (``writers``). None without a weight."""
    workout = row.get("workout") or {}
    codes = {"filled_in": [], "written": []}
    filled = [item.get("now") for item in workout.get(KEY) or []]
    for line in garmin_strength.block_lines(workout.get("garmin_block")) or []:
        if line in filled:
            codes["filled_in"].append(line.split()[0])
            filled.remove(line)
        elif " weight=" in line:
            codes["written"].append(line.split()[0])
    if not any(codes.values()):
        return None
    return {**codes, **({"last_written": writer} if writer else {})}


def origins(engine: Engine, plan_id: str, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """``weights`` per session that has any. A failure leaves them out, never the plan read."""
    try:
        loaded = [r for r in rows if weights(r, None)]
        found = writers(engine, plan_id, loaded) if loaded else {}
        return {r["id"]: weights(r, found.get(r["id"])) or {} for r in loaded}
    except Exception:
        log.warning("where the strength weights come from could not be read", exc_info=True)
        return {}


def stored(engine: Engine, session_id: str | None) -> Filled:
    """The filled lines of a stored session."""
    if not session_id:
        return []
    with engine.connect() as conn:
        workout = conn.execute(
            select(plan_session.c.workout).where(plan_session.c.id == session_id)
        ).scalar()
    return (workout or {}).get(KEY) or []


def written(workout: dict[str, Any] | None) -> dict[str, Any] | None:
    """A stored ``workout`` as it was written, so a new weight is no change of the session."""
    if not workout:
        return workout
    workout = exercise_time.as_estimated(workout)
    if KEY not in workout:
        return workout
    block_text = restore(workout.get("garmin_block") or "", workout[KEY])
    return {**{k: v for k, v in workout.items() if k != KEY}, "garmin_block": block_text}


def _with(line: str, tokens: str, cue: str | None) -> str:
    """The exercise line with its tokens before the label, and the cue after the label."""
    head, options, label = _parts(line)
    kept = [p for p in options if not p.lower().startswith("src=")]
    return _line(head, [*kept, tokens], ": ".join(p for p in (label, cue) if p))


def block(checker: strength_load.Checker, text: str, day: date, lang: str) -> tuple[str, Filled]:
    """A ``[garmin]`` block with a weight on every loaded line that had none."""
    parsed = garmin_strength.parse_block(text)
    lines = [
        line
        for line in garmin_strength.block_lines(text) or []
        if line.split()[0].lower() != "sport"  # not a step
    ]
    if parsed is None:
        return text, []
    method, library, known = checker.ready(day)
    filled: Filled = []
    for line, step in zip(lines, parsed.steps, strict=True):
        if step.weight is not None or step.bodyweight or not step.reps:
            continue
        if not strength_load.is_loaded(library, step, method, known):
            continue
        exercise = strength_load.resolve(library, f"{step.category}/{step.name}")
        found = checker.decide(exercise, step.reps, day)
        cue = method.cue(lang) if found["weight_kg"] is None else None
        filled.append({"was": line, "now": _with(line, found["tokens"], cue)})
        garmin_strength.parse_block(f"{garmin_strength.MARKER}\n{filled[-1]['now']}")
    was = {item["was"] for item in filled}
    for item in filled:
        same = [x for x in lines if x not in was and _emptied(x, item) is not None]
        if same:
            item["beside"] = "\n".join(same)
    now = {item["was"]: item["now"] for item in filled}
    return "\n".join(now.get(line.strip(), line) for line in text.split("\n")), filled


def _language(template: dict[str, Any] | None) -> str:
    from vibesynergy.core import localisation
    from vibesynergy.query import plan_changes

    data_dir = localisation.active_data_dir()
    lang = (template or {}).get("lang")
    return lang or (plan_changes.plan_language(data_dir) if data_dir else "nl")


def _window(checker: strength_load.Checker, today: date) -> tuple[date, date]:
    method, _, _ = checker.ready(today)
    return today, today + timedelta(weeks=method.get("scope", "plan_weeks"))


def on_write(engine: Engine, day: date, workout: dict[str, Any]) -> None:
    """Fill the weights of a session about to be stored, in place. A failure leaves the
    session as written: the plan check then names what is missing. Within one
    ``request_memo.scope`` the sessions share what they are filled from."""
    from vibesynergy.core.timeutil import user_today
    from vibesynergy.query import request_memo

    if not workout.get("garmin_block"):
        return
    try:
        checker = request_memo.once(
            ("strength_fill", engine), lambda: strength_load.Checker(engine)
        )
        first, last = _window(checker, user_today())
        if first <= day <= last:
            _apply(checker, day, workout)
    except Exception:
        log.warning("filling the strength weights of %s failed", day, exc_info=True)


def _apply(checker: strength_load.Checker, day: date, workout: dict[str, Any]) -> None:
    lang = _language(workout.get("template"))
    base = restore(workout["garmin_block"], workout.pop(KEY, None))
    workout["garmin_block"], filled = block(checker, base, day, lang)
    if filled:
        workout[KEY] = filled


def refresh(engine: Engine, today: date, say: Callable[..., str] | None = None) -> list[str] | None:
    """Work out the filled weights and the length of the coming sessions again, and fill the
    ones that came within the window. The sets never change here. Returns the ids of the
    sessions that changed, or None while a revision runs. They keep their own plan version: a
    weight or a length says nothing about whether the athlete agreed to or edited a session."""
    from vibesynergy.query import plan_model

    plan_id = plan_model.current_plan_id(engine)
    if plan_model.revision_in_progress(engine):
        return None
    if plan_id is None:
        return []
    checker = strength_load.Checker(engine)
    first, last = _window(checker, today)
    known = exercise_time.learned(engine, today)
    weighed: list[str] = []
    retimed: list[str] = []
    changed: list[tuple[Any, dict[str, Any]]] = []
    with engine.begin() as conn:
        rows = conn.execute(
            select(plan_session)
            .where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date.between(first, last),
            )
            .order_by(plan_session.c.date, plan_session.c.id)
        ).mappings()
        for row in rows.all():
            before = row["workout"] or {}
            if not before.get("garmin_block"):
                continue
            after = dict(before)
            try:
                _apply(checker, row["date"], after)
            except Exception:  # one broken block must not keep the others without weights
                log.warning("filling the weights of %s failed", row["id"], exc_info=True)
                continue
            values: dict[str, Any] = {"workout": after}
            if after != before:
                weighed.append(row["id"])
            if row["date"] > today:  # one of today may be under way
                fitted = exercise_time.fit({**row, "workout": after}, known)
                if any(fitted[k] != row[k] for k in fitted.keys() - {"workout"}):
                    retimed.append(row["id"])
                    values = fitted
            if any(value != row[key] for key, value in values.items()):
                changed.append((row, values))
        # The first write takes the lock. A session that someone changed since it was read keeps
        # that change: the new plan version brings the next look at it.
        changed = [
            (row, values)
            for row, values in changed
            if conn.execute(
                update(plan_session)
                .where(
                    plan_session.c.id == row["id"],
                    plan_session.c.version == row["version"],
                    plan_session.c.status == "planned",
                    plan_session.c.date == row["date"],
                )
                .values(**values)
            ).rowcount
        ]
        if not changed:
            return []
        reason = ". ".join(
            (say or str.format)(text, sessions=", ".join(dict.fromkeys(names)))
            for text, which in ((REASON, weighed), (TIME_REASON, retimed))
            if (names := [row["name"] for row, _ in changed if row["id"] in which])
        )
        ids = [row["id"] for row, _ in changed]
        version = plan_model._bump(
            conn, plan_id, author=AUTHOR, reason=reason, summary={"weights": ids}
        )
        plan_model._feed_change(
            conn,
            author=AUTHOR,
            reason=reason,
            day=today,
            version=version,
            change={"action": "weights", "sessions": ids},
        )
    return ids


def fill_up(
    engine: Engine, today: date, data_dir: Any, say: Callable[..., str] | None = None
) -> list[str] | None:
    """The coming sessions that plan clearly more time than their exercises take are built
    again from their template, so the exercises fill the time instead of the time shrinking to
    them (#1111). One visible revision, which can be undone. A session someone wrote or changed
    stays, and so does one that already states the time it takes. Returns the ids of the
    sessions, or None while a revision runs."""
    from vibesynergy.query import horizon, plan_changes, plan_model, plan_revision, workout_rerender

    plan_id = plan_model.current_plan_id(engine)
    read_at = plan_model.version_now(engine, plan_id)
    if plan_model.revision_in_progress(engine):
        return None
    if plan_id is None:
        return []
    first, last = _window(strength_load.Checker(engine), today)
    known = exercise_time.learned(engine, today)
    with engine.connect() as conn:
        rows = {
            row["id"]: dict(row)
            for row in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date > first,
                    plan_session.c.date <= last,
                )
            ).mappings()
        }
    short: dict[str, int] = {}
    for ident, row in rows.items():
        takes = exercise_time.fit(row, known).get("duration_s")
        if takes and (row["duration_s"] or 0) - takes > exercise_time.OVER_S:
            short[ident] = takes
    if not short:
        return []
    found = []
    for change in workout_rerender.changes(engine, first, today, last=last, data_dir=data_dir)[
        "changes"
    ]:
        takes = short.get(change["session_id"])
        if takes is None or change.get("remove") or not change.get("description"):
            continue
        if (exercise_time.minutes(change["description"]) or 0) * 60 > takes:
            found.append(change)
    if not found:
        return []
    reason = (say or str.format)(
        FILL_REASON, sessions=", ".join(dict.fromkeys(c["name"] for c in found))
    )
    plan_revision.apply(
        engine,
        reason=reason,
        author=AUTHOR,
        cause={"kind": "settings", "text": reason},
        today=today,
        horizon_end=horizon.window(data_dir, today)[1],
        sessions=[
            {
                "id": c["session_id"],
                "date": date.fromisoformat(c["date"]),
                "name": c["name"],
                "sport": c["sport"],
                "description": c["description"],
                "template": c["template"],
                "slot": rows[c["session_id"]].get("slot"),
                **{
                    k: v
                    for k in ("layer", "origin", "agreed")
                    if (v := (rows[c["session_id"]].get("workout") or {}).get(k))
                },
            }
            for c in found
        ],
        language=plan_changes.plan_language(data_dir),
        read_at=read_at,
    )
    return [c["session_id"] for c in found]


_seen: weakref.WeakKeyDictionary[Engine, tuple[Any, ...]] = weakref.WeakKeyDictionary()
_lock = threading.Lock()


def after_derive(rt: Any) -> list[str]:
    """``_after_derive``, and a failure never stops what else follows new data."""
    try:
        return _after_derive(rt)
    except Exception:
        log.warning("filling the strength weights after new data failed", exc_info=True)
        return []


def _after_derive(rt: Any) -> list[str]:
    """After new data: ``refresh`` when the day, a strength session, how it felt, a starting
    weight or the plan changed since the last look, and let the copies follow."""
    from vibesynergy import i18n
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import plan_model

    today = today_in(rt.settings.timezone)
    with rt.engine.connect() as conn:
        state = (
            today,
            conn.execute(
                select(func.max(activity.c.updated_at)).where(
                    activity.c.source == "garmin", activity.c.sport.in_(EXERCISE_SPORTS)
                )
            ).scalar(),
            conn.execute(select(func.max(strength_baseline.c.id))).scalar(),
            conn.execute(select(func.max(activity_effort.c.updated_at))).scalar(),
            conn.execute(select(func.max(plan.c.current_version))).scalar(),
        )
    with _lock:
        if _seen.get(rt.engine) == state:
            return []
        say = i18n.for_settings(rt.settings)
        # First the exercises up to the planned time, then the time to the exercises.
        filled = fill_up(rt.engine, today, rt.settings.data_dir, say)
        changed = None if filled is None else refresh(rt.engine, today, say)
        if filled and rt.jobs is not None:
            plan_model.mirror_soon(rt.jobs)
        if changed is None:  # a revision started meanwhile: the next look does it
            return filled or []
        _seen[rt.engine] = state
    if changed and rt.jobs is not None:
        plan_model.mirror_soon(rt.jobs)
    return list(dict.fromkeys([*(filled or []), *changed]))
