"""Swim technique drills, chosen systematically ("I don't know what to do
exactly"; it must be systematic and use my equipment, not all of it in one session).

The technique swim rotates through the focuses of the method, one per ISO week. Each focus has
its drills for the 8x50 (each ``cue_repeat`` times in a row) and one way to swim the 100s, with
the equipment they need. A drill whose equipment the athlete lacks falls back to its plain
version. The step's cue is short, so it fits the watch.

The code here only picks from the rotation. Which focuses there are, their order, the drills,
their equipment, cues, instructions and the intro text are the ``[swim_drills]`` table of the
workout method (knowledge-base article ``workout-method``, #155); the functions take that
table (``Method.settings["swim_drills"]``, validated when read). Background and sources:
knowledge-base article ``swim-technique-drills``.
"""

from __future__ import annotations

from typing import Any

EVERY = "every_drill"  # a method setting: explain every drill, as sessions built before did
Plan = dict[str, Any]  # the [swim_drills] table of the workout method


def _pick(words: dict[str, str], lang: str) -> str:
    return words["nl"] if lang == "nl" else words["en"]


def focus_for_week(plan: Plan, iso_week: int) -> str:
    foci = plan["foci"]
    return foci[(iso_week - 1) % len(foci)]


def _have(kit: list[str], equipment: list[str] | tuple[str, ...]) -> bool:
    return all(k in equipment for k in kit)


def how(plan: Plan, focus: str, lang: str = "nl") -> list[tuple[str, str]]:
    """(cue, instruction) for the drills of a focus."""
    out = []
    for drill in plan["focus"][focus]["drills"]:
        have = _have(drill["equipment"], plan["equipment"])
        cue = _pick(drill["cue"] if have else drill["plain"], lang)
        out.append((cue, _pick(drill["how"], lang)))
    return out


def drill_cues(
    plan: Plan, focus: str, lang: str = "nl", equipment: tuple[str, ...] | None = None
) -> list[str]:
    """The drill cues of a focus, each as plain when its kit is missing."""
    kit = plan["equipment"] if equipment is None else equipment
    return [
        _pick(d["cue"] if _have(d["equipment"], kit) else d["plain"], lang)
        for d in plan["focus"][focus]["drills"]
    ]


def hundred_cue(
    plan: Plan, focus: str, lang: str = "nl", equipment: tuple[str, ...] | None = None
) -> str:
    kit = plan["equipment"] if equipment is None else equipment
    hundred = plan["focus"][focus]["hundred"]
    if not _have(hundred["equipment"], kit):
        return _pick(plan["easy"], lang)
    return _pick(hundred, lang)


def intro(plan: Plan, focus: str, lang: str = "nl", drills: int | None = None) -> str:
    """The focus and its drills explained. ``drills``: how many of them the session holds,
    counted from the first; what it does not hold is not named."""
    name = _pick(plan["focus"][focus]["name"], lang)
    lines = [f"• {cue}: {text}" for cue, text in how(plan, focus, lang)[:drills] if text]
    head = _pick(plan["intro"], lang).replace("{focus}", name)
    label = _pick(plan["drills_label"], lang)
    return head + (f"\n{label}\n" + "\n".join(lines) if lines else "")


def details(plan: Plan, focus: str, lang: str = "nl") -> list[dict[str, Any]]:
    """For the coach and the page: each drill with its kit."""
    return [
        {"cue": _pick(d["cue"], lang), "equipment": list(d["equipment"])}
        for d in plan["focus"][focus]["drills"]
    ]
