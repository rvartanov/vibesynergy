"""What comes after a block without a race (#1226, docs/design/plan-templates.md, "A block
without a race"): one proposal near its end, and the same offer in the plan form.

A plan without a race ends; nothing follows by itself. When its test is done, or on its last two
days, the athlete gets one decision in the inbox: the same kind of block again from next Monday,
or the way to a race that came into the calendar since. Its reason is the outcome of the test and
what was really done in the last weeks; the block itself starts from that as well, as every new
plan from a template does (``start_answers``). A yes makes the plan as one change with undo, a no
is kept, and a proposal for a plan that is no longer there is taken back.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, or_, select, update

from vibesynergy import i18n
from vibesynergy.core import localisation
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_blocks
from vibesynergy.query import template_season as ts

log = logging.getLogger(__name__)

NEXT = "next_block"  # in the arguments of the proposal: the key of the block that ends
LAST_DAYS = 1  # without a test that was done: from the day before the last one on
# A block that ended longer ago gets no first proposal any more; the form still has the offer.
LATE_DAYS = 28
# Per sport the threshold its test measures, and whether a higher value is the better one.
MEASURES = {"run": ("threshold_pace", False), "ride": ("ftp", True), "swim": ("css", False)}


def ending(engine: Engine, data_dir: Any) -> dict[str, Any] | None:
    """The block the plan there is was made for, with its last day; None for any other plan, for
    other settings than that block's, and with the plan templates off."""
    from vibesynergy.query import plan_builder, plan_model

    if data_dir is None or not ts.enabled():
        return None
    record = ts.stored(engine, plan_model.current_plan_id(engine))
    current = plan_builder.chosen_settings(data_dir)
    if record is None or record.get("kind") != ts.TEMPLATE or plan_blocks.asked(current) is None:
        return None
    until = date.fromisoformat(current["goal"][plan_blocks.UNTIL])
    if record["key"] != plan_blocks.key(current, until):
        return None
    return {"key": record["key"], "until": until, "settings": current, "sport": current["sport"]}


# --- what was done ----------------------------------------------------------------------------


def test_outcome(engine: Engine, sport: str, until: date, today: date) -> dict[str, Any]:
    """The test in the last week of a block: ``state`` is ``none`` (there is none in the plan),
    ``open`` (not done), ``done`` (done, with nothing worked out from it yet), ``first`` (no
    threshold to compare it with), or ``better``, ``same`` or ``lower`` than the one before.
    ``confirmed``: whether the athlete took the new threshold over."""
    from vibesynergy.query import race_test_marks
    from vibesynergy.store.schema import athlete_threshold as t

    days = [until - timedelta(days=n) for n in range(6, -1, -1)]
    planned = [d for d in days if race_test_marks.test_sessions(engine, d)]
    if not planned:
        return {"state": "none"}
    done = [d for d in planned if d <= today and race_test_marks.tests_done(engine, d)]
    if not done:
        return {"state": "open"}
    metric, higher = MEASURES[sport]
    names = ("ride", "bike") if sport == "ride" else (sport,)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.value, t.c.date_set, t.c.method, t.c.status)
            .where(
                t.c.sport.in_(names),
                t.c.metric == metric,
                or_(t.c.status != "rejected", t.c.status.is_(None)),
            )
            .order_by(t.c.date_set.desc(), t.c.id.desc())
        ).all()
    day = done[-1]
    new = next((r for r in rows if r.method == "test" and r.date_set and r.date_set >= day), None)
    if new is None:
        return {"state": "done"}
    now = _value(metric, new.value)
    out = {"now": now, "confirmed": new.status != "proposed", "metric": metric}
    was = next(
        (r for r in rows if r.date_set and r.date_set < day and r.status != "proposed"), None
    )
    if was is None:
        return {**out, "state": "first"}
    before = _value(metric, was.value)
    # As the athlete reads both numbers: a difference that is not seen is none.
    state = "same" if before == now else "better" if (new.value > was.value) == higher else "lower"
    return {**out, "state": state, "was": before}


def _value(metric: str, value: float) -> str:
    if metric == "ftp":
        return f"{round(value)} W"
    if metric == "css":
        return f"{round(value) // 60}:{round(value) % 60:02d}/100 m"
    return localisation.threshold_pace(value)


def _done(engine: Engine, data_dir: Any, sport: str, today: date) -> dict[str, Any]:
    """The usual week and the longest session of the last four weeks, in minutes."""
    from vibesynergy.query import start_answers

    found = start_answers.answers(engine, data_dir, today, sport)["sports"][sport]
    return {k: found[k]["value"] for k in ("week", "longest")}


# --- what comes next --------------------------------------------------------------------------


def _toward(
    engine: Engine, data_dir: Any, today: date, method: str | None
) -> dict[str, Any] | None:
    """The first race in the calendar there is a template for, with the method: that of the
    block when it has one for this race."""
    from vibesynergy.query import plan_start

    goals = plan_start.races_of(engine, data_dir, today)
    for goal in sorted(goals, key=lambda g: g["date"]):
        if goal["reason"] is None:
            fits = [m["id"] for m in goal["methods"] if m["reason"] is None]
            return {**goal, "method": method if method in fits else goal["method"]}
    return None


def offer(engine: Engine, data_dir: Any, today: date, language: str) -> dict[str, Any] | None:
    """What the plan form offers first on a plan without a race: the way to a race that is in
    the calendar, at any moment; else, near the end and after it, the next block. None when
    there is nothing to offer."""
    block = ending(engine, data_dir)
    if block is None:
        return None
    race = _toward(engine, data_dir, today, block["settings"].get("method"))
    outcome = test_outcome(engine, block["sport"], block["until"], today)
    tested = outcome["state"] not in ("none", "open")
    ends = tested or today >= block["until"] - timedelta(days=LAST_DAYS)
    if race is None and not ends:
        return None
    tr = i18n.translator(language)
    first = ts.next_start(today)
    out: dict[str, Any] = {
        "ends": ends,
        "until": block["until"].isoformat(),
        "first": first.isoformat(),
        "method": race["method"] if race else block["settings"].get("method"),
        "why": _reason(outcome, _done(engine, data_dir, block["sport"], today), tr),
        "key": block["key"],
    }
    if race:
        return {
            **out,
            "goal": race["id"],
            "kind": race["kind"],
            "name": race["name"],
            "date": race["date"],
            "race": True,
        }
    what = block["settings"]["goal"][plan_blocks.BLOCK]
    return {
        **out,
        "goal": f"{plan_blocks.ANSWER}:{what}",
        "kind": block["sport"],
        "name": plan_blocks.title(what, block["sport"], tr),
        "date": plan_blocks.last_day(engine, first).isoformat(),
        "race": False,
    }


def _reason(outcome: dict[str, Any], done: dict[str, Any], tr: i18n.Translator) -> str:
    """Why this proposal: the test, and what was done. The next block starts from both."""
    said = {
        "none": tr("There was no test in this block."),
        "open": tr("Your test is not done yet, or no workout was found for it."),
        "done": tr("You did your test; no new threshold came out of it yet."),
        "first": tr("Your test gave {now}.", now=outcome.get("now", "")),
        "better": tr(
            "Your test was better: {now}, it was {was}.",
            now=outcome.get("now", ""),
            was=outcome.get("was", ""),
        ),
        "same": tr("Your test gave the same as before: {now}.", now=outcome.get("now", "")),
        "lower": tr(
            "Your test was lower: {now}, it was {was}. One test says little; your sleep, the "
            "weather or tired legs can do that.",
            now=outcome.get("now", ""),
            was=outcome.get("was", ""),
        ),
    }[outcome["state"]]
    parts = [said]
    if outcome.get("confirmed") is False:
        parts.append(tr("Confirm it under Zones & thresholds, then your new weeks use it."))
    if done["week"]:
        parts.append(
            tr(
                "In the last four weeks you trained {week} minutes a week and {longest} minutes at "
                "the longest. The new weeks start from there.",
                week=round(done["week"]),
                longest=round(done["longest"] or 0),
            )
        )
    else:
        parts.append(
            tr(
                "No training was found in the last four weeks, so the new weeks start low. Look at "
                "your answers first if you did train."
            )
        )
    return " ".join(str(p) for p in parts)


def change(engine: Engine, data_dir: Any, today: date, found: dict[str, Any]) -> dict[str, Any]:
    """The builder settings that carry an offer out, by the same route as the form's answers."""
    from vibesynergy.query import chat_results, plan_builder

    stored = plan_builder.chosen_settings(data_dir)
    goal = found["goal"] if found["race"] else f"{found['goal']}:{found['kind']}"
    races = chat_results.own_races(engine, today)
    out = chat_results.settings_change({"goal": goal}, stored, races, engine=engine, today=today)
    if found["race"] and found["kind"]:
        out["distance"] = found["kind"]
    return {**out, "method": found["method"], ts.SETTING: ts.TEMPLATE}


# --- the proposal -----------------------------------------------------------------------------


def _rows(conn: Any) -> list[Any]:
    """The proposals of a next block, the newest first."""
    from vibesynergy.query import plan_proposals
    from vibesynergy.store.schema import plan_proposal as p

    rows = conn.execute(
        select(p)
        .where(p.c.tool == plan_proposals.SETTINGS_TOOL, p.c.author == ts.OFFERED_BY)
        .order_by(p.c.id.desc())
    ).mappings()
    return [r for r in rows if (r["arguments"] or {}).get(NEXT)]


def sync(engine: Engine, data_dir: Any, today: date) -> None:
    """Keep the one proposal in step with the plan: made once per block when it nears its end,
    brought up to date while it waits, and taken back when that plan is no longer there. One
    the athlete answered is never made again. Looking and writing are one transaction."""
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_changes, plan_proposals
    from vibesynergy.store.schema import plan_proposal as p

    language = plan_changes.plan_language(data_dir) if data_dir else "nl"
    tr = i18n.translator(language)
    block = ending(engine, data_dir)
    found = offer(engine, data_dir, today, language) if block else None
    if found and not found["ends"]:
        found = None
    with engine.connect() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        rows = _rows(conn)
        for r in rows:
            gone = block is None or r["arguments"][NEXT] != block["key"]
            waits = r["status"] == plan_proposals.OPEN
            # The one that is being decided at this moment is left to that decision.
            if gone and waits and not plan_proposals.claimed(r["decided_at"]):
                text = tr("There is another plan since, so this proposal no longer fits.")
                result = {"withdrawn": True, "text": text}
                plan_proposals.close(conn, r["id"], result, ts.OFFERED_BY)
        if found and block:
            mine = next(
                (
                    r
                    for r in rows
                    if r["arguments"][NEXT] == block["key"]
                    and not (r["result"] or {}).get("withdrawn")
                ),
                None,
            )
            values = {
                "arguments": {NEXT: block["key"]},
                "reason": found["why"],
                "summary": {
                    "action": NEXT,
                    **{k: found[k] for k in ("until", "first", "name", "date", "race")},
                },
            }
            if mine is None and today <= block["until"] + timedelta(days=LATE_DAYS):
                conn.execute(
                    p.insert().values(
                        created_at=utc_now(),
                        author=ts.OFFERED_BY,
                        author_name=None,
                        role=roles.PRIMARY,
                        tool=plan_proposals.SETTINGS_TOOL,
                        status=plan_proposals.OPEN,
                        **values,
                    )
                )
            elif (
                mine is not None
                and mine["status"] == plan_proposals.OPEN
                and not plan_proposals.claimed(mine["decided_at"])
            ):
                conn.execute(update(p).where(p.c.id == mine["id"]).values(**values))
        conn.commit()


def after_derive(rt: Any) -> None:
    """Called by ``Runtime.derive`` and with the alerts; a failure never stops either."""
    from vibesynergy.core.timeutil import today_in

    try:
        if ts.enabled():
            sync(rt.engine, rt.settings.data_dir, today_in(rt.settings.timezone))
    except Exception:
        log.exception("the proposal for the next block failed")


def accept(rt: Any, arguments: dict[str, Any], summary: dict[str, Any], reason: str) -> dict:
    """The athlete's yes: the plan as one change with undo, worked out now, so its weeks start
    from what was done until today."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import plan_changes

    engine, data_dir = rt.engine, rt.settings.data_dir
    today = today_in(rt.settings.timezone)
    found = offer(engine, data_dir, today, plan_changes.plan_language(data_dir))
    # Another plan, or another goal than the athlete read: not what the yes was for.
    seen = (summary.get("race"), summary.get("name"))
    if (
        found is None
        or found["key"] != arguments[NEXT]
        or (found["race"], found["name"]) != seen
        or (found["race"] and found["date"] != summary.get("date"))
    ):
        raise i18n.Refusal(
            "Your plan or your calendar changed since this proposal. Make your next plan in the "
            "plan form."
        )
    edit = {"subject": plan_changes.SETTINGS, "settings": change(engine, data_dir, today, found)}
    try:
        done = plan_changes.commit(
            rt, [edit], author="portal", builder_author="athlete", today=today, reason=reason
        )
    except plan_changes.RevisionRunning as exc:
        raise i18n.Refusal("Your plan is being changed right now. Try again in a minute.") from exc
    if not done.get("revision"):
        raise ValueError(str(done.get("error") or "No plan was made. Make it in the plan form."))
    return {"revision": done["revision"]}
