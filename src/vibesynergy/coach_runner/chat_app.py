"""The chat does what the athlete can do in the app: one tool, through the page's own door.

``chat_app_do`` runs one of ``ACTIONS``. An action is a route of the portal's API, called in
this process with the same checks, the same log and the same undo as the button on the page.
So nothing is built twice, and a change to a page's rules holds in the chat at once. What the
MCP tools already do well (the plan, races, notes, limits) stays theirs.

Every write route of the portal is in ``ACTIONS`` or has its reason in ``NOT_HERE``;
``tests/test_chat_app.py`` fails until a new one is. Three kinds stay the athlete's own step:
keys, passwords, connections and who has access; what costs money; and a file he has to pick.

An action that leaves VibeSynergy, that nothing brings back, that lets others see something, or
that changes what the AI coach itself goes by, needs
his plain yes each time (``asks``), checked in what is stored and not by the model's word: the
first call keeps the question on the answer (``offer``), and only a next message that is a yes
and nothing else lets exactly that call through (``refusal``), as for publishing.

The routes run on the AI's view of the data, so what may not reach an AI does not. A write
answers with little more than its ids.
"""

from __future__ import annotations

import inspect
import json
import logging
import typing
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.routing import APIRoute
from pydantic import BaseModel, ValidationError
from starlette.responses import Response

from vibesynergy import ai_view
from vibesynergy.coach_runner import chat_publish

log = logging.getLogger(__name__)

TOOL = "chat_app_do"
READ_CHARS = 12_000  # of what a look-up answers; the pages themselves show the rest


@dataclass(frozen=True)
class Action:
    """One thing the app can do. ``path``: the route without ``/api``."""

    path: str
    about: str  # for the model: what it does, and where its ids come from
    label: str = ""  # for the athlete: the line under the answer (translated on the page)
    link: str = "#/dashboard"
    kind: str = "other"  # ``chat_changes``: under which count it falls
    does: str = "change"
    method: str = "POST"
    fixed: dict[str, Any] | None = None  # parameters the chat does not choose
    without: tuple[str, ...] = ()  # parameters the chat may not give
    asks: tuple[str, ...] | None = None  # needs a plain yes; the places the question names

    @property
    def reads(self) -> bool:
        return self.method == "GET"


# Preferences the chat may change. The others send something to another service by themselves,
# or are kept by a page for itself.
PREFS = {
    "athlete_name": "his name",
    "language": "auto, en or nl",
    "localisation": "region, dates, numbers and units, as an object",
    "palette": "the colours",
    "refresh_min": "minutes between reloads of an open page",
    "day_view": "how the day page is laid out",
    "nav": "order of the menu and hidden tabs",
    "dashboard_order": "the start page's blocks in order",
    "dashboard_hidden": "blocks switched off on the start page",
    "dashboard_pinned": "blocks kept while they have no data",
    "best_runs_period": "period of the best runs",
    "best_sport": "sport of the best efforts",
    "daily_advice": "ai, rules or off",
    "plan_horizon_days": "7 to 14 days",
    "weather_location": "where the forecast is for",
    "exercise_pictures": "the picture set, or none",
    "exercise_pictures_fill": "true: fill gaps from another set",
    "garmin_mark": "the mark before workout names on the watch",
    "garmin_mark_mode": "one, per_type or none",
    "garmin_marks": "a mark per workout type",
    "alert_routes": "where each kind of notice goes",
}

_GEAR: dict[str, Any] = {"link": "#/gear"}
_ROUTE: dict[str, Any] = {"link": "#/routes", "kind": "route"}
_LAB: dict[str, Any] = {"link": "#/lab", "kind": "measurement"}
_ZONES: dict[str, Any] = {"link": "#/zones", "kind": "zones"}
_PLAN: dict[str, Any] = {"link": "#/schedule", "kind": "plan"}
_MEDIA: dict[str, Any] = {"kind": "activity", "link": "#/activities"}
_KB: dict[str, Any] = {"link": "#/kb/changes", "kind": "knowledge"}
_LOG: dict[str, Any] = {"link": "#/coach/log", "kind": "log"}

ACTIONS: dict[str, Action] = {
    # What an action's ids come from, where no other tool gives them.
    "waiting_read": Action("/inbox", "what waits for him, with ids", method="GET"),
    "settings_read": Action("/prefs", "his preferences now", method="GET"),
    "drafts_read": Action("/plan/drafts", "saved plan changes not carried out", method="GET"),
    "gear_links_read": Action("/gear-map", "gear linked to Strava and Garmin", method="GET"),
    "workout_gear_read": Action("/workout-gear", "gear of one activity", method="GET"),
    "starts_read": Action("/route-starts", "places where routes start", method="GET"),
    "coach_profiles_read": Action("/coach/profiles", "the AI coach's profiles", method="GET"),
    "group_trainings_read": Action(
        "/plan/group-trainings", "group trainings with a workout to take over", method="GET"
    ),
    "thresholds_read": Action("/thresholds", "thresholds and proposals with row ids", method="GET"),
    # Waiting for him.
    "proposal_approve": Action(
        "/plan_proposals/{proposal_id}/{decision}",
        "approve and carry out a waiting plan proposal",
        "A waiting proposal, approved",
        fixed={"decision": "approve"},
        asks=(),
        **_PLAN,
    ),
    "proposal_reject": Action(
        "/plan_proposals/{proposal_id}/{decision}",
        "reject a waiting plan proposal",
        "A waiting proposal, rejected",
        fixed={"decision": "reject"},
        **_PLAN,
    ),
    "knowledge_proposal_approve": Action(
        "/knowledge/proposal/approve",
        "approve a waiting change of the knowledge base",
        "A knowledge base proposal, approved",
        asks=(),
        **_KB,
    ),
    "knowledge_proposal_reject": Action(
        "/knowledge/proposal/reject",
        "reject a waiting change of the knowledge base",
        "A knowledge base proposal, rejected",
        **_KB,
    ),
    "notices_read": Action("/inbox/seen", "mark a notice as read (key), or all up to until"),
    # The plan, beside the plan tools.
    "chat_change_undo": Action(
        "/plan_chat_changes/{change_id}/undo",
        "undo a plan change made in a chat (its change_id)",
        "A plan change, undone",
        does="revert",
        **_PLAN,
    ),
    "change_undo": Action(
        "/changes/{subject}/{change_id}/revert",
        "undo any change of vibesynergy_changes (subject, change_id)",
        "A change, undone",
        does="revert",
        link="#/coach/log",
        asks=(),
    ),
    "draft_delete": Action(
        "/plan/drafts/{draft_id}/delete",
        "throw a saved plan change away for good",
        "A plan draft",
        asks=(),
        **_PLAN,
    ),
    "group_training_adopt": Action(
        "/plan/session/group-training",
        "take over the group training's workout for a session",
        "The workout of a group training",
        without=("date",),
        **_PLAN,
    ),
    "ready_plan_preview": Action(
        "/plan/ready/preview", "what a ready-made plan would put in the calendar; writes nothing"
    ),
    "ready_plan_apply": Action(
        "/plan/ready/apply",
        "put a ready-made plan in the calendar; preview it first",
        "A ready-made plan",
        **_PLAN,
    ),
    "ready_week_read": Action(
        "/plan/ready/week",
        "the week of his walk and run plan to choose about, with its Monday, or none",
        method="GET",
    ),
    "ready_week_choose": Action(
        "/plan/ready/week",
        "after that week: on, again (the same week once more) or back (a week back)",
        "The next week of walking and running",
        **_PLAN,
    ),
    "agreements_read": Action(
        "/plan/agreements",
        "his standing agreements about exercises, with the workouts and what can replace what",
        method="GET",
    ),
    "agreement_preview": Action(
        "/plan/agreements/preview",
        "which trainings a standing agreement (or a change of one) alters; writes nothing",
    ),
    "agreement_save": Action(
        "/plan/agreements",
        "a standing agreement, for this and every later plan: another exercise in the place of "
        "one, always or every other week, or variation in strength, core or mobility; also "
        "change or stop one; preview it first and name what changes in the question",
        "A standing agreement about exercises",
        link="#/planning/builder?agreements=1",
        kind="plan",
        asks=(),
    ),
    "plan_mirror_resume": Action(
        "/plan_conflict/{mirror}/resume",
        "he stopped the other app that changed the plan copy (mirror: garmin or intervals_icu)",
        "The copy of the plan elsewhere, on again",
        asks=(),
        **_PLAN,
    ),
    "garmin_send_now": Action(
        "/garmin/deliver_now",
        "send the coming workouts to Garmin again now",
        "The coming workouts, sent to Garmin again",
        asks=("garmin",),
        **_PLAN,
    ),
    # Thresholds. Putting them in Garmin or intervals.icu is its own action.
    "threshold_set": Action(
        "/thresholds/set",
        "store a threshold he names (sport bike, run or swim; metric ftp, lthr, pace, css, max_hr)",
        "A threshold",
        without=("push",),
        **_ZONES,
    ),
    "threshold_accept": Action(
        "/thresholds/{row_id}/accept",
        "take a proposed threshold over",
        "A proposed threshold, taken over",
        without=("push",),
        **_ZONES,
    ),
    "threshold_dismiss": Action(
        "/thresholds/{row_id}/dismiss",
        "do not take a proposed threshold over",
        "A proposed threshold, not taken over",
        **_ZONES,
    ),
    "threshold_undo": Action(
        "/thresholds/{row_id}/undo",
        "undo a threshold",
        "A threshold, undone",
        does="revert",
        **_ZONES,
    ),
    "thresholds_send": Action(
        "/thresholds/push",
        "set a sport's zones in Garmin",
        "Zones, set in Garmin",
        fixed={"push": {"garmin": True, "intervals": False}},
        asks=("garmin",),
        **_ZONES,
    ),
    "strength_weight_confirm": Action(
        "/strength/baselines/confirm",
        "the shown working weight of an exercise is right",
        "A working weight",
        link="#/exercises",
    ),
    # Gear.
    "gear_default": Action("/gear-default", "default gear per sport", "Default gear", **_GEAR),
    "workout_gear_set": Action(
        "/workout-gear",
        "link gear to an activity (refs from vibesynergy_gear)",
        "Gear of an activity",
        **_GEAR,
    ),
    "gear_links_save": Action(
        "/gear-map", "link his gear to Strava and Garmin", "Gear links", **_GEAR
    ),
    "gear_own_save": Action(
        "/gear-own", "add gear of his own, or rename it with ref", "Your own gear", **_GEAR
    ),
    "gear_change": Action("/gear/{ref}", "status, life in km and note of gear", "Gear", **_GEAR),
    "gear_service_add": Action(
        "/gear/{ref}/service", "add upkeep every so many km or days", "Gear upkeep", **_GEAR
    ),
    "gear_service_done": Action(
        "/gear/service/{service_id}/done", "upkeep was done", "Gear upkeep, done", **_GEAR
    ),
    "gear_service_remove": Action(
        "/gear/service/{service_id}/remove",
        "remove an upkeep reminder for good",
        "Gear upkeep",
        does="remove",
        asks=(),
        **_GEAR,
    ),
    # Workouts and routes.
    "workout_copy": Action(
        "/workouts/copy",
        "copy a library workout into his own",
        "Your own workout",
        does="add",
        link="#/workouts",
        kind="knowledge",
    ),
    "workout_from_session": Action(
        "/workouts/from-session",
        "keep a planned session's workout in his library",
        "Your own workout",
        does="add",
        link="#/workouts",
        kind="knowledge",
    ),
    "start_add": Action(
        "/route-starts", "add a start point", "A start point", does="add", **_ROUTE
    ),
    "start_change": Action(
        "/route-starts/{start_id}", "change a start point", "A start point", **_ROUTE
    ),
    "start_delete": Action(
        "/route-starts/{start_id}/delete",
        "delete a start point",
        "A start point",
        does="remove",
        **_ROUTE,
    ),
    "start_restore": Action(
        "/route-starts/{start_id}/restore",
        "bring a start point back",
        "A start point",
        does="revert",
        **_ROUTE,
    ),
    "session_route_use": Action(
        "/plan/session/{session_id}/route/use",
        "put an existing route beside a planned session",
        "The route of a session",
        **_ROUTE,
    ),
    "session_route_delete": Action(
        "/plan/session/{session_id}/route/delete",
        "take the route off a session",
        "The route of a session",
        does="remove",
        **_ROUTE,
    ),
    "session_route_undo": Action(
        "/plan/session/{session_id}/route/undo",
        "bring a session's earlier route back",
        "The route of a session",
        does="revert",
        **_ROUTE,
    ),
    "session_route_send": Action(
        "/plan/session/{session_id}/route/garmin",
        "send a session's route to Garmin",
        "A route, sent to Garmin",
        asks=("garmin",),
        **_ROUTE,
    ),
    "session_route_unsend": Action(
        "/plan/session/{session_id}/route/garmin/delete",
        "take a session's route off Garmin",
        "A route, taken off Garmin",
        asks=("garmin",),
        **_ROUTE,
    ),
    # Photos and videos of an activity (ids from vibesynergy_media_list).
    "media_edit": Action(
        "/activity-media/edit",
        "caption of a photo or video",
        "A photo or video",
        without=("visibility",),
        **_MEDIA,
    ),
    "media_visibility": Action(
        "/activity-media/edit",
        "who may see a photo or video: private, share (may be on share links) or public_candidate",
        "A photo or video",
        without=("caption",),
        asks=(),
        **_MEDIA,
    ),
    "media_hide": Action(
        "/activity-media/remove",
        "hide a photo or video in VibeSynergy",
        "A photo or video, hidden",
        does="remove",
        **_MEDIA,
    ),
    "media_restore": Action(
        "/activity-media/restore",
        "show a hidden photo or video again",
        "A photo or video",
        does="revert",
        **_MEDIA,
    ),
    "public_text_remove": Action(
        "/activity-publication/remove",
        "take the text VibeSynergy put on Strava or Garmin away there; preview_version from "
        "vibesynergy_activity_publication_preview",
        "A public text, taken away",
        does="remove",
        asks=(),
        **_MEDIA,
    ),
    # What he measured or typed in.
    "lab_add": Action("/lab-results", "store a lab result", "A lab result", does="add", **_LAB),
    "lab_change": Action("/lab-results/{result_id}", "change a lab result", "A lab result", **_LAB),
    "lab_delete": Action(
        "/lab-results/{result_id}/delete",
        "delete a lab result",
        "A lab result",
        does="remove",
        **_LAB,
    ),
    "lab_undo": Action(
        "/lab-results/{result_id}/undo",
        "undo the last change of a lab result",
        "A lab result",
        does="revert",
        **_LAB,
    ),
    "typed_undo": Action(
        "/manual/undo",
        "take a typed-in weight, blood pressure or activity away",
        "A measurement you typed in",
        does="remove",
        asks=(),
        link="#/body",
        kind="measurement",
    ),
    "sizes_delete": Action(
        "/manual/sizes/remove",
        "delete one time of measuring girths",
        "Body measurements",
        does="remove",
        asks=(),
        link="#/body",
        kind="measurement",
    ),
    "complaint_entry": Action(
        "/diary/injury/entry",
        "take one log entry of a complaint back, or comment on it",
        "An entry of a complaint",
        link="#/injuries",
        kind="injury",
    ),
    # The knowledge base and the AI coach itself.
    "article_add": Action(
        "/kb/custom",
        "add an article of his own",
        "Your own article",
        does="add",
        asks=(),
        **_KB,
    ),
    "article_change": Action(
        "/kb/custom/edit",
        "change, archive or bring back an article of his own",
        "Your own article",
        asks=(),
        **_KB,
    ),
    "article_edit": Action(
        "/knowledge/article/edit",
        "a new version of any article",
        "An article",
        asks=(),
        **_KB,
    ),
    "rule_edit": Action(
        "/knowledge/rule/edit", "change a rule or switch it off", "A rule", asks=(), **_KB
    ),
    "coach_manner": Action(
        "/coach/policy",
        "the AI coach's profile, humour, strictness or detail (ids from coach_profiles_read)",
        "How the AI coach talks to you",
        link="#/coach",
    ),
    "coach_profile_text": Action(
        "/coach/profile/custom",
        "his own text of a profile (profile, text), or reset: true",
        "Your own text for the AI coach",
        method="PUT",
        asks=(),
        link="#/coach",
    ),
    "coach_entry_undo": Action(
        "/coach/retract/{entry_id}/undo",
        "bring a withdrawn coach entry back",
        "An entry in the coach log",
        does="revert",
        **_LOG,
    ),
    "earlier_version": Action(
        "/coach-log/revert",
        "bring an earlier version of a text in the coach log back (kind, target, version)",
        "An earlier version, back",
        does="revert",
        asks=(),
        **_LOG,
    ),
    "coach_reply": Action(
        "/coach/replies", "answer an entry of the AI coach", "Your answer to the AI coach", **_LOG
    ),
    "advice_refresh": Action(
        "/advice/refresh", "fetch new data and have today's advice written again"
    ),
    "settings_change": Action(
        "/prefs",
        "change preferences; changes: an object with one or more of "
        + "; ".join(f"{k} ({v})" for k, v in PREFS.items()),
        "Your preferences",
        link="#/settings",
    ),
}

_TOOL = "has its own tool: "
_KEYS = "a key, password, connection or who has access: the athlete's own step"
_MONEY = "decides what the AI may cost or do: the athlete's own step"
_FILE = "takes a file the athlete picks on the page"
_PAGE = "a page keeps it for itself"
_OUT = "deletes a whole recording at another service, for good: the athlete's own step"
_CHAT = "a button of the chat itself"
# Every other write route of the portal and why it is no action. ``*`` ends a prefix.
NOT_HERE: dict[str, str] = {
    "/about/check": _PAGE,
    "/activity-effort": _TOOL + "vibesynergy_activity_set_effort",
    "/activity-insight-correction": _TOOL + "chat_insight_correct",
    "/activity-media/undo": _TOOL + "media_edit with the old caption",
    "/activity-media/upload": _FILE,
    "/activity-publication": _TOOL + "vibesynergy_activity_publish",
    "/activity-publish*": _TOOL + "vibesynergy_activity_publish",
    "/activity-purpose": _TOOL + "vibesynergy_activity_set_purpose",
    "/activity-texts*": _TOOL + "the chat's function for a name and public text",
    "/advice/*": _PAGE,
    "/alerts/*": _PAGE,
    "/caldav/*": _KEYS,
    "/changes/{subject}/{change_id}/comments": _TOOL + "vibesynergy_change_comment",
    "/chat/*": _CHAT,
    "/coach-runner/*": _MONEY,
    "/coach/replies/{reply_id}": _PAGE,
    "/coach/retract/{entry_id}": _TOOL + "vibesynergy_coach_retract",
    "/coach/setup*": _MONEY,
    "/coach/threshold-confirm/{entry_id}": _TOOL + "threshold_accept",
    "/coach/{kind}/*": _TOOL + "coach_manner and vibesynergy_coach_memory_write",
    "/diary/checkin": _TOOL + "vibesynergy_checkin",
    "/diary/draft": _CHAT,
    "/diary/injury": _TOOL + "vibesynergy_log_injury",
    "/diary/limit": _TOOL + "vibesynergy_limit_add",
    "/diary/limit/{limit_id}": _TOOL + "vibesynergy_limit_change and vibesynergy_limit_end",
    "/diary/note": _TOOL + "vibesynergy_add_note and vibesynergy_edit_note",
    "/diary/sleep-incomplete": _TOOL + "vibesynergy_sleep_check_set",
    "/files/upload": _FILE,
    "/gear-available": _TOOL + "chat_equipment_form",
    "/garmin_rides/remove": _OUT,
    "/history*": _FILE,
    "/ical_feed/*": _KEYS,
    "/intervals_uploads/remove": _OUT,
    "/kb/note*": _TOOL + "vibesynergy_kb_note_add",
    "/knowledge/seed-prompts": _PAGE,
    "/lab-results/import*": _TOOL + "lab_add",
    "/lab-results/reader": _FILE,
    "/mail/*": _KEYS,
    "/manual/activity": _TOOL + "vibesynergy_manual_add",
    "/manual/blood-pressure": _TOOL + "vibesynergy_manual_add",
    "/manual/sizes": _TOOL + "vibesynergy_manual_add",
    "/manual/weight": _TOOL + "vibesynergy_manual_add",
    "/mcp*": _KEYS,
    "/open-parts": _PAGE,
    "/plan/changes": _TOOL + "vibesynergy_plan_settings_set",
    "/plan/drafts": _TOOL + "a concept in the chat",
    "/plan/panel": _MONEY,
    "/plan/preview": _TOOL + "vibesynergy_plan_replan_preview",
    "/plan/revisions/*": _TOOL + "vibesynergy_plan_revision_revert and _comment",
    "/plan/session/move": _TOOL + "vibesynergy_plan_session_move",
    "/plan/session/put-back": _TOOL + "vibesynergy_plan_session_skip",
    "/plan/session/skip": _TOOL + "vibesynergy_plan_session_skip",
    "/plan/session/{session_id}/route": _TOOL + "vibesynergy_session_route_suggest",
    "/plan/week/hours-choice": _TOOL + "vibesynergy_plan_week_set",
    "/push/*": _KEYS,
    "/race-priority": _TOOL + "vibesynergy_race_set_priority",
    "/races*": _TOOL + "the race and event tools",
    "/resync": _TOOL + "vibesynergy_refresh",
    "/routes*": _TOOL + "vibesynergy_route_make and vibesynergy_route_change",
    "/settings*": _KEYS,
    "/share_links*": _KEYS,
    "/sources/*": _KEYS,
    "/speech/*": _CHAT,
    "/sql": "free database queries go around the rules on private data",
    "/strava_uploads/remove": _OUT,
    "/strength/baselines": _TOOL + "vibesynergy_strength_baseline_set",
    "/thresholds/ignore": _TOOL + "threshold_dismiss",
    "/workouts/preview": _PAGE,
    "/workouts/save": _TOOL + "the chat's function for a workout",
}


def why_not(path: str) -> str | None:
    """The reason a route is no action; the longest entry that fits it."""
    found = [k for k in NOT_HERE if path == k or (k.endswith("*") and path.startswith(k[:-1]))]
    return NOT_HERE[max(found, key=len)] if found else None


def routers(rt: Any) -> list[APIRouter]:
    """The portal's own routers with something in them for the chat."""
    from vibesynergy.portal.api import build_router
    from vibesynergy.portal.coach_runner_api import build_coach_runner_router
    from vibesynergy.portal.settings_api import build_settings_router
    from vibesynergy.portal.thresholds_api import build_thresholds_router

    builders: list[Callable[[Any], APIRouter]] = [
        build_router,
        build_thresholds_router,
        build_settings_router,
        build_coach_runner_router,
    ]
    return [build(rt) for build in builders]


def endpoints(rt: Any) -> dict[tuple[str, str], Callable[..., Any]]:
    return {
        (method, route.path): route.endpoint
        for router in routers(ai_view.runtime(rt))
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }


def _parts(endpoint: Callable[..., Any]) -> tuple[str | None, Any, dict[str, Any]]:
    """An endpoint's body (its name and model, or ``dict``) and its other parameters."""
    hints = typing.get_type_hints(endpoint)
    hints.pop("return", None)
    body: tuple[str | None, Any] = (None, None)
    rest: dict[str, Any] = {}
    for name, hint in hints.items():
        kinds = [a for a in (typing.get_args(hint) or (hint,)) if isinstance(a, type)]
        model = next((a for a in kinds if issubclass(a, BaseModel)), None)
        if model is not None:
            body = (name, model)
        elif typing.get_origin(hint) is dict or hint is dict:
            body = (name, dict)
        else:
            rest[name] = next((a for a in kinds if a in (int, float, bool, str)), None)
    return body[0], body[1], rest


def parameters(action: Action, endpoint: Callable[..., Any]) -> dict[str, Any]:
    """What a call takes, as JSON schema: the path's parts and the body's fields together."""
    _, model, rest = _parts(endpoint)
    hidden = {*action.without, *(action.fixed or {})}
    signature = inspect.signature(endpoint).parameters
    names = {int: "integer", float: "number", bool: "boolean", str: "string"}
    schema: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
    if model is dict:
        schema["additionalProperties"] = True
    elif model is not None:
        found = model.model_json_schema()
        schema["properties"].update(found.get("properties") or {})
        schema["required"] += found.get("required") or []
        if found.get("$defs"):
            schema["$defs"] = found["$defs"]
    for name, kind in rest.items():
        if kind is not None:
            schema["properties"][name] = {"type": names[kind]}
            if signature[name].default is inspect.Parameter.empty:  # the path's, or a query's
                schema["required"].append(name)
    for name in hidden:
        schema["properties"].pop(name, None)
    schema["required"] = [n for n in schema["required"] if n not in hidden]
    return schema


def about_labs(arguments: Any) -> bool:
    """Whether a call is about the lab results themselves: there a test may be named, and what
    the answer says of it is kept apart."""
    return isinstance(arguments, dict) and str(arguments.get("action")).startswith("lab_")


def definition() -> dict[str, Any]:
    return {
        "name": TOOL,
        "description": (
            "Do what he can do in the app and no other tool does: approve or reject what waits, "
            "undo, settings, gear, start points, thresholds, lab results, photos, own articles, "
            "your manner. Call it without action for the list; with action only for its "
            "parameters; then with params ({} when it takes none)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "params": {"type": "object", "additionalProperties": True},
            },
            "additionalProperties": False,
        },
    }


def _describe(name: str, action: Action, endpoint: Callable[..., Any]) -> dict[str, Any]:
    out = {"action": name, "does": action.about, "params": parameters(action, endpoint)}
    if action.asks is not None:
        out["needs"] = "his plain yes in his next message; the first call with params says how"
    return out


def offer(rt: Any, name: str, action: Action, params: dict[str, Any]) -> dict[str, Any]:
    """The question kept on the answer: what a yes in the next message is a yes to."""
    places = list(action.asks or ())
    if params.get("destination") in chat_publish.NAMES:
        places.append(params["destination"])
    # ``label`` and ``params`` stand under the answer (ask_card.js): what he says yes to is not
    # only what the AI coach says about it.
    return {
        "action": name,
        "label": action.label,
        "params": params,
        "places": places,
        "question": chat_publish.question(rt, places, publish=False),
    }


ASK = (
    "Not done yet: this needs the athlete's own yes. The page shows him the action with these "
    "params under your answer and asks him there. Say in one sentence what happens and ask no "
    "question yourself in this answer. Call this again with the same params only "
    "after his next message is a plain yes."
)
SPOKEN = (
    "Not done: this yes was spoken in a live conversation and can be misheard. Ask him to type "
    "his yes in the message field: the app asks him again under this answer."
)


def note(found: dict[str, Any]) -> str:
    """The offer as a later turn reads it: the call to make after a yes."""
    call = {"action": found["action"], "params": found["params"]}
    tool = TOOL
    if found["action"] in HELD:
        # Its name and date are what the page shows; the tool takes a reason instead.
        call = {k: v for k, v in found["params"].items() if k not in SHOWN}
        tool, call = found["action"], {**call, "reason": "the athlete's own yes in the chat"}
    return f"[Klaar om uit te voeren met {tool}, alleen na zijn ja: {json.dumps(call)}]"


def _agreed(rt: Any, session_id: int, user: dict[str, Any], wanted: dict[str, Any]) -> bool:
    """Whether his message is a plain yes to the one question the last answer asked, and that
    question was about exactly this call."""
    row = chat_publish.last_answer(rt, session_id, user)
    if row is None:
        return False
    tools = row["tools"] or []
    offers = [t["ask"] for t in tools if t.get("ask")]
    if any(o != wanted for o in offers) or not offers or any(t.get("publish") for t in tools):
        return False  # nothing asked, or a yes that could be about something else
    return chat_publish.asked(row["text"], wanted["question"]) and chat_publish.plain_yes(
        user.get("text"), wanted["places"]
    )


# Tools of the AI coach that take a race or event away: also these wait for his typed yes.
RACE_DELETE = "vibesynergy_race_delete"
RACE_REVERT = "vibesynergy_race_revert"
HELD = (RACE_DELETE, RACE_REVERT)
SHOWN = ("name", "date")  # beside the call's own arguments, so he knows which one it is


def _race_gone(rt: Any, name: str, args: dict[str, Any]) -> dict[str, Any] | None:
    """What a call takes away, as the page shows it; None when it takes nothing away. Raises
    ValueError when it cannot be done."""
    from vibesynergy.query import race_events

    engine = ai_view.full(rt).engine
    try:
        if name == RACE_REVERT:
            audit_id = int(args.get("audit_id") or 0)
            race = race_events.added(engine, audit_id)
            given: dict[str, Any] = {"audit_id": audit_id}
        else:
            ident, scope = str(args.get("race_id") or ""), args.get("scope")
            race_events.pending_rows(engine, ident, None, scope)
            race = race_events.get(engine, ident)
            given = {"race_id": ident, **({"scope": scope} if scope else {})}
    except (TypeError, LookupError) as exc:
        raise ValueError(str(exc)) from exc
    if race is None:
        return None
    return {**given, "name": race.get("name"), "date": str(race.get("date"))}


def hold(
    rt: Any, session_id: int, user: dict[str, Any], name: str, args: Any
) -> dict[str, Any] | None:
    """A call that takes a race or event away without his yes: the question instead of the
    call (``ask``; None when it cannot be asked now). None when the call may run."""
    if name not in HELD or not isinstance(args, dict):
        return None
    try:
        shown = _race_gone(rt, name, args)
    except ValueError as exc:  # never through to the tool: that would skip the question
        return {"text": str(exc), "ask": None}
    if shown is None:
        return None
    wanted = {
        "action": name,
        "label": "A race or event, removed",
        "params": shown,
        "places": [],
        "question": chat_publish.question(rt, [], publish=False),
    }
    if (user.get("page") or {}).get("spoken"):
        return {"text": SPOKEN, "ask": None}
    if _agreed(rt, session_id, user, wanted):
        return None
    return {"text": ASK, "ask": wanted}


def _arguments(action: Action, endpoint: Callable[..., Any], params: dict[str, Any]) -> dict:
    """The endpoint's arguments. Raises ValueError with what is wrong, in plain words."""
    refused = sorted({*action.without, *(action.fixed or {})} & set(params))
    if refused:
        raise ValueError(f"not from the chat: {', '.join(refused)}")
    params = {**params, **(action.fixed or {})}
    body, model, rest = _parts(endpoint)
    out: dict[str, Any] = {}
    for name, kind in rest.items():
        if name in params and kind is not None and (model is dict or name not in _fields(model)):
            try:
                out[name] = kind(params.pop(name))
            except (TypeError, ValueError):
                raise ValueError(f"{name}: not a valid value") from None
        elif "{" + name + "}" in action.path:
            raise ValueError(f"{name} is needed")
    if body is None:
        if params:
            raise ValueError(f"unknown: {', '.join(sorted(params))}")
    elif model is dict:
        out[body] = params
    else:
        unknown = sorted(set(params) - _fields(model))
        if unknown:
            raise ValueError(f"unknown: {', '.join(unknown)}")
        try:
            out[body] = model(**params)
        except ValidationError as exc:
            lines = [
                f"{'.'.join(str(p) for p in e['loc']) or 'params'}: {e['msg']}"
                for e in exc.errors(include_url=False, include_input=False)
            ]
            raise ValueError("; ".join(lines)) from None
    return out


def _fields(model: Any) -> set[str]:
    return set(getattr(model, "model_fields", ()))


_IDS = ("id", "change_id", "audit_id", "revision", "revision_id", "status", "queued", "version")


def _brief(data: Any) -> dict[str, Any]:
    """What a write answers the model: its ids, never the whole page."""
    inner = data.get("data") if isinstance(data, dict) else None
    inner = inner if isinstance(inner, dict) else {}
    return {k: inner[k] for k in _IDS if isinstance(inner.get(k), str | int | bool)}


def _error(response: Response) -> str:
    try:
        found = json.loads(bytes(response.body))
    except ValueError:
        return "That did not work."
    return str(found.get("error") or found.get("detail") or "That did not work.")


def do(
    rt: Any, session_id: int, user: dict[str, Any], args: dict[str, Any], item: dict[str, Any]
) -> tuple[str, bool]:
    """``chat_app_do``: (what the model is told, whether it failed). ``item`` gets what the
    page shows under the answer, as for every write of the chat."""
    name = str(args.get("action") or "")
    action = ACTIONS.get(name)
    if action is None:
        listed = "\n".join(f"{key}: {found.about}" for key, found in ACTIONS.items())
        return f"{'There is no such action. ' if name else ''}Actions:\n{listed}", bool(name)
    endpoint = endpoints(rt).get((action.method, action.path))
    if endpoint is None:  # pragma: no cover - test_every_action_is_a_route
        return "This action is not there now.", True
    params = args.get("params")
    if isinstance(params, str):  # some models send an object as JSON text
        try:
            params = json.loads(params or "{}")
        except ValueError:
            params = None
    # A write without ``params`` only asks what it takes, also when it needs none.
    if "params" not in args and (not action.reads or parameters(action, endpoint)["required"]):
        return json.dumps(_describe(name, action, endpoint)), False
    params = {} if params is None and "params" not in args else params
    if not isinstance(params, dict):
        return "params: an object", True
    try:
        if name == "settings_change":
            _check_prefs(params)
        given = _arguments(action, endpoint, dict(params))
    except ValueError as exc:
        return f"{exc}\n{json.dumps(_describe(name, action, endpoint))}", True
    if action.asks is not None:
        wanted = offer(rt, name, action, params)
        if (user.get("page") or {}).get("spoken"):
            return SPOKEN, True
        if not _agreed(rt, session_id, user, wanted):
            item["ask"] = wanted
            return ASK, False
    try:
        answer = endpoint(**given)
    except HTTPException as exc:
        return str(exc.detail), True
    except (ValueError, LookupError) as exc:  # as the portal answers these: a plain line
        return str(exc) or "That was not found.", True
    if isinstance(answer, Response) and answer.status_code >= 400:
        return _error(answer), True
    if action.reads or not action.label:
        text = json.dumps(answer, ensure_ascii=False, default=str)
        return text[:READ_CHARS], False
    item["write"] = True
    item["link"] = action.link
    item["undo"] = {"link": action.link}
    item["what"] = {"kind": action.kind, "action": action.does, "key": None, "label": action.label}
    return json.dumps({"done": True, **_brief(answer)}), False


def _check_prefs(params: dict[str, Any]) -> None:
    changes = params.get("changes")
    names: Iterable[str] = changes if isinstance(changes, dict) else ()
    unknown = sorted(set(names) - set(PREFS))
    if unknown:
        raise ValueError(f"not from the chat: {', '.join(unknown)}. He changes that in Settings")
