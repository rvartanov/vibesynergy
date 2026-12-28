"""The season method: the coaching values of the season layer, from the knowledge base (#229).

Coaching values never come from code. The season layer reads them from the knowledge-base
article ``season-method``: one fenced ``toml`` block, like the workout method (#142). The
athlete approves the article and every change to it (``vibesynergy_kb_propose_change``).
There is no seed in code: until the article is there, ``load`` returns an empty method and
each reader says what it does without the value.

The tables it reads (see the PR of #229 phase 2 for the proposed text):

- ``[stability]``: how large a revision may be beyond the plan horizon before its entry
  says "grote wijziging buiten de horizon": ``max_weeks`` (weeks whose phase, kind, hours
  or targets change), ``max_hours_share`` (how much a week's hours may move, as a share)
  and ``max_sessions`` (sessions added, changed or removed). A value that is missing
  allows nothing, so every such change is called large. It only decides that flag: a
  revision is applied either way (the athlete's decision of 01-12-2026).
- ``[races.A]``, ``[races.B]``, ``[races.C]``: what a race of that priority does to the
  plan. ``taper_weeks`` (a later race that ends the season), ``recovery_weeks`` (after an A
  race, before the next block), ``week_hours_share`` (the hours of a B or C race's week as a
  share of what the week would have), ``easy_days_before`` and ``easy_days_after`` (days
  around the race with only easy sessions: a harder one becomes its ``easier`` template),
  ``long_share`` (the long sessions of a B or C race's week keep this share of their
  minutes, #290 F30) and ``recovery_days`` (rows ``{ up_to_minutes, days }``: that many
  days after a B or C race of that length hold no test, key or hard session, #290 F32).
  Without these two the plan names the missing rule and does what it did before.
- ``[race_length]``: ``minutes_per_km`` per sport, to estimate how long a race without a
  goal time takes (#290 F31, F32: a long race is that week's long session; the recovery
  days go by the race's length). Without it such a race has no length.
- ``[events.<kind>]``: ``train = false`` for an event kind without training on its days.
  The kind ``unavailable`` means just that, so it needs no rule.
- ``[builder]`` and ``[pattern]``: the plan builder's shares and weekly pattern (#155). The
  builder still has these in code (``plan_builder``); a value here wins over it.
- ``[recent]``: building on the recent training (#251, ``recent_start``): ``lookback_weeks``,
  ``max_ramp``, ``missed_share``, ``missed_in_average``, ``missed_is_recovery``,
  ``injury_max_ramp``, ``hold_below_form_pct`` and ``test_fresh_weeks``. Without every one of
  them the build names the missing rule and starts from the settings alone.
  ``test_fresh_weeks`` is also the least weeks between two tests of a sport (#290 F21).
- ``[race_sim]``: what follows a race simulation (#290 F26): ``long_share`` (the long
  sessions within ``within_days`` days after it keep this share of their minutes;
  ``test_free_days`` and ``test_free_before``: that many days after and before it hold no
  test, #784). Without ``long_share`` the
  plan names the missing rule and the long sessions stay as they are.
- ``[brick_pair.<distance>]``: the long brick as a ride+run pair (BRICK-2, #786; see
  ``brick_pairs``): ``last_weeks``, ``count_min``, ``count_max``, ``ride_min``, ``ride_max``,
  ``run_min``, ``run_max``, ``days_before_race``, ``ride_templates``. ``brick.grows`` counts
  only valid pairs.
- ``[blocks]``: race blocks for a B or C race in another sport (#254, ``race_blocks``):
  ``max_borrow_share``, ``taper_share``, ``hard_gap_days``, ``[blocks.priority.<P>]``
  ``sharpen``, ``[blocks.propose]`` ``c_within_days`` and per sport its ``method``,
  ``roles``, ``templates`` and ``[[blocks.<sport>.doses]]`` (see
  ``docs/plan-methods/README.md``). Without it no block is made and the rule is named.
- ``[limits.<sport>.<role>]``: the minutes of one session (#268), and ``grow``: how a long
  session builds to its maximum before the taper (#285, ``plan_builder.grow_target``), with
  ``grow.step``: the most minutes it gains from one load week to the next (#290,
  ``plan_builder.LongSessions``). ``[limits.<sport>.key]`` holds the key sessions (#290).
- ``[progression]``: how a key session builds up over the load weeks of a phase (#789,
  ``workout_library.progressed``). Without it a key session stays the same.
- ``[split.<sport>]``: the share of the hours per sport of a plan with several sports
  (#285). The builder still has its own in code (``plan_builder.SPLITS``); a rule here, or
  the training method's, wins over it.
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

SLUG = "season-method"
_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)


def article(engine: Engine | None) -> dict[str, Any] | None:
    """The active ``season-method`` article (slug, version, body), or None."""
    if engine is None:
        return None
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        row = conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
    if row is None or row["status"] != "active":
        return None
    return dict(row)


def parse(body_md: str | None) -> dict[str, Any]:
    """The block's tables; empty when the article has no block or it is not TOML."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return {}
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def load(engine: Engine | None) -> dict[str, Any]:
    """The season method in use: the article's tables plus ``_version`` (None without one)."""
    found = article(engine)
    if found is None:
        return {"_version": None}
    return {**parse(found["body_md"]), "_version": found["version"]}


def _table(method: dict[str, Any], *path: str) -> dict[str, Any] | None:
    node: Any = method
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else None


def number(method: dict[str, Any], *path: str) -> float | None:
    """A number in the method (``number(m, "races", "B", "taper_weeks")``), or None."""
    *table, key = path
    found = _table(method, *table)
    value = found.get(key) if found else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


def stability(method: dict[str, Any]) -> dict[str, Any] | None:
    """The stability rule, or None when the article does not have it."""
    return _table(method, "stability")


def race_rule(method: dict[str, Any], priority: str | None) -> dict[str, Any] | None:
    return _table(method, "races", priority or "")


def trains_on(method: dict[str, Any], kind: str) -> bool:
    """Whether the athlete trains on the days of an event of this kind."""
    if kind == "unavailable":
        return False
    rule = _table(method, "events", kind)
    return not (rule is not None and rule.get("train") is False)
