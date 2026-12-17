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
portal's phase 1 shows them and copies a shipped one. Whether the steps fit the sport is a
check for the screen and the AI (``workout_profiles``), never a gate.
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
    garmin_strength,
    kb_seeds,
    kb_wiki,
    knowledge,
    workout_library,
    workout_method,
    workout_model,
    workout_profiles,
)
from vibesynergy.store.schema import kb_article, kb_change

TOPIC = "custom-workout"
ID_PREFIX = "own:"
REASON_COPY = "Copied from the workout library."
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
    return seconds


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
                # The Garmin exercise name: the page finds its explanation and pictures by it.
                "code": step.name,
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
    author = knowledge._author(author)
    title = " ".join(source["name"].split())[: kb_wiki.TITLE_MAX] or "Workout"
    body = body_for(
        sport=source["sport"],
        purpose=source["purpose"],
        text=text,
        copied_from=None if source["own"] else workout_id,
    )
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
    change_id = _log_new(engine, slug, title, body, int(saved["version"]), author)
    return {"workout": detail(engine, ID_PREFIX + slug, lang, method), "change_id": change_id}


def _log_new(engine: Engine, slug: str, title: str, body: str, version: int, author: str) -> int:
    """The change-log row and the feed entry of a new own workout; undoing it archives the
    article (``knowledge.revert_change``)."""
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
                reason=REASON_COPY,
                grounds={"own_workout": {"op": "copy"}},
                base_version=0,
                version=version,
                diff=knowledge._short_diff("article", None, {"title": title, "body_md": body}),
                status="applied",
            )
            .returning(kb_change.c.id)
        ).scalar_one()
        knowledge._feed_kb(
            conn,
            author=author,
            text_value=f"Kennisbank aangepast: {name}\n{REASON_COPY}",
            meta={
                "action": "kb.change",
                "change": {"subject": "kb_change", "id": change_id},
                "kb": {"kind": "article", "target": slug, "title": name, "version": version},
            },
        )
    return int(change_id)
