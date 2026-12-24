"""Group trainings from RunSynergy as the workout for a "Training geven" session.

The athlete gives group trainings and runs along easy the whole time. The plan holds a
"Training geven" session for each, with a generic workout. RunSynergy's group schedule has
the real content: warm-up and technique, the core on time (so he can blow the whistle) and
the cool-down. This module builds a workout from that schedule for the matching session and
lets him adopt it, after which the normal plan delivery puts it on the watch.

* **Match:** a coached run session (``coaching.is_coached_title``) and a RunSynergy group
  training (``soort`` groep, ``rol`` coach or assistent) on the same day. With more than one
  on a day, the club name in the session title decides.
* **Workout (#235):** a trainer workout, no target anywhere (``free``); every cue says
  what the runners do, and his own "rustig mee" is in the intro with RunSynergy's full text
  per part. The warm-up (with the technique block) is one step until the lap button, its
  minutes RunSynergy's, all its parts in the cue; the cool-down likewise. The core is on
  time, one step per RunSynergy block: the group's own ``kern`` part (not the per-level
  variants with ``niveau``), split into its blocks (``doorlopen (6 min): …``). A block is
  read as a repeat (``7x (3 min DL3 + 1 min DL1-dribbel)``, ``7x 4' DL2 / 2' DL3``,
  ``7x op de 4-minutenklok``), a pyramid (``1-2-3-2-1 min DL3, na elk blok 1 min DL1``)
  or timed parts (``4 min DL3, daarna 2 min DL1``), and must add up to the minutes
  RunSynergy states for it; else it is one timed step with its text. ``kern_stappen``, when
  sent, is the core. Times are RunSynergy's own; the defaults only fill a part it does not
  send.
* **Name:** adopting sets the length in the session name to the steps' total
  ("Training geven Run group 58'"), so the name never contradicts the steps.
* **Proposal:** shown while the session's workout differs from the one built here, so a
  change in RunSynergy makes a new one. Nothing is written until he adopts it.
* **Its day (#113):** each proposal says which day it is for (``when``: "do 20-11-2026 19:30"),
  whether that moment has passed (``past``) and which other sessions the plan already has
  that day (``same_day``), so he can decide. It shows on Today, under Waiting for you, on
  Planning, as a notice (``alerts``) and in the MCP plan view.
* **Not in the plan (#275):** an optional fixed moment ("soms") is never planned, so on its
  day there is no "Training geven" session. A RunSynergy group training he coaches on a day
  without one is proposed as a session to add (``adds``, its id ``ADD`` plus the training's
  id). Adopting it adds the session; the portal then queues the AI coach's replan for that
  one week (``replan.queue_moment``), which rechecks the hard-day spacing by the method.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.user_datetime import format_user_short_day
from vibesynergy.query import coaching, plan_lint, workout_model
from vibesynergy.store.schema import plan_session, planned_item

SOURCE = "runsynergy"
COACH_ROLES = {"coach", "assistent", "assistent-coach", "assistant"}
REASON = "Groepstraining uit RunSynergy overgenomen"
REASON_EN = "Group training from RunSynergy taken over"
# A proposal for a group training without its session in the plan (#275): this plus the
# training's RunSynergy id stands for the session that adopting it adds.
ADD = "add:"
ADD_SLOT = "coaching"
FREE = {"type": "none"}
# Only when RunSynergy gives no part at all: the step still needs a length.
DEFAULT_WARMUP_MIN = 15
DEFAULT_COOLDOWN_MIN = 10
DEFAULT_CORE_MIN = 30
CUE_MAX = 100  # a short cue on the watch; the full text is in the description
LAP_CUE_MAX = 500  # warm-up and cool-down name all their parts (Garmin keeps 512)
PART_NAME = {
    "warming_up": "Warming-up",
    "techniek": "Techniek",
    "kern": "Kern",
    "cooling_down": "Cooling-down",
}
# VibeSynergy's own words in a group-training workout, in the athlete's language (#273). The
# group's schedule itself (RunSynergy's part texts) stays as the trainer wrote it.
TEXTS = {
    "nl": {
        "part": PART_NAME,
        "group": "Groepstraining",
        "warm": "Inlopen",
        "cool": "Uitlopen",
        "core": "Kern volgens het groepsschema",
        "warm_group": "Inlopen met de groep",
        "cool_group": "Uitlopen met de groep",
        "steps": "Stappen",
        "coach": "Training geven, {head}. Tijden volgens het groepsschema in RunSynergy, om te "
        "fluiten; elke stap zegt wat de lopers doen, zonder doel op het horloge. "
        "Zelf rustig mee. Warming-up en cooling-down: druk op Lap als je klaar bent.",
        "runner": "Groepstraining, {head}. Je loopt mee in de groep, volgens het groepsschema "
        "in RunSynergy. Warming-up en cooling-down: druk op Lap als je klaar bent.",
        "placeholder": "Training geven, {name}. Zelf rustig mee, zonder doel op het horloge. "
        "Warming-up en cooling-down: druk op Lap als je klaar bent. Staat de training in "
        "RunSynergy, dan kun je die inhoud overnemen.",
    },
    "en": {
        "part": {
            "warming_up": "Warm-up",
            "techniek": "Technique",
            "kern": "Main set",
            "cooling_down": "Cool-down",
        },
        "group": "Group training",
        "warm": "Warm up",
        "cool": "Cool down",
        "core": "Main set as in the group schedule",
        "warm_group": "Warm up with the group",
        "cool_group": "Cool down with the group",
        "steps": "Steps",
        "coach": "Coaching, {head}. Times as in the group schedule in RunSynergy, for the "
        "whistle; each step says what the runners do, with no target on the watch. "
        "Run along easy yourself. Warm-up and cool-down: press Lap when you are done.",
        "runner": "Group training, {head}. You run with the group, as in the group schedule "
        "in RunSynergy. Warm-up and cool-down: press Lap when you are done.",
        "placeholder": "Coaching, {name}. Run along easy, with no target on the watch. "
        "Warm-up and cool-down: press Lap when you are done. Once the training is in "
        "RunSynergy, you can take over its content.",
    },
}


def _texts(language: str) -> dict[str, Any]:
    return TEXTS.get(language, TEXTS["nl"])


# "3 min", "3'", "3 minuten" (not "20 m": that is metres, nor "4-minutenklok").
_MIN = r"(\d+(?:[.,]\d+)?)\s*(?:'|\u2019|\u2032|minuten\b|min\b\.?)"
_MIN_TOKEN = re.compile(_MIN, re.IGNORECASE)
# A part's own length up front: "12 min: 8 min inlopen DL1, …".
_PART_HEAD = re.compile(rf"^\s*{_MIN}\s*:\s*", re.IGNORECASE)
# A block in a part: "7x op de 4-minutenklok (28 min): …; doorlopen (6 min): 6 min DL1."
_BLOCK_HEAD = re.compile(
    r"(?:^|(?<=[;.]))\s*(?P<label>[^;:.()]+?)\s*\(\s*(?P<min>\d+(?:[.,]\d+)?)\s*min\.?\s*\)\s*:",
    re.IGNORECASE,
)
_TIMES = re.compile(r"(?<![\w-])(?P<n>\d+)\s*[x\u00d7]\s*", re.IGNORECASE)
_CLOCK = re.compile(r"(?P<n>\d+)\s*[x\u00d7]\s*op de (?P<m>\d+)-minutenklok", re.IGNORECASE)
# "1-2-3-4-3-2-1 min DL3, na elk blok 1 min DL1-dribbel"
_PYRAMID = re.compile(
    rf"(?P<steps>\d+(?:\s*-\s*\d+)+)\s*min\.?\s+(?P<work>[^,;.]+?)\s*,\s*na elk blok\s+{_MIN}"
    r"\s*(?P<easy>[^,;.]+)",
    re.IGNORECASE,
)
# Where a timed part starts: at the start, or after ",", ";" or "." (and "daarna", "dan", "en").
_PART_START = re.compile(rf"(?:^|(?<=[,;.]))\s*(?:(?:daarna|dan|en)\s+)?{_MIN}\s*", re.IGNORECASE)


Easy = Callable[[str], bool]


def easy_check(engine: Engine | None = None) -> Easy:
    """Whether a step's text is an easy part (jog, dribble, walk, DL1): its words come from
    the workout method article's ``[group_training]`` table (#447), the seed's without an
    install. No word, nothing is easy."""
    table = _method_settings(engine)
    words = [str(w).strip().casefold() for w in table.get("easy_words") or [] if str(w).strip()]
    if not words:
        return lambda _text: False
    found = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\d)", re.IGNORECASE
    )
    return lambda text: found.search(text or "") is not None


def _method_settings(engine: Engine | None) -> dict[str, Any]:
    from vibesynergy.query import workout_method

    return workout_method.load(engine).settings.get(workout_method.GROUP_TRAINING) or {}


def _minutes(value: Any) -> float | None:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 600 else None


def _cue(text: str, limit: int = CUE_MAX) -> str:
    """Step text that the step syntax reads back as text only: one line, no token that
    looks like a duration or distance (``20m``), no ``Press lap``; short, cut between
    words."""
    words = []
    for word in " ".join(str(text or "").split()).split(" "):
        if not word:
            continue
        if workout_model._duration(word) is not None or workout_model._distance(word) is not None:
            word = re.sub(r"^(\d+(?:[.,]\d+)?)(.*)$", r"\1 \2", word)
        words.append(word)
    cue = " ".join(words)
    cue = re.sub(r"(?i)press\s+lap", "lap", cue).strip(" ,;:.")
    if len(cue) > limit:
        cue = cue[: limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:.(") + "…"
    return cue[:1].upper() + cue[1:]


def _main_parts(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The parts in training order. RunSynergy adds per-level variants of the core
    (``niveau``); the group's own part is the one without, else the first variant."""
    parts = [p for p in data.get("onderdelen") or [] if isinstance(p, dict) and p.get("deel")]
    out: list[dict[str, Any]] = []
    for deel in PART_NAME:
        mine = [p for p in parts if p["deel"] == deel]
        main = [p for p in mine if not p.get("niveau")]
        out += main or mine[:1]
    return out


def _step(kind: str, minutes: float, cue: str) -> dict[str, Any]:
    step: dict[str, Any] = {"kind": kind, "duration_s": round(minutes * 60), "target": dict(FREE)}
    if cue := _cue(cue):
        step["cue"] = cue
    return step


def _join(label: str, text: str) -> str:
    label, text = label.strip(" ,;:."), text.strip(" ,;:.")
    return f"{label}: {text}" if label and text else label or text


def _timed(text: str) -> list[tuple[float, str]] | None:
    """``"8 min inlopen DL1, daarna 4 min loopscholing: …"`` as (minutes, text) parts.
    None when the text has no timed part or has text before the first one."""
    starts = list(_PART_START.finditer(text))
    if not starts or text[: starts[0].start()].strip(" ,;."):
        return None
    out = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        minutes = _minutes(match.group(1))
        if minutes is None:
            return None
        out.append((minutes, text[match.end() : end].strip(" ,;.")))
    return out


def _recover(steps: list[dict[str, Any]], easy: Easy) -> None:
    """An easy part after a first step is a recovery step (#447); the first stays work."""
    for step in steps[1:]:
        if step["kind"] == "work" and easy(step.get("cue", "")):
            step["kind"] = "recovery"


def _repeat(body: str, kind: str, easy: Easy) -> tuple[dict[str, Any], str, str] | None:
    """``7x (3 min DL3 + 1 min DL1-dribbel)`` or ``7x 4' DL2 / 2' DL3``: the first repeat
    that reads, the text before it and the text after it."""
    for match in _TIMES.finditer(body):
        found = _repeat_at(body, match, kind, easy)
        if found is not None:
            return found
    return None


def _repeat_at(
    body: str, match: re.Match[str], kind: str, easy: Easy
) -> tuple[dict[str, Any], str, str] | None:
    times = int(match.group("n"))
    rest = body[match.end() :]
    if rest.startswith("("):
        close = rest.find(")")
        if close < 0:
            return None
        inner, after = rest[1:close], rest[close + 1 :]
    else:
        cut = re.search(r"[.;]", rest)
        inner, after = (rest[: cut.start()], rest[cut.start() :]) if cut else (rest, "")
    tokens = list(_MIN_TOKEN.finditer(inner))
    if not tokens or inner[: tokens[0].start()].strip() or not 1 <= times <= 50:
        return None
    steps = []
    for index, token in enumerate(tokens):
        end = tokens[index + 1].start() if index + 1 < len(tokens) else len(inner)
        label = re.sub(r"(?i)\s*(?:\+|/|,|;|\ben)\s*$", "", inner[token.end() : end])
        minutes = _minutes(token.group(1))
        if minutes is None:
            return None
        steps.append(_step(kind, minutes, label))
    _recover(steps, easy)
    return {"kind": "repeat", "times": times, "steps": steps}, body[: match.start()], after


def _clock_steps(
    kind: str, times: int, clock: float, label: str, body: str
) -> list[dict[str, Any]]:
    """``6x op de 5-minutenklok: 4 min DL3, rest wandelen``: each round starts on the clock,
    so what is left of the clock after the effort is the easy part (#447)."""
    first = _MIN_TOKEN.match(body.strip())
    work = _minutes(first.group(1)) if first else None
    steps = [_step(kind, clock, body or label)]
    if first is not None and work is not None and 0 < work < clock:
        effort, _, rest = body.strip()[first.end() :].partition(",")
        steps = [
            _step(kind, work, effort),
            _step("recovery", clock - work, rest.strip(" ,;.") or "rustig"),
        ]
    return [{"kind": "repeat", "times": times, "steps": steps}]


def _block(
    kind: str, label: str, minutes: float | None, body: str, easy: Easy
) -> tuple[list, bool]:
    """One RunSynergy block as steps, and whether its time was read (not one fallback step).
    The steps must add up to the block's stated minutes."""
    body = body.strip(" ,;.")
    whole = _join(label, body)
    found: list[dict[str, Any]] | None = None
    repeat = _repeat(body, kind, easy)
    clock = _CLOCK.search(f"{label} {body}")
    pyramid = _PYRAMID.search(body)
    if repeat is not None and not _MIN_TOKEN.search(repeat[1]):
        step, _before, after = repeat
        note = after.strip(" ,;.")
        if note and step["steps"]:
            first = step["steps"][0]
            first["cue"] = _cue(f"{first.get('cue', '')} ({note})")
        found = [step]
    elif pyramid is not None and not body[: pyramid.start()].strip():
        pause = _minutes(pyramid.group(3)) or 0
        found = []
        for value in re.findall(r"\d+", pyramid.group("steps")):
            found += [
                _step(kind, float(value), pyramid.group("work")),
                _step(
                    "recovery" if easy(pyramid.group("easy")) else kind,
                    pause,
                    pyramid.group("easy"),
                ),
            ]
    elif clock is not None:
        found = _clock_steps(kind, int(clock.group("n")), float(clock.group("m")), label, body)
    elif (parts := _timed(body)) is not None:
        if len(parts) == 1 and label:
            parts = [(parts[0][0], _join(label, parts[0][1]))]
        found = [_step(kind, m, text) for m, text in parts]
    if found and (minutes is None or workout_model.total_seconds(found) == round(minutes * 60)):
        return found, True
    if minutes is None:
        return [], False
    return [_step(kind, minutes, whole)], bool(label) and not _MIN_TOKEN.search(body)


def _part_blocks(part: dict[str, Any]) -> list[tuple[str, float | None, str]]:
    """A part as (label, minutes, body) blocks: ``label (N min): body`` each, else the
    whole part with its own minutes."""
    text = " ".join(str(part.get("tekst") or "").split())
    minutes = _minutes(part.get("min"))
    if (head := _PART_HEAD.match(text)) is not None:
        minutes = _minutes(head.group(1)) or minutes
        text = text[head.end() :]
    heads = list(_BLOCK_HEAD.finditer(text))
    if not heads or text[: heads[0].start()].strip(" ,;."):
        return [("", minutes, text)]
    out = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        out.append((head.group("label"), _minutes(head.group("min")), text[head.end() : end]))
    return out


def _from_structured(blocks: Any, easy: Easy) -> list[dict[str, Any]] | None:
    """``kern_stappen``: ``[{"herhaal": 7, "stappen": [{"min": 4, "zone": "DL2"}, …]}]`` or
    single steps ``{"min": 10, "zone": "DL1", "tekst": …}``. None when it doesn't read."""
    if not isinstance(blocks, list) or not blocks:
        return None
    out: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            return None
        if "stappen" in block:
            inner = _from_structured(block.get("stappen"), easy)
            times = int(block.get("herhaal") or 1)
            if not inner or any(s["kind"] == "repeat" for s in inner) or not 1 <= times <= 50:
                return None
            if times > 1:
                _recover(inner, easy)
                out.append({"kind": "repeat", "times": times, "steps": inner})
            else:
                out.extend(inner)
            continue
        minutes = _minutes(block.get("min"))
        if minutes is None:
            return None
        label = " ".join(str(block.get(k) or "").strip() for k in ("zone", "tekst")).strip()
        out.append(_step("work", minutes, label))
    return out


def _part_steps(part: dict[str, Any], easy: Easy) -> tuple[list[dict[str, Any]], bool]:
    kind = "work"
    steps: list[dict[str, Any]] = []
    read = True
    for label, minutes, body in _part_blocks(part):
        found, ok = _block(kind, label, minutes, body, easy)
        steps += found
        read = read and ok
    return steps, read


def _between(steps: list[dict[str, Any]], easy: Easy) -> list[dict[str, Any]]:
    """An easy step between two core steps is a recovery step (#447). One at the very start
    or end stays work: a recovery before the cool-down's lap button never reaches the watch."""
    for step in steps[1:-1]:
        if step["kind"] == "work" and easy(step.get("cue", "")):
            step["kind"] = "recovery"
    return steps


def core_steps(
    data: dict[str, Any], easy: Easy | None = None, language: str = "nl"
) -> tuple[list[dict[str, Any]], str]:
    """The core as steps and how it was read: ``structured``, ``text`` or ``fallback``
    (a block that is one timed step with its text). The easy parts between blocks are
    recovery steps (#447); ``easy`` says which text is easy (the method's words)."""
    easy = easy or easy_check()
    structured = _from_structured(data.get("kern_stappen"), easy)
    if structured:
        return _between(structured, easy), "structured"
    steps: list[dict[str, Any]] = []
    read = True
    for part in (p for p in _main_parts(data) if p["deel"] == "kern"):
        found, ok = _part_steps(part, easy)
        steps += found
        read = read and ok
    if not steps:
        return [_step("work", DEFAULT_CORE_MIN, _texts(language)["core"])], "fallback"
    return _between(steps, easy), "text" if read else "fallback"


def _lap_step(
    parts: list[dict[str, Any]],
    deel: tuple[str, ...],
    kind: str,
    default: int,
    empty: str,
    language: str = "nl",
) -> dict[str, Any]:
    """Warm-up (with technique) or cool-down: one step until the lap button, its minutes
    RunSynergy's own, every part in the cue."""
    mine = [p for p in parts if p["deel"] in deel]
    minutes = sum(m for p in mine if (m := _minutes(p.get("min")))) or default
    texts = []
    for part in mine:
        text = " ".join(str(part.get("tekst") or "").split())
        text = _PART_HEAD.sub("", text).strip(" ;.")
        if part["deel"] == "techniek" and text:
            text = f"{_texts(language)['part']['techniek']}: {text}"
        if text:
            texts.append(text)
    step = _step(kind, minutes, "")
    step["cue"] = _cue("; ".join(texts) or empty, LAP_CUE_MAX)
    step["until_lap"] = True
    return step


def build(data: dict[str, Any], easy: Easy | None = None, language: str = "nl") -> tuple[str, str]:
    """intervals.icu text for the session, and how the core was read. A trainer workout,
    no target anywhere: warm-up and cool-down until lap, the core one time step per
    RunSynergy block; each cue says what the runners do."""
    tx = _texts(language)
    parts = _main_parts(data)
    core, how = core_steps(data, easy, language)
    steps = _frame(parts, core, language)
    lines = [tx["coach"].format(head=_head(data, language))]
    for part in parts:
        text = " ".join(str(part.get("tekst") or "").split())
        if text:
            lines.append(f"{tx['part'][part['deel']]}: {text}")
    text = workout_model.to_intervals(workout_model.Workout(steps=steps, intro="\n".join(lines)))
    return text, how


def has_content(data: dict[str, Any]) -> bool:
    """Whether RunSynergy gives the training's content yet (#425): parts with text, the
    structured core, or the runner's core and steps. Before that the event's workout is the
    placeholder (kind and minutes) and nothing goes to the watch."""
    parts = [p for p in _main_parts(data) if str(p.get("tekst") or "").strip()]
    return bool(parts or data.get("kern_stappen") or data.get("kern") or data.get("stappen"))


def minutes_of(data: dict[str, Any]) -> int | None:
    """How long the training takes: the minutes of its parts, else the calendar event's own
    length; None when RunSynergy says neither."""
    total = sum(m for p in _main_parts(data) if (m := _minutes(p.get("min"))))
    if total:
        return round(total)
    length = _minutes(data.get("minutes"))
    return round(length) if length else None


def _frame(
    parts: list[dict[str, Any]], core: list[dict[str, Any]], language: str
) -> list[dict[str, Any]]:
    """Warm-up and cool-down until the lap button around the core."""
    tx = _texts(language)
    return [
        _lap_step(
            parts, ("warming_up", "techniek"), "warmup", DEFAULT_WARMUP_MIN, tx["warm"], language
        ),
        *core,
        _lap_step(parts, ("cooling_down",), "cooldown", DEFAULT_COOLDOWN_MIN, tx["cool"], language),
    ]


def _head(data: dict[str, Any], language: str) -> str:
    club = str(data.get("club") or "").strip()
    title = str(data.get("titel") or "").strip()
    return ": ".join(x for x in (club, title) if x) or _texts(language)["group"]


def build_runner(data: dict[str, Any], easy: Easy | None = None, language: str = "nl") -> str:
    """intervals.icu text for a group training he joins as a runner (#425): the group's own
    training, warm-up and cool-down until the lap button, the core on time as the group
    schedule gives it, no target on the watch (the group sets the pace)."""
    parts = _main_parts(data)
    if not parts and data.get("kern"):
        # The runner's schedule (MCP) gives the core as one line and the steps as text.
        parts = [{"deel": "kern", "tekst": str(data["kern"])}]
    tx = _texts(language)
    core, _how = core_steps({**data, "onderdelen": parts}, easy, language)
    steps = _frame(parts, core, language)
    lines = [tx["runner"].format(head=_head(data, language))]
    for part in parts:
        text = " ".join(str(part.get("tekst") or "").split())
        if text:
            lines.append(f"{tx['part'][part['deel']]}: {text}")
    if not _main_parts(data):
        steps_text = "; ".join(" ".join(str(x).split()) for x in data.get("stappen") or [] if x)
        if steps_text:
            lines.append(f"{tx['steps']}: {steps_text}")
    return workout_model.to_intervals(workout_model.Workout(steps=steps, intro="\n".join(lines)))


def same_text(a: str | None, b: str | None) -> bool:
    """Two workout texts that are the same but for trailing spaces."""
    return _norm(a) == _norm(b)


def session_text(session: dict[str, Any]) -> str:
    """A plan session's workout as intervals.icu text, to compare with a built one."""
    return _current_text(session)


def step_cue(text: str, limit: int = CUE_MAX) -> str:
    """A step text the step syntax reads back as text only (``_cue``)."""
    return _cue(text, limit)


def placeholder(name: str, minutes: int, language: str = "nl") -> str:
    """The trainer workout for a "Training geven" fixed moment (#249) before RunSynergy has
    the group's schedule: the same format (warm-up and cool-down each one step until the
    lap button, the core on time, no target anywhere), its length the moment's. When the
    group training is in RunSynergy, adopting it replaces this one (``adopt``)."""
    warm, cool = DEFAULT_WARMUP_MIN, DEFAULT_COOLDOWN_MIN
    if minutes < warm + cool + DEFAULT_CORE_MIN / 3:
        share = minutes / (warm + cool + DEFAULT_CORE_MIN)
        warm, cool = max(round(warm * share), 1), max(round(cool * share), 1)
    core = max(minutes - warm - cool, 1)
    steps = []
    tx = _texts(language)
    for kind, length, text in (
        ("warmup", warm, tx["warm_group"]),
        ("work", core, tx["core"]),
        ("cooldown", cool, tx["cool_group"]),
    ):
        step = _step(kind, length, "" if kind != "work" else text)
        if kind != "work":
            step["cue"] = _cue(text, LAP_CUE_MAX)
            step["until_lap"] = True
        steps.append(step)
    intro = tx["placeholder"].format(name=name)
    return workout_model.to_intervals(workout_model.Workout(steps=steps, intro=intro))


def is_placeholder(text: str | None) -> bool:
    """Is this still the workout ``placeholder`` wrote, in either language? Its fixed words
    say so, whatever the moment's name and length were."""
    found = _norm(text)
    return any(_norm(tx["placeholder"].split("{name}")[1]) in found for tx in TEXTS.values())


def _norm(text: str | None) -> str:
    return "\n".join(line.rstrip() for line in (text or "").strip().splitlines())


def _club_words(club: str) -> list[str]:
    return [w for w in re.split(r"\W+", club.casefold()) if len(w) > 2]


def _pick(session_title: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(candidates) == 1:
        return candidates[0]
    title = (session_title or "").casefold()
    scored = [
        (sum(word in title for word in _club_words(c["extra"].get("club") or "")), c)
        for c in candidates
    ]
    scored.sort(key=lambda pair: -pair[0])
    if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        return scored[0][1]
    return None


def trainings(engine: Engine, start: date, end: date) -> list[dict[str, Any]]:
    """RunSynergy group trainings the athlete coaches in the window."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(planned_item).where(
                planned_item.c.source == SOURCE,
                planned_item.c.kind == "group_training",
                planned_item.c.date.between(start, end),
            )
        ).mappings()
        out = []
        for row in rows:
            extra = dict(row["extra"] or {})
            if extra.get("soort") != "groep":
                continue
            if str(extra.get("rol") or "").casefold() not in COACH_ROLES:
                continue
            out.append({**dict(row), "extra": extra})
    return out


RUN_SPORTS = {"run", "running", "trailrun", "trail_running"}
# Waiting for you and Planning keep a proposal this many days after its day, marked as past.
PAST_DAYS = 2
AHEAD_DAYS = 14


def _planned(engine: Engine, start: date, end: date) -> list[dict[str, Any]]:
    """Every planned session of the current plan in the window."""
    from vibesynergy.query import plan_model

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return []
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.date.between(start, end),
                plan_session.c.status == "planned",
            )
        ).mappings()
        return [dict(r) for r in rows]


def is_coached(session: dict[str, Any]) -> bool:
    """A coached run session ("Training geven"): the one a group training can fill."""
    return (session["sport"] or "").casefold() in RUN_SPORTS and coaching.is_coached_title(
        session["name"], "running"
    )


def is_past(day: date, start: str | None, now: datetime | None) -> bool:
    """Has the training's moment passed? The day before today; today once its start time
    (local ``HH:MM``) is reached. Unknown without ``now``."""
    if now is None:
        return False
    if day != now.date():
        return day < now.date()
    return bool(start) and str(start) <= now.strftime("%H:%M")


def when(proposal: dict[str, Any], language: str = "en") -> str:
    """The day it is for, with the start time when there is one: "do 20-11-2026 19:30"."""
    day = format_user_short_day(date.fromisoformat(proposal["date"]), language)
    return f"{day} {proposal['start']}" if proposal.get("start") else day


def _current_text(session: dict[str, Any]) -> str:
    workout = session.get("workout") or {}
    return workout_model.to_intervals(
        workout_model.Workout(
            steps=list(workout.get("steps") or []),
            intro=session.get("description") or "",
            garmin_block=workout.get("garmin_block") or "",
        )
    )


def proposals(
    engine: Engine,
    start: date,
    end: date,
    *,
    now: datetime | None = None,
    language: str = "nl",
) -> dict[str, dict[str, Any]]:
    """Per plan session id: the RunSynergy training it matches and the workout built from it.

    ``state`` is ``proposed`` (the session differs), ``adopted`` (it already is this
    workout) or ``cancelled`` (RunSynergy cancelled the training). ``past`` says whether
    its moment has passed by ``now`` (local, naive); ``same_day`` lists the plan's other
    planned sessions that day (#113).

    ``language``: of the workout built (#273); one adopted in another language still counts.

    Once the roles are chosen in the RunSynergy link settings (#425) the trainings come in as
    events with their workout (``runsynergy_events``), so there is nothing to propose."""
    from vibesynergy.query import runsynergy

    if runsynergy.roles(engine) is not None:
        return {}
    found = trainings(engine, start, end)
    if not found:
        return {}
    easy = easy_check(engine)
    by_day: dict[date, list[dict[str, Any]]] = {}
    for item in found:
        by_day.setdefault(item["date"], []).append(item)
    planned = _planned(engine, start, end)
    out: dict[str, dict[str, Any]] = {}
    coached_days = set()
    for session in (s for s in planned if is_coached(s)):
        coached_days.add(session["date"])
        training = _pick(session["name"] or "", by_day.get(session["date"], []))
        if training is None:
            continue
        current = _current_text(session)
        out[session["id"]] = _proposal(
            training, session["id"], current, planned, now, easy, language
        )
    from vibesynergy.query import plan_model

    if plan_model.current_plan_id(engine) is None:
        return out  # no plan to add a session to
    for day, items in by_day.items():
        if day in coached_days:
            continue
        # Not in the plan (an optional moment, #275): adopting it adds the session.
        for training in items:
            if training["extra"].get("cancelled"):
                continue
            ident = f"{ADD}{training['source_id']}"
            made = _proposal(training, ident, "", planned, now, easy, language)
            out[ident] = {**made, "adds": True}
    return out


def _proposal(
    training: dict[str, Any],
    ident: str,
    current: str,
    planned: list[dict[str, Any]],
    now: datetime | None,
    easy: Easy | None = None,
    language: str = "nl",
) -> dict[str, Any]:
    """One proposal: the training, the workout built from it and its state against the
    session's workout (``current``; empty for a session still to add)."""
    extra = training["extra"]
    built, how = build(extra, easy, language)
    steps = workout_model.parse_intervals(built).steps
    if extra.get("cancelled"):
        state = "cancelled"
    elif current and _norm(current) in {_norm(build(extra, easy, other)[0]) for other in TEXTS}:
        state = "adopted"
    else:
        state = "proposed"
    day = training["date"]
    return {
        "session_id": ident,
        "date": day.isoformat(),
        "state": state,
        "adds": False,
        "club": extra.get("club"),
        "title": extra.get("titel") or training.get("title"),
        "start": extra.get("start"),
        "url": extra.get("url"),
        "core_read": how,
        "workout": built,
        "steps": steps,
        "current": current,
        "minutes": round(workout_model.total_seconds(steps) / 60),
        "past": is_past(day, extra.get("start"), now),
        "same_day": [
            {"session_id": other["id"], "name": other["name"], "sport": other["sport"]}
            for other in planned
            if other["date"] == day and other["id"] != ident
        ],
    }


def waiting(
    engine: Engine, today: date, now: datetime | None = None, language: str = "nl"
) -> list[dict[str, Any]]:
    """The proposals that wait for the athlete (not adopted), from ``PAST_DAYS`` back to
    ``AHEAD_DAYS`` ahead, by date: Waiting for you and Planning."""
    start, end = today - timedelta(days=PAST_DAYS), today + timedelta(days=AHEAD_DAYS)
    found = proposals(engine, start, end, now=now, language=language)
    return [
        {k: v for k, v in p.items() if k != "current"}
        for p in sorted(found.values(), key=lambda p: (p["date"], p.get("start") or ""))
        if p["state"] != "adopted"
    ]


def proposal_for(
    engine: Engine, session_id: str, around: date, language: str = "nl"
) -> dict[str, Any] | None:
    day = timedelta(days=1)
    found = proposals(engine, around - day, around + day, language=language)
    return found.get(session_id)


def _add(engine: Engine, ident: str, *, author: str, language: str) -> dict[str, Any]:
    """Adopt a group training that has no session in the plan (#275): add it as a
    "Training geven" session on its day. ``adds`` and ``date`` tell the caller to let the AI
    coach adjust that week."""
    from vibesynergy.query import plan_model

    source_id = ident[len(ADD) :]
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(planned_item.c.date).where(
                    planned_item.c.source == SOURCE, planned_item.c.source_id == source_id
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise ValueError("unknown RunSynergy group training")
    proposal = proposals(engine, row["date"], row["date"], language=language).get(ident)
    if proposal is None:
        raise ValueError("no RunSynergy group training to add on this day")
    if proposal["state"] == "cancelled":
        raise ValueError("RunSynergy cancelled this group training")
    label = proposal["club"] or proposal["title"] or ""
    # Both titles mark a training you give (session_purpose).
    title = "Coaching:" if language == "en" else "Training geven"
    name = " ".join(f"{title} {label} {proposal['minutes']}'".split())
    out = plan_model.set_session(
        engine,
        session_id=None,
        day=row["date"],
        name=name,
        sport="Run",
        description=proposal["workout"],
        reason=REASON_EN if language == "en" else REASON,
        author=author,
        slot=ADD_SLOT,
    )
    return {**out, "state": "adopted", "adds": True, "date": row["date"].isoformat(), "name": name}


def adopt(
    engine: Engine, session_id: str, *, author: str = "athlete", language: str = "nl"
) -> dict[str, Any]:
    """Write the RunSynergy workout into the session (a new plan version); for a training
    without its session in the plan (``ADD``), add the session (#275)."""
    from vibesynergy.query import plan_model

    if session_id.startswith(ADD):
        return _add(engine, session_id, author=author, language=language)
    with engine.connect() as conn:
        session = (
            conn.execute(select(plan_session).where(plan_session.c.id == session_id))
            .mappings()
            .first()
        )
    if session is None:
        raise ValueError("unknown plan session")
    proposal = proposal_for(engine, session_id, session["date"], language)
    if proposal is None:
        raise ValueError("no RunSynergy group training matches this session")
    if proposal["state"] == "cancelled":
        raise ValueError("RunSynergy cancelled this group training")
    out = plan_model.set_session(
        engine,
        session_id=session_id,
        day=session["date"],
        # The name says the steps' length, so no name_duration check after adopting.
        name=plan_lint.with_minutes(session["name"] or "", proposal["minutes"]),
        sport=session["sport"],
        description=proposal["workout"],
        reason=REASON_EN if language == "en" else REASON,
        author=author,
        plan_id=session["plan_id"],
        slot=session["slot"],
        template=plan_model.fixed_stamp(engine, session_id),
    )
    return {**out, "state": "adopted", "adds": False}
