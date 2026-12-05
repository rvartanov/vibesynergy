"""The plan's rules on paper (#331): what the coach booklet and the plan export print.

The plan itself is the plan model (``plan_model``): its weeks, sessions and notes. Its rules
come from these places:

1. **The method the athlete chose** (the plan builder's settings, else the plan model's
   method, else the built-in one): the knowledge-base rules its article cites (``kb`` of its
   adjust rules, ``kb_rules`` of its templates), each only while it is in use. A rule of an
   archived article, or one that does not exist, is left out (the lint names it).
2. Until it is archived, an active plan article of before the plan builder (slug
   ``*-plan``, ``knowledge.legacy_plan``): its rules in use, after the method's. The lint
   asks to archive it once what is unique in it has moved.
3. **The athlete's own supplements** from the private layer (agreements, limits and race
   notes, §11.7 of the #331 design). That layer is not built yet: ``private_supplements`` is
   the hook and adds nothing until it is. Product text never holds them.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.store.schema import kb_article, kb_rule


def chosen(engine: Engine, today: date, data_dir: Path | None = None) -> dict[str, Any]:
    """The plan builder's settings as they stand: the current plan's defaults (its method)
    with what the athlete chose on top."""
    from vibesynergy.query import plan_builder

    current = dict(plan_builder.defaults(engine, today))
    if data_dir is not None:
        current.update(plan_builder.chosen_settings(data_dir))
    return current


def _rule_texts(engine: Engine, ids: list[str]) -> list[dict[str, str]]:
    """The text of each rule in use among ``ids``, in the order given."""
    if not ids:
        return []
    with engine.connect() as conn:
        rows = conn.execute(
            select(kb_rule.c.id, kb_rule.c.text)
            .join(kb_article, kb_article.c.id == kb_rule.c.article_id)
            .where(
                kb_rule.c.id.in_(ids),
                kb_rule.c.active.is_(True),
                kb_article.c.status == "active",
            )
        ).all()
    text = {r.id: r.text for r in rows}
    return [{"id": rid, "text": text[rid]} for rid in ids if rid in text]


def private_supplements(engine: Engine, today: date) -> list[dict[str, str]]:
    """The athlete's own additions to the plan's rules, from the private layer (#331, step
    3 of the design: agreements, limits and race notes with their race and end date). Not
    built yet, so nothing: no product article and no coach memory is read here."""
    return []


def rules(
    engine: Engine, today: date, settings: dict[str, Any] | None = None, lang: str = "nl"
) -> dict[str, Any]:
    """The method (id, name, article) and the rules to print: the method's rules in use,
    then the private supplements. ``settings`` are the builder's (``chosen``)."""
    from vibesynergy.query import plan_methods

    current = settings if settings is not None else chosen(engine, today)
    defn = plan_methods.get(engine, current.get("method") or plan_methods.BUILTIN)
    method = None
    out: list[dict[str, str]] = []
    if defn is not None:
        method = {"id": defn.id, "name": defn.name(lang), "article": plan_methods.PREFIX + defn.id}
        cited = plan_methods.cited_rules(defn, current.get("sport"), current.get("distance"))
        out = [{**r, "source": "method"} for r in _rule_texts(engine, cited)]
    # A plan article of before the plan builder still counts until it is archived.
    from vibesynergy.query import knowledge

    seen = {r["id"] for r in out}
    for rule in (knowledge.legacy_plan(engine) or {}).get("rules") or []:
        if rule["id"] not in seen:
            out.append({"id": rule["id"], "text": rule["text"], "source": "legacy_plan"})
            seen.add(rule["id"])
    out += [{**r, "source": "private"} for r in private_supplements(engine, today)]
    return {"method": method, "rules": out}
