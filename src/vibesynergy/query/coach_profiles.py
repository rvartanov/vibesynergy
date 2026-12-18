"""The AI coach's profile (#468): its character and coaching type, chosen from ready-made ones.

A profile is a knowledge-base article of the topic ``coach-profile`` (a shipped seed, so
profiles grow and change without a release). The article holds a Dutch and an English
section: ``name:``, ``line:`` and ``type:`` lines, then the text, a short prose "soul".

The athlete picks one (the policy's ``profile``, a slug) and may make it their own: the edit
is a private article that supplements the profile, so resetting archives that article and the
ready-made text is back. Nothing here changes a ready-made profile.

The AI coach reads the chosen profile in every run (the ``coach_profile`` context block)
after the fixed prompt, whose safety knowledge (pain, illness, seeing a clinician) and
wording rules come first and win over any profile.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.engine import Engine

from vibesynergy.query import coach, kb_language, knowledge

TOPIC = "coach-profile"
OWN_PREFIX = "own-"
CUSTOM_MAX = 6000
LANGUAGES = ("nl", "en")
_HEADINGS = {"nederlands": "nl", "english": "en"}
_META = re.compile(r"^(name|line|type):\s*(.*)$")


# What the context block tells the AI coach about the athlete's two choices.
_HUMOUR_LINES = {
    "none": "humor: geen; hou het zakelijk",
    "little": "humor: een beetje, droog en luchtig",
    "often": "humor: vaak en warm, nooit ten koste van de atleet",
}
_STRICTNESS_LINES = {
    "gentle": "strengheid: zacht; laat ruimte voor de dag zoals hij is",
    "balanced": "strengheid: gemiddeld; duidelijk advies, ruimte voor de dag",
    "strict": "strengheid: stevig; duidelijke normen, nooit beschamend",
}
_DETAIL_LINES = {
    "concise": "uitleg: beknopt",
    "standard": "uitleg: gewoon",
    "detailed": "uitleg: uitgebreid",
}
_LANGUAGE_LINES = {"nl": "taal van het advies: Nederlands", "en": "taal van het advies: English"}


def own_slug(slug: str) -> str:
    """The slug of the athlete's own version of a profile."""
    return f"{OWN_PREFIX}{slug}"


def parse(body_md: str) -> dict[str, dict[str, str]]:
    """The language sections of a profile article: ``{lang: {name, line, type, text}}``."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for raw in str(body_md or "").splitlines():
        if raw.startswith("## "):
            lang = _HEADINGS.get(raw[3:].strip().casefold())
            current = sections.setdefault(lang, []) if lang else None
            continue
        if current is not None:
            current.append(raw)
    parsed: dict[str, dict[str, str]] = {}
    for lang, lines in sections.items():
        meta: dict[str, str] = {}
        rest = list(lines)
        while rest and (not rest[0].strip() or _META.match(rest[0])):
            line = rest.pop(0)
            found = _META.match(line)
            if found:
                meta[found.group(1)] = found.group(2).strip()
        parsed[lang] = {
            "name": meta.get("name", ""),
            "line": meta.get("line", ""),
            "type": meta.get("type", ""),
            "text": "\n".join(rest).strip(),
        }
    return parsed


def _section(parsed: dict[str, dict[str, str]], lang: str) -> dict[str, str]:
    return parsed.get(lang) or parsed.get("en") or next(iter(parsed.values()), {})


def _product_articles(engine: Engine) -> list[dict[str, Any]]:
    return [
        row
        for row in knowledge.list_articles(engine, status=knowledge.ACTIVE)
        if row["topic"] == TOPIC and row["layer"] == knowledge.PRODUCT
    ]


def _own(engine: Engine, slug: str) -> dict[str, Any] | None:
    try:
        found = knowledge.get_article(engine, own_slug(slug))
    except LookupError:
        return None
    return found if found["status"] == knowledge.ACTIVE else None


def policy_values(engine: Engine) -> dict[str, Any]:
    active = coach.state(engine, "policy").get("active") or {}
    return {**coach.Policy().model_dump(), **(active.get("payload") or {})}


def listing(engine: Engine, lang: str = "nl") -> dict[str, Any]:
    """The ready-made profiles in ``lang``, the chosen one and the athlete's own versions."""
    lang = lang if lang in LANGUAGES else "nl"
    policy = policy_values(engine)
    profiles = []
    for row in _product_articles(engine):
        article = knowledge.get_article(engine, row["slug"])
        section = _section(parse(article["body_md"]), lang)
        own = _own(engine, row["slug"])
        profiles.append(
            {
                "slug": row["slug"],
                "name": section.get("name") or article["title"],
                "line": section.get("line", ""),
                "type": section.get("type", ""),
                "text": section.get("text", ""),
                "custom": bool(own),
                "custom_text": own["body_md"] if own else None,
                "custom_version": own["version"] if own else None,
            }
        )
    return {
        "profiles": profiles,
        "chosen": policy.get("profile") or "",
        "humour": policy.get("humour", "profile"),
        "strictness": policy.get("strictness", "profile"),
    }


def _one(engine: Engine, slug: str) -> dict[str, Any]:
    if not any(row["slug"] == slug for row in _product_articles(engine)):
        raise LookupError(f"no coach profile {slug}")
    return knowledge.get_article(engine, slug)


def save_custom(engine: Engine, slug: str, text: str, *, author: str = "user") -> dict[str, Any]:
    """The athlete's own text for a profile: a private article that supplements it."""
    article = _one(engine, slug)
    text = str(text or "").strip()
    if not text:
        raise ValueError("write the profile text, or reset to the ready-made one")
    if len(text) > CUSTOM_MAX:
        raise ValueError(f"keep the profile text within {CUSTOM_MAX:,} characters")
    knowledge.upsert_article(
        engine,
        slug=own_slug(slug),
        title=f"{article['title']} (eigen versie)",
        body_md=text,
        topic=TOPIC,
        status=knowledge.ACTIVE,
        layer=knowledge.PRIVATE,
        supplements=slug,
        author=author,
    )
    return {"slug": slug, "custom": True}


def reset_custom(engine: Engine, slug: str, *, author: str = "user") -> dict[str, Any]:
    """Back to the ready-made text. The own version is archived, so its versions stay."""
    _one(engine, slug)
    if _own(engine, slug) is not None:
        knowledge.upsert_article(
            engine, slug=own_slug(slug), status=knowledge.ARCHIVED, author=author
        )
    return {"slug": slug, "custom": False}


def choose(engine: Engine, changes: dict[str, Any], *, actor: str = "portal") -> dict[str, Any]:
    """Set the policy's ``profile``, ``humour``, ``strictness``, ``detail`` or ``language`` and
    activate it.

    Everything else in the policy stays as it is. An empty ``profile`` means none."""
    allowed = {"profile", "humour", "strictness", "detail", "language"}
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"cannot set: {', '.join(sorted(unknown))}")
    slug = changes.get("profile")
    if slug:
        _one(engine, slug)
    head = coach.state(engine, "policy")
    payload = {**policy_values(engine), **changes}
    draft = coach.save_draft(
        engine, "policy", payload, expected_version=head["version"], actor=actor, reason=None
    )
    return coach.activate(engine, "policy", expected_version=draft["version"], actor=actor)


def coach_language(engine: Engine, settings: Any) -> str:
    """The language the AI coach writes in: the coach language chosen in the policy, else the
    portal language, else Dutch for a background task (``kb_language.pick_language``)."""
    return kb_language.resolve_language(settings, policy_values(engine).get("language"))


def block(engine: Engine, language: str) -> str:
    """The text the AI coach reads in every run: the chosen profile and the athlete's two
    choices, or "" when none is chosen. ``language`` is the advice language when the policy
    says "auto". The fixed prompt's safety knowledge and wording rules come first."""
    policy = policy_values(engine)
    slug = policy.get("profile") or ""
    if not slug:
        return ""
    lang = kb_language.pick_language(policy.get("language"), language)
    try:
        article = _one(engine, slug)
    except LookupError:
        return ""
    section = _section(parse(article["body_md"]), lang)
    own = _own(engine, slug)
    text = own["body_md"].strip() if own else section.get("text", "")
    if not text:
        return ""
    settings = [
        _HUMOUR_LINES.get(policy.get("humour", "profile")),
        _STRICTNESS_LINES.get(policy.get("strictness", "profile")),
        _DETAIL_LINES.get(policy.get("detail", "concise")),
        _LANGUAGE_LINES.get(policy.get("language", "auto")),
    ]
    head = (
        "Dit is jouw karakter en coachstijl. Veiligheid (pijn, ziekte, naar een arts of "
        "fysio) en de schrijfregels hierboven gaan altijd voor; het profiel bepaalt alleen "
        "hoe je klinkt."
    )
    name = section.get("name") or article["title"]
    kind = section.get("type")
    title = f"Profiel: {name}" + (f" ({kind})" if kind else "")
    choices = "; ".join(s for s in settings if s)
    return "\n".join(
        part
        for part in (head, title, text, f"Keuzes van de atleet: {choices}." if choices else "")
        if part
    )
