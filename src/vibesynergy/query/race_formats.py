"""Race distances and multisport formats: coaching content, from the knowledge base (#424).

The KB article ``race-formats`` holds one fenced ``toml`` block (like ``event-kinds``):

- ``[sports.<sport>]``: ``presets_m`` the distance chips of a single-sport race, in metres;
  ``elevation`` (a field for the elevation gain) and ``elevation_optional``; ``water`` (pool
  or open water);
- ``[formats.<format>]``: ``legs``, the legs of a multisport race in order, and
  ``[formats.<format>.standards.<name>]`` with ``distances_m``, one per leg;
- ``[legs] add``: the legs "Add a leg" offers.

The names of sports, formats and legs are the vocabulary of ``item_sports``; a value the
article has in another shape or for an unknown name is left out, never guessed. An install
without the article reads the product seed (``docs/kb``); without either every list is empty
and the sheet shows a free distance.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import item_sports, season_method

SLUG = "race-formats"
_MAX_M = 1_000_000.0


def _metres(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= _MAX_M else None


def parse(body_md: str) -> dict[str, Any]:
    """The article's values in a checked shape: ``sports``, ``formats``, ``leg_sports``."""
    raw = season_method.parse(body_md) or {}
    sports: dict[str, Any] = {}
    for sport, table in (raw.get("sports") or {}).items():
        if sport not in item_sports.RACE_SPORTS or not isinstance(table, dict):
            continue
        presets = [m for m in (_metres(v) for v in table.get("presets_m") or []) if m]
        sports[sport] = {
            "presets_m": presets,
            "elevation": table.get("elevation") is True,
            "elevation_optional": table.get("elevation_optional") is True,
            "water": table.get("water") is True,
        }
    formats: dict[str, Any] = {}
    for fmt, table in (raw.get("formats") or {}).items():
        if fmt not in item_sports.FORMATS or not isinstance(table, dict):
            continue
        legs = [leg for leg in table.get("legs") or [] if leg in item_sports.LEG_SPORTS]
        standards: dict[str, list[float]] = {}
        for name, std in (table.get("standards") or {}).items():
            found = [_metres(v) for v in (std or {}).get("distances_m") or []]
            if len(found) == len(legs) and all(m is not None for m in found):
                standards[str(name)] = [float(m or 0) for m in found]
        formats[fmt] = {"legs": legs, "standards": standards}
    add = [leg for leg in (raw.get("legs") or {}).get("add") or [] if leg in item_sports.LEG_SPORTS]
    return {
        "sports": sports,
        "formats": formats,
        "leg_sports": add,
        "plan_bands": _bands(raw.get("plan_bands")),
    }


def _bands(raw: Any) -> dict[str, Any]:
    """``[plan_bands.<sport>]`` in a checked shape (#802): per builder sport ``by`` (the leg
    that decides), ``bands`` (``distance``, ``upto_km``, ``ref_km`` per leg; ascending) and
    the ``scale`` limits. A band or table in another shape is left out."""
    out: dict[str, Any] = {}
    for sport, table in (raw or {}).items() if isinstance(raw, dict) else ():
        if not isinstance(table, dict) or table.get("by") not in LEGS:
            continue
        rows: list[dict[str, Any]] = []
        for band in table.get("bands") or []:
            refs = band.get("ref_km") if isinstance(band, dict) else None
            if not isinstance(refs, dict) or not isinstance(band.get("distance"), str):
                continue
            ref = {k: _km(v) for k, v in refs.items() if k in LEGS}
            upto = _km(band.get("upto_km"))
            if upto is None or table["by"] not in ref or any(v is None for v in ref.values()):
                continue
            rows.append({"distance": band["distance"], "upto_km": upto, "ref_km": ref})
        if rows and [r["upto_km"] for r in rows] == sorted(r["upto_km"] for r in rows):
            low, high = _km(table.get("scale_min")), _km(table.get("scale_max"))
            out[str(sport)] = {
                "by": table["by"],
                "bands": rows,
                "scale": (low or 0.5, high or 1.5),
            }
    return out


LEGS = ("swim", "ride", "run")


def _km(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


def _seed_body() -> str | None:
    from vibesynergy.query import kb_seeds

    try:
        return next((s.body_md for s in kb_seeds.load() if s.slug == SLUG), None)
    except kb_seeds.SeedError:
        return None


def load(engine: Engine | None) -> dict[str, Any]:
    """The article's values plus ``_version``: the install's article when it is there, else
    its product seed (``_version`` "seed"; an install that has not synced the KB yet), else
    empty lists."""
    from vibesynergy.store.schema import kb_article

    row = None
    if engine is not None:
        with engine.connect() as conn:
            row = (
                conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
            )
    if row is not None and row["status"] == "active":
        return {**parse(row["body_md"]), "_version": row["version"]}
    body = _seed_body()
    if body is None:
        return {"sports": {}, "formats": {}, "leg_sports": [], "plan_bands": {}, "_version": None}
    return {**parse(body), "_version": "seed"}


def standard_legs(formats: dict[str, Any], fmt: str, name: str) -> list[dict[str, Any]] | None:
    """The legs of standard distance ``name`` of ``fmt``, as stored; None when unknown."""
    table = (formats.get("formats") or {}).get(fmt) or {}
    distances = (table.get("standards") or {}).get(name)
    if distances is None:
        return None
    return [
        {"sport": leg, "distance_m": None if leg == "transition" else m}
        for leg, m in zip(table["legs"], distances, strict=True)
    ]


def standard_of(
    formats: dict[str, Any], fmt: str | None, legs: list[dict[str, Any]] | None
) -> str | None:
    """The standard distance these legs are (same sports in order, same distances), or None."""
    if not fmt or not legs:
        return None
    table = (formats.get("formats") or {}).get(fmt) or {}
    for name in table.get("standards") or {}:
        std = standard_legs(formats, fmt, name) or []
        if [(x["sport"], x["distance_m"]) for x in std] == [
            (x.get("sport"), x.get("distance_m")) for x in legs
        ]:
            return name
    return None
