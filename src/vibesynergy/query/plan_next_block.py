"""What comes after a block without a race (#1226, docs/design/plan-templates.md, "A block
without a race"): one proposal near its end, and the same offer in the plan form.

A plan without a race ends; nothing follows by itself. When its test is done in the last week,
or on its last two days, the athlete gets one decision in the inbox: the same kind of block
again from next Monday, or the way to a race that came into the calendar since. Its reason is
the outcome of the test and what was really done in the last weeks; the block itself starts from
that as well, as every new plan from a template does (``start_answers``). A yes makes the plan
as one change with undo, a no is kept, and a proposal for a plan that is no longer there is
taken back.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select, update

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
REJECTED = "rejected"
OWN_VALUES = ("test", "manual")  # the thresholds a test can be compared with
# The outcomes of a test that leave the block under way until its last days.
NOT_TESTED = ("none", "skipped", "open", "unclear")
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
    return {
        "key": record["key"],
        "first": record["first"],
        "until": until,
        "settings": current,
        "sport": current["sport"],
    }


# --- what was done ----------------------------------------------------------------------------


def test_outcome(
    engine: Engine, sport: str, first: date, until: date, today: date
) -> dict[str, Any]:
    """The test at the end of a block, by what there is to show for it: a threshold that came out
    of a test, or the athlete's own word. A workout of the sport on that day is not enough: it
    can be an easy one. ``state``:

    - ``better``, ``same``, ``lower`` than before, or ``first``: nothing to compare it with. Only
      an earlier test or a threshold the athlete set is; what a watch estimates is another kind.
    - ``typed``: the athlete set the threshold after it. ``declined``: they did not take it over.
    - ``done``: the athlete calls the workout a test, and nothing was worked out from it.
    - ``unclear``: a workout on that day in which no test was found. ``open``: not even that.
    - ``skipped``, or ``none``: there is no test in the plan.

    ``confirmed``: whether the athlete took the new threshold over."""
    from vibesynergy.store.schema import athlete_threshold as t

    metric, higher = MEASURES[sport]
    names = ("ride", "bike") if sport == "ride" else (sport,)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.value, t.c.date_set, t.c.method, t.c.status, t.c.source_device)
            .where(t.c.sport.in_(names), t.c.metric == metric, t.c.date_set.is_not(None))
            .order_by(t.c.date_set.desc(), t.c.id.desc())
        ).all()
    planned = tests_in(engine, sport, first, until)
    days = [s["date"] for s in planned if (s["status"] or "planned") != "skipped"]
    day = max((d for d in days if d <= today), default=None)
    since = min([until - timedelta(days=6), *days])
    came = [r for r in rows if r.method == "test" and since <= r.date_set <= today]
    did = _workouts(engine, sport, day) if day else []
    typed = [r for r in rows if day and did and r.method == "manual" and r.date_set >= day]
    new = next((r for r in came if r.status != REJECTED), None)
    if new is None and typed:
        now = _value(metric, typed[0].value)
        return {"state": "typed", "now": now, "confirmed": True, "metric": metric}
    if new is None and came:
        return {"state": "declined"}
    if new is None:
        if day and did:
            return {"state": "done" if any(did) else "unclear"}
        if days:
            return {"state": "open"}
        return {"state": "skipped" if planned else "none"}
    now = _value(metric, new.value)
    out = {"now": now, "confirmed": new.status != "proposed", "metric": metric}
    was = next(
        (
            r
            for r in rows
            if r.date_set < new.date_set
            and r.status not in ("proposed", REJECTED)
            and r.method in OWN_VALUES
            and (not r.source_device or r.source_device == (new.source_device or r.source_device))
        ),
        None,
    )
    if was is None:
        return {**out, "state": "first"}
    before = _value(metric, was.value)
    # As the athlete reads both numbers: a difference that is not seen is none.
    state = "same" if before == now else "better" if (new.value > was.value) == higher else "lower"
    return {**out, "state": state, "was": before}


def tests_in(engine: Engine, sport: str, first: date, until: date) -> list[dict[str, Any]]:
    """The tests of this sport in a block: the one of the template wherever it was moved to, and
    in the last week also one by its name."""
    from vibesynergy.query import plan_model, race_test_marks
    from vibesynergy.query.plan import family
    from vibesynergy.store.schema import plan_session as p

    with engine.connect() as conn:
        rows = conn.execute(
            select(p.c.date, p.c.sport, p.c.name, p.c.status, p.c.workout).where(
                p.c.plan_id == plan_model.current_plan_id(engine), p.c.date.between(first, until)
            )
        ).mappings()
        found = [dict(r) for r in rows if family(r["sport"]) == sport]

    def own(row: dict[str, Any]) -> bool:
        stamp = (row["workout"] or {}).get("template")
        made = stamp.get(ts.MEASURED) if isinstance(stamp, dict) else None
        return isinstance(made, dict) and made.get("role") == "test"

    last = until - timedelta(days=6)
    named = race_test_marks.TEST_NAME
    return [r for r in found if own(r) or (r["date"] >= last and named.search(r["name"] or ""))]


def _workouts(engine: Engine, sport: str, day: date) -> list[bool]:
    """Per workout of this sport that the athlete did on ``day``: whether they say themselves
    that it was a test. The automatic mark (``race_test_marks``) only says what was planned."""
    from vibesynergy.query import session_purpose
    from vibesynergy.query.plan import family
    from vibesynergy.store.schema import activity_unified as a

    with engine.connect() as conn:
        rows = conn.execute(
            select(a.c.sport, a.c.purpose, a.c.sources).where(a.c.local_date == day)
        ).all()
        return [
            r.purpose == "test"
            and not session_purpose.mark_state(conn, list(r.sources or []))["automatic"]
            for r in rows
            if family(r.sport) == sport and r.purpose != session_purpose.COACHED
        ]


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


def _new_goals(engine: Engine, today: date, block: dict[str, Any]) -> set[str]:
    """The A races after the block that came into the calendar since its plan was made: a goal
    the athlete did not have when they chose to train without one."""
    from vibesynergy.query import plan_model, races
    from vibesynergy.store.schema import calendar_item, plan_revision

    later = {
        r["source_id"]
        for r in races.rows(engine, today, since=block["until"] + timedelta(days=1))
        if r["priority"] == "A"
    }
    if not later:
        return set()
    with engine.connect() as conn:
        causes = conn.execute(
            select(plan_revision.c.created_at, plan_revision.c.cause)
            .where(plan_revision.c.plan_id == plan_model.current_plan_id(engine))
            .order_by(plan_revision.c.id)
        )
        made = next(
            at for at, c in causes if ((c or {}).get(ts.RECORD) or {}).get("key") == block["key"]
        )
        rows = conn.execute(
            select(calendar_item.c.id).where(
                calendar_item.c.id.in_(later), calendar_item.c.created_at > made
            )
        )
        return {r.id for r in rows}


def _fits(
    engine: Engine,
    data_dir: Any,
    today: date,
    settings: dict[str, Any],
    language: str,
    why: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Whether these settings make a plan: a dry run of the change itself, so a proposal is
    always one that can be accepted. ``settings``: with what a template cannot hold left out, as
    the athlete did for the block before, or new since; ``leaves``: the latter, to be said.
    None when no plan comes of it; ``why`` then gets what the preview says about it."""
    from vibesynergy.query import plan_builder, plan_changes, plan_texts

    before = (plan_builder.chosen_settings(data_dir).get(ts.LEAVE_OUT) or {}).get("what") or []
    what: set[str] = set()
    for _ in range(3):  # leaving one thing out can show the next
        edit = {"subject": plan_changes.SETTINGS, "settings": settings}
        found = plan_changes.preview(engine, data_dir, today, [edit], previewed=False)
        if not found["error"]:
            new = [code for code in sorted(what) if code not in before]
            alone = plan_blocks.asked(settings) is not None
            said = plan_texts.unfit(new, language, alone=alone) if new else ""
            return {"settings": settings, "leaves": said}
        stays = found.get("stays") or {}
        if why is not None:
            why.update(stays)
        leave = (stays.get("blocked") or {}).get("leave_out")
        if not leave or set(leave["what"]) <= what:
            return None
        what |= set(leave["what"])
        settings = {**settings, ts.LEAVE_OUT: {**leave, "what": sorted(what)}}
    return None


# The last answer of ``_next``, for as long as the day and the plan, settings and races it rests
# on are the same: the page and the nightly work ask for it again and again.
_last: dict[str, Any] = {}


def _next(
    engine: Engine, data_dir: Any, today: date, block: dict[str, Any], ends: bool, language: str
) -> dict[str, Any] | None:
    """What can come after the block, tried out: the way to a new goal race there is a template
    and enough time for; else, when the block ``ends``, the same kind of block again."""
    from vibesynergy.query import plan_changes

    rests = plan_changes.base_version(engine, data_dir, today)
    asked = json.dumps([str(engine.url), today, ends, language, rests], sort_keys=True, default=str)
    if _last.get("asked") != asked:
        found = _tried(engine, data_dir, today, block, ends, language)
        _last.update(asked=asked, found=found)
    return _last["found"]


def _tried(
    engine: Engine, data_dir: Any, today: date, block: dict[str, Any], ends: bool, language: str
) -> dict[str, Any] | None:
    from vibesynergy.query import plan_start

    method = block["settings"].get("method")
    new = _new_goals(engine, today, block)
    goals = plan_start.races_of(engine, data_dir, today) if new else []
    short = None  # the first of them for which the time or the hours are too little
    for goal in sorted(goals, key=lambda g: g["date"]):
        if goal["id"] not in new or goal["reason"] is not None:
            continue
        fits = [m["id"] for m in goal["methods"] if m["reason"] is None]
        found = {
            "goal": goal["id"],
            "kind": goal["kind"],
            "name": goal["name"],
            "date": goal["date"],
            "method": method if method in fits else goal["method"],
            "race": True,
        }
        asks = change(engine, data_dir, today, found)
        why: dict[str, Any] = {}
        if made := _fits(engine, data_dir, today, asks, language, why):
            return {**found, **made}
        if why.get("no_time") or (why.get("blocked") or {}).get("more"):
            short = short or {"name": goal["name"], "date": goal["date"]}
    if not ends:
        return None
    what, tr = block["settings"]["goal"][plan_blocks.BLOCK], i18n.translator(language)
    found = {
        "goal": f"{plan_blocks.ANSWER}:{what}",
        "kind": block["sport"],
        "name": plan_blocks.title(what, block["sport"], tr),
        "date": plan_blocks.last_day(engine, ts.next_start(today)).isoformat(),
        "method": method,
        "race": False,
        "short_for": short,
    }
    made = _fits(engine, data_dir, today, change(engine, data_dir, today, found), language)
    return {**found, **made} if made else None


def _offer(engine: Engine, data_dir: Any, today: date, language: str) -> dict[str, Any] | None:
    """``offer``, with the ``settings`` that carry it out."""
    block = ending(engine, data_dir)
    if block is None:
        return None
    first = date.fromisoformat(block["first"])
    outcome = test_outcome(engine, block["sport"], first, block["until"], today)
    # A test that was moved forward waits for the last week: the next block begins after this one.
    last_week = ts.next_start(today) > block["until"]
    tested = last_week and outcome["state"] not in NOT_TESTED
    ends = tested or today >= block["until"] - timedelta(days=LAST_DAYS)
    found = _next(engine, data_dir, today, block, ends, language)
    if found is None:
        return None
    tr = i18n.translator(language)
    why = _reason(outcome, _done(engine, data_dir, block["sport"], today), tr)
    if found["leaves"]:
        why += " " + tr("This plan does not take into account: {what}.", what=found["leaves"])
    return {
        **found,
        "ends": ends,
        "until": block["until"].isoformat(),
        "first": ts.next_start(today).isoformat(),
        "why": why,
        "key": block["key"],
    }


def offer(engine: Engine, data_dir: Any, today: date, language: str) -> dict[str, Any] | None:
    """What the plan form offers first on a plan without a race: the way to a goal race that
    came into the calendar since, at any moment; else, near the end and after it, the next
    block. None when there is nothing to offer."""
    found = _offer(engine, data_dir, today, language)
    return found and {k: v for k, v in found.items() if k not in ("settings", "leaves")}


def _reason(outcome: dict[str, Any], done: dict[str, Any], tr: i18n.Translator) -> str:
    """Why this proposal: the test, and what was done. The next block starts from both."""
    said = {
        "none": tr("There is no test in the last week of this block."),
        "skipped": tr("You skipped the test of this block."),
        "unclear": tr(
            "There is a workout on the day of your test, but no test was recognised in it."
        ),
        "typed": tr(
            "After your test you set your threshold yourself: {now}.", now=outcome.get("now", "")
        ),
        "declined": tr("You did your test and did not take its result over."),
        "open": tr("Your test is not done yet, or no workout was found for it."),
        "done": tr("You did your test; no new threshold came out of it yet."),
        "first": tr(
            "Your test gave {now}. There is no earlier test to compare it with.",
            now=outcome.get("now", ""),
        ),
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
    brought up to date while it waits, and taken back when that plan is no longer there or
    nothing can follow on it any more. One the athlete answered is never made again. Looking and
    writing are one transaction."""
    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_changes, plan_proposals
    from vibesynergy.store.schema import plan_proposal as p

    language = plan_changes.plan_language(data_dir) if data_dir else "nl"
    tr = i18n.translator(language)
    block = ending(engine, data_dir)
    found = _offer(engine, data_dir, today, language) if block else None
    possible = found is not None
    if found and not found["ends"]:
        found = None
    with engine.connect() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        rows = _rows(conn)
        _take_back(conn, rows, block, possible, tr)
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


def _take_back(
    conn: Any, rows: list[Any], block: dict[str, Any] | None, possible: bool, tr: Any
) -> None:
    """Close what waits for another plan than the one there is, and what a yes can no longer
    carry out (``possible``)."""
    from vibesynergy.query import plan_proposals

    for r in rows:
        gone = block is None or r["arguments"][NEXT] != block["key"]
        waits = r["status"] == plan_proposals.OPEN
        # The one that is being decided at this moment is left to that decision.
        if (gone or not possible) and waits and not plan_proposals.claimed(r["decided_at"]):
            text = (
                tr("There is another plan since, so this proposal no longer fits.")
                if gone
                else tr(
                    "With your settings of now no plan can be made of this proposal. Make your "
                    "next plan in the plan form."
                )
            )
            plan_proposals.close(conn, r["id"], {"withdrawn": True, "text": text}, ts.OFFERED_BY)


def after_change(engine: Engine, data_dir: Any) -> None:
    """Right after a change of the plan: a proposal for the block that was there before goes
    away at once."""
    from vibesynergy.query import plan_changes

    if not ts.enabled():
        return
    with engine.connect() as conn:
        rows = _rows(conn)
    if not rows:
        return
    block = ending(engine, data_dir)
    with engine.begin() as conn:
        tr = i18n.translator(plan_changes.plan_language(data_dir))
        _take_back(conn, rows, block, True, tr)  # the daily run looks at what is possible


def announces(engine: Engine, data_dir: Any, today: date, end: date) -> date | None:
    """The last day of a block that ends before or in the week after ``end``, when the athlete
    hears what comes next from its one proposal: then no other notice says that the plan runs
    out. None for any other plan, and also for a block that has no proposal once it ends: one
    the AI coach made, one with the plan templates switched off since, or one nothing can follow
    on."""
    from vibesynergy.query import plan_model

    until = plan_blocks.last_day_of(engine, plan_model.leading_plan(engine))
    if until is None or until >= end + timedelta(days=7):
        return None
    block = ending(engine, data_dir)
    if block is None:
        return None
    if today < until:  # it is made by then
        return until
    with engine.connect() as conn:
        mine = [r for r in _rows(conn) if r["arguments"][NEXT] == block["key"]]
    return until if any(not (r["result"] or {}).get("withdrawn") for r in mine) else None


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
    found = _offer(engine, data_dir, today, plan_changes.plan_language(data_dir))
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
    edit = {"subject": plan_changes.SETTINGS, "settings": found["settings"]}
    try:
        done = plan_changes.commit(
            rt, [edit], author="portal", builder_author="athlete", today=today, reason=reason
        )
    except plan_changes.RevisionRunning as exc:
        raise i18n.Refusal("Your plan is being changed right now. Try again in a minute.") from exc
    if not done.get("revision"):
        raise ValueError(str(done.get("error") or "No plan was made. Make it in the plan form."))
    return {"revision": done["revision"]}
