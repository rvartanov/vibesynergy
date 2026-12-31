"""The Dashboard: how you are and what to do today, from fixed, explainable rules.

- Verdict: recovery (readiness, HRV and resting HR against your own baseline, last night's
  sleep, form) combined with today's planned session, the coaching plan and the next race.
- Needs attention: recovery, training load, injuries and the system, only when something
  is off; each item says which rule fired.
- Plan, this week and trends: the coaching plan and race countdown, this week against your
  usual week, and the notable changes of the last four weeks.

The rules' verdict uses no AI: the same inputs always give the same words. The advice the
page shows (``advice``) is ``daily_advice.resolve``: the AI coach's valid advice when the
setting is AI, else these rules with the reason (#89). It is guidance, not medical advice.
"""

from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Engine, func, select

from vibesynergy.core.timeutil import Window, utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.i18n import ENGLISH, Translator
from vibesynergy.query import (
    analysis,
    daily_advice,
    fitness_model,
    injury_assessment,
    journal,
    key_sessions,
    latency,
    measurement,
    safety_floor,
    sleep_quality,
    training,
    views,
    week_progress,
    zone_times,
)
from vibesynergy.query import plan as plan_q
from vibesynergy.query import series as qs
from vibesynergy.store.schema import (
    activity_unified,
    checkin,
    daily_metric,
    job,
    planned_item,
)

log = logging.getLogger(__name__)
BLOCK_ERROR = "unavailable"

BASELINE_DAYS = 60
# The floor owns the numbers. These names stay so attention and older imports keep working.
HRV_LOW_Z = safety_floor.THRESHOLDS["hrv_z"]
HRV_LOW_STREAK = safety_floor.THRESHOLDS["hrv_low_streak"]
RHR_UP_BPM = safety_floor.THRESHOLDS["rhr_up_bpm"]
IRREGULAR_SLEEP_SD_MIN = 60
ACWR_HIGH = safety_floor.THRESHOLDS["acwr_high"]
IDLE_DAYS = 7
STALE_HOURS = 24

HARD_WORDS = safety_floor.HARD_WORDS
EASY_WORDS = safety_floor.EASY_WORDS
TREND_METRICS = (
    ("hr.resting", "Resting heart rate", "bpm", 2.0, False),
    ("hrv.night_avg", "Overnight HRV", "ms", 3.0, True),
    ("sleep.duration", "Time asleep", "s", 20 * 60, True),
    ("body.weight", "Weight", "kg", 0.8, None),
)


def _block(fn):
    """One section. A failure stays in that section; the rest of the page still returns."""
    try:
        return fn()
    except Exception:
        log.exception("dashboard block failed")
        return {"error": BLOCK_ERROR}


def _failed(value: Any) -> bool:
    return isinstance(value, dict) and value.get("error") == BLOCK_ERROR and len(value) == 1


def _load_runtime(rt, engine: Engine, athlete: dict | None):
    if rt is not None:
        return rt
    return SimpleNamespace(engine=engine, settings=SimpleNamespace(athlete=athlete))


MEASURED = (activity_unified.c.group_id, daily_metric.c.metric)
ENTERED = (planned_item.c.source_id, checkin.c.date)


def _has_athlete_data(engine: Engine, probes: tuple[Any, ...] = (*MEASURED, *ENTERED)) -> bool:
    with engine.connect() as conn:
        for column in probes:
            if conn.scalar(select(column).limit(1)) is not None:
                return True
    return False


def dashboard(
    engine: Engine,
    today: date,
    *,
    timezone: str,
    athlete: dict | None,
    sources: list[str],
    gear: list[dict] | None = None,
    tr: Translator = ENGLISH,
    include_calendar: bool = True,
    rt=None,
    allow_ai: bool = True,
) -> dict[str, Any]:
    if not sources and not _has_athlete_data(engine):
        return {"onboarding": True, "date": str(today), "updated_at": utc_now().isoformat()}

    load_rt = _load_runtime(rt, engine, athlete)
    completed = _block(lambda: _completed(engine, today))
    # The sleep check of the nights the baselines use (#100), before the baselines: a
    # badly recorded night stays out of them.
    marks = _block(lambda: _sleep_marks(engine, rt, today, timezone))
    recovery = _block(lambda: _recovery(engine, today, timezone))
    rows: list[list[Any]] = []  # the fitness rows, read once for the load and the plan's
    load: dict[str, Any] = _block(lambda: _load(engine, today, load_rt, rows))
    if not _failed(load):
        # This week's load per sport for the Form tile: a short window of stored loads.
        load["week_by_sport"] = _block(lambda: _week_load_by_sport(engine, today, load_rt))
    _today_zones(engine, rt, today, athlete)
    plan = _block(
        lambda: plan_q.plan(
            engine,
            Window(today - timedelta(days=today.weekday()), today + timedelta(days=21)),
            today,
            include_calendar=include_calendar,
        )
    )
    injuries = _block(lambda: journal.injuries(engine, today, days=14, tr=tr))
    sick = _block(
        lambda: journal.tagged_days(engine, Window(today - timedelta(days=2), today), ["sick"])
    )
    checkin_tags = _block(lambda: _checkin_and_tags(engine, today))
    gap = _block(lambda: measurement.night(engine, getattr(rt, "raw", None), today))
    attention = _block(
        lambda: (
            _attention_block(
                engine, today, recovery, load, injuries, sources, tr, gear, _horizon_args(rt)
            )
            + _coach_runs(rt, engine, timezone, tr)
        )
    )
    queried_at = utc_now().isoformat()
    delivery = _block(lambda: delivery_status(engine, sources, queried_at=queried_at))
    verdict = _block(
        lambda: _verdict_block(
            recovery,
            load,
            plan,
            injuries,
            sick,
            checkin_tags,
            tr,
            completed,
            gap,
            _mark_of(marks, today),
        )
    )
    # The advice shown (#89): the AI's when there is a valid one, else the rules' with the
    # reason. ``verdict`` stays the rules' own outcome (the shadow and the safety floor).
    advice = _block(
        lambda: daily_advice.resolve(
            rt, today, None if _failed(verdict) else verdict, tr=tr, allow_ai=allow_ai
        )
    )
    # Tomorrow's advice once the evening run wrote it (#138): a card under today's.
    tomorrow = (
        _block(lambda: daily_advice.upcoming(rt, today, tr=tr))
        if allow_ai and rt is not None
        else None
    )
    if not _failed(plan) and rt is not None:
        _block(lambda: key_sessions.mark(engine, rt.settings.data_dir, plan["items"]))
    plan_view = _block(lambda: _plan_view(plan, today))
    week = _block(lambda: _week(engine, today, None if _failed(plan) else plan))
    progress = _block(lambda: _progress(engine, today, plan, load_rt, rt, include_calendar, rows))
    trends = _block(lambda: _trends(engine, today, tr))
    group_trainings = _block(lambda: _group_trainings(engine, today, timezone))
    open_injuries = _block(lambda: _open_injuries(injuries))
    result = {
        "date": str(today),
        "onboarding": False,
        # A plan or a check-in, but no workout or measurement yet: the page keeps to what works.
        "nothing_measured": not _has_athlete_data(engine, MEASURED),
        "next_race": None if _failed(plan) else plan["next_race"],
        "plan_phase": None if _failed(plan) else plan["plan_phase"],
        "supporting": [] if _failed(plan) else (plan.get("supporting") or []),
        "updated_at": queried_at,
        "delivery": delivery,
        "completed": completed,
        "verdict": verdict,
        "advice": advice,
        "advice_tomorrow": tomorrow,
        "attention": attention,
        "recovery": recovery,
        "load": load,
        "plan": plan_view,
        "week": week,
        "week_progress": progress,
        "trends": trends,
        "injuries": open_injuries,
        "group_trainings": group_trainings,
    }
    if _failed(verdict):
        result["safety"] = {"error": BLOCK_ERROR}
    else:
        result["safety"] = {
            "level": verdict["safety_level"],
            "rules": verdict["rules"],
            "sports": verdict.get("sports") or {},
            "restrictions": verdict.get("restrictions") or [],
        }
    if not _failed(completed):
        latency.dashboard_visible(engine, completed["activities"])
    return result


def _group_trainings(engine: Engine, today: date, timezone: str) -> list[dict[str, Any]]:
    """RunSynergy group trainings this week and next that wait for a decision: a workout
    to adopt for a "Training geven" session, or a cancelled training."""
    from vibesynergy.core.timeutil import local_now
    from vibesynergy.query import group_training

    found = group_training.proposals(
        engine, today, today + timedelta(days=7), now=local_now(timezone)
    )
    return [
        {k: v for k, v in p.items() if k != "current"}
        for p in sorted(found.values(), key=lambda p: p["date"])
        if p["state"] != "adopted"
    ]


def _plan_check_text(item: dict[str, Any], tr: Translator) -> str | None:
    day = format_user_date(date.fromisoformat(item["date"]))
    name, params = item["name"], item.get("params") or {}
    if item["code"] == "name_duration":
        return tr(
            "{day}, {name}: the name says {minutes}' but the steps take {planned}'.",
            day=day,
            name=name,
            minutes=params.get("minutes"),
            planned=params.get("planned"),
        )
    if item["code"] == "strength_warmup":
        return tr(
            "{day}, {name}: the barbell work starts without a full warm-up (STR-4).",
            day=day,
            name=name,
        )
    if item["code"] == "stale_reference":
        return tr(
            "{day}, {name}: the text refers to a {session} session that is not there.",
            day=day,
            name=name,
            session=params.get("session"),
        )
    if item["code"] == "strength_load":
        if params.get("ask"):
            return tr(
                "{day}, {name}: no history for {exercise}: enter a weight you know or plan the "
                "initial test.",
                day=day,
                name=name,
                exercise=params.get("exercise"),
            )
        return tr(
            "{day}, {name}: {exercise} has no weight from your history yet; suggested {suggested}.",
            day=day,
            name=name,
            exercise=params.get("exercise"),
            suggested=params.get("suggested"),
        )
    if item["code"] == "incomplete_reference":
        return tr(
            "{day}, {name}: the text refers to another session; write the drills out in full.",
            day=day,
            name=name,
        )
    return None


def _plan_checks(engine: Engine, today: date, tr: Translator) -> list[dict[str, Any]]:
    """Consistency layer 1 (#60): what the plan checks find in the coming two weeks."""
    from vibesynergy.query import plan_lint

    try:
        found = plan_lint.upcoming(engine, today)
    except Exception:  # the start page must still answer
        log.warning("plan checks failed", exc_info=True)
        return []
    return [
        {"level": "warning", "area": "plan", "message": text, "link": "#/schedule?view=week"}
        for item in found
        if (text := _plan_check_text(item, tr))
    ]


def _completed(engine: Engine, today: date) -> dict[str, Any]:
    completed = views.activities(engine, Window(today, today), limit=50)
    with engine.connect() as conn:
        changed = conn.scalar(
            select(func.max(activity_unified.c.updated_at)).where(
                activity_unified.c.local_date == today
            )
        )
    return {**completed, "changed_at": changed.isoformat() if changed else None}


def _horizon_args(rt) -> tuple:
    from vibesynergy.portal import prefs

    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    if data_dir is None:
        return prefs.HORIZON_DEFAULT, ()
    from vibesynergy.query import plan_model

    stored = prefs.load(data_dir)
    sports = tuple(stored.get("garmin_delivery") or ())
    from vibesynergy.query import garmin_strength

    marks = garmin_strength.marks_from(stored)
    copied, pool = plan_model.copy_enabled(data_dir), garmin_strength.pool_of(data_dir)
    return prefs.horizon_days(data_dir), sports, None, marks, copied, pool


def _shown_day(day: Any) -> str:
    """A day as the athlete's date format shows it."""
    try:
        return format_user_date(day if isinstance(day, date) else date.fromisoformat(str(day)))
    except ValueError:
        return str(day)


def _coach_runs(rt, engine, timezone: str, tr) -> list:
    """A coach routine that did not run: the athlete hears it, the plan may be stale."""
    from vibesynergy.query import coach_tasks

    try:
        tasks = (
            coach_tasks.status(engine, utc_now(), timezone)
            if rt is None or not hasattr(getattr(rt, "settings", None), "secrets_dir")
            else coach_tasks.status_for(rt)
        )
    except Exception:  # the start page must still answer
        return []
    return [
        {
            "level": "warn",
            "area": "coach",
            "message": tr(
                "Your AI coach skipped the {task} ({day}).",
                task=tr(task["title"]).lower(),
                day=_shown_day(day),
            ),
            "link": "#/coach",
        }
        for task in tasks
        for day in task["missing"]
    ]


def _attention_block(
    engine, today, recovery, load, injuries, sources, tr, gear, horizon_args=None
) -> list:
    if any(_failed(part) for part in (recovery, load, injuries)):
        raise RuntimeError("attention inputs failed")
    attention = _attention(engine, today, recovery, load, injuries, sources, tr)
    from vibesynergy.query import horizon

    attention += _plan_checks(engine, today, tr)
    guard = horizon.status(engine, today, *(horizon_args or _horizon_args(None)))
    for item in guard["missing"]:
        # Why, in a few words (#232); the Planning page has the details and "Try again".
        why = horizon.cause_text(tr, item.get("cause"))
        message = tr(
            "Not on your Garmin yet: {title} ({day}).",
            title=item["title"],
            day=_shown_day(item["date"]),
        )
        if item.get("cause") == "no_steps":  # the Planning page asks the AI coach (#445)
            message = tr("{title} ({day}):", title=item["title"], day=_shown_day(item["date"]))
        attention.append(
            {
                "level": "warning",
                "area": "plan",
                "message": f"{message} {why}".strip(),
                "link": "#/schedule?view=week",
            }
        )
    for item in guard["duplicates"]:
        attention.append(
            {
                "level": "info",
                "area": "plan",
                "message": tr(
                    "Twice on your Garmin: {title} ({day}).",
                    title=item["title"],
                    day=_shown_day(item["date"]),
                ),
                "link": "#/schedule?view=week",
            }
        )
    for item in guard.get("outdated") or []:
        attention.append(
            {
                "level": "warning",
                "area": "plan",
                "message": tr(
                    "Old version on your Garmin: {title} ({day}).",
                    title=item["title"],
                    day=_shown_day(item["date"]),
                ),
                "link": "#/schedule?view=week",
            }
        )
    fill = guard.get("fill") or {}
    if fill.get("behind"):
        through = fill.get("planned_through")
        short = (
            through is None
            or (date.fromisoformat(guard["through"]) - date.fromisoformat(through)).days >= 3
        )
        attention.append(
            {
                # A short plan for days on end means the coach did not fill it: tell the athlete.
                "level": "warn" if short else "warning",
                "area": "plan",
                "message": tr(
                    "Nothing is planned between {start} and {day}. Ask your AI coach to fill the "
                    "days between.",
                    start=_shown_day(through),
                    day=_shown_day(fill["resumes"]),
                )
                if fill.get("resumes") and through
                else tr(
                    "Nothing is planned until {day}. Ask your AI coach to fill the days before it.",
                    day=_shown_day(fill["resumes"]),
                )
                if fill.get("resumes")
                else tr(
                    "Your plan runs only to {day}. Ask your AI coach to fill it up to {end}.",
                    day=_shown_day(through or guard["from"]),
                    end=_shown_day(guard["through"]),
                ),
                "link": "#/schedule?view=week",
            }
        )
    for g in gear or []:  # maintenance that is due
        for svc in g.get("services") or []:
            if svc.get("state") == "due":
                attention.append(
                    {
                        "level": "info",
                        "area": "gear",
                        "message": tr(
                            "{name}: {what} is due.", name=g.get("name") or "", what=svc["what"]
                        ),
                        "link": "#/gear",
                    }
                )
    for g in gear or []:  # worn shoes you still run in
        if g.get("warning") and g.get("used_last_30_days"):
            past = g.get("warning_level") == "past"
            attention.append(
                {
                    "level": "info",
                    "area": "gear",
                    "message": tr("{name}: past its lifetime, replace it soon.", name=g["name"])
                    if past
                    else tr(
                        "{name}: close to its lifetime, time to look for a new one.",
                        name=g["name"],
                    ),
                    "link": "#/gear",
                }
            )
    return attention


def _today_zones(engine: Engine, rt, today: date, athlete: dict | None) -> None:
    """Today's heart-rate time in zones, computed and stored before the plan is read: the
    deviation from the plan is judged on it (#88). Without streams nothing happens."""
    parquet = getattr(rt, "parquet", None)
    if parquet is None:
        return
    try:
        zone_times.for_window(engine, parquet, Window(today, today), "hr", athlete)
    except Exception:  # the plan is then judged on duration and RPE
        log.debug("today's heart-rate zones could not be computed", exc_info=True)


def _sleep_marks(engine: Engine, rt, today: date, timezone: str) -> dict[date, dict]:
    """The sleep check of the nights in the baseline window, recomputed where a night's
    inputs changed (#100)."""
    return sleep_quality.nights(
        engine,
        getattr(rt, "raw", None),
        Window(today - timedelta(days=BASELINE_DAYS), today),
        timezone,
    )


def _mark_of(marks: Any, day: date) -> dict | None:
    """The night's mark from ``_sleep_marks``, or ``None`` when that block failed."""
    if _failed(marks) or not isinstance(marks, dict):
        return None
    found = marks.get(day)
    return found if isinstance(found, dict) else None


def _verdict_block(
    recovery, load, plan, injuries, sick, checkin_tags, tr, completed, gap=None, mark=None
) -> dict:
    if any(
        _failed(part) for part in (recovery, load, plan, injuries, sick, checkin_tags, completed)
    ):
        raise RuntimeError("verdict inputs failed")
    checkin, tags = checkin_tags
    return _verdict(
        recovery,
        load,
        plan,
        injuries,
        bool(sick),
        tr,
        completed_count=completed["totals"]["count"],
        checkin=checkin,
        tags=tags,
        measurement=None if _failed(gap) else gap,
        sleep_check=mark,
    )


def rules_verdict(rt, day: date, *, tr: Translator = ENGLISH, include_calendar: bool = True):
    """The rules' verdict for ``day`` on its own: the same blocks and the same function as
    the dashboard, without the rest of the page (``daily_advice.current``)."""
    engine, settings = rt.engine, rt.settings
    completed = _completed(engine, day)
    marks = _block(lambda: _sleep_marks(engine, rt, day, settings.timezone))
    recovery = _recovery(engine, day, settings.timezone)
    load = _load(engine, day, rt)
    _today_zones(engine, rt, day, settings.athlete)
    plan = plan_q.plan(
        engine,
        Window(day - timedelta(days=day.weekday()), day + timedelta(days=21)),
        day,
        include_calendar=include_calendar,
    )
    injuries = journal.injuries(engine, day, days=14, tr=tr)
    sick = journal.tagged_days(engine, Window(day - timedelta(days=2), day), ["sick"])
    checkin_tags = _checkin_and_tags(engine, day)
    gap = _block(lambda: measurement.night(engine, getattr(rt, "raw", None), day))
    return _verdict_block(
        recovery,
        load,
        plan,
        injuries,
        sick,
        checkin_tags,
        tr,
        completed,
        gap,
        _mark_of(marks, day),
    )


def _plan_view(plan: dict, today: date) -> dict:
    if _failed(plan):
        raise RuntimeError("plan failed")
    return {
        "active": plan["active_plans"],
        "today": plan["today"],
        "next_event": plan["next_event"],
        "races": plan["races"],
        "week": [
            i
            for i in plan["items"]
            if i["kind"] != "event"
            and i["date"] <= str(today + timedelta(days=6 - today.weekday()))
        ],
        "adherence": plan["adherence"],
        "plan_source": plan.get("plan_source"),
        "weeks": plan.get("weeks") or [],
    }


def _progress(engine, today: date, plan, load_rt, rt, include_calendar: bool, rows) -> dict:
    if _failed(plan):
        raise RuntimeError("plan failed")
    from vibesynergy.query import planning  # imports this module

    def counts() -> planning.SessionLoads:
        return planning.session_loads(
            engine,
            today,
            athlete=load_rt.settings.athlete,
            parquet=getattr(load_rt, "parquet", None),
            rows=rows,
        )

    return week_progress.week_progress(
        engine,
        today - timedelta(days=today.weekday()),
        today,
        plan=plan,
        raw=getattr(rt, "raw", None),
        include_calendar=include_calendar,
        load_of=counts,
    )


def _open_injuries(injuries) -> list:
    if _failed(injuries):
        raise RuntimeError("injuries failed")
    return [
        {
            k: i[k]
            for k in (
                "id",
                "title",
                "body_part",
                "side",
                "kind",
                "status",
                "latest_pain",
                "flags",
                "pain_log",
                "status_line",
            )
        }
        for i in injuries
        if i["status"] != "resolved"
    ]


def delivery_status(engine: Engine, sources: list[str], *, queried_at: str) -> dict[str, Any]:
    """Arrival status for one dashboard read. Does not start sync or assessment work.

    ``last_collected_at`` is the newest successful collection of any dataset for that
    source. It does not mean every dataset, or today's workout, is current.
    ``activity_sync`` watches the activities dataset only: a queued or running sync of
    that source (or the whole source), or current activity rows not yet normalised, is
    ``running``. A fetch or mapping problem with no active sync is ``failed``. Otherwise
    ``idle``. A history window is a backfill, not today's arrival.
    """
    status = views.sync_status(engine)
    fresh = views.freshness(engine)
    enabled = set(sources)
    visible: dict[str, str | None] = {
        source: at
        for source, at in fresh.items()
        if not source.endswith("_export") and source != "files"
    }
    for source in sources:
        if source.endswith("_export") or source == "files":
            continue
        visible.setdefault(source, None)
    activity = [
        row
        for row in status["datasets"]
        if row["source"] in enabled and row["dataset"] == "activities"
    ]
    problems = [row for row in activity if row["problem_stages"]]
    pending = any(row["processing"]["state"] == "pending" for row in activity)
    if _activity_sync_jobs(engine, enabled) or (pending and not problems):
        activity_sync = "running"
    elif problems:
        activity_sync = "failed"
    else:
        activity_sync = "idle"
    return {
        "queried_at": queried_at,
        "sources": [
            {"source": source, "last_collected_at": visible[source]} for source in sorted(visible)
        ],
        "activity_sync": activity_sync,
    }


def _activity_sync_jobs(engine: Engine, sources: set[str]) -> bool:
    with engine.connect() as conn:
        rows = conn.execute(
            select(job.c.payload).where(
                job.c.kind == "sync", job.c.status.in_(("queued", "running"))
            )
        ).all()
    for (payload,) in rows:
        if not isinstance(payload, dict) or payload.get("source") not in sources:
            continue
        if payload.get("window"):
            continue
        if payload.get("dataset") in (None, "", "activities"):
            return True
    return False


# Recovery -----------------------------------------------------------------------------


def _recovery(engine: Engine, today: date, timezone: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for metric in (
        "recovery.readiness",
        "hrv.night_avg",
        "hr.resting",
        "sleep.score",
        "sleep.duration",
    ):
        b = qs.baseline(engine, metric, today, window_days=BASELINE_DAYS)
        out[metric] = b
    # HRV below the usual range for several days running: each day against its own 60 days.
    hrv = qs.daily_values(
        engine, ["hrv.night_avg"], Window(today - timedelta(days=BASELINE_DAYS + 7), today)
    )["hrv.night_avg"]
    streak = 0
    for back in range(7):
        day = today - timedelta(days=back)
        history = [v for d, v in hrv.items() if day - timedelta(days=BASELINE_DAYS) <= d < day]
        if day not in hrv or len(history) < 7:
            break
        mean, sd = statistics.fmean(history), statistics.stdev(history)
        if not sd or (hrv[day] - mean) / sd >= HRV_LOW_Z:
            break
        streak += 1
    out["hrv_low_days"] = streak
    nights = views.sleep(engine, Window(today - timedelta(days=13), today), timezone=timezone)
    out["sleep_regularity"] = nights.get("regularity")
    return out


def _z(b: dict | None) -> float | None:
    return b["z"] if b else None


def _reading_value(block) -> float | None:
    """Today's number, or None when the reading is missing.

    A block with a null value is not a reading. Resting heart rate is a separate
    signal and is not part of this picture.
    """
    if not isinstance(block, dict):
        return None
    value = block.get("value")
    if value is None:
        return None
    return value


# Load ---------------------------------------------------------------------------------


ACWR_DAYS = 28


def _load(engine: Engine, today: date, rt, kept: list[list[Any]] | None = None) -> dict[str, Any]:
    """``kept``: gets the daily fitness rows, for who needs them after this."""
    # Form (CTL/ATL/TSB) is the shared 180-day snapshot. ACWR uses the same own
    # (VibeSynergy) loads over the last 28 days, so every load number comes from one model.
    # One 180-day series (#203): its last 28 days are the ACWR's, as the same loads a
    # separate 28-day window with its own warm-up gave.
    current, rows = training.load_snapshot(rt, today, engine)
    if kept is not None:
        kept += rows
    loads = [row[1] for row in rows[-ACWR_DAYS:]]
    acute = statistics.fmean(loads[-7:]) if loads else 0.0
    chronic = statistics.fmean(loads) if loads else 0.0
    with engine.connect() as conn:
        last = conn.execute(
            select(func.max(activity_unified.c.local_date)).where(
                activity_unified.c.local_date <= today
            )
        ).scalar()
    # The Form tile (#247, #230): fitness and fatigue a week ago, for the change.
    week_ago = rows[-8] if len(rows) >= 8 else None
    return {
        **current,
        "acwr": round(acute / chronic, 2)
        if chronic and not fitness_model.short_history(current)
        else None,
        "days_since_training": (today - last).days if last else None,
        "ctl_7d_ago": week_ago[2] if week_ago else None,
        "atl_7d_ago": week_ago[3] if week_ago else None,
    }


def coach_load(engine: Any, today: date, rt) -> dict[str, Any]:
    """The dashboard's load numbers for the daily coach's inputs (#684): ACWR, form and the
    knowledge base's form bands, from the one function the dashboard itself uses, so the
    safety floor reads the same load in the advice as on the dashboard. ``engine`` is the
    capture's own snapshot, so the load describes the same moment as its other inputs."""
    block = _load(engine, today, rt)
    keys = ["acwr", "tsb", "form", "form_bands"]
    # Only while the history is too short, so the inputs stay as they were for the others.
    if fitness_model.short_history(block):
        keys.append("history")
    return {key: block.get(key) for key in keys}


def _week_load_by_sport(engine: Engine, today: date, rt) -> list[dict[str, Any]]:
    """This week's own load per sport family, highest first (the Form tile's details)."""
    monday = today - timedelta(days=today.weekday())
    totals: dict[str, float] = {}
    for item in training.activity_loads(
        engine,
        Window(monday, today),
        getattr(rt.settings, "athlete", None),
        parquet=getattr(rt, "parquet", None),
    ):
        family = item.get("family") or "other"
        totals[family] = totals.get(family, 0.0) + (item.get("load") or 0.0)
    return [
        {"family": family, "load": round(load, 1)}
        for family, load in sorted(totals.items(), key=lambda kv: -kv[1])
        if load > 0
    ]


# Verdict ------------------------------------------------------------------------------


def _intensity(session: dict) -> str:
    if session.get("coached"):
        return "easy"  # a training you give: you run along easy
    return safety_floor.title_band(session.get("title"))


def _checkin_and_tags(engine: Engine, today: date) -> tuple[dict | None, list[str]]:
    """Today's check-in, plus note tags from yesterday and today (same window as coaching)."""
    tags: set[str] = set()
    checkin = None
    for offset in (1, 0):
        day = journal.day_journal(engine, today - timedelta(days=offset))
        for note in day["notes"]:
            tags.update(note.get("tags") or [])
        if offset == 0 and day.get("checkin"):
            checkin = day["checkin"]
    return checkin, sorted(tags)


def sleep_check_view(mark: dict | None, tr: Translator = ENGLISH) -> dict | None:
    """The night's mark for the page, the brief and the MCP: the stored fields plus the
    words (``sleep_quality.describe``). ``None`` when there is nothing to say."""
    words = sleep_quality.describe(mark, tr)
    if words is None or mark is None:
        return None
    return {
        **words,
        "date": mark.get("date"),
        "metrics": mark.get("metrics") or {},
        "not_counted_metrics": mark.get("not_counted") or [],
        "checked_at": mark.get("checked_at"),
        "sleep_s": mark.get("sleep_s"),
        "rules": [r["rule"] for r in mark.get("reasons") or []],
    }


def complaint_title(item: dict[str, Any], tr: Translator) -> str:
    """The name of a complaint in the reader's language (``complaintTitle`` in the portal): the
    athlete's own title as it is, a default one ("Left calf") translated."""
    part = str(item.get("body_part") or "").replace("_", " ")
    side = item.get("side") or "none"
    title = item.get("title")
    default = part if side == "none" else f"{side} {part}"
    if not part or (title and title.lower() != default.lower()):
        return title or tr("A complaint")
    name = tr(part) if side == "none" else tr("{side} {part}", side=tr(side), part=tr(part))
    return name[:1].upper() + name[1:]


def _floor_reason(item: dict, tr: Translator) -> str:
    values = dict(item.get("values") or {})
    if "metrics" in item:
        values["metrics"] = sleep_quality.join([tr(m) for m in item["metrics"]], tr)
    if "answers" in item:
        values["answers"] = sleep_quality.join([tr(a) for a in item["answers"]], tr)
    if "sports" in item:
        values["sports"] = sport_names(item["sports"], tr)
    if "why" in item:
        values["why"] = sleep_quality.join(
            [tr(injury_assessment.WHY_TEXT[w]) for w in item["why"]], tr
        )
    if "complaint" in item:
        values["complaint"] = complaint_title(item["complaint"], tr)
    if "part" in item:
        values["part"] = tr(str(item["part"] or "other").replace("_", " "))
    if "seconds" in item:
        values["time"] = _hm(item["seconds"], tr)
    for name, seconds in (item.get("times") or {}).items():
        values[name] = _hm(seconds, tr)
    return tr(item["key"], **values)


def _verdict(
    recovery,
    load,
    plan,
    injuries,
    sick: bool,
    tr: Translator = ENGLISH,
    *,
    completed_count: int = 0,
    checkin: dict | None = None,
    tags: list[str] | None = None,
    measurement: dict | None = None,
    sleep_check: dict | None = None,
) -> dict:
    """Colour and sentences for the dashboard. The level comes from the shared floor.
    ``sleep_check`` is the night's mark (``sleep_quality.night``, #100); without one, the
    check-in rule and the athlete's choice alone (``sleep_quality.from_checkin``)."""
    sleep_block = recovery.get("sleep.duration")
    mark = sleep_check or sleep_quality.from_checkin(checkin, _reading_value(sleep_block))
    floor = safety_floor.evaluate(
        safety_floor.signals_from_dashboard(
            recovery,
            load,
            injuries,
            sick,
            checkin=checkin,
            tags=tags,
            measurement=measurement,
            sleep_check=mark,
        )
    )
    color = safety_floor.COLOURS[floor["level"]]
    notes = [_floor_reason(item, tr) for item in floor["notes"]]
    hrv, sleep = recovery["hrv.night_avg"], recovery["sleep.duration"]
    hrv_value, sleep_value = _reading_value(hrv), _reading_value(sleep)
    reasons = [_floor_reason(item, tr) for item in floor["reasons"]]
    # Nothing known about the night, measured or told (#322): not a green light, and not a
    # reason to ease off either. The shared level does not move: coaching has the same empty
    # inputs and stays ok.
    unknown = floor["level"] == "ok" and floor["picture"] == "none"
    if unknown:
        color = "amber"
        reasons = [tr("no measurements of last night and no check-in yet")]
    good: list[str] = []
    if color == "green" and floor["picture"] == "checkin":
        good.append(tr("your check-in looks good; there are no measurements of last night"))
    elif color == "green":
        z = _z(hrv)
        if hrv_value is not None and z is not None and z >= 0:
            good.append(tr("HRV normal or better"))
        if sleep_value is not None and sleep_value >= 7 * 3600:
            good.append(tr("slept {time}", time=_hm(sleep_value, tr)))
    # A measurement gap is said, whatever the level: it explains a number that looks off.
    shown = (reasons or good)[:3] + notes[:2]
    headline = {
        "green": tr("Well recovered"),
        "amber": tr("Take it a bit easier"),
        "red": tr("Rest or keep it very easy"),
    }[color]
    if unknown:
        headline = tr("Recovery unknown")
    advice = _advice(
        "unknown" if unknown else color, plan, tr, completed_count=completed_count, floor=floor
    )
    if unknown:
        advice += " " + tr("Fill in the check-in for advice that fits today.")
    return {
        # The night's sleep check (#53, #100): the mark, why, and what does not count. The
        # portal shows it with "yes, incomplete" / "no, it's right"; null when there is
        # nothing to say.
        "sleep_check": sleep_check_view(mark, tr),
        "measurement": measurement,
        "notes": [
            {"rule": item["rule"], "text": text}
            for item, text in zip(floor["notes"], notes, strict=True)
        ],
        "level": color,
        # What the advice rests on (#322): measured, checkin or none.
        "picture": floor["picture"],
        "safety_level": floor["level"],
        "rules": floor["rules"],
        # Per sport and per complaint (#328): where a complaint is stricter than the day.
        "sports": floor["sports"],
        "restrictions": restriction_view(floor["restrictions"], tr),
        "headline": headline,
        "reasons": shown,
        "signals": [
            {"rule": item["rule"], "text": _floor_reason(item, tr)}
            for item in floor["reasons"]
            if item.get("rule")
        ],
        "advice": advice,
        "text": f"{headline}: {', '.join(shown)}. {advice}" if shown else f"{headline}. {advice}",
    }


def sport_names(sports: list[str], tr: Translator) -> str:
    """Sport families (``plan.family``) as words in a sentence: "running and walking"."""
    names = [tr(injury_assessment.SPORT_NAMES.get(s, s)).lower() for s in sports]
    return sleep_quality.join(names, tr)


def restriction_view(restrictions: list[dict[str, Any]], tr: Translator) -> list[dict]:
    """Per complaint (#328): what triggered what, which sports rest and why, what stays
    fine, and what must be true to resume. Lines for the advice, in the reader's language."""
    out = []
    for found in restrictions or []:
        lines: list[str] = []
        title = complaint_title(found, tr)
        if found["outcome"] == "scoped":
            sports = sport_names(found["sports"], tr)
            moves = ", ".join(found.get("provoking") or []) or tr("some movements")
            lines.append(
                tr(
                    "{title}: pain {n}/10, short and intermittent, with {moves}. {sports} "
                    "load this region and rest today.",
                    title=title,
                    n=found["pain"],
                    moves=moves,
                    sports=sports[:1].upper() + sports[1:],
                )
            )
            if found.get("exercises"):
                lines.append(tr("Leave out: {exercises}.", exercises=", ".join(found["exercises"])))
            fine = [s for s in injury_assessment.SPORT_NAMES if s not in found["sports"]]
            lines.append(
                tr(
                    "Still fine, at an easy effort and without what provokes it: {sports}.",
                    sports=sport_names(fine, tr),
                )
            )
            lines.append(
                tr(
                    "Have it assessed by a physiotherapist or doctor. That is advice about "
                    "care, apart from the training restriction."
                )
            )
            resume = (found.get("resume") or {}).get(tr.lang) or (found.get("resume") or {}).get(
                "en"
            )
            lines.append(
                tr("Before {sports} return: {resume}", sports=sports, resume=resume)
                if resume
                else tr(
                    "Before {sports} return: the knowledge base has no rule for this yet; ask "
                    "a physiotherapist or doctor.",
                    sports=sports,
                )
            )
        elif found.get("missing_rule"):
            lines.append(
                tr(
                    "{title}: pain {n}/10 only with some movements. The whole day rests "
                    "until the knowledge base says which sports load this region "
                    "(missing: {rule}).",
                    title=title,
                    n=found["pain"],
                    rule=found["missing_rule"],
                )
            )
        elif found.get("above_scoped_max") is not None:
            lines.append(
                tr(
                    "{title}: pain {n}/10 is above {limit}/10, so the whole day rests.",
                    title=title,
                    n=found["pain"],
                    limit=found["above_scoped_max"],
                )
            )
        elif found.get("why"):
            why = sleep_quality.join([tr(injury_assessment.WHY_TEXT[w]) for w in found["why"]], tr)
            lines.append(
                tr(
                    "{title}: pain {n}/10 {why}, so the whole day rests.",
                    title=title,
                    n=found["pain"],
                    why=why,
                )
            )
        else:
            lines.append(
                tr(
                    "{title}: pain {n}/10. How it behaves is not known, so the whole day rests.",
                    title=title,
                    n=found["pain"],
                )
            )
        out.append(
            {
                "injury_id": found.get("injury_id"),
                "title": title,
                "outcome": found["outcome"],
                "sports": list(found.get("sports") or []),
                "lines": lines,
            }
        )
    return out


def _todo_line(
    level: str, session: dict[str, Any], tr: Translator, *, no_hard: bool = False
) -> str:
    """What to do with a session still on today's plan, for the day's colour. ``no_hard``: the
    day's rules ask for no hard training, so the line does not offer to do it controlled."""
    title = session["title"]
    if level == "green":
        return tr("Today's plan: {title}, go ahead.", title=title)
    if level == "unknown":
        return tr("Today's plan stays: {title}, without extra on top.", title=title)
    if level == "amber":
        if _intensity(session) == "hard" and no_hard:
            return tr(
                "Today's plan: {title}, a hard session. Better swap it for an easy one or move "
                "it. You decide.",
                title=title,
            )
        if _intensity(session) == "hard":
            return tr(
                "Today's plan: {title}; do it controlled or swap for an easy session.",
                title=title,
            )
        return tr("Today's plan: {title}, fine at an easy effort.", title=title)
    return tr("Swap today's {title} for rest or a very easy session.", title=title)


def _deviation_line(session: dict[str, Any], tr: Translator) -> str:
    """How a finished session departed from the plan (``plan.deviation``), in words."""
    found = session.get("deviation") or {}
    title = session["title"]
    kind = found.get("kind")
    if kind == "harder":
        return tr(
            "Today's {title} ran harder than planned: {n} minutes above the planned zone. "
            "Recover before you add more.",
            title=title,
            n=round(found.get("above_s", 0) / 60),
        )
    if kind == "longer":
        return tr(
            "Today's {title} ran longer than planned. Recover before you add more.", title=title
        )
    if kind == "shorter":
        return tr("Today's {title} was shorter than planned.", title=title)
    return tr("Today's {title} differed from the plan. Recover before you add more.", title=title)


def _advice(
    level: str,
    plan: dict[str, Any],
    tr: Translator = ENGLISH,
    *,
    completed_count: int = 0,
    floor: dict[str, Any] | None = None,
) -> str:
    """The advice sentence. Branches, in order (#88: each has a regression test):

    1. a session that cannot be matched to an activity, unless the day is red: review first;
    2. everything planned is finished: how it departed from the plan (harder, longer,
       shorter, other), else done;
    3. activities recorded and the day is not red: the count, and what is still on the plan
       with what the day's colour means for it;
    4. sessions still to do: go ahead, easy or controlled, or swap for rest;
    5. nothing planned: what the colour allows.

    ``unknown`` (nothing known about the night) leaves the plan as it is, without extra.
    In a taper the race line is added.
    """
    sessions = plan["today"]
    race = plan["next_race"]
    no_hard = (floor or {}).get("level") == "flag"
    # The taper and the race week, as the plan has them (#229).
    taper = plan["plan_phase"] and plan["plan_phase"]["phase"] in plan_q.TAPERING
    finished = [s for s in sessions if s["status"] in ("done", "changed")]
    # A session that could not be matched is not "to do": on a red day there is nothing to
    # swap when another session is certain, and it never leads the advice.
    todo = [s for s in sessions if s["status"] not in ("done", "changed", "uncertain")]
    # A session in a sport a complaint restricts (#328) is not "to do" on a day that is not
    # red: it is said apart, and the advice goes on with what remains.
    restricted = [s for s in todo if level != "red" and _restricted(s, floor)]
    todo = [s for s in todo if s not in restricted]
    skip = (
        " "
        + tr(
            "Skip {titles} today: it loads a complaint.",
            titles=", ".join(str(s["title"]) for s in restricted),
        )
        if restricted
        else ""
    )
    unsure = [s for s in sessions if s["status"] == "uncertain"]
    if unsure and level != "red":
        tail = tr(
            "The plan cannot be matched reliably to completed activity. "
            "Review it before adding training."
        )
    elif finished and not todo and not unsure:
        changed = [s for s in finished if s["status"] == "changed"]
        # The deviation that matters most leads: harder before longer before the rest.
        order = {"harder": 0, "longer": 1}
        changed.sort(key=lambda s: order.get(str((s.get("deviation") or {}).get("kind")), 2))
        if changed:
            tail = _deviation_line(changed[0], tr)
        else:
            tail = tr("Today's {title} is done; recover well.", title=finished[0]["title"])
    elif completed_count and level != "red":
        tail = (
            tr("One activity recorded today.")
            if completed_count == 1
            else tr("{n} activities recorded today.", n=completed_count)
        )
        if todo:
            tail += " " + tr("Still on the plan: {title}.", title=todo[0]["title"])
            if level == "amber":
                # Amber with a session still to come: say what amber means for it.
                tail += " " + (
                    tr("Better swap it for an easy session or move it. You decide.")
                    if no_hard and _intensity(todo[0]) == "hard"
                    else tr("Do it controlled or swap it for an easy session.")
                    if _intensity(todo[0]) == "hard"
                    else tr("Keep it at an easy effort.")
                )
        elif level == "amber":
            tail += " " + tr("Keep anything more easy.")
    elif todo or unsure:
        tail = _todo_line(level, (todo or unsure)[0], tr, no_hard=no_hard)
    elif restricted:
        tail = skip.strip() + " " + tr("Other training stays easy.")
        skip = ""
    else:
        tail = {
            "green": tr("Nothing planned: a good day for quality if you feel like it."),
            "amber": tr("Nothing planned: keep any training easy."),
            "unknown": tr("Nothing planned today."),
            "red": tr("Nothing planned: rest."),
        }[level]
    if level != "red" and any(_intensity(s) == "hard" for s in todo):
        # An open complaint is named beside a hard session; the athlete weighs it.
        for note in (floor or {}).get("notes") or []:
            if note.get("rule") == "injury_open":
                # The note ends with it too: said once.
                tail = tail.removesuffix(tr("You decide.")).rstrip()
                tail += " " + _floor_reason(note, tr)
    if taper:
        tail += " " + tr(
            "{race} in {n} days: protect freshness, nothing new.",
            race=race["name"],
            n=race["days_to_go"],
        )
        if any(_intensity(s) == "hard" for s in todo):
            tail += " " + tr("Warning: this hard session may conflict with the taper.")
    return tail + skip


def _restricted(session: dict[str, Any], floor: dict[str, Any] | None) -> bool:
    """Whether a complaint rests this session's sport today (#328)."""
    if not floor or not floor.get("sports"):
        return False
    return safety_floor.sport_level(floor, session.get("sport")) == "refuse"


# Needs attention -----------------------------------------------------------------------


def _attention(
    engine, today, recovery, load, injuries, sources, tr: Translator = ENGLISH
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []

    def add(level: str, area: str, message: str, link: str) -> None:
        items.append({"level": level, "area": area, "message": message, "link": link})

    if recovery["hrv_low_days"] >= HRV_LOW_STREAK:
        add(
            "warn",
            "recovery",
            tr("HRV below your usual range {n} days running.", n=recovery["hrv_low_days"]),
            "#/metrics?m=hrv.night_avg",
        )
    rhr = recovery["hr.resting"]
    if rhr and rhr["value"] - rhr["baseline_mean"] >= RHR_UP_BPM:
        add(
            "warn",
            "recovery",
            tr(
                "Resting heart rate is {up} bpm above your usual, often an early sign of "
                "illness or strain. Take it easy.",
                up=round(rhr["value"] - rhr["baseline_mean"]),
            ),
            "#/metrics?m=hr.resting",
        )
    reg = recovery.get("sleep_regularity")
    if reg and reg["bedtime"]["sd_min"] > IRREGULAR_SLEEP_SD_MIN:
        add(
            "info",
            "sleep",
            tr(
                "Your bedtime has varied by about {n} min lately; a steadier one helps recovery.",
                n=reg["bedtime"]["sd_min"],
            ),
            "#/sleep",
        )
    if (load.get("acwr") or 0) > ACWR_HIGH:
        add(
            "warn",
            "training",
            tr(
                "Training has ramped up fast: this week is {x} times your 4-week "
                "average. Ease off to stay injury-free.",
                x=load["acwr"],
            ),
            "#/training",
        )
    if load.get("form") == fitness_model.OVERREACHING:
        add(
            "warn",
            "training",
            tr("You're carrying a lot of fatigue: take it easy for a few days."),
            "#/training",
        )
    if (load.get("days_since_training") or 0) >= IDLE_DAYS:
        add(
            "info",
            "training",
            tr("No training for {n} days.", n=load["days_since_training"]),
            "#/activities",
        )
    for i in injuries:
        for f in i["flags"]:
            add(
                "stop" if f["level"] == "stop" else "warn",
                "injury",
                tr("{title}: {message}", title=i["title"], message=f["message"]),
                "#/injuries",
            )
    status = views.sync_status(engine)
    for p in status["problems"]:
        if p["source"] in sources and any(
            w in (p["last_error"] or "") for w in ("AuthError", "not logged in", "invalid_grant")
        ):
            add(
                "warn",
                "system",
                tr(
                    "{source}: login needed ({dataset}).",
                    source=p["source"].title(),
                    dataset=p["dataset"],
                ),
                "#/settings",
            )
    now = utc_now()
    for source, at in views.freshness(engine).items():
        if source in sources and (now - _parse(at)).total_seconds() > STALE_HOURS * 3600:
            add(
                "info",
                "system",
                tr(
                    "{source} hasn't synced for {n} hours.",
                    source=source.title(),
                    n=round((now - _parse(at)).total_seconds() / 3600),
                ),
                "#/settings/data/sync",
            )
    order = {"stop": 0, "warn": 1, "info": 2}
    return sorted(items, key=lambda i: order[i["level"]])


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


# This week and trends ------------------------------------------------------------------


_CHIP_RANK = {"missed": 0, "changed": 1, "uncertain": 2, "today": 3, "done": 4, "upcoming": 5}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _planned_piece(item: dict) -> dict[str, float]:
    """Distance in metres, duration in seconds, climb in metres, from a calendar extra."""
    extra = item.get("extra") or {}
    duration = _number(extra.get("duration_s")) or _number(extra.get("duration"))
    distance = _number(extra.get("distance_m")) or _number(extra.get("distance"))
    ascent = _number(
        extra.get("ascent_m")
        or extra.get("ascent")
        or extra.get("elevation")
        or extra.get("elevationGain")
    )
    target = extra.get("completionTarget")
    if isinstance(target, dict):
        unit = str(target.get("unitType") or "")
        value = _number(target.get("value"))
        if value is not None:
            # Garmin completion targets use kilometres for distance. See race_phase.
            if unit == "distance" and distance is None:
                distance = value * 1000
            elif unit in {"time", "duration"} and duration is None:
                duration = value
            elif unit in {"elevation", "ascent"} and ascent is None:
                ascent = value
    return {
        "moving_s": duration or 0.0,
        "distance_m": distance or 0.0,
        "ascent_m": ascent or 0.0,
    }


def _week_chips(items: list[dict], today: date, monday: date) -> list[dict[str, str]]:
    by_day: dict[str, list[dict]] = {}
    for item in items:
        by_day.setdefault(item["date"], []).append(item)
    chips = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        key = day.isoformat()
        rows = by_day.get(key) or []
        if not rows:
            continue
        chosen = min(rows, key=lambda row: _CHIP_RANK.get(row.get("status"), 9))
        chips.append(
            {
                "date": key,
                "status": chosen.get("status") or "upcoming",
                "title": chosen.get("title") or "",
            }
        )
    return chips


def _week(engine: Engine, today: date, plan: dict | None) -> dict[str, Any]:
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    this = training.volume(engine, Window(monday, today), granularity="week", by="all")[
        "totals"
    ].get("all", {})
    past = training.volume(
        engine,
        Window(monday - timedelta(weeks=8), monday - timedelta(days=1)),
        granularity="week",
        by="all",
    )
    # Averaged over all 8 weeks, including weeks without training.
    usual = {
        k: round(sum(b.get(k, 0) for b in past["buckets"]) / 8, 1)
        for k in ("moving_s", "distance_m", "ascent_m", "count")
    }
    items = []
    if plan:
        items = [
            i
            for i in plan["items"]
            if i["kind"] in plan_q.TRAINING_KINDS
            and monday.isoformat() <= i["date"] <= sunday.isoformat()
        ]
    week_plan = next(
        (w for w in (plan or {}).get("weeks") or [] if w["start"] == monday.isoformat()), None
    )
    targets = [t for t in (week_plan or {}).get("targets") or [] if t.get("time_s")]
    basis = None
    if items:
        target = {"moving_s": 0.0, "distance_m": 0.0, "ascent_m": 0.0, "count": float(len(items))}
        for item in items:
            piece = _planned_piece(item)
            for key in ("moving_s", "distance_m", "ascent_m"):
                target[key] += piece[key]
        compare = "plan"
        basis = "sessions"
    else:
        target = usual
        compare = "usual"
    if targets:
        # The weekly TARGET time per sport is the plan's own number for the week.
        if compare != "plan":
            target = {"moving_s": 0.0, "distance_m": 0.0, "ascent_m": 0.0, "count": 0.0}
        target = {**target, "moving_s": float(sum(t["time_s"] for t in targets))}
        compare = "plan"
        basis = "targets"
    actual = {
        "moving_s": this.get("moving_s") or 0,
        "distance_m": this.get("distance_m") or 0,
        "ascent_m": this.get("ascent_m") or 0,
        "count": this.get("count") or 0,
    }
    return {
        "start": str(monday),
        "days": today.weekday() + 1,
        "compare": compare,
        "this": this,
        "target": target,
        "usual_week": usual,
        "actual": actual,
        "chips": _week_chips(items, today, monday) if items else [],
        "basis": basis,
        "targets": [
            {
                "sport": t["sport"],
                "title": t["title"],
                "planned_s": t["time_s"],
                "done_s": t["done_s"],
            }
            for t in targets
        ],
        "note": (week_plan or {}).get("note"),
    }


def _trends(engine: Engine, today: date, tr: Translator = ENGLISH) -> list[dict[str, Any]]:
    recent = Window(today - timedelta(days=27), today)
    before = analysis.previous_window(recent, "previous")
    result = analysis.compare(
        engine, [m for m, *_ in TREND_METRICS], recent, before, exclude_tags=["sick"]
    )
    out = []
    for metric, label, unit, minimum, higher_better in TREND_METRICS:
        r = result.get(metric, {})
        diff = r.get("difference")
        if diff is None or abs(diff) < minimum or (r.get("mann_whitney_p") or 1) > 0.05:
            continue
        good = None if higher_better is None else (diff > 0) == higher_better
        amount = _hm(abs(diff), tr) if unit == "s" else f"{abs(diff):.1f} {unit}"
        name = tr(label)
        text = (
            tr("{metric} up {amount} over the last 4 weeks.", metric=name, amount=amount)
            if diff > 0
            else tr("{metric} down {amount} over the last 4 weeks.", metric=name, amount=amount)
        )
        out.append(
            {
                "metric": metric,
                "text": text,
                "good": good,
            }
        )
    return out


def _hm(seconds: float, tr: Translator = ENGLISH) -> str:
    minutes = round(seconds / 60)
    if minutes >= 60:
        return tr("{h} h {m} min", h=minutes // 60, m=f"{minutes % 60:02d}")
    return tr("{m} min", m=minutes)
