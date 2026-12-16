"""When a sport is "on track" this week (#424 phase c): coaching content, from the KB.

The KB article ``week-on-track`` holds one fenced ``toml`` block (like ``race-formats``):
``[default]``, ``[sports.<family>]``, ``[methods.<method>]`` and
``[methods.<method>.sports.<family>]``, each with ``behind_min`` (minutes) and
``behind_share`` (0..1). A sport is on track while it is at most the larger of the two
behind what the plan expected so far. A value in another shape is left out, never guessed;
without the article (install or seed) nothing is judged.
"""

from __future__ import annotations

import copy
import functools
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import season_method

SLUG = "week-on-track"
KEYS = ("behind_min", "behind_share")


def _clean(table: Any) -> dict[str, float]:
    if not isinstance(table, dict):
        return {}
    out: dict[str, float] = {}
    minutes = table.get("behind_min")
    if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes >= 0:
        out["behind_min"] = float(minutes)
    share = table.get("behind_share")
    if isinstance(share, (int, float)) and not isinstance(share, bool) and 0 <= share <= 1:
        out["behind_share"] = float(share)
    return out


def parse(body_md: str | None) -> dict[str, Any]:
    """The article's thresholds in a checked shape. Read once per exact text (a page asks
    for them once per week it shows); every call gets its own copy."""
    return copy.deepcopy(_parsed(body_md or ""))


@functools.lru_cache(maxsize=8)
def _parsed(body_md: str) -> dict[str, Any]:
    raw = season_method.parse(body_md) or {}
    methods: dict[str, Any] = {}
    for name, table in (raw.get("methods") or {}).items():
        if not isinstance(table, dict):
            continue
        methods[str(name)] = {
            "default": _clean(table),
            "sports": {str(k): _clean(v) for k, v in (table.get("sports") or {}).items()},
        }
    return {
        "default": _clean(raw.get("default")),
        "sports": {str(k): _clean(v) for k, v in (raw.get("sports") or {}).items()},
        "methods": methods,
    }


def _seed_body() -> str | None:
    from vibesynergy.query import kb_seeds

    try:
        return next((s.body_md for s in kb_seeds.load() if s.slug == SLUG), None)
    except kb_seeds.SeedError:
        return None


def load(engine: Engine | None) -> dict[str, Any]:
    """The install's active article, else the product seed, else no thresholds."""
    from vibesynergy.store.schema import kb_article

    row = None
    if engine is not None:
        with engine.connect() as conn:
            row = (
                conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
            )
    if row is not None and row["status"] == "active":
        return parse(row["body_md"])
    return parse(_seed_body())


def threshold(kb: dict[str, Any], family: str | None, method: str | None = None) -> dict | None:
    """``{"behind_min", "behind_share"}`` for this sport and method, most specific first;
    None when the article gives no complete threshold."""
    found: dict[str, float] = {}
    layers = []
    own = (kb.get("methods") or {}).get(method or "") or {}
    layers.append((own.get("sports") or {}).get(family or "") or {})
    layers.append(own.get("default") or {})
    layers.append((kb.get("sports") or {}).get(family or "") or {})
    layers.append(kb.get("default") or {})
    for layer in layers:
        for key in KEYS:
            if key not in found and key in layer:
                found[key] = layer[key]
    return found if len(found) == len(KEYS) else None


def judge(done_s: float, expected_s: float, rule: dict[str, float] | None) -> dict[str, Any]:
    """``state``: ``ahead``, ``on_track`` or ``behind`` (None without a rule or nothing
    expected yet), and ``behind_s``, how far behind the expected time."""
    behind = max(0.0, (expected_s or 0) - (done_s or 0))
    if rule is None or not expected_s:
        return {"state": None if rule is None else "on_track", "behind_s": round(behind, 1)}
    allowed = max(rule["behind_min"] * 60, rule["behind_share"] * expected_s)
    if done_s > expected_s:
        state = "ahead"
    elif behind <= allowed:
        state = "on_track"
    else:
        state = "behind"
    return {"state": state, "behind_s": round(behind, 1)}


def judge_distance(
    done_m: float | None, expected_m: float | None, rule: dict[str, float] | None
) -> dict[str, Any]:
    """The same judgement in metres: ``distance_state`` (``ahead``, ``on_track``, ``behind``;
    None without a rule) and ``behind_m``. Only the share of the threshold applies: its
    minutes have no distance."""
    behind = max(0.0, (expected_m or 0) - (done_m or 0))
    if rule is None:
        return {"distance_state": None, "behind_m": round(behind, 1)}
    if not expected_m:
        return {"distance_state": "on_track", "behind_m": round(behind, 1)}
    if (done_m or 0) > expected_m:
        state = "ahead"
    elif behind <= rule["behind_share"] * expected_m:
        state = "on_track"
    else:
        state = "behind"
    return {"distance_state": state, "behind_m": round(behind, 1)}
