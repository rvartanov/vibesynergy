"""The race profile and the race simulation check (#786), from the knowledge base.

The KB article ``race-formats`` holds, next to the distances, ``[profile.<format>.<standard>]``:
``terrain`` per leg (``road``, ``mtb``, ``open_water``, ...) and ``sim`` per leg, the band of
a race simulation as a share of FTP (``{ ride = { unit = "ftp", low, high } }``);
``[terrain_words.<leg>]`` the words a session text names a terrain with and
``[reason_words] any`` the words that introduce a reason. The plan builder makes no
simulation; a simulation is a planned multisport (``multisport.slot_part``) written by the
athlete or the AI coach, and :func:`mismatches` says where its parts differ from the profile.
"""

from __future__ import annotations

import re
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import multisport, race_formats, season_method

_BAND = re.compile(
    r"(\d{2,3}(?:[.,]\d+)?)\s*(?:-|\u2013|tot|to)\s*(\d{2,3}(?:[.,]\d+)?)\s*%\s*"
    r"(?:van\s+(?:de\s+)?|of\s+(?:the\s+)?)?ftp",
    re.IGNORECASE,
)
_TOLERANCE = 0.01  # a band within one percentage point of the profile's is the profile's


def _body(engine: Engine | None) -> str | None:
    from vibesynergy.store.schema import kb_article

    if engine is not None:
        with engine.connect() as conn:
            row = (
                conn.execute(select(kb_article).where(kb_article.c.slug == race_formats.SLUG))
                .mappings()
                .first()
            )
        if row is not None and row["status"] == "active":
            return row["body_md"]
    return race_formats._seed_body()  # pyright: ignore[reportPrivateUsage]


def parse(body_md: str | None) -> dict[str, Any]:
    """The article's profile values in a checked shape: ``profiles`` (format -> standard ->
    ``terrain``, ``sim``), ``words`` (leg -> terrain -> words), ``reasons``, ``legs`` (format ->
    legs). A value in another shape is left out, never guessed."""
    raw = season_method.parse(body_md)
    profiles: dict[str, dict[str, Any]] = {}
    for fmt, standards in (raw.get("profile") or {}).items():
        if not isinstance(standards, dict):
            continue
        for name, table in standards.items():
            if not isinstance(table, dict):
                continue
            terrain = {
                str(k): str(v)
                for k, v in (table.get("terrain") or {}).items()
                if isinstance(v, str)
            }
            sim: dict[str, tuple[float, float]] = {}
            for leg, band in (table.get("sim") or {}).items():
                low, high = (band or {}).get("low"), (band or {}).get("high")
                numbers = [
                    isinstance(x, (int, float)) and not isinstance(x, bool) for x in (low, high)
                ]
                if (band or {}).get("unit") == "ftp" and all(numbers):
                    sim[str(leg)] = (float(cast(float, low)), float(cast(float, high)))
            profiles.setdefault(str(fmt), {})[str(name)] = {"terrain": terrain, "sim": sim}
    words: dict[str, dict[str, list[str]]] = {}
    for leg, labels in (raw.get("terrain_words") or {}).items():
        if isinstance(labels, dict):
            words[str(leg)] = {
                str(label): [str(w).lower() for w in found if isinstance(w, str)]
                for label, found in labels.items()
                if isinstance(found, list)
            }
    reasons = [str(w).lower() for w in ((raw.get("reason_words") or {}).get("any") or [])]
    legs = {
        fmt: [leg for leg in (t.get("legs") or []) if leg != "transition"]
        for fmt, t in (raw.get("formats") or {}).items()
        if isinstance(t, dict)
    }
    return {"profiles": profiles, "words": words, "reasons": reasons, "legs": legs}


def load(engine: Engine | None) -> dict[str, Any]:
    """The profile values of the install's ``race-formats`` article, else of its seed."""
    return parse(_body(engine))


def profile_for(found: dict[str, Any], fmt: str, standard: str | None) -> dict[str, Any] | None:
    """The profile of a standard distance of a format, or None when the KB has none."""
    return ((found.get("profiles") or {}).get(fmt) or {}).get(standard or "")


def _has(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", text) is not None


def _text(session: dict[str, Any]) -> str:
    return f"{session.get('name') or ''}\n{session.get('description') or ''}".lower()


def simulations(sessions: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """The planned multisports among ``sessions``: (date, group) -> parts in order, only the
    groups of two or more parts."""
    groups: dict[tuple[str, str], list[tuple[int, dict[str, Any]]]] = {}
    for s in sessions:
        part = multisport.slot_part(s.get("slot"))
        if part is not None:
            groups.setdefault((s["date"], part[0]), []).append((part[1], s))
    return {
        key: [s for _, s in sorted(found, key=lambda p: p[0])]
        for key, found in groups.items()
        if len(found) >= 2
    }


def mismatches(
    parts: list[dict[str, Any]], profile: dict[str, Any], found: dict[str, Any], legs: list[str]
) -> list[str]:
    """Where the parts of one simulation differ from the race profile, as short stable
    phrases: a sport that is no leg of the race (or out of the race's order), a terrain the
    text names that is not the race's, a band that is not the race's and has no stated
    reason."""
    out: list[str] = []
    order = [leg for leg in legs]
    last = -1
    for part in parts:
        sport = part.get("sport") or ""
        if legs and sport not in legs:
            out.append(f"sport {sport} is no leg of the race")
        elif legs:
            at = order.index(sport)
            if at < last:
                out.append(f"sport {sport} out of the race order")
            last = max(last, at)
    texts = [_text(p) for p in parts]
    for leg, want in (profile.get("terrain") or {}).items():
        for label, words in ((found.get("words") or {}).get(leg) or {}).items():
            if label != want and any(_has(t, w) for t in texts for w in words):
                out.append(f"terrain {leg} {label}, race {want}")
    for leg, (low, high) in (profile.get("sim") or {}).items():
        for part, text in zip(parts, texts, strict=True):
            hit = _BAND.search(text)
            if part.get("sport") != leg or hit is None:
                continue
            said = [float(x.replace(",", ".")) / 100 for x in hit.groups()]
            if abs(said[0] - low) <= _TOLERANCE and abs(said[1] - high) <= _TOLERANCE:
                continue
            if any(_has(text, w) for w in found.get("reasons") or []):
                continue
            out.append(
                f"band {leg} {said[0] * 100:.0f}-{said[1] * 100:.0f}, "
                f"race {low * 100:.0f}-{high * 100:.0f}, no reason"
            )
    return out
