"""JSON API behind the portal pages. Thin: parse parameters, call ``vibesynergy.query``.

Responses look like the MCP tools' envelope: ``{"data": …, "meta": {…}}``; values are SI
(seconds, metres, kilograms, m/s) and the pages format them for display.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from vibesynergy.core.timeutil import today_in
from vibesynergy.i18n import Refusal
from vibesynergy.portal.tiles import DEFAULT_MAX_AGE_DAYS, DEFAULT_UPSTREAM, TileCache
from vibesynergy.query import (
    views,
)
from vibesynergy.runtime import Runtime

log = logging.getLogger(__name__)

LOCAL_TILES = "tiles/{z}/{x}/{y}.png"  # the server's tile cache, relative to the page

# The key numbers on the Today page, each with a 14-day trend.
TODAY_METRICS = [
    "recovery.readiness",
    "sleep.score",
    "sleep.duration",
    "hrv.night_avg",
    "hr.resting",
    "recovery.body_battery.max",
    "recovery.body_battery.min",
    "recovery.stress.avg",
    "body.weight",
    "daily.steps",
    "activity.duration",
]
TREND_DAYS = 14

# The Day page's timeline: all-day samples, averaged per INTRADAY_MINUTES.
INTRADAY_METRICS = ["hr.sample", "stress.sample", "bodybattery.sample"]
INTRADAY_MINUTES = 5


class PublicationRequest(BaseModel):
    id: str
    destination: Literal["strava", "garmin"]
    preview_version: str
    language: Literal["en", "nl"] = "en"


class InboxSeen(BaseModel):
    """One notice (``key``), or everything ``until`` a moment and the notices in ``keys``."""

    key: str | None = None
    until: AwareDatetime | None = None
    keys: list[str] = []


class KnowledgeDecision(BaseModel):
    id: str


class KnowledgeArticleEdit(BaseModel):
    slug: str
    expected_version: int
    title: str | None = None
    body_md: str | None = None
    # "retired" is the name archived had before #331; still accepted, stored as archived.
    status: Literal["active", "archived", "retired"] | None = None


class KnowledgeRuleEdit(BaseModel):
    id: str
    expected_version: int
    text: str | None = None
    active: bool | None = None


class GearEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "spare", "retired"] | None = None
    life_km: float | None = Field(default=None, gt=0, lt=100_000)
    note: str | None = Field(default=None, max_length=1000)


class WorkoutMediaChange(BaseModel):
    """Remove a photo of a workout in VibeSynergy, or restore it (#114, phase 6)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    media: str = Field(min_length=3, max_length=100)


class WorkoutMediaEdit(BaseModel):
    """Save the caption and/or visibility of one photo or video (#624). A field left out is
    not changed; ``caption`` "" clears it."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    media: str = Field(min_length=3, max_length=100)
    caption: str | None = Field(default=None, max_length=500)
    visibility: Literal["private", "share", "public_candidate"] | None = None


class WorkoutMediaUndo(BaseModel):
    """Take back one caption or visibility change (the id in the item's history)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    change: int = Field(ge=1)


class WorkoutGearRequest(BaseModel):
    """The gear card on the workout page (#114): ``main`` a gear ref, "none" (no main item)
    or null (Strava's or the sport's default); ``extras`` gear of your own."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    main: str | None = Field(default=None, max_length=100)
    extras: list[str] = Field(default_factory=list, max_length=12)


class GearMapRequest(BaseModel):
    """The one-time gear mapping (#114): per gear ref a Garmin gear uuid, or null for "not
    on Garmin". ``accept_suggestions`` saves every suggested match instead."""

    model_config = ConfigDict(extra="forbid")
    choices: dict[str, str | None] = Field(default_factory=dict)
    accept_suggestions: bool = False


class GearOwnRequest(BaseModel):
    """Gear of your own (a pull buoy, a wetsuit): ``ref`` set renames it."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["swim", "bike", "shoes", "other"] = "swim"
    ref: str | None = Field(default=None, max_length=100)


class GearDefaultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport: str = Field(min_length=1, max_length=60)
    ref: str | None = Field(default=None, max_length=100)  # None removes the default


class ChatForm(BaseModel):
    """The form "What you can use" under an answer in the chat: the message, the place of the
    form among its tools, and the period as saved."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    message: int = Field(ge=1)
    index: int = Field(ge=0, le=1000)
    first: date | None = Field(default=None, alias="from")
    last: date | None = Field(default=None, alias="to")


class GearAvailableRequest(BaseModel):
    """What the athlete can use (#256): the items switched off and the periods away
    (``{"item", "from", "to"}``). ``seen_*``: the same as the form was opened with, so a
    change made elsewhere in the meantime stays. ``pool_m``: the length of the pool."""

    model_config = ConfigDict(extra="forbid")
    off: list[str] = Field(default_factory=list, max_length=40)
    away: list[dict[str, str]] = Field(default_factory=list, max_length=40)
    seen_off: list[str] | None = Field(default=None, max_length=40)
    seen_away: list[dict[str, str]] | None = Field(default=None, max_length=40)
    pool_m: float | None = None
    chat: ChatForm | None = None


class AgreementChange(BaseModel):
    """One change of the standing agreements about exercises, in ``change``: ``{"set": {...}}``
    (an agreement: ``replace`` and ``with``, an exercise's Garmin code or name; ``workouts``,
    the workout ids it is for, empty for all; ``weeks``, all or other; ``from``, a day; and its
    ``sets``, ``reps`` or ``time``, ``side`` and ``rest_s`` where they differ; with an ``id``: a
    change of that one), ``{"stop": id}`` or ``{"vary": {"strength"|"core"|"mobility": true or
    false}}``."""

    model_config = ConfigDict(extra="forbid")
    change: dict[str, Any]


class PlanSessionChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(min_length=3, max_length=200)
    date: str | None = Field(default=None, max_length=10)  # move: the new day


class ReadyPlanChoice(BaseModel):
    """A ready-made plan and how it is fitted (#430): a start date or a race date."""

    model_config = ConfigDict(extra="forbid")
    plan: str = Field(min_length=3, max_length=40)
    start: str | None = Field(default=None, max_length=10)
    race: str | None = Field(default=None, max_length=10)
    days: list[int] = Field(min_length=1, max_length=7)
    long_day: int = Field(ge=0, le=6)
    lang: str = Field(default="nl", max_length=2)


class ReadyWeekChoice(BaseModel):
    """After a week of a ready-made plan with steps: ``on``, ``again`` or ``back``."""

    model_config = ConfigDict(extra="forbid")
    monday: str = Field(min_length=10, max_length=10)
    choice: str = Field(min_length=2, max_length=5)
    lang: str = Field(default="nl", max_length=2)


class PlanWeekHoursChoice(BaseModel):
    """The athlete's choice on a week whose hours target and feasible hours differ (#679)."""

    model_config = ConfigDict(extra="forbid")
    monday: str = Field(min_length=10, max_length=10)
    choice: str = Field(min_length=3, max_length=12)


class PlanChangeRequest(BaseModel):
    """The athlete's own plan change (#245): edits of the builder settings or races and
    events (``plan_changes``), and/or drafts by id, to preview or carry out together."""

    model_config = ConfigDict(extra="forbid")
    edits: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    drafts: list[int] = Field(default_factory=list, max_length=50)
    # While a revision runs (#267): "after" waits for it, "interrupt" stops its fine-tuning.
    when: Literal["after", "interrupt"] | None = None
    # The token of the preview the athlete looked at: carrying out checks it is still true.
    token: str | None = Field(default=None, max_length=64)


class PlanDraftRequest(BaseModel):
    """Opslaan als concept (#245): one edit kept as a draft; ``id`` updates that draft."""

    model_config = ConfigDict(extra="forbid")
    edit: dict[str, Any]
    id: int | None = None


class PlanRevisionComment(BaseModel):
    """The athlete's comment on a plan revision or any applied change ("Commentaar geven",
    #229, #236)."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


class GearServiceAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: str = Field(min_length=1, max_length=80)
    every_km: float | None = Field(default=None, gt=0, lt=100_000)
    every_days: int | None = Field(default=None, gt=0, lt=3660)
    km_now: float | None = Field(default=None, ge=0, description="not used: the total counts")


class GearServiceDone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    km_now: float | None = Field(default=None, ge=0, description="not used: the total counts")


class CoachLogRevert(BaseModel):
    kind: str
    target: str
    version: int


class CoachRetract(BaseModel):
    reason: str


class ActivityEffortRequest(BaseModel):
    id: str
    rpe: int | None = None
    feel: int | None = None
    # Which of rpe/feel to change; a named field that is null clears VibeSynergy's entry.
    fields: list[Literal["rpe", "feel"]] | None = None


class ActivityTextsRequest(BaseModel):
    """The workout page (#114): a field left out stays as it is; "" clears it."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    name: str | None = Field(default=None, max_length=1000)
    public: str | None = Field(default=None, max_length=40000)
    private: str | None = Field(default=None, max_length=40000)


class ActivityTextRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    version: int = Field(ge=1)


class ActivityInsightCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=1, max_length=2000)


class ActivityPublishTick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    publish: bool


class ActivitySectionRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=3, max_length=200)
    destination: Literal["strava", "garmin"]


class ActivityPurposeRequest(BaseModel):
    id: str
    purpose: Literal["training", "recovery", "leisure", "coached_by_me", "race", "test"] | None = (
        None
    )
    reason: str | None = None


class RaceForm(BaseModel):
    """Add or change a race or event in the portal (#91). Checked by the same function as
    the MCP (``race_events.validate``); an empty field clears it."""

    model_config = ConfigDict(extra="forbid")
    kind: str = Field(default="race", max_length=40)
    name: str = Field(default="", max_length=400)
    date: str = Field(default="", max_length=10)
    end_date: str | None = Field(default=None, max_length=10)
    sport: str | None = Field(default=None, max_length=40)
    distance_km: str | float | None = None
    priority: str | None = Field(default=None, max_length=1)
    start_time: str | None = Field(default=None, max_length=10)
    location: str | None = Field(default=None, max_length=400)
    url: str | None = Field(default=None, max_length=1000)
    goal_time: str | None = Field(default=None, max_length=12)
    notes: str | None = Field(default=None, max_length=4000)
    # A repeating event (#424): its rule, how long it takes and the workout that goes with
    # it; ``scope`` says which dates a change of one date of it is for.
    repeat: dict[str, Any] | str | None = None
    duration_min: int | str | None = None
    session: dict[str, Any] | str | None = None
    # The sport addendum (#424): a multisport race's format and legs, the climb of a trail
    # or ride race, the water of a swim race.
    format: str | None = Field(default=None, max_length=20)
    legs: list[dict[str, Any]] | str | None = None
    elevation_m: str | float | None = None
    water: str | None = Field(default=None, max_length=20)
    load: str | None = Field(default=None, max_length=20)
    scope: str | None = Field(default=None, max_length=20)


class RaceWorkout(BaseModel):
    """The workout of an event, made by hand in the portal (#424): its sport, minutes and a
    line on what it is ("Make one"), or its name and steps (intervals.icu text)."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=8000)
    sport: str | None = Field(default=None, max_length=20)
    duration_min: int | None = None
    # A ready workout from the library instead (#424 phase b), in the athlete's language.
    template_id: str | None = Field(default=None, max_length=80)
    lang: Literal["nl", "en"] = "nl"


class RaceRevert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audit_id: int


class RacePriorityRequest(BaseModel):
    source: str
    source_id: str
    priority: Literal["A", "B", "C"] | None = None


MAX_EXPLORER_METRICS = 6

# Settings → Sources → Status: the coverage map's rows, and job priorities. Webhooks use 10 and
# scheduled syncs 0; a long re-sync runs below both, so it never holds up the regular updates.
COVERAGE_METRICS = [
    "sleep.score",
    "hrv.night_avg",
    "hr.resting",
    "daily.steps",
    "recovery.body_battery.max",
    "body.weight",
    "bp.systolic",
    "activity.count",
]
# Sleep page: per-night series, and hypnograms only for shorter periods (one row per night).
SLEEP_METRICS = [
    "sleep.score",
    "sleep.duration",
    "sleep.deep",
    "sleep.light",
    "sleep.rem",
    "sleep.awake",
    "sleep.avg_hrv",
    "sleep.avg_hr",
    "sleep.avg_respiration",
]
HYPNOGRAM_NIGHTS = 31
# Over this many days (a leap year) Recovery & sleep shows averages per week.
SLEEP_WEEKS_AFTER_DAYS = 366

# Body page: weight and composition from the scale, blood pressure from the monitor.
BODY_METRICS = [
    "body.weight",
    "body.fat_pct",
    "body.fat_mass",
    "body.muscle_mass",
    "body.lean_mass",
    "body.water_mass",
    "body.bone_mass",
    "bp.systolic",
    "bp.diastolic",
    "bp.pulse",
]
# Longer than "All time" (from 2000), so that choice always opens; pages/recovery.js has the same.
MAX_SLEEP_NIGHTS = 15000

# SQL notebook: rows returned at most (as vibesynergy_sql).
MAX_SQL_ROWS = 5000

# Correlations page: lags shown, y up to a week after x.
MAX_LAG = 7

# Training page: sport filters match activity sports by substring, like the MCP tools.
TRAINING_SPORTS = ("run", "cycl", "walk", "swim")
RESYNC_PRIORITY = 10
BACKFILL_PRIORITY = -1
COMPARES = ("previous", "same_last_year")


def upstream_tiles(settings) -> str:
    """The tile server the cache fills from (``[portal] tiles``; OpenStreetMap by default)."""
    return str(settings.portal.get("tiles", DEFAULT_UPSTREAM))


def tile_cache_enabled(settings) -> bool:
    return bool(settings.portal.get("tile_cache", True))


def tile_url(settings) -> str:
    """The tile address the map in the browser uses: the local cache unless it is off."""
    return LOCAL_TILES if tile_cache_enabled(settings) else upstream_tiles(settings)


def tile_cache(settings) -> TileCache:
    return TileCache(
        settings.data_dir / "tiles",
        upstream_tiles(settings),
        max_age_days=float(settings.portal.get("tile_max_age_days", DEFAULT_MAX_AGE_DAYS)),
    )


@dataclass(frozen=True)
class PortalKit:
    """What the route modules need from build_router."""

    router: APIRouter
    rt: Any
    engine: Any
    settings: Any
    today: Callable[[], date]
    envelope: Callable[..., dict[str, Any]]
    diary_changed: Callable[..., dict[str, Any]]
    # The answer as this request may read it: a share link gets it without the owner's settings.
    shown: Callable[..., Any]


def build_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    engine, settings = rt.engine, rt.settings

    def today() -> date:
        return today_in(settings.timezone)

    def envelope(data: Any, **meta: Any) -> dict[str, Any]:
        return {
            "data": data,
            "meta": {
                "timezone": settings.timezone,
                "freshness": views.freshness(engine),
                **meta,
            },
        }

    def shown(request: Request, data: Any, *, one: bool = False) -> Any:
        from vibesynergy.query import shared_view

        shared = bool(request.scope.get("vibesynergy_share"))
        return shared_view.reading(engine, data, one=one) if shared else data

    def diary_changed(data: Any) -> dict[str, Any]:
        return envelope(data)

    from vibesynergy.portal.routes import coach as routes_coach
    from vibesynergy.portal.routes import core as routes_core
    from vibesynergy.portal.routes import data as routes_data
    from vibesynergy.portal.routes import health as routes_health
    from vibesynergy.portal.routes import kb as routes_kb
    from vibesynergy.portal.routes import lab as routes_lab
    from vibesynergy.portal.routes import routes as routes_routes
    from vibesynergy.portal.routes import views as routes_views
    from vibesynergy.portal.routes import workouts as routes_workouts

    kit = PortalKit(
        router=router,
        rt=rt,
        engine=engine,
        settings=settings,
        today=today,
        envelope=envelope,
        diary_changed=diary_changed,
        shown=shown,
    )
    routes_core.register(kit)
    routes_coach.register(kit)
    routes_kb.register(kit)
    routes_workouts.register(kit)
    routes_views.register(kit)
    routes_health.register(kit)
    routes_data.register(kit)
    routes_lab.register(kit)
    routes_routes.register(kit)

    return router


class SqlRequest(BaseModel):
    query: str
    limit: int = 500


class NoteRequest(BaseModel):
    id: str | None = None
    text: str | None = None
    date: str | None = None
    end: str | None = None
    tags: list[str] | None = None
    delete: bool = False
    # A new note about one activity ("garmin:123"); it also shows on that activity.
    activity_id: str | None = None


class DraftRequest(BaseModel):
    """The words of the say-it box (Today, Quick add), for the AI coach's draft (#463).
    ``hint`` is the chip the athlete tapped first ("pain" or "illness"); ``day`` the day the
    athlete is looking at (YYYY-MM-DD), for a day the words do not name."""

    model_config = ConfigDict(extra="forbid")

    text: str = ""
    hint: Literal["pain", "illness"] | None = None
    day: str | None = Field(default=None, max_length=10)


class CheckinRequest(BaseModel):
    date: str | None = None
    sleep_quality: int | None = None
    soreness: int | None = None
    mood: int | None = None
    stress: int | None = None
    motivation: int | None = None
    note: str | None = None


class ManualEntry(BaseModel):
    """A weigh-in, a blood pressure reading or a done activity typed in with quick add; the
    fields of the kind that is not asked stay empty."""

    model_config = ConfigDict(extra="forbid")
    date: str = Field(default="", max_length=10)
    time: str | None = Field(default=None, max_length=5)
    kg: str | float | None = None
    systolic: str | int | None = None
    diastolic: str | int | None = None
    pulse: str | int | None = None
    sport: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=200)
    minutes: str | int | None = None
    distance_km: str | float | None = None


class BodySizesEntry(BaseModel):
    """One time of measuring girths and skinfolds; ``id`` changes an entry that is there."""

    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=80)
    date: str = Field(default="", max_length=10)
    time: str | None = Field(default=None, max_length=5)
    added: datetime | None = None  # when it was first typed in: only to put one back
    values: dict[str, str | float | None] = Field(max_length=40)


class ManualUndo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=80)


class SleepIncompleteRequest(BaseModel):
    """The athlete's choice on a night's sleep check (#53, #100): true = "yes, incomplete",
    false = "no, it's right", null = undo."""

    date: str | None = None
    incomplete: bool | None = True


class InjuryRequest(BaseModel):
    injury_id: str | None = None
    body_part: str | None = None
    side: str | None = None
    kind: str | None = None
    title: str | None = None
    date: str | None = None
    pain: int | None = None
    timing: str | None = None
    affects_movement: bool | None = None
    note: str | None = None
    status: str | None = None
    notes: str | None = None
    # The pattern of the pain (#328), all optional: unknown stays unknown.
    pain_rest: int | None = None
    pain_movement: int | None = None
    pain_exercise: int | None = None
    pain_exercise_sport: str | None = None
    pain_after: int | None = None
    pain_night: bool | None = None
    frequency: str | None = None
    duration: str | None = None
    character: list[str] | None = None
    provoking: list[str] | None = None
    course: str | None = None
    # From the athlete's own words and the one line for training (#461).
    source_text: str | None = None
    advice: str | None = None
    score_only: bool = False  # change the day's score, keep the rest of its entry (#959)
    sick_until: str | None = None  # undo of closing an illness: its last sick day before that


class InjuryEntryRequest(BaseModel):
    """One log entry of a complaint (#461): take it back, or add the athlete's comment."""

    injury_id: str
    date: str
    action: Literal["undo", "comment"]
    text: str | None = None


class StrengthBaselineRequest(BaseModel):
    """A working weight the athlete gives for one exercise (#448): the weight in kg, or none
    for bodyweight, the reps and how hard it felt (RPE or reps in reserve). With ``basis``
    ``max`` the weight is his max (1RM) and the reps do not apply."""

    exercise: str
    weight_kg: float | None = None
    reps: int = 1
    rpe: float | None = None
    rir: float | None = None
    lifted_on: date | None = None
    note: str | None = None
    basis: Literal["baseline", "max"] = "baseline"


class StrengthConfirmRequest(BaseModel):
    """One tap on "looks right" for the weight a Starting weights row shows (#457)."""

    exercise: str


class LimitRequest(BaseModel):
    """A limit in the athlete's own words (#332): add one, change its wording, or end it."""

    text: str | None = None
    injury_id: str | None = None
    action: str | None = None  # change | confirm | end (for an existing limit)
    reason: str | None = None


class UploadStart(BaseModel):
    name: str
    size: int


class UploadFinish(BaseModel):
    expect: Literal["garmin_export", "strava_export"] | None = None


# A zip uploaded on one source's card that isn't that source's export.
WRONG_ARCHIVE = {
    "garmin_export": "This isn't the Garmin export. Choose the zip Garmin emailed you "
    "(it has a DI_CONNECT folder).",
    "strava_export": "This isn't the Strava export. Choose the zip Strava emailed you "
    "(it has activities.csv).",
}


class ResyncRequest(BaseModel):
    source: str
    dataset: str | None = None
    start: str
    end: str


def _jobs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keep = ("id", "kind", "payload", "status", "priority", "attempts", "max_attempts", "last_error")
    times = ("created_at", "started_at", "finished_at", "run_after")
    return [
        {
            **{k: r[k] for k in keep},
            **{k: r[k].isoformat() if r[k] else None for k in times},
        }
        for r in rows
    ]


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise Refusal("not a date: {value} (use YYYY-MM-DD)", at="date", value=value) from exc
