"""The athlete's own workouts and the library page's data (#443, phase 1).

An own workout is a private knowledge-base article (layer ``private``, topic
``custom-workout``): versions, the change log with undo and "never overwritten by an update"
come with the knowledge base, and there is no table of its own. The article's text is one
line of purpose and one fenced ``toml`` block::

    sport = "run"
    purpose = "..."
    copied_from = "run_easy"      # optional: the shipped workout it came from
    text = '''...'''              # the steps in the workout model's text form

The ``text`` is the form ``workout_model`` reads and writes (the intervals.icu steps and
repeat blocks, and a ``[garmin]`` block for strength, core and mobility), so a workout on a
calendar item, the plan and the watch is the same thing as one in the library. The id of an
own workout is ``own:<article slug>``. A shipped workout (a template of the workout method)
keeps its template id.

The AI coach writes one with ``vibesynergy_kb_upsert`` (private layer, this topic); the
portal shows them, copies a shipped one, edits an own one (phase 2: name, purpose, sport, steps
and repeat blocks, each save a new version with a log entry and an undo) and keeps a workout
of a calendar item in the library. Whether the steps fit the sport is a check for the screen
and the AI (``workout_profiles``), never a gate.
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import (
    exercise_time,
    garmin_strength,
    kb_seeds,
    kb_wiki,
    knowledge,
    workout_library,
    workout_method,
    workout_model,
    workout_profiles,
)
from vibesynergy.store.schema import kb_article, kb_change, plan_session

TOPIC = "custom-workout"
ID_PREFIX = "own:"
REASON_COPY = "Copied from the workout library."
REASON_EDIT = "Edited in the workout library."
REASON_SAVE = "Saved to the workout library from a planned workout."
REASON_NEW = "Made in the workout library."
REASON_COACH = "Written by the AI coach at your request."
STEP_KINDS = ("warmup", "work", "recovery", "rest", "cooldown")
TARGET_TYPES = ("pct_ftp", "pct_lthr", "pct_pace", "hr_zone", "pace_zone")
TIMES_MAX = 99
_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)


def is_own(workout_id: str | None) -> bool:
    return bool(workout_id) and str(workout_id).startswith(ID_PREFIX)


def _slug_of(workout_id: str) -> str:
    return workout_id[len(ID_PREFIX) :]


def _toml_string(value: str) -> str:
    """A TOML string: a multi-line literal when the text allows, else a basic string (one
    line, so a line of the text that is a code fence cannot end the article's block)."""
    plain = "'''" not in value and not value.endswith("'") and "\r" not in value
    if "\n" in value and plain and not re.search(r"^```", value, re.MULTILINE):
        return f"'''\n{value}'''"
    import json

    return json.dumps(value, ensure_ascii=False)


def body_for(*, sport: str, purpose: str, text: str, copied_from: str | None = None) -> str:
    """The article text of an own workout."""
    lines = [f"sport = {_toml_string(sport)}", f"purpose = {_toml_string(purpose)}"]
    if copied_from:
        lines.append(f"copied_from = {_toml_string(copied_from)}")
    lines.append(f"text = {_toml_string(text)}")
    first = " ".join(purpose.split()) or "Own workout"
    return f"{first}\n\n```toml\n" + "\n".join(lines) + "\n```\n"


def _read(body_md: str | None) -> dict[str, Any] | None:
    """The values of an own workout's block, or None when it is not a usable one."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return None
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError:
        return None
    if not isinstance(data.get("sport"), str) or not isinstance(data.get("text"), str):
        return None
    if not data["sport"].strip() or not data["text"].strip():
        return None
    purpose, copied = data.get("purpose"), data.get("copied_from")
    return {
        "sport": data["sport"].strip().lower(),
        "purpose": purpose.strip() if isinstance(purpose, str) else "",
        "text": data["text"].strip(),
        "copied_from": copied if isinstance(copied, str) else None,
    }


def _rows(engine: Engine, slug: str | None = None) -> list[Any]:
    query = select(kb_article).where(
        kb_article.c.topic == TOPIC,
        kb_article.c.layer == kb_seeds.PRIVATE,
        kb_article.c.status == knowledge.ACTIVE,
    )
    if slug is not None:
        query = query.where(kb_article.c.slug == slug)
    with engine.connect() as conn:
        return list(conn.execute(query.order_by(kb_article.c.title)).mappings())


def _seconds(sport: str, text: str) -> int | None:
    seconds, _metres = workout_model.planned_totals(
        workout_model.parse_intervals(text).steps, swim=sport == "swim"
    )
    taken = exercise_time.minutes(text) if garmin_strength.MARKER in text else None
    return taken * 60 if taken else seconds


def _summary(row: Any, values: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ID_PREFIX + row["slug"],
        "own": True,
        "sport": values["sport"],
        "name": row["title"],
        "purpose": values["purpose"],
        "load": None,
        "seconds": _seconds(values["sport"], values["text"]),
    }


def listing(engine: Engine) -> list[dict[str, Any]]:
    """The athlete's own workouts in use (one that does not read is left out)."""
    out = []
    for row in _rows(engine):
        values = _read(row["body_md"])
        if values is not None:
            out.append(_summary(row, values))
    return out


def render(engine: Engine, workout_id: str, lang: str = "nl") -> dict[str, Any]:
    """An own workout as ``workout_library.render`` gives a shipped one: the name, the sport,
    the intervals.icu type and text, and the planned seconds. ``lang`` is unused: the text is
    in the language it was written in."""
    del lang
    found = _rows(engine, _slug_of(workout_id))
    values = _read(found[0]["body_md"]) if found else None
    if not found or values is None:
        raise ValueError(f"unknown own workout {workout_id!r}")
    row = found[0]
    return {
        "template": workout_id,
        "sport": values["sport"],
        "name": row["title"],
        "type": workout_library.icu_type(values["sport"]),
        "load": None,
        "easier": None,
        "params": {},
        "method": {"article": row["slug"], "version": int(row["version"]), "own": True},
        "text": values["text"],
        "seconds": _seconds(values["sport"], values["text"]) or 0,
    }


# --- the library page -------------------------------------------------------------------------


def library(engine: Engine, lang: str, method: workout_method.Method) -> dict[str, Any]:
    """Every workout the athlete can pick: the shipped ones, then their own, with the sports
    they are for and the sport profiles."""
    items: list[dict[str, Any]] = []
    for entry in workout_library.catalogue(lang, method):
        try:
            seconds = workout_library.render(entry["id"], lang, method)["seconds"]
        except ValueError:
            seconds = None
        items.append(
            {
                "id": entry["id"],
                "own": False,
                "sport": entry["sport"],
                "name": entry["name"],
                "purpose": entry["purpose"],
                "load": entry["load"],
                "seconds": seconds or None,
            }
        )
    items += listing(engine)
    return {"workouts": items, "profiles": workout_profiles.profiles(method)}


def _detail(base: dict[str, Any], text: str, method: workout_method.Method) -> dict[str, Any]:
    sport = base["sport"]
    workout = workout_model.parse_intervals(text)
    allowed = workout_profiles.profiles(method).get(sport)
    tree = workout_profiles.annotate(workout.steps, allowed)
    exercises: list[dict[str, Any]] = []
    try:
        block = garmin_strength.parse_block(text)
    except garmin_strength.BlockError:
        block = None
    for step in block.steps if block else []:
        exercises.append(
            {
                "kind": step.kind,
                "label": step.label,
                # The Garmin exercise code: the page finds its explanation and pictures by it.
                "code": f"{step.category}/{step.name}" if step.category else step.name,
                "sets": step.sets,
                "reps": step.reps,
                "seconds": step.seconds,
                "rest_s": step.rest or None,
                "sides": len(step.sides) or None,
                "weight": list(step.weight) if step.weight else None,
            }
        )
    return {
        **base,
        "intro": workout.intro,
        "steps": tree,
        "exercises": exercises,
        "profile": allowed,
        "off": workout_profiles.mismatches(tree),
    }


def detail(
    engine: Engine, workout_id: str, lang: str, method: workout_method.Method
) -> dict[str, Any]:
    """One workout for the library page: its summary, the steps as a tree (repeat blocks
    with their steps), the exercises of a strength-style block, the sport's profile and the
    fields of its steps that do not fit that profile."""
    if is_own(workout_id):
        found = _rows(engine, _slug_of(workout_id))
        values = _read(found[0]["body_md"]) if found else None
        if not found or values is None:
            raise LookupError(f"no own workout {workout_id}")
        base = {
            **_summary(found[0], values),
            "slug": found[0]["slug"],
            "version": int(found[0]["version"]),
            "copied_from": values["copied_from"],
        }
        return _detail(base, values["text"], method)
    try:
        ready = workout_library.render(workout_id, lang, method)
    except ValueError as exc:
        raise LookupError(str(exc)) from exc
    entry = next((e for e in workout_library.catalogue(lang, method) if e["id"] == workout_id), {})
    base = {
        "id": workout_id,
        "own": False,
        "sport": ready["sport"],
        "name": ready["name"],
        "purpose": entry.get("purpose") or "",
        "load": ready.get("load"),
        "seconds": ready["seconds"] or None,
    }
    return _detail(base, ready["text"], method)


def copy(
    engine: Engine,
    workout_id: str,
    lang: str,
    method: workout_method.Method,
    *,
    author: str,
) -> dict[str, Any]:
    """Copy a shipped (or an own) workout into a new own one: a private article, applied at
    once, logged in the knowledge base's change log with an undo. Returns the new workout's
    detail and ``change_id``."""
    source = detail(engine, workout_id, lang, method)
    if source["own"]:
        text = _read(_rows(engine, source["slug"])[0]["body_md"])["text"]  # type: ignore[index]
    else:
        text = workout_library.render(workout_id, lang, method)["text"]
    slug, change_id = _create(
        engine,
        " ".join(source["name"].split())[: kb_wiki.TITLE_MAX] or "Workout",
        body_for(
            sport=source["sport"],
            purpose=source["purpose"],
            text=text,
            copied_from=None if source["own"] else workout_id,
        ),
        author=knowledge._author(author),
        reason=REASON_COPY,
        op="copy",
    )
    return {"workout": detail(engine, ID_PREFIX + slug, lang, method), "change_id": change_id}


def _create(
    engine: Engine, title: str, body: str, *, author: str, reason: str, op: str
) -> tuple[str, int]:
    """A new own workout article with its change-log row (undoing it archives the article,
    ``knowledge.revert_change``): ``(slug, change_id)``."""
    with engine.connect() as conn:
        slug = kb_wiki._slug_for(conn, title)
    saved = knowledge.upsert_article(
        engine,
        slug=slug,
        author=author,
        title=title,
        body_md=body,
        topic=TOPIC,
        evidence_grade="D",
        status=knowledge.ACTIVE,
        layer=kb_seeds.PRIVATE,
    )
    change_id = _log(
        engine,
        slug,
        title,
        before=None,
        body=body,
        base_version=0,
        version=int(saved["version"]),
        author=author,
        reason=reason,
        op=op,
    )
    return slug, change_id


def _log(
    engine: Engine,
    slug: str,
    title: str,
    *,
    before: dict[str, str] | None,
    body: str,
    base_version: int,
    version: int,
    author: str,
    reason: str,
    op: str,
) -> int:
    """One change-log row (applied at once, with the undo of the knowledge base) and its
    feed entry. ``before`` is the article's earlier title and text, None for a new one."""
    name = f"Workout: {title}"[:200]
    with engine.begin() as conn:
        change_id = conn.execute(
            kb_change.insert()
            .values(
                proposal_id=new_id("kbown"),
                kind="article",
                target=slug,
                title=name,
                article=slug,
                created_at=utc_now(),
                author=author,
                reason=reason,
                grounds={"own_workout": {"op": op}},
                base_version=base_version,
                version=version,
                diff=knowledge._short_diff("article", before, {"title": title, "body_md": body}),
                status="applied",
            )
            .returning(kb_change.c.id)
        ).scalar_one()
        knowledge._feed_kb(
            conn,
            author=author,
            text_value=f"Kennisbank aangepast: {name}\n{reason}",
            meta={
                "action": "kb.change",
                "change": {"subject": "kb_change", "id": change_id},
                "kb": {"kind": "article", "target": slug, "title": name, "version": version},
            },
        )
    return int(change_id)


# --- editing (phase 2) ------------------------------------------------------------------------


def _int(value: Any, what: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise ValueError(f"{what} is a whole number")
    if not low <= int(value) <= high:
        raise ValueError(f"{what} is {low} to {high}")
    return int(value)


def _clean_step(raw: Any, *, inside: bool) -> dict[str, Any]:
    """One step or repeat block of a posted tree as the workout model has it."""
    if not isinstance(raw, dict):
        raise ValueError("a step is an object")
    kind = raw.get("kind")
    if kind == "repeat":
        if inside:
            raise ValueError("a repeat block cannot hold another repeat block")
        steps = [_clean_step(s, inside=True) for s in raw.get("steps") or []]
        if not steps:
            raise ValueError("a repeat block needs at least one step")
        return {
            "kind": "repeat",
            "times": _int(raw.get("times"), "times", 1, TIMES_MAX),
            "steps": steps,
        }
    if kind not in STEP_KINDS:
        raise ValueError(f"a step is one of {', '.join(STEP_KINDS)}")
    step: dict[str, Any] = {"kind": kind}
    if raw.get("until_lap"):
        step["until_lap"] = True
    if raw.get("distance_m") not in (None, ""):
        step["distance_m"] = float(_int(raw["distance_m"], "distance", 1, 1_000_000))
    else:
        step["duration_s"] = _int(raw.get("duration_s"), "duration", 1, 86_400)
    target = raw.get("target")
    if isinstance(target, dict) and target.get("type") not in (None, "", "none"):
        ttype = target["type"]
        if ttype not in TARGET_TYPES:
            raise ValueError(f"a target is one of {', '.join(TARGET_TYPES)}")
        top = 9 if ttype.endswith("zone") else 999
        low = _int(target.get("low"), "target", 1 if top == 9 else 0, top)
        high = _int(target.get("high", low), "target", low, top)
        step["target"] = {"type": ttype, "low": low, "high": high}
    elif isinstance(target, dict) and target.get("type") == "none":
        step["target"] = {"type": "none"}
    cadence = raw.get("cadence")
    if isinstance(cadence, (list, tuple)) and len(cadence) == 2:
        low = _int(cadence[0], "cadence", 1, 300)
        step["cadence"] = [low, _int(cadence[1], "cadence", low, 300)]
    cue = " ".join(str(raw.get("cue") or "").split())
    if cue:
        step["cue"] = cue
    return step


def _write_steps(steps: Any, base_text: str) -> str:
    """The text form of a posted tree. The cue before the first step and a ``[garmin]``
    block stay as they are. Raises ValueError when the steps cannot be written and read back
    as the same steps (a cue that reads as an amount, for one)."""
    if not isinstance(steps, list):
        raise ValueError("steps is a list")
    cleaned = [_clean_step(s, inside=False) for s in steps]
    kept = workout_model.parse_intervals(base_text)
    if not cleaned and not kept.garmin_block:
        raise ValueError("a workout needs at least one step")
    written = workout_model.render_text(
        workout_model.Workout(steps=cleaned, intro=kept.intro, garmin_block=kept.garmin_block)
    )
    again = workout_model.parse_intervals(written)
    if again.steps != cleaned or again.unparsed:
        raise ValueError("these steps cannot be written down as they are; simplify a cue")
    return written


def _fields(name: str, purpose: str, sport: str) -> tuple[str, str, str]:
    name = " ".join((name or "").split())
    if not name or len(name) > kb_wiki.TITLE_MAX:
        raise ValueError(f"a workout needs a name of at most {kb_wiki.TITLE_MAX} characters")
    purpose = " ".join((purpose or "").split())
    if len(purpose) > 300:
        raise ValueError("the purpose is at most 300 characters")
    sport = (sport or "").strip().lower()
    if not re.fullmatch(r"[a-z_]{2,30}", sport):
        raise ValueError("a workout needs a sport")
    return name, purpose, sport


def preview(
    engine: Engine, workout_id: str, sport: str, steps: Any, method: workout_method.Method
) -> dict[str, Any]:
    """What an edit of an own workout would give, nothing written: the steps as the library
    page shows them (with the fields the sport does not have), the planned seconds and the
    text form. The workout's cue and ``[garmin]`` block are kept."""
    written = _write_steps(steps, _text_of(engine, workout_id))
    sport = (sport or "").strip().lower()
    tree = workout_profiles.annotate(
        workout_model.parse_intervals(written).steps, workout_profiles.profiles(method).get(sport)
    )
    return {
        "steps": tree,
        "off": workout_profiles.mismatches(tree),
        "seconds": _seconds(sport, written),
        "text": written,
    }


def _text_of(engine: Engine, workout_id: str) -> str:
    if not workout_id:  # a new workout: nothing to keep yet
        return ""
    found = _rows(engine, _slug_of(workout_id)) if is_own(workout_id) else []
    values = _read(found[0]["body_md"]) if found else None
    if values is None:
        raise LookupError(f"no own workout {workout_id}")
    return values["text"]


def save(
    engine: Engine,
    workout_id: str,
    lang: str,
    method: workout_method.Method,
    *,
    name: str,
    purpose: str,
    sport: str,
    steps: Any,
    expected_version: int,
    author: str,
) -> dict[str, Any]:
    """Save an edit of an own workout: a new version of its article, applied at once and
    logged with an undo. An empty ``workout_id`` makes a new own workout from the steps
    (``expected_version`` is not used). A shipped workout is read-only. ``change_id`` is None
    when nothing changed. Raises ``knowledge.KnowledgeError`` (``stale``, ``shipped_read_only``),
    ``LookupError`` and ``ValueError``."""
    if not workout_id:
        title, purpose_text, sport_name = _fields(name, purpose, sport)
        body = body_for(sport=sport_name, purpose=purpose_text, text=_write_steps(steps or [], ""))
        slug, change_id = _create(
            engine,
            title,
            body,
            author=knowledge._author(author),
            reason=REASON_NEW,
            op="new",
        )
        return {"workout": detail(engine, ID_PREFIX + slug, lang, method), "change_id": change_id}
    if not is_own(workout_id):
        raise knowledge.KnowledgeError(
            "a shipped workout is read-only; copy it first", code="shipped_read_only"
        )
    found = _rows(engine, _slug_of(workout_id))
    values = _read(found[0]["body_md"]) if found else None
    if not found or values is None:
        raise LookupError(f"no own workout {workout_id}")
    row = found[0]
    if int(row["version"]) != int(expected_version):
        raise knowledge.KnowledgeError("the workout changed since you opened it", code="stale")
    title, purpose_text, sport_name = _fields(name, purpose, sport)
    written = _write_steps(steps, values["text"]) if steps is not None else values["text"]
    body = body_for(
        sport=sport_name, purpose=purpose_text, text=written, copied_from=values["copied_from"]
    )
    change_id = _update(
        engine, row, title, body, author=knowledge._author(author), reason=REASON_EDIT, op="edit"
    )
    return {"workout": detail(engine, workout_id, lang, method), "change_id": change_id}


def _update(
    engine: Engine, row: Any, title: str, body: str, *, author: str, reason: str, op: str
) -> int | None:
    """A new version of an own workout with its change-log row; None when nothing changed."""
    saved = knowledge.upsert_article(
        engine,
        slug=row["slug"],
        author=author,
        title=title,
        body_md=body,
        status=knowledge.ACTIVE,
    )
    if int(saved["version"]) == int(row["version"]):
        return None
    return _log(
        engine,
        row["slug"],
        title,
        before={"title": row["title"], "body_md": row["body_md"]},
        body=body,
        base_version=int(row["version"]),
        version=int(saved["version"]),
        author=author,
        reason=reason,
        op=op,
    )


def title(engine: Engine, workout_id: str) -> str | None:
    """The name of an own workout, or None when ``workout_id`` is not one."""
    found = _rows(engine, _slug_of(workout_id)) if is_own(workout_id) else []
    return str(found[0]["title"]) if found else None


def write(
    engine: Engine,
    *,
    name: str,
    purpose: str,
    sport: str,
    text: str,
    author: str,
    workout_id: str | None = None,
) -> dict[str, Any]:
    """The AI coach's workout, in the workout model's text form (steps, repeat blocks, a
    ``[garmin]`` block): a new own workout, or a new version of the own one ``workout_id``
    names. A shipped id is never changed: it becomes the new one's ``copied_from``. Applied at
    once, logged with an undo. Only what cannot be read back is refused (ValueError)."""
    title, purpose_text, sport_name = _fields(name, purpose, sport)
    text = (text or "").strip()
    workout = workout_model.parse_intervals(text)
    if workout.unparsed:
        raise ValueError("these lines are not a step: " + "; ".join(workout.unparsed[:5]))
    try:
        garmin_strength.parse_block(text)
    except garmin_strength.BlockError as exc:
        raise ValueError(str(exc)) from exc
    if not workout.steps and not workout.garmin_block:
        raise ValueError("a workout needs at least one step or a [garmin] block")
    author = knowledge._author(author)
    change_id: int | None
    if is_own(workout_id):
        found = _rows(engine, _slug_of(str(workout_id)))
        values = _read(found[0]["body_md"]) if found else None
        if not found or values is None:
            raise ValueError(f"unknown own workout {workout_id!r}")
        body = body_for(
            sport=sport_name, purpose=purpose_text, text=text, copied_from=values["copied_from"]
        )
        slug, made = found[0]["slug"], False
        change_id = _update(
            engine, found[0], title, body, author=author, reason=REASON_COACH, op="coach"
        )
    else:
        body = body_for(
            sport=sport_name, purpose=purpose_text, text=text, copied_from=workout_id or None
        )
        slug, change_id = _create(
            engine, title, body, author=author, reason=REASON_COACH, op="coach"
        )
        made = True
    return {
        "id": ID_PREFIX + slug,
        "name": title,
        "sport": sport_name,
        "new": made,
        "change_id": change_id,
    }


def _session_sport(plan_sport: str | None, text: str) -> str:
    """The library sport of a planned session: its family, ``core`` or ``mobility`` when
    its ``[garmin]`` block says so."""
    from vibesynergy.query.plan import family

    try:
        block = garmin_strength.parse_block(text)
    except garmin_strength.BlockError:
        block = None
    if block is not None and block.sport in ("core", "mobility"):
        return block.sport
    found = family(plan_sport)
    return found or "other"


def from_session(
    engine: Engine,
    session_id: str,
    lang: str,
    method: workout_method.Method,
    *,
    author: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Keep the workout of a planned session in the library as an own workout (a private
    article, applied at once, logged with an undo). The session stays as it is."""
    from vibesynergy.query import strength_fill

    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_session).where(plan_session.c.id == session_id))
            .mappings()
            .first()
        )
    if row is None:
        raise LookupError(f"no planned workout {session_id}")
    # Without the weights VibeSynergy filled in: each session made from it gets its own (#963).
    text = strength_fill.unfilled(dict(row))
    parsed = workout_model.parse_intervals(text)
    if not parsed.steps and not parsed.garmin_block:
        raise ValueError("this workout has no steps to keep")
    title = " ".join((name or row["name"] or "").split())[: kb_wiki.TITLE_MAX] or "Workout"
    sport = _session_sport(row["sport"], text)
    author = knowledge._author(author)
    body = body_for(sport=sport, purpose="", text=text)
    slug, change_id = _create(
        engine, title, body, author=author, reason=REASON_SAVE, op="from_session"
    )
    return {"workout": detail(engine, ID_PREFIX + slug, lang, method), "change_id": change_id}
