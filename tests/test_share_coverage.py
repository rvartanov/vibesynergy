"""Every API call a shared page makes is part of its share link, or explicitly not.

The page modules are read as text: each ``get("…")`` / ``post("…")`` of a page and the
modules it imports must be allowed by ``share.PAGES`` for that page, or be listed in
NOT_SHARED with a reason. A new call on a shared page then can't silently fall outside
the link again.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from vibesynergy.portal import share

JS = Path(__file__).resolve().parents[1] / "src/vibesynergy/portal/static/js"
IMPORT = re.compile(r"""(?:import\s[^'"]*?from\s*|import\(\s*)["'](\.{1,2}/[^"']+)["']""")
CALL = re.compile(r"""(?<![\w.])(get|post)\(\s*[`"']([^`"'?]+)""")

# Share page -> its page module.
MODULES = {
    "dashboard": "dashboard",
    "activities": "activities",
    "planning": "planning",
    "schedule": "schedule",
    "zones": "zones",
    "coach": "coach",
    "gear": "gear",
    "sleep": "recovery",
    "recovery": "recovery",
    "injuries": "injuries",
    "body": "body",
    "metrics": "metrics",
    "correlations": "correlations",
    "sql": "sql",
}
# The start page shows the sections of the pages it took in (and the coach's advice).
GROUP = {"dashboard": ("today", "calendar", "diary", "coach")}
# Calls a shared page makes that stay with the owner; the page copes without them.
OWNER_ONLY = {
    ("GET", "/meta"),  # always allowed (share.ALWAYS)
    # The route of a planned session and the start points (#315): places, only for the owner.
    ("GET", "/route-starts"),
    ("POST", "/route-starts"),
    ("GET", "/routes"),
    ("GET", "/plan/session/x"),
    ("POST", "/plan/session/x"),
    # The one plan form (#1189): meta.plan_form is only there for the owner.
    ("GET", "/plan/form"),
    ("GET", "/plan/start-answers"),
    ("GET", "/plan/threshold-from-result"),
    ("GET", "/plan/threshold-from-test"),
    # The item sheet (#424 phase b): edits and its lists, never on a shared view.
    ("GET", "/races"),
    ("GET", "/workout-library"),
    ("POST", "/races"),
    # The working weights (#448): the owner's; the page leaves the card out of a shared view.
    ("GET", "/strength/baselines"),
    ("POST", "/strength/baselines"),
    ("POST", "/strength/baselines/confirm"),
    # Girths and skinfolds (#955): the row on Body is not drawn in a shared view.
    ("POST", "/manual/sizes"),
    ("GET", "/prefs"),  # the owner's menu and blocks; a shared view uses the defaults
    # One event with its repeat rule and workout (#424): only for the edit form, which a
    # shared view never shows.
    ("GET", "/races/x"),
    # The text card's warning icon comes from calendar_icons.js, which imports the item sheet
    # (#501); only the owner's calendar opens a sheet, a shared page never calls this.
    ("GET", "/calendar-items/x"),
    # The say-it box's calendar kinds (#463): a training, an activity, a race or a calendar
    # note is saved and undone by the owner; a shared view's card leaves those kinds out.
    ("POST", "/manual/activity"),
    ("POST", "/manual/undo"),
    ("POST", "/races/revert"),
    # Undoing the conversion of the fixed moments into events (#424): the owner's.
    ("POST", "/races/fixed-moments/undo"),
    # A running plan revision's progress (#267): the owner's; a shared view shows no line.
    ("GET", "/plan/revision-status"),
    # Calendar → Overview's plan line per week (#247): a calendar-only link shows the weeks
    # without it, so the plan's revisions stay with the plan links.
    ("GET", "/plan/season"),
    # The calendar's week text (#424 phase a): the week note of the plan, shown only when
    # the plan itself is shared; a calendar-only link shows the week without it.
    ("GET", "/planning"),
    # Plan → Progress (#592): the week cards read the calendar's data and are left out of a
    # link that does not share the calendar; the chart under them is the planning page's.
    ("GET", "/schedule"),
    ("GET", "/schedule/progress"),
    # The season chart (#1191) shows the whole plan with what was done: not drawn behind a link.
    ("GET", "/season-chart"),
    ("GET", "/weather"),  # a coming day's forecast on the day page: never in a shared view
    ("POST", "/prefs"),
    # Which sections are open on each screen (#960): a shared view starts from the defaults.
    ("GET", "/open-parts"),
    ("POST", "/open-parts"),
    ("POST", "/activity-effort"),  # the owner's own RPE
    ("POST", "/diary/sleep-incomplete"),  # marking a night is the owner's (#53)
    (
        "POST",
        "/diary/draft",
    ),  # the AI coach's draft of an entry (#463): the owner's coach, never in a link
    ("POST", "/race-priority"),
    ("GET", "/activity-annotation-preview"),  # publishing to Strava/Garmin is the owner's
    ("GET", "/activity-publication-preview"),
    ("POST", "/activity-publication"),
    ("POST", "/activity-publication/remove"),
    ("POST", "/activity-purpose"),
    ("POST", "/activity-insight-correction"),  # the insight correction is private (#114)
    # The workout's own texts and the Publish tick (#114): the private text never leaves
    # the owner's portal.
    ("GET", "/activity-texts"),
    ("POST", "/activity-texts"),
    ("POST", "/activity-texts/restore"),
    ("POST", "/activity-publish"),
    # The workout's gear card, your own gear and the gear mapping (#114): the owner's.
    ("GET", "/workout-gear"),
    ("POST", "/workout-gear"),
    ("GET", "/gear-map"),
    ("POST", "/gear-map"),
    ("POST", "/gear-own"),
    ("POST", "/gear-default"),
    ("GET", "/gear-available"),  # what the athlete can use (#256)
    ("POST", "/gear-available"),
    ("GET", "/plan/agreements"),  # the standing agreements about exercises
    ("POST", "/plan/agreements"),
    ("POST", "/plan/agreements/preview"),
    ("GET", "/settings"),  # configuration
    ("POST", "/settings"),
    ("POST", "/settings/restart"),
    ("GET", "/weather/places"),  # choosing the weather place is the owner's (Settings)
    ("GET", "/events/subscriptions"),  # the coach's webhook links (Coach → Settings)
    ("POST", "/events/subscriptions"),
    ("POST", "/garmin/deliver_now"),  # "Try again" on the watch card (#232): the owner's
    ("GET", "/plan/builder"),  # the plan builder's settings are the owner's
    ("GET", "/plan/ready"),  # ready-made plans write the owner's calendar (#430)
    ("POST", "/plan/ready"),
    ("POST", "/plan/session/move"),  # changing the plan is the owner's
    ("POST", "/plan/session/skip"),
    ("POST", "/plan/session/put-back"),  # #330
    ("POST", "/plan/session/group-training"),
    ("POST", "/plan/week/hours-choice"),  # #679: the week's target vs. feasible choices
    # The preview, carrying out and drafts of the owner's own plan changes (#245).
    ("POST", "/plan/preview"),
    ("POST", "/plan/changes"),
    ("GET", "/plan/panel"),  # the internal review of the owner's plan
    ("POST", "/plan/panel"),
    ("GET", "/plan/drafts"),
    ("POST", "/plan/drafts"),
    ("GET", "/push"),  # push notifications are the owner's device
    ("POST", "/push/subscribe"),
    ("POST", "/push/unsubscribe"),
    ("POST", "/push/test"),
    ("POST", "/settings/update"),
    ("POST", "/thresholds"),  # thresholds change in the owner's portal only
    ("POST", "/thresholds/set"),
    ("POST", "/thresholds/push"),
    ("GET", "/coach"),  # the coach's memory and settings
    ("POST", "/coach"),
    ("GET", "/coach-runner"),
    ("POST", "/coach-runner"),
    ("GET", "/speech"),  # the speech service runs on the owner's key
    ("POST", "/speech"),
    # The day's advice on the Coach page and its update button are the owner's (#89); a
    # shared start page shows the advice from /dashboard.
    ("GET", "/advice"),
    ("GET", "/advice/refresh"),
    ("POST", "/advice/refresh"),
    ("GET", "/mcp_clients"),
    ("GET", "/knowledge/archive"),
    ("POST", "/coach-log/revert"),
    ("POST", "/changes"),  # undo and comment on an applied change (#236) are the owner's
    ("POST", "/coach/replies"),
    ("POST", "/coach/threshold-confirm"),
    ("POST", "/knowledge/article/edit"),
    ("POST", "/knowledge/rule/edit"),
    ("POST", "/knowledge/proposal"),
    ("POST", "/knowledge/seed-prompts"),
    ("POST", "/gear"),  # gear settings are the owner's
    ("GET", "/setup"),  # the "Get started" guide is the owner's; a shared view never asks
    # The chat with the AI coach and what it applies or undoes are the owner's (#382); the
    # plan page's request block that opens it is not drawn in a shared view.
    ("GET", "/chat"),
    ("GET", "/series"),  # a chart in the chat (#1046); a shared Metrics page has it in PAGES
    ("POST", "/chat"),
    ("POST", "/plan/revisions"),
    ("POST", "/plan_chat_changes"),
    # Keeping a workout in the library is the owner's (#443): a shared link allows no writes, and
    # the item sheet's button is as owner-only as its Save.
    ("POST", "/workouts/from-session"),
}
# The parts of the app under an answer in the chat (#1049) draw other pages' components. The
# chat is the owner's alone, so what those pages ask for is no call of the shared page.
CHAT_PARTS = JS / "chat_parts.js"
# Diary reads and writes count under the Diary page, also where another page shows them.
DIARY = {
    ("GET", "/diary"),
    ("GET", "/notes"),
    ("POST", "/diary/note"),
    ("POST", "/diary/checkin"),
    ("POST", "/diary/injury"),
}


def _modules(name: str) -> set[Path]:
    seen: set[Path] = set()
    todo = [(JS / "pages" / f"{name}.js").resolve()]
    while todo:
        path = todo.pop()
        if path in seen or path == CHAT_PARTS or not path.exists() or "vendor" in path.parts:
            continue
        seen.add(path)
        todo += [(path.parent / m).resolve() for m in IMPORT.findall(path.read_text())]
    return seen


def _calls(name: str) -> set[tuple[str, str]]:
    out = set()
    for path in _modules(name):
        for method, target in CALL.findall(path.read_text()):
            route = "/" + target.split("${")[0].strip("/")
            if "${" in target:
                route += "/x"  # an id after the route: /coach/report/<id>
            out.add((method.upper(), route))
    return out


def _owner_only(method: str, route: str) -> bool:
    return any(method == m and (route == r or route.startswith(r + "/")) for m, r in OWNER_ONLY)


@pytest.mark.parametrize("page", sorted(MODULES))
def test_every_call_of_a_shared_page_is_in_its_link(page: str) -> None:
    link = share.Share("x", "t", (page, "diary", *GROUP.get(page, ())), True)
    missing = sorted(
        f"{m} {r}"
        for m, r in _calls(MODULES[page])
        if not link.allows(m, r) and not _owner_only(m, r) and (m, r) not in DIARY
    )
    assert not missing, f"{page}: add to share.PAGES or OWNER_ONLY: {missing}"


def test_everything_means_every_page_also_later_ones() -> None:
    link = share.Share("x", "t", (share.ALL,), False)
    assert set(link.public()["pages"]) == set(share.PAGES) and link.public()["all"]
    assert link.allows("GET", "/gear") and link.allows("GET", "/coach/report/12")
    assert not link.allows("GET", "/coach/report/12/x") and not link.allows("GET", "/settings")
    assert not link.allows("POST", "/diary/note")  # read only
    assert set(share.CHOICES) <= set(share.PAGES)
